#!/usr/bin/python3
"""Temporary experimental receiver. Loopback-only control; output raw s16le 48 kHz.
F Hz, M FM|AM, S dBFS, P (channel mean power dBFS), GET.
The 8 kHz one-sided channel cutoff is at half amplitude: sidebands near
8 kHz are attenuated. Channel selectivity differs from 10 kHz total RF.
"""
import os, subprocess
import argparse, json, math, secrets, signal, socketserver, sys, threading, time


def json_command(rx, text):
    try:
        request = json.loads(text, parse_constant=lambda x: (_ for _ in ()).throw(ValueError('nonfinite')))
        if not isinstance(request, dict): raise ValueError('object required')
        if request.get('op') == 'tune' and set(request) == {'op', 'frequency', 'mode', 'threshold'}:
            f, m, t = request['frequency'], request['mode'], request['threshold']
            if type(f) is not int or not 24000000 <= f <= 1700000000: raise ValueError('frequency range')
            if m not in ('FM', 'AM'): raise ValueError('mode')
            if type(t) not in (int, float) or not math.isfinite(t) or not -160 <= t <= 0: raise ValueError('threshold')
            return json.dumps({'ok': True, 'generation': rx.tune(f, m, t)})
        if request == {'op': 'power'}:
            generation, sequence, value = rx.power_sample()
            result = dict(ok=True, generation=generation, sequence=sequence, power_dbfs=value)
            if hasattr(rx, 'spectrum'):
                try: result['audio_spectrum'] = rx.spectrum.preview(generation)
                except Exception: result['audio_spectrum'] = None  # never interrupt scan
            return json.dumps(result, allow_nan=False)
        raise ValueError('bad command')
    except Exception:
        return json.dumps({'ok': False, 'error': 'invalid request or receiver unavailable'})


def make_power_probe(gr, np, lock):
    class PowerProbe(gr.sync_block):
        def __init__(self):
            gr.sync_block.__init__(self, name='fresh channel power', in_sig=[np.complex64], out_sig=None)
            self.average = 0.0
            self.sequence = 0
            self.generation = None
            self.weights = .005 * np.power(.995, np.arange(1023, -1, -1))
        def reset(self, generation):
            self.average = 0.0
            self.sequence = 0
            self.generation = generation
        def work(self, inputs, outputs):
            with lock:
                samples = inputs[0]
                # Weighted blocks implement y[n] = .995*y[n-1] + .005*|x[n]|².
                for start in range(0, len(samples), 1024):
                    part = samples[start:start+1024]
                    n = len(part)
                    weights = self.weights[-n:]
                    power = np.square(part.real.astype(np.float64)) + np.square(part.imag.astype(np.float64))
                    self.average = self.average * (.995 ** n) + float(np.dot(power, weights))
                if len(samples): self.sequence += len(samples)
                return len(samples)
        def sample(self):
            if self.generation is None or self.sequence == 0: raise RuntimeError('no fresh samples')
            return self.generation, self.sequence, 10*math.log10(max(self.average, 1e-20))
    return PowerProbe()

def runtime_deadline(seconds, now):
    if seconds is None: return None
    if not math.isfinite(seconds) or seconds <= 0: raise ValueError('duration must be positive')
    return now + seconds

def tuning_plan(frequency):
    return frequency - 150000, 150000

def make_am_branch(analog, filt):
    return (analog.agc2_cc(attack_rate=0.0003, decay_rate=0.0003, reference=1.0, gain=1.0, max_gain=100),
            analog.am_demod_cf(channel_rate=48000, audio_decim=1, audio_pass=5000, audio_stop=6500),
            filt.dc_blocker_ff(1024, True))

class ReceiverConfig:
    rate=960000
    decimation=20
    quad_rate=48000
    stages=(10,2)
    cutoff=8000
    transition=3000

def command(rx, text):
    if text.lstrip().startswith(('{', '[')):
        return json_command(rx, text)
    p=text.strip().split()
    try:
        if len(p)==2 and p[0]=='F':
            f=int(p[1])
            if not 24000000 <= f <= 1700000000: raise ValueError('frequency range')
            rx.set_frequency(f); return 'OK'
        if len(p)==2 and p[0]=='M' and p[1] in ('AM','FM'):
            rx.set_mode(p[1]); return 'OK'
        if len(p)==2 and p[0]=='S':
            v=float(p[1])
            if not math.isfinite(v) or not -160 <= v <= 0: raise ValueError('squelch range')
            rx.set_squelch(v); return 'OK'
        if p==['P']: return '%.2f' % rx.power()
        if p==['AUDIO'] and getattr(rx, 'headphones', None):
            tap = rx.headphones
            return json.dumps(dict(written_bytes=tap.written, dropped_bytes=tap.dropped, nonzero_samples=tap.nonzero))
        if p==['GET']: return f'{rx.frequency} {rx.mode} {rx.threshold}'
    except Exception as e: return 'ERR '+str(e)
    return 'ERR bad command'

