#!/usr/bin/python3
"""Transient, receiver-only GNU Radio -> FIFO -> FFmpeg -> Icecast source."""
import base64, os, pathlib, select, shutil, signal, socket, subprocess, sys, tempfile

def connect_source(host, port, password):
    s=socket.create_connection((host,port),timeout=5)
    try:
        auth=base64.b64encode(('source:'+password).encode()).decode('ascii')
        s.sendall(('SOURCE /scanner.mp3 HTTP/1.0\r\nAuthorization: Basic '+auth+'\r\nContent-Type: audio/mpeg\r\nIce-Name: Scanner\r\n\r\n').encode('ascii'))
        response=b''
        while b'\r\n\r\n' not in response and len(response)<8192:
            data=s.recv(1024)
            if not data: break
            response+=data
        if not response.startswith((b'HTTP/1.0 200 ',b'HTTP/1.1 200 ')):
            raise RuntimeError('Icecast rejected source')
        s.settimeout(10)
        return s
    except BaseException:
        s.close(); raise

def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    root=pathlib.Path(__file__).resolve().parent
    secret=(pathlib.Path.home()/'.local/share/jeep-sdr/source-secret').read_text().strip()
    sock=connect_source('127.0.0.1',8000,secret)
    d=tempfile.mkdtemp(prefix='noaa-stream-',dir=os.environ['XDG_RUNTIME_DIR'])
    fifo=os.path.join(d,'receiver.pcm'); os.mkfifo(fifo,0o600)
    rx=ff=None
    try:
        rx=subprocess.Popen(['/usr/bin/python3',str(root/'noaa_prototype.py'),fifo,'--headphones'],stdout=subprocess.DEVNULL)
        ff=subprocess.Popen(['ffmpeg','-nostdin','-hide_banner','-loglevel','warning','-f','s16le','-ar','48000','-ac','1','-i',fifo,'-c:a','libmp3lame','-b:a','64k','-f','mp3','pipe:1'],stdout=subprocess.PIPE)
        while True:
            if rx.poll() is not None: raise RuntimeError('receiver ended; closing source')
            if not select.select([ff.stdout],[],[],1)[0]:
                if ff.poll() is not None: raise RuntimeError('encoder ended; closing source')
                continue
            data=os.read(ff.stdout.fileno(),8192)
            if not data: raise RuntimeError('encoder ended; closing source')
            sock.sendall(data)
    finally:
        sock.close()
        for p in (rx,ff):
            if p and p.poll() is None: p.terminate()
        for p in (rx,ff):
            if p:
                try: p.wait(timeout=5)
                except subprocess.TimeoutExpired: p.kill(); p.wait()
        shutil.rmtree(d,ignore_errors=True)
if __name__=='__main__': main()
