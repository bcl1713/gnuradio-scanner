#!/usr/bin/python3
"""Launch a local loading screen while the Jeep dashboard starts."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import re
import ipaddress
import http.server
import pathlib


def dashboard_base(command):
    match = re.search(r'(?:^|\s)--bind(?:=|\s+)([^\s;]+)', command)
    host = match.group(1) if match else '127.0.0.1'
    address = ipaddress.ip_address(host)
    if address.is_unspecified:
        host = '127.0.0.1' if address.version == 4 else '::1'
    if ':' in host:
        host = '[' + host + ']'
    port = re.search(r'(?:^|\s)--port(?:=|\s+)(\d+)', command)
    return f'http://{host}:{port.group(1) if port else "18767"}'

def configured_base():
    command = subprocess.check_output(['/usr/bin/systemctl', '--user', 'show', 'jeep-dashboard.service', '-p', 'ExecStart', '--value'], text=True, timeout=3)
    return dashboard_base(command)

def is_dashboard(status, body):
    return status == 200 and b'controller-adapter.js' in body

def dashboard_ready(base):
    try:
        with urllib.request.urlopen(base + '/', timeout=2) as response:
            if not is_dashboard(response.status, response.read(131072)):
                return False
        with urllib.request.urlopen(base + '/api/status', timeout=2) as response:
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

def ready_url():
    try:
        base = configured_base()
        return base + '/?local=1' if dashboard_ready(base) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def bootstrap_server(check=ready_url):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                body = pathlib.Path(__file__).with_name('kiosk-loading.html').read_bytes()
                content_type = 'text/html; charset=utf-8'
            elif self.path == '/ready':
                body = json.dumps({'url': check()}).encode()
                content_type = 'application/json'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, format, *args):
            pass
    return http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)


def main():
    if competing_browser():
        raise SystemExit('Kiosk profile is already in use; refusing another browser')
    if not wait_for(display_ready, 120):
        raise SystemExit('Timed out waiting for 800x600 Wayland display')
    server = bootstrap_server()
    url = f'http://127.0.0.1:{server.server_port}/'
    if os.fork() == 0:
        try:
            server.serve_forever()
        finally:
            os._exit(0)
    server.server_close()
    args = ['/usr/bin/chromium', '--password-store=basic', '--ozone-platform=wayland',
            '--kiosk', '--no-first-run', '--no-default-browser-check', '--disable-sync',
            '--disable-background-networking', '--disable-session-crashed-bubble',
            '--user-data-dir=/home/brian/.local/share/jeep-sdr/kiosk-profile',
            '--force-device-scale-factor=1', '--mute-audio', url]
    os.execv(args[0], args)

if __name__ == '__main__': main()