def make_server(rx, address=('127.0.0.1', 17356)):
    if address[0] != '127.0.0.1': raise ValueError('loopback required')
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(1)
            try:
                while True:
                    line = self.rfile.readline(65537)
                    if not line: break
                    if len(line) > 65536 or not line.endswith(b'\n'): break
                    self.wfile.write((command(rx,line.decode('ascii','replace'))+'\n').encode())
                    self.wfile.flush()
            except (OSError, ValueError):
                pass
    server = socketserver.TCPServer(address, Handler)
    server.timeout = .2
    return server


def set_center_frequency(source, frequency):
    actual = source.set_center_freq(frequency)
    if isinstance(actual, (int, float)) and (not math.isfinite(actual) or actual <= 0):
        raise RuntimeError('tune failed')

class ReceiverControl:
    def tune(self, f, m, t):
        with self.state_lock:
            self.probe.reset(None)
            set_center_frequency(self.src, tuning_plan(f)[0])
            self.selector.set_input_index(0 if m=='FM' else 1)
            self.squelch.set_threshold(t)
            self.frequency, self.mode, self.threshold = f, m, t
            self.generation += 1
            self.probe.reset(self.generation)
            if hasattr(self, "spectrum"): self.spectrum.reset(self.generation)
            if hasattr(self, "rf"): self.rf.reset(self.generation)
            return self.generation
    def set_frequency(self,v):
        with self.state_lock: self.tune(v, self.mode, self.threshold)
    def set_mode(self,v):
        with self.state_lock:
            self.probe.reset(None)
            self.selector.set_input_index(0 if v=='FM' else 1)
            self.mode = v
            self.generation += 1
            self.probe.reset(self.generation)
            if hasattr(self, "spectrum"): self.spectrum.reset(self.generation)
            if hasattr(self, "rf"): self.rf.reset(self.generation)
    def set_squelch(self,v):
        with self.state_lock:
            self.probe.reset(None)
            self.squelch.set_threshold(v)
            self.threshold = v
            self.generation += 1
            self.probe.reset(self.generation)
            if hasattr(self, "spectrum"): self.spectrum.reset(self.generation)
            if hasattr(self, "rf"): self.rf.reset(self.generation)
    def power_sample(self):
        with self.state_lock: return self.probe.sample()
    def power(self): return self.power_sample()[2]

class Spectrum:
    """Single DSP writer; bounded immutable sample windows, lazy cached FFTs.

    Consume real successive windows even if USB delivered a batch. Slow
    clients skip old data rather than increasing playback/graph latency.
    """
    def __init__(self, np, clock=time.monotonic):
        self.np, self.clock = np, clock
        window = np.hanning(self.size)
        self.window = window * (self.scale / window.sum())
        self.serial = 0
        self.cache_lock = threading.Lock()
        self.reset(None)

    def reset(self, generation):
        # Late scheduler callbacks can only modify the retired source.
        self.source = [generation, self.clock() + .15, (), b'']

    def push(self, samples):
        src = self.source
        now = self.clock()
        if now < src[1] or not len(samples): return
        tail = src[3] + samples.tobytes()
        while len(tail) >= self.width:
            self.serial += 1
            entry = [now, self.serial, tail[:self.width], None]
            src[2] = src[2][-4:] + (entry,)
            tail = tail[self.hop:]
        src[3] = tail

    def next_frame(self, generation, after=None):
        current, _, entries, _ = self.source
        if current != generation or not entries: return None
        now = self.clock()
        entry = entries[-1] if after is None else next((e for e in entries if e[1] > after and now-e[0] < .2), None)
        if not entry or now - entry[0] > .3: return None
        with self.cache_lock:
            if entry[3] is None:
                bins = self.analyze(entry[2])
                entry[3] = dict(at=entry[0], id=entry[1], bins=bins, silent=not bins)
            return entry[3]

    def read(self, generation):
        return self.next_frame(generation)

    def db(self, magnitude):
        np = self.np
        return np.rint(20*np.log10(np.maximum(magnitude, 1e-5))).astype(int).tolist()


