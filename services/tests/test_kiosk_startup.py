import importlib.util
import pathlib
import unittest
from unittest import mock

path = pathlib.Path(__file__).resolve().parents[1] / 'kiosk_startup.py'
spec = importlib.util.spec_from_file_location('kiosk_startup', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class StartupTests(unittest.TestCase):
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
