#!/usr/bin/env python3
"""Explicit handoff from the observed transient GNU Radio chain; run as Pi user."""
import argparse, json, os, pathlib, signal, socket, subprocess, sys, time, urllib.request

HOME = pathlib.Path.home()
BASE = HOME / '.local/share/jeep-sdr/gnuradio'
STATE = BASE / 'handoff-state.json'
OLD_RX = HOME / '.cache/rtl-udp-spike/integrated-check/noaa_stream.py'
ICE = HOME / '.local/share/jeep-sdr/icecast.xml'
SECRET = HOME / '.local/share/jeep-sdr/source-secret'
NEW = ('jeep-gnuradio.service', 'jeep-icecast.service')
OLD = ('noaa-headless-live.service', 'jeep-icecast-live.service')

def ctl(*args, check=True):
    return subprocess.run(['systemctl', '--user', *args], check=check, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

def active(unit): return ctl('is-active', '--quiet', unit, check=False)

def control(cmd):
    with socket.create_connection(('127.0.0.1', 17356), timeout=1) as s:
        s.sendall((cmd+'\n').encode()); return s.recv(1024).decode().strip()

def wait_for(fn, timeout=45):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        try:
            value=fn()
            if value: return value
        except (OSError, ValueError): pass
        time.sleep(.25)
    raise RuntimeError('Timed out waiting for receiver/stream readiness')

def stream():
    with urllib.request.urlopen('http://127.0.0.1:8000/scanner.mp3',timeout=3) as f:
        return len(f.read(4096)) == 4096

def verify():
    wait_for(lambda: control('GET'))
    wait_for(stream)

def tune(value):
    fields=value.split()
    if len(fields)!=3: raise RuntimeError('invalid saved receiver state')
    for cmd in ('F '+fields[0], 'M '+fields[1], 'S '+fields[2]):
        if control(cmd) != 'OK': raise RuntimeError('receiver rejected restored state')
    if control('GET').split() != fields: raise RuntimeError('receiver state did not restore')

def run_transient(name, command, env=()):
    subprocess.run(['systemd-run','--user','--unit='+name,*env,*command],check=True)

def rollback(state):
    ctl('disable', *NEW, check=False)
    ctl('stop', *NEW, check=False)
    if any(active(x) for x in NEW): raise RuntimeError('new services still active; not starting old owners')
    if state['ice'] and not active(OLD[1]):
        run_transient('jeep-icecast-live',['/usr/bin/icecast2','-c',str(ICE)])
    if state['rx'] and not active(OLD[0]):
        run_transient('noaa-headless-live',['/usr/bin/python3',str(OLD_RX)],['--setenv=XDG_RUNTIME_DIR='+os.environ['XDG_RUNTIME_DIR']])
    if state['rx']:
        wait_for(lambda: control('GET'))
        tune(state['tuning'])
        if state['ice']: wait_for(stream)
    print('Prior transient chain restored and checked' if state['rx'] else 'Prior inactive receiver state restored')

def handoff():
    for path in (OLD_RX, OLD_RX.parent/'noaa_prototype.py', ICE, SECRET, BASE/'noaa_stream.py', BASE/'noaa_prototype.py'):
        if not path.is_file() or not os.access(path,os.R_OK): raise RuntimeError('Missing or unreadable artifact: '+str(path))
    if any(active(x) for x in NEW): raise RuntimeError('New services already active; inspect before handoff')
    if active('gqrx-noaa-live.service') or active('gqrx-noaa-stream.service'):
        raise RuntimeError('Gqrx is active; this handoff is for the observed GNU Radio transient chain')
    state={'rx':active(OLD[0]),'ice':active(OLD[1]),'tuning':None}
    if state['rx']:
        state['tuning']=control('GET')
        if len(state['tuning'].split()) != 3: raise RuntimeError('Cannot capture current receiver tuning')
    BASE.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(state)); os.chmod(tmp,0o600); tmp.replace(STATE)
    try:
        ctl('stop', *OLD, check=False)
        if any(active(x) for x in OLD): raise RuntimeError('prior services still active')
        ctl('start', 'jeep-icecast.service')
        ctl('start', 'jeep-gnuradio.service')
        verify()
        if state['rx']: tune(state['tuning'])
        print('Handoff verified: control responds and stream delivered 4096 bytes')
    except BaseException:
        print('Handoff failed; attempting prior-chain rollback',file=sys.stderr)
        rollback(state)
        raise

def main():
    p=argparse.ArgumentParser(); p.add_argument('action',choices=['handoff','rollback']); a=p.parse_args()
    def interrupted(signum, frame): raise InterruptedError('interrupted')
    signal.signal(signal.SIGTERM,interrupted); signal.signal(signal.SIGINT,interrupted)
    if a.action=='handoff': handoff()
    else: rollback(json.loads(STATE.read_text()))

if __name__=='__main__':
    try: main()
    except Exception as e: print('ERROR:',e,file=sys.stderr); sys.exit(1)
