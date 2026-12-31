import json
import socketserver
import threading
import unittest

from transport import ReceiverAdapter


class ProtocolHandler(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            request = json.loads(line)
            self.server.requests.append(request)
            if request['op'] == 'tune':
                result = {'ok': True, 'generation': 1}
            else:
                result = self.server.sample
            self.wfile.write((json.dumps(result) + '\n').encode())
            self.wfile.flush()


class TransportTests(unittest.TestCase):
    def test_atomic_tune_and_freshness_fail_closed(self):
        server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), ProtocolHandler)
        server.requests = []
        server.sample = {'ok': True, 'generation': 1, 'sequence': 0, 'power_dbfs': -80}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        adapter = ReceiverAdapter(*server.server_address)
        adapter.tune({'frequency': 162400000, 'mode': 'FM'}, -85)
        self.assertEqual(server.requests[0], {'op': 'tune', 'frequency': 162400000, 'mode': 'FM', 'threshold': -85})
        self.assertIsNone(adapter.power())
        server.sample = {'ok': True, 'generation': 1, 'sequence': 1, 'power_dbfs': -80}
        import time
        frame = dict(at=time.monotonic(), id=1, silent=False, bins=[-40]*133)
        server.sample['audio_spectrum'] = frame
        self.assertEqual(adapter.power(), -80)
        self.assertEqual(getattr(adapter, 'audio_spectrum', None), frame)
        server.sample = {'ok': True, 'generation': 1, 'sequence': 1, 'power_dbfs': -80}
        self.assertIsNone(adapter.power())
        server.sample = {'ok': True, 'generation': 0, 'sequence': 2, 'power_dbfs': -80}
        with self.assertRaisesRegex(RuntimeError, 'generation'):
            adapter.power()
