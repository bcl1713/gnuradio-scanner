"""Unauthenticated HTTP interface on an explicitly chosen IPv4 address."""
import json
import http.client
import socket
import time
import threading
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def mp3_sync_offset(data):
    """Find three complete, compatible MPEG Layer III frames."""
    def frame(pos):
        if pos + 4 > len(data): return None
        h = int.from_bytes(data[pos:pos+4], 'big')
        version, layer = (h >> 19) & 3, (h >> 17) & 3
        bitrate, rate, padding = (h >> 12) & 15, (h >> 10) & 3, (h >> 9) & 1
        if h >> 21 != 0x7ff or version == 1 or layer != 1 or bitrate in (0, 15) or rate == 3: return None
        sample_rate = (44100, 48000, 32000)[rate] // {3: 1, 2: 2, 0: 4}[version]
        rates = (0,32,40,48,56,64,80,96,112,128,160,192,224,256,320) if version == 3 else (0,8,16,24,32,40,48,56,64,80,96,112,128,144,160)
        length = (144 if version == 3 else 72) * rates[bitrate] * 1000 // sample_rate + padding
        return length, (version, rate)
    for pos in range(max(0, len(data)-3)):
        start = pos
        signature = None
        for _ in range(3):
            result = frame(pos)
            if result is None: break
            length, sig = result
            if (signature is not None and sig != signature) or pos + length > len(data): break
            signature = sig
            pos += length
        else: return start
    return None


def fresh_frame(packet, generation, now, size):
    return (generation is not None and isinstance(packet, list) and len(packet)==4
            and packet[0]==generation and type(packet[1]) in (float,int) and 0 <= now-packet[1] < .3
            and type(packet[2]) is int and isinstance(packet[3],list) and len(packet[3]) in (0,size)
            and all(type(db) is int and -100 <= db <= 6 for db in packet[3]))


