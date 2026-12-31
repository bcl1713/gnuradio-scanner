import importlib.util
import pathlib
import unittest
from unittest import mock

path = pathlib.Path(__file__).resolve().parents[1] / 'kiosk_startup.py'
spec = importlib.util.spec_from_file_location('kiosk_startup', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class StartupTests(unittest.TestCase):
    def test_dashboard_bind_comes_from_service_configuration(self):
        self.assertEqual(module.dashboard_base('python3 runtime.py --bind 192.0.2.8 --port 1234'), 'http://192.0.2.8:1234')
        self.assertEqual(module.dashboard_base('python3 runtime.py --bind 0.0.0.0'), 'http://127.0.0.1:18767')

    def test_bootstrap_serves_ready_state_without_waiting_for_dashboard(self):
        server = module.bootstrap_server(lambda: None)
        import threading, urllib.request, json
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = 'http://127.0.0.1:%s' % server.server_port
            with urllib.request.urlopen(base + '/') as response:
                self.assertIn(b'Jeep Scanner', response.read())
            with urllib.request.urlopen(base + '/ready') as response:
                self.assertEqual(json.load(response), {'url': None})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_browser_launch_does_not_wait_for_dashboard(self):
        class StopLaunch(Exception): pass
        with mock.patch.object(module, 'competing_browser', return_value=False), \
             mock.patch.object(module, 'wait_for', return_value=True) as wait, \
             mock.patch.object(module, 'bootstrap_server') as server, \
             mock.patch.object(module.os, 'fork', return_value=123), \
             mock.patch.object(module.os, 'execv', side_effect=StopLaunch) as execute:
            server.return_value.server_port = 32123
            with self.assertRaises(StopLaunch): module.main()
            self.assertIs(wait.call_args.args[0], module.display_ready)
            self.assertEqual(execute.call_args.args[1][-1], 'http://127.0.0.1:32123/')

    def test_unrelated_service_is_not_dashboard_and_real_dashboard_can_appear_later(self):
        import http.server, threading
        class Handler(http.server.BaseHTTPRequestHandler):
            mode = 'unrelated'
            def do_GET(self):
                if self.mode == 'unrelated': body = b'not the scanner'
                elif self.path == '/': body = b'<script src="controller-adapter.js"></script>'
                else: body = b'{"config": {}, "revision": 1, "scanning": false}'
                self.send_response(200); self.end_headers(); self.wfile.write(body)
            def log_message(self, *args): pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            self.assertFalse(module.dashboard_ready(base))
            Handler.mode = 'real'
            self.assertTrue(module.dashboard_ready(base))
        finally:
            server.shutdown(); server.server_close(); thread.join()
        self.assertFalse(module.dashboard_ready(base))

    def test_application_identity_not_just_listening_port(self):
        self.assertTrue(module.is_dashboard(200, b'<script src="controller-adapter.js"></script>'))
        self.assertFalse(module.is_dashboard(200, b'an unrelated service'))
        self.assertFalse(module.is_dashboard(503, b'controller-adapter.js'))

    def test_readiness_is_bounded(self):
        clock = iter([0, 0, 1, 2, 3])
        with mock.patch.object(module.time, 'monotonic', side_effect=lambda: next(clock)), mock.patch.object(module.time, 'sleep'):
            self.assertFalse(module.wait_for(lambda: False, 2))

    def test_readiness_returns_when_ready(self):
        self.assertTrue(module.wait_for(lambda: True, 2))

    def test_detects_only_matching_chromium_profile(self):
        self.assertTrue(module.is_competing_browser(['chromium', '--user-data-dir=/home/brian/.local/share/jeep-sdr/kiosk-profile']))
        self.assertTrue(module.is_competing_browser(['/usr/lib/chromium/chromium --type=renderer --user-data-dir=/home/brian/.local/share/jeep-sdr/kiosk-profile']))
        self.assertFalse(module.is_competing_browser(['chromium', '--user-data-dir=/tmp/other']))
        self.assertFalse(module.is_competing_browser(['other', '--user-data-dir=/home/brian/.local/share/jeep-sdr/kiosk-profile']))

if __name__ == '__main__': unittest.main()