class AudioSpectrum(Spectrum):
    size, scale, width, hop = 2048, 2/32768, 4096, 3072  # 32 ms hop

    def reset(self, generation):
        super().reset(generation)
        self.preview_frame = None

    def preview(self, generation):
        # Backwards-compatible status field, independent of the fast stream.
        if self.source[0] != generation: return None
        if not self.preview_frame or self.clock()-self.preview_frame['at'] >= .24:
            self.preview_frame = self.read(generation)
        return self.preview_frame

    def analyze(self, raw):
        np = self.np
        samples = np.frombuffer(raw, dtype=np.int16)
        if not np.any(samples): return []
        return self.db(np.abs(np.fft.rfft(samples * self.window)[13:146]))


class RFSpectrum(Spectrum):
    size, scale, width, hop = 1024, 1, 8192, 8192

    def analyze(self, raw):
        np = self.np
        samples = np.frombuffer(raw, dtype=np.complex64)
        if not np.any(samples): return []
        # Tuner is 150 kHz below selection: crop -150..+450 kHz from
        # tuner => +/-300 kHz from channel. Four 937.5 Hz bins per bar.
        center = self.size//2 + round(tuning_plan(0)[1]*self.size/ReceiverConfig.rate)
        mag = np.abs(np.fft.fftshift(np.fft.fft(samples*self.window)))
        return self.db(mag[center-320:center+320].reshape(160,4).max(axis=1))


def connect_rf(graph, gr, blocks, np, source, spectrum):
    class Tap(gr.sync_block):
        def __init__(self):
            gr.sync_block.__init__(self, name='IQ snapshots', in_sig=[(np.complex64,1024)], out_sig=None)
        def work(self, inputs, outputs):
            spectrum.push(inputs[0])
            return len(inputs[0])
    tap = Tap()
    # Keep entire contiguous vectors, never decimate individual IQ samples.
    vectors = blocks.stream_to_vector(gr.sizeof_gr_complex,1024)
    # Default 64 KiB holds only eight vectors; avoid tiny scheduler bursts.
    vectors.set_min_output_buffer(32)
    graph.connect(source, vectors, blocks.keep_one_in_n(1024*gr.sizeof_gr_complex,30), tap)
    return tap


def spectrum_server(rx, port=17357):
    import socket
    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = daemon_threads = True
    slots = threading.BoundedSemaphore(8)
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            if not slots.acquire(False): return
            try:
                # Linux nice is per-thread. Do not compete with PCM on overload.
                os.nice(5)
                self.connection.settimeout(1)
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                feed = {b'audio\n':rx.spectrum, b'rf\n':rx.rf}.get(self.rfile.readline(8))
                if not feed: return
                after = None
                deadline = time.monotonic()
                heartbeat = 0
                while True:
                    generation = rx.generation
                    frame = feed.next_frame(generation, after)
                    now = time.monotonic()
                    if frame and generation == rx.generation:
                        after = frame['id']
                        payload = json.dumps([str(generation), frame['at'], after, frame['bins']], separators=(',',':'), allow_nan=False)
                        self.wfile.write(payload.encode()+b'\n')
                        heartbeat = now + .25
                    elif now >= heartbeat:
                        self.wfile.write(b'null\n')
                        heartbeat = now + .25
                    deadline = max(deadline+.031, now+.012)
                    time.sleep(max(0,deadline-time.monotonic()))
            except OSError:
                pass
            finally:
                slots.release()
    return Server(('127.0.0.1',port),Handler)


class Headphones:
    """Only the control thread starts/reaps aplay. DSP never waits for it."""
    def __init__(self):
        import numpy as np
        self.count_nonzero = np.count_nonzero
        self.player = self.fd = None
        self.lock = threading.Lock()
        self.retry = 0
        self.written = self.dropped = self.nonzero = 0

    def write(self, pcm):
        n = 0
        if self.lock.acquire(False):
            try:
                if self.fd is not None:
                    n = os.write(self.fd, pcm)
            except OSError:  # full pipe or player gone
                pass
            finally:
                self.lock.release()
        self.written += n
        self.dropped += len(pcm) - n
        if n:
            self.nonzero += int(self.count_nonzero(memoryview(pcm)[:n].cast('h')))

    def maintain(self):
        if self.player and self.player.poll() is None:
            return
        if time.monotonic() < self.retry:
            return
        self.retry = time.monotonic() + 5
        self.close()
        try:
            self.player = subprocess.Popen([
                '/usr/bin/aplay', '-q', '-D', 'plughw:CARD=Headphones,DEV=0',
                '-t', 'raw', '-f', 'S16_LE', '-c', '1', '-r', '48000',
                '--buffer-time=200000', '--period-time=20000'],
                stdin=subprocess.PIPE, bufsize=0, pipesize=65536)
            fd = self.player.stdin.fileno()
            os.set_blocking(fd, False)
            with self.lock:
                self.fd = fd
        except OSError as exc:
            print('Headphones unavailable:', exc, file=sys.stderr)
            self.close()

    def close(self):
        with self.lock:
            self.fd = None
        if self.player:
            self.player.stdin.close()
            try:
                self.player.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                self.player.kill()
                self.player.wait()
            self.player = None


