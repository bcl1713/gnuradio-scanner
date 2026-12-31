import unittest
import threading
import socket
import struct
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen
from urllib.error import HTTPError

class RelayTests(unittest.TestCase):
    def test_broken_client_closes_upstream_and_releases_slot(self):
        from api import make_server
        disconnected = threading.Event()
        frame = bytes.fromhex('fffb9000') + bytes(413)
        class Source(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                self.send_response(200); self.end_headers()
                try:
                    while True:
                        self.wfile.write(frame * 10); self.wfile.flush(); time.sleep(.01)
                except (OSError, ConnectionError): disconnected.set()
        upstream=ThreadingHTTPServer(('127.0.0.1',0),Source)
        server=make_server(None,audio_port=upstream.server_port)
        for s in (upstream,server):
            threading.Thread(target=s.serve_forever,daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        client=socket.create_connection(('127.0.0.1',server.server_port),timeout=3)
        client.sendall(('GET /api/audio HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n'%server.server_port).encode())
        self.assertIn(b'200 OK',client.recv(4096))
        client.setsockopt(socket.SOL_SOCKET,socket.SO_LINGER,struct.pack('ii',1,0)); client.close()
        self.assertTrue(disconnected.wait(5),'upstream was not closed after client reset')
        with urlopen('http://127.0.0.1:%d/api/audio'%server.server_port,timeout=3) as r:
            self.assertEqual(r.status,200)

    def test_audio_concurrency_is_bounded_and_released(self):
        from api import make_server
        release=threading.Event()
        frame=bytes.fromhex('fffb9000')+bytes(413)
        class Source(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(frame*4)
                release.wait(10)
        upstream=ThreadingHTTPServer(('127.0.0.1',0),Source)
        server=make_server(None,audio_port=upstream.server_port)
        for s in (upstream, server):
            threading.Thread(target=s.serve_forever,daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        self.addCleanup(release.set)
        url='http://127.0.0.1:%d/api/audio' % server.server_port
        clients=[urlopen(url,timeout=3) for _ in range(4)]
        for client in clients: self.addCleanup(client.close)
        with self.assertRaises(HTTPError) as exc: urlopen(url,timeout=3)
        self.assertEqual(exc.exception.code,503); exc.exception.close()
        release.set()
        for client in clients: client.read(); client.close()
        with urlopen(url,timeout=3) as response: self.assertEqual(response.status,200)

    def test_upstream_stall_times_out_before_sending_audio(self):
        from api import make_server
        release=threading.Event()
        class Source(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                self.send_response(200); self.end_headers(); release.wait(5)
        upstream=ThreadingHTTPServer(('127.0.0.1',0),Source)
        server=make_server(None,audio_port=upstream.server_port)
        for s in (upstream,server):
            threading.Thread(target=s.serve_forever,daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        self.addCleanup(release.set)
        start=time.monotonic()
        with self.assertRaises(HTTPError) as exc:
            urlopen('http://127.0.0.1:%d/api/audio'%server.server_port,timeout=4)
        self.assertEqual(exc.exception.code,502); exc.exception.close()
        self.assertLess(time.monotonic()-start,3.5)

    def test_invalid_upstream_is_rejected(self):
        from api import make_server
        class Source(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(200); self.end_headers()
                try: self.wfile.write(b'\xff' * 20000)
                except OSError: pass
        upstream=ThreadingHTTPServer(('127.0.0.1',0),Source)
        server=make_server(None,audio_port=upstream.server_port)
        for s in (upstream, server):
            threading.Thread(target=s.serve_forever,daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        with self.assertRaises(HTTPError) as exc:
            urlopen('http://127.0.0.1:%d/api/audio' % server.server_port,timeout=3)
        self.assertEqual(exc.exception.code,502); exc.exception.close()

    def test_relays_aligned_mp3_from_local_upstream(self):
        from api import make_server
        frame = bytes.fromhex('fffb9000') + bytes(413)
        class Source(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b'junk' + frame * 4)
        upstream = ThreadingHTTPServer(('127.0.0.1', 0), Source)
        server = make_server(None, audio_port=upstream.server_port)
        for s in (upstream, server):
            threading.Thread(target=s.serve_forever, daemon=True).start()
            self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        with urlopen('http://127.0.0.1:%d/api/audio' % server.server_port, timeout=3) as response:
            self.assertEqual(response.headers.get_content_type(), 'audio/mpeg')
            self.assertEqual(response.read(), frame * 4)

class FrameTests(unittest.TestCase):
    def test_rejects_invalid_and_mismatched_frame_headers(self):
        from api import mp3_sync_offset
        header=int.from_bytes(bytes.fromhex('fffb9000'),'big')
        for bad in (header & ~(3<<19) | (1<<19), header & ~(3<<17), header & ~(15<<12), header | (15<<12), header | (3<<10)):
            frame=bad.to_bytes(4,'big')+bytes(413)
            self.assertIsNone(mp3_sync_offset(frame*3))
        first=bytes.fromhex('fffb9000')+bytes(413)
        other=bytes.fromhex('fffb9400')+bytes(380)
        self.assertIsNone(mp3_sync_offset(first+other+first))
        self.assertIsNone(mp3_sync_offset((first*3)[:-1]))

    def test_finds_three_complete_matching_frames_after_junk(self):
        from api import mp3_sync_offset
        frame = bytes.fromhex('fffb9000') + bytes(413)
        self.assertEqual(mp3_sync_offset(b'junk' + frame * 3), 4)
        self.assertIsNone(mp3_sync_offset(b'junk' + frame * 2))
        self.assertIsNone(mp3_sync_offset(b'\xff' * 4096))

if __name__ == '__main__': unittest.main()
