#!/usr/bin/python3
"""Start the local Jeep kiosk only after the session and real dashboard are ready."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

BASE = 'http://10.10.10.104:18767'

def is_dashboard(status, body):
    return status == 200 and b'controller-adapter.js' in body

def dashboard_ready():
    try:
        with urllib.request.urlopen(BASE + '/', timeout=2) as response:
            if not is_dashboard(response.status, response.read(131072)):
                return False
        with urllib.request.urlopen(BASE + '/api/status', timeout=2) as response:
            status = json.load(response)
        return isinstance(status, dict) and {'config', 'revision', 'scanning'} <= status.keys()
    except (OSError, ValueError, urllib.error.URLError):
        return False

def display_ready():
    try:
        result = subprocess.run(['/usr/bin/wlr-randr'], capture_output=True, text=True, timeout=3, check=True)
        return 'HDMI-A-1' in result.stdout and '800x600 px, 60.317001 Hz (current)' in result.stdout
    except (OSError, subprocess.SubprocessError):
        return False

def wait_for(check, timeout):
    deadline = time.monotonic() + timeout
    while True:
        if check(): return True
        left = deadline - time.monotonic()
        if left <= 0: return False
        time.sleep(min(1, left))

def is_competing_browser(args):
    tokens = [part for arg in args for part in arg.split()]
    return bool(tokens and os.path.basename(tokens[0]) in ('chromium', 'chromium-browser') and
                '--user-data-dir=/home/brian/.local/share/jeep-sdr/kiosk-profile' in tokens)

def competing_browser():
    for name in os.listdir('/proc'):
        if not name.isdigit(): continue
        try:
            with open('/proc/' + name + '/cmdline', 'rb') as f:
                args = [s.decode(errors='replace') for s in f.read().split(b'\0') if s]
            if is_competing_browser(args): return True
        except (OSError, UnicodeError):
            continue
    return False

def main():
    if competing_browser():
        raise SystemExit('Kiosk profile is already in use; refusing another browser')
    if not wait_for(lambda: display_ready() and dashboard_ready(), 120):
        raise SystemExit('Timed out waiting for 800x600 Wayland display and Jeep dashboard')
    args = ['/usr/bin/chromium', '--password-store=basic', '--ozone-platform=wayland',
            '--kiosk', '--no-first-run', '--no-default-browser-check', '--disable-sync',
            '--disable-background-networking', '--disable-session-crashed-bubble',
            '--user-data-dir=/home/brian/.local/share/jeep-sdr/kiosk-profile',
            '--force-device-scale-factor=1', '--mute-audio', BASE + '/?local=1']
    os.execv(args[0], args)

if __name__ == '__main__': main()