def make_server(controller, address=('127.0.0.1',0), static_dir=None, spectrum_port=17357, audio_port=8000):
    slots = threading.BoundedSemaphore(8)
    audio_slots = threading.BoundedSemaphore(4)
    try: bind_ip=ipaddress.IPv4Address(address[0])
    except ipaddress.AddressValueError: raise ValueError('explicit IPv4 bind address required') from None
    if bind_ip.is_unspecified or bind_ip.is_multicast or bind_ip.is_reserved:
        raise ValueError('explicit unicast IPv4 bind address required')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def allowed(self):
            port=self.server.server_address[1]
            names={str(bind_ip), '127.0.0.1', 'localhost'}
            hosts={f'{name}:{port}' for name in names}
            if port==80: hosts.update(names)
            host_headers=self.headers.get_all('Host',[])
            origins=self.headers.get_all('Origin',[])
            sites=self.headers.get_all('Sec-Fetch-Site',[])
            if len(host_headers)!=1 or len(origins)>1 or len(sites)>1: return False
            host=host_headers[0]
            return host in hosts and (not origins or origins[0] == 'http://'+host) and (not sites or sites[0] in ('same-origin','none'))
        def reply(self, status, data):
            payload=json.dumps(data,allow_nan=False).encode()
            self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)
        def stream(self, chart):
            if not slots.acquire(False): return self.reply(503,{'error':'spectrum busy'})
            try:
                self.connection.settimeout(1)
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.send_response(200)
                self.send_header('Content-Type','text/event-stream')
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                self.wfile.write(b'retry: 1000\n\n')
                with socket.create_connection(('127.0.0.1',spectrum_port),1) as sock, sock.makefile('rb') as src:
                    sock.sendall(chart.encode()+b'\n')
                    size = 160 if chart=='rf' else 133
                    while True:
                        line = src.readline(2048)
                        if not line.endswith(b'\n'): break
                        frame = json.loads(line)
                        if not fresh_frame(frame,controller.stream_generation(),time.monotonic(),size):
                            line = b'null\n'
                        self.wfile.write(b'data:'+line+b'\n')
            except (OSError,ValueError):
                pass
            finally:
                slots.release()

        def audio(self):
            if not audio_slots.acquire(False): return self.reply(503, {'error':'audio busy'})
            upstream = http.client.HTTPConnection('127.0.0.1', audio_port, timeout=2)
            sent = False
            response = None
            try:
                deadline = time.monotonic() + 8
                upstream.request('GET', '/scanner.mp3', headers={'Icy-MetaData':'0'})
                upstream_socket = upstream.sock
                response = upstream.getresponse()
                if response.status != 200: raise OSError('upstream unavailable')
                data = bytearray()
                offset = None
                while len(data) < 16384 and time.monotonic() < deadline:
                    upstream_socket.settimeout(min(2, max(.01, deadline - time.monotonic())))
                    chunk = response.read1(min(2048, 16384-len(data)))
                    if not chunk: break
                    data.extend(chunk)
                    offset = mp3_sync_offset(data)
                    if offset is not None: break
                if offset is None: raise OSError('no MP3 frame sync')
                self.connection.settimeout(2)
                self.send_response(200)
                self.send_header('Content-Type','audio/mpeg')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff')
                self.end_headers(); sent = True
                self.wfile.write(data[offset:])
                upstream_socket.settimeout(5)
                while True:
                    chunk = response.read1(2048)
                    if not chunk: break
                    self.wfile.write(chunk)
            except (OSError, http.client.HTTPException, ValueError):
                if not sent:
                    try: self.reply(502, {'error':'audio unavailable'})
                    except OSError: pass
            finally:
                if response is not None: response.close()
                upstream.close()
                audio_slots.release()

        def do_GET(self):
            if not self.allowed(): return self.reply(403,{'error':'forbidden'})
            path=urlsplit(self.path).path
            if path=='/api/audio': self.audio()
            elif path=='/api/status': self.reply(200,controller.status())
            elif path in ('/api/spectrum/audio','/api/spectrum/rf'): self.stream(path.rsplit('/',1)[1])
            elif static_dir is not None and path in ('/','/index.html','/app.js','/controller-adapter.js'):
                filename='index.html' if path=='/' else path[1:]
                try: payload=(Path(static_dir)/filename).read_bytes()
                except OSError: return self.reply(404,{'error':'not found'})
                self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8' if filename.endswith('.html') else 'text/javascript; charset=utf-8'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; media-src http: https:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(payload))); self.end_headers(); self.wfile.write(payload)
            else: self.reply(404,{'error':'not found'})
        def change(self):
            try:
                if not self.allowed(): return self.reply(403,{'error':'forbidden'})
                length=int(self.headers.get('Content-Length','0'))
                if length<1 or length>65536: raise ValueError('invalid body length')
                if self.headers.get_content_type()!='application/json': raise ValueError('application/json required')
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict) or not isinstance(body.get('revision'),str): raise ValueError('revision required')
                if self.command=='POST' and self.path=='/api/action' and set(body)=={'action','revision'}:
                    controller.action(body['action'],body['revision'])
                elif self.command=='POST' and self.path=='/api/select' and set(body)=={'channel','revision'}:
                    if not isinstance(body['channel'],str): raise ValueError('invalid channel')
                    controller.select(body['channel'],body['revision'])
                elif self.command=='POST' and self.path=='/api/threshold' and set(body)=={'threshold','revision'}:
                    controller.set_global_threshold(body['threshold'],body['revision'])
                elif self.command=='PUT' and self.path=='/api/config' and set(body)=={'config','revision'}:
                    controller.configure(body['config'],body['revision'])
                else: return self.reply(404,{'error':'not found'})
                self.reply(200,controller.status())
            except (ValueError,TypeError,KeyError,json.JSONDecodeError) as e:
                self.reply(409 if str(e)=='stale revision' else 400,{'error':str(e)})
            except Exception:
                self.reply(503,{'error':'operation failed; inspect local status'})
        do_POST=change
        do_PUT=change
    return ThreadingHTTPServer(address,Handler)
