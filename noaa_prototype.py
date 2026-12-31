#!/usr/bin/python3
"""Temporary experimental receiver. Loopback-only control; output raw s16le 48 kHz.
F Hz, M FM|AM, S dBFS, P (channel mean power dBFS), GET.
The 8 kHz one-sided channel cutoff is at half amplitude: sidebands near
8 kHz are attenuated. Channel selectivity differs from 10 kHz total RF.
"""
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
            return json.dumps({'ok': True, 'generation': generation, 'sequence': sequence, 'power_dbfs': value}, allow_nan=False)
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
                    weights = .005 * np.power(.995, np.arange(n-1, -1, -1))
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
    def set_squelch(self,v):
        with self.state_lock:
            self.probe.reset(None)
            self.squelch.set_threshold(v)
            self.threshold = v
            self.generation += 1
            self.probe.reset(self.generation)
    def power_sample(self):
        with self.state_lock: return self.probe.sample()
    def power(self): return self.power_sample()[2]

def make_receiver(path, source):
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
            self.connect(self.selector,blocks.multiply_const_ff(12000),blocks.float_to_short(1,1),blocks.file_sink(gr.sizeof_short,path,False))
    return Receiver(path)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('path')
    parser.add_argument('--duration', type=float, default=None)
    args=parser.parse_args()
    try: deadline=runtime_deadline(args.duration, time.monotonic())
    except ValueError as e: parser.error(str(e))
    import osmosdr
    source=osmosdr.source(args='rtl=0,offset_tune=1')
    source.set_sample_rate(960000); set_center_frequency(source, tuning_plan(162400000)[0])
    source.set_freq_corr(0); source.set_gain_mode(False); source.set_gain(40); source.set_if_gain(40); source.set_bb_gain(0)
    rx=make_receiver(args.path, source)
    server=make_server(rx)
    try:
        rx.start()
    except Exception:
        server.server_close()
        raise
    done=threading.Event()
    def stop(*args): done.set()
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    print('READY',file=sys.stderr,flush=True)
    try:
        while not done.is_set() and (deadline is None or time.monotonic()<deadline): server.handle_request()
    finally:
        server.server_close(); rx.stop(); rx.wait()
if __name__=='__main__': main()
