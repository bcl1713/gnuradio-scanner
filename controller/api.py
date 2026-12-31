"""Unauthenticated HTTP interface on an explicitly chosen IPv4 address."""
import json
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def make_server(controller, address=('127.0.0.1',0), static_dir=None):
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
        def do_GET(self):
            if not self.allowed(): return self.reply(403,{'error':'forbidden'})
            path=urlsplit(self.path).path
            if path=='/api/status': self.reply(200,controller.status())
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
                elif self.command=='POST' and self.path=='/api/threshold' and set(body)=={'channel','threshold','revision'}:
                    if not isinstance(body['channel'],str): raise ValueError('invalid channel')
                    controller.set_threshold(body['channel'],body['threshold'],body['revision'])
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
