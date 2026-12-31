#!/usr/bin/python3
"""Apply startup PCM after system ALSA and the headphone session node exist."""
import subprocess
import time

SINK='alsa_output.platform-3f00b840.mailbox.stereo-fallback'

def has_headphones(text):
    return any(SINK in line for line in text.splitlines())

def ready():
    try:
        restore=subprocess.run(['/usr/bin/systemctl','is-active','--quiet','alsa-restore.service'],timeout=3)
        if restore.returncode: return False
        nodes=subprocess.run(['/usr/bin/wpctl','status','-n'],capture_output=True,text=True,timeout=3,check=True)
        return has_headphones(nodes.stdout)
    except (OSError,subprocess.SubprocessError):
        return False

def wait_for(check, timeout):
    deadline=time.monotonic()+timeout
    while True:
        if check(): return True
        left=deadline-time.monotonic()
        if left<=0: return False
        time.sleep(min(1,left))

def main():
    if not wait_for(ready,60):
        raise SystemExit('ALSA restore or headphone session sink did not become ready')
    subprocess.run(['/usr/bin/amixer','-c','Headphones','sset','PCM','100%','unmute'],check=True,timeout=5)

if __name__=='__main__': main()