def make_audio_tap(gr, np, headphones, spectrum=None):
    class AudioTap(gr.sync_block):
        def __init__(self):
            gr.sync_block.__init__(self, name='local PCM', in_sig=[np.int16], out_sig=None)

        def work(self, inputs, outputs):
            samples = inputs[0]
            if headphones: headphones.write(samples.tobytes())
            if spectrum is not None: spectrum.push(samples)
            return len(samples)
    return AudioTap()


def make_receiver(path, source, headphones=None):
    from gnuradio import gr, blocks, analog, filter
    from gnuradio.filter import firdes
    import numpy as np
    class Receiver(ReceiverControl, gr.top_block):
        def __init__(self,path):
            gr.top_block.__init__(self,'experimental receiver')
            self.frequency=162400000; self.mode='FM'; self.threshold=-150.0
            self.state_lock = threading.RLock()
            self.generation = secrets.randbits(62) + 1
            self.src=source
            pre=filter.freq_xlating_fir_filter_ccc(10,firdes.low_pass(1,960000,25000,25000),tuning_plan(self.frequency)[1],960000)
            chan=filter.fir_filter_ccf(2,firdes.low_pass(1,96000,ReceiverConfig.cutoff,ReceiverConfig.transition))
            self.probe=make_power_probe(gr, np, self.state_lock)
            self.probe.reset(self.generation)
            self.squelch=analog.pwr_squelch_cc(self.threshold,0.001,0,False)
            fm=analog.nbfm_rx(audio_rate=48000,quad_rate=48000,tau=75e-6,max_dev=5000)
            agc,am,dc=make_am_branch(analog,filter)
            self.selector=blocks.selector(gr.sizeof_float,0,0)
            self.connect(self.src,pre,chan); self.connect(chan,self.probe); self.connect(chan,self.squelch)
            self.connect(self.squelch,fm,(self.selector,0)); self.connect(self.squelch,agc,am,dc,(self.selector,1))
            pcm = blocks.float_to_short(1,1)
            self.connect(self.selector,blocks.multiply_const_ff(12000),pcm,blocks.file_sink(gr.sizeof_short,path,False))
            self.headphones = headphones
            self.rf = RFSpectrum(np)
            self.rf.reset(self.generation)
            self.rf_tap = connect_rf(self, gr, blocks, np, self.src, self.rf)
            self.spectrum = AudioSpectrum(np)
            self.spectrum.reset(self.generation)
            # Keep the Python block alive while the C++ scheduler uses it.
            self.audio_tap = make_audio_tap(gr, np, headphones, self.spectrum)
            self.connect(pcm, self.audio_tap)
    return Receiver(path)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('path')
    parser.add_argument('--headphones', action='store_true')
    parser.add_argument('--duration', type=float, default=None)
    args=parser.parse_args()
    try: deadline=runtime_deadline(args.duration, time.monotonic())
    except ValueError as e: parser.error(str(e))
    import osmosdr
    source=osmosdr.source(args='rtl=0,offset_tune=1')
    source.set_sample_rate(960000); set_center_frequency(source, tuning_plan(162400000)[0])
    source.set_freq_corr(0); source.set_gain_mode(False); source.set_gain(40); source.set_if_gain(40); source.set_bb_gain(0)
    headphones = Headphones() if args.headphones else None
    rx=make_receiver(args.path, source, headphones)
    server=make_server(rx)
    try:
        if headphones: headphones.maintain()  # prepare nonblocking sink before first PCM burst
        rx.start()
    except Exception:
        server.server_close()
        if headphones: headphones.close()
        raise
    try:
        streams = spectrum_server(rx)
        threading.Thread(target=streams.serve_forever, daemon=True).start()
    except OSError as exc:
        print('Spectrum unavailable:', exc, file=sys.stderr)
    done=threading.Event()
    def stop(*args): done.set()
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    print('READY',file=sys.stderr,flush=True)
    try:
        while not done.is_set() and (deadline is None or time.monotonic()<deadline):
            if headphones: headphones.maintain()
            server.handle_request()
    finally:
        server.server_close(); rx.stop(); rx.wait()
        if headphones: headphones.close()
if __name__=='__main__': main()