#!/usr/bin/python3
"""Set and stabilize only the Jeep headphone route during startup."""
import configparser
import json
import pathlib
import subprocess
import time

SINK='alsa_output.platform-3f00b840.mailbox.stereo-fallback'
CARD='alsa_card.platform-3f00b840.mailbox'
ROUTE_KEY=CARD+':output:analog-output'

def has_headphones(text):
    return any(SINK in line for line in text.splitlines())

def find_route(objects):
    matches=[]
    for obj in objects:
        info=obj.get('info',{})
        if obj.get('type')!='PipeWire:Interface:Device' or info.get('props',{}).get('device.name')!=CARD: continue
        for route in info.get('params',{}).get('Route',[]):
            if route.get('name')=='analog-output' and route.get('direction')=='Output':
                volumes=route.get('props',{}).get('channelVolumes',[])
                if type(obj.get('id')) is int and type(route.get('index')) is int and type(route.get('device')) is int and 1 <= len(volumes) <= 8:
                    matches.append((obj['id'],route['index'],route['device'],len(volumes)))
    return matches[0] if len(matches)==1 else None

def command(*args):
    return subprocess.run(args,capture_output=True,text=True,timeout=6,check=True).stdout

def ready():
    try:
        command('/usr/bin/systemctl','is-active','--quiet','alsa-restore.service')
        return has_headphones(command('/usr/bin/wpctl','status','-n')) and find_route(json.loads(command('/usr/bin/pw-dump'))) is not None
    except (OSError,ValueError,subprocess.SubprocessError):
        return False

def persisted_max():
    try:
        conf=configparser.ConfigParser(interpolation=None,delimiters=('=',)); conf.optionxform=str
        with (pathlib.Path.home()/'.local/state/wireplumber/default-routes').open() as f: conf.read_file(f)
        data=json.loads(conf['default-routes'][ROUTE_KEY]); values=data['channelVolumes']
        return data.get('mute') is False and bool(values) and all(abs(float(x)-1)<0.001 for x in values)
    except (OSError,KeyError,ValueError,TypeError,configparser.Error):
        return False

def confirmed():
    try:
        mixer=command('/usr/bin/amixer','-c','Headphones','sget','PCM')
        return ready() and persisted_max() and '[100%]' in mixer and '[on]' in mixer
    except (OSError,subprocess.SubprocessError):
        return False

def repair():
    if not ready(): return
    route=find_route(json.loads(command('/usr/bin/pw-dump')))
    if route is None: return
    card,index,device,channels=route
    # Trigger a real route update even when hardware is already at 100%; PipeWire
    # may otherwise ignore save=true when no value changes.
    for volume in (0.9,1.0):
        param={'index':index,'device':device,'props':{'mute':False,'channelVolumes':[volume]*channels},'save':True}
        command('/usr/bin/pw-cli','set-param',str(card),'Route',json.dumps(param))
    command('/usr/bin/amixer','-c','Headphones','sset','PCM','100%','unmute')

def wait_for(check,timeout):
    deadline=time.monotonic()+timeout
    while True:
        if check(): return True
        left=deadline-time.monotonic()
        if left<=0: return False
        time.sleep(min(1,left))

def stabilize(check,repair,stable_for,timeout,clock=time.monotonic,sleep=time.sleep):
    deadline=clock()+timeout; since=None; last_repair=None
    while clock()<deadline:
        now=clock()
        if check():
            if since is None: since=now
            if now-since>=stable_for: return True
        else:
            since=None
            if last_repair is None or now-last_repair>=4:
                repair(); last_repair=now
        sleep(min(1,max(0,deadline-clock())))
    return False

def main():
    if not stabilize(confirmed,repair,stable_for=20,timeout=90):
        raise SystemExit('Headphone route and mixer did not remain ready at 100%')
    print('Headphone route persisted and PCM held at 100% for 20 seconds',flush=True)

if __name__=='__main__': main()
