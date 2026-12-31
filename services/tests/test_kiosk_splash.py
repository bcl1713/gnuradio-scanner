import importlib.util
import pathlib
import unittest
from unittest import mock

path = pathlib.Path(__file__).resolve().parents[1] / 'kiosk_splash.py'

class SplashTests(unittest.TestCase):
    def test_session_autostart_is_additive_for_merged_labwc(self):
        script = (path.parent / 'labwc-autostart').read_text()
        self.assertIn('kiosk_splash.py', script)
        commands = '\n'.join(line for line in script.splitlines() if not line.startswith('#'))
        for program in ('pcmanfm-pi', 'wf-panel-pi', 'kanshi', 'lxsession-xdg-autostart'):
            self.assertNotIn(program, commands)

    def test_distinguishes_current_and_historical_undervoltage(self):
        spec = importlib.util.spec_from_file_location('kiosk_splash', path)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        self.assertEqual(module.voltage_message('throttled=0x0'), '')
        self.assertIn('now', module.voltage_message('throttled=0x1'))
        self.assertIn('since boot', module.voltage_message('throttled=0x10000'))
        self.assertEqual(module.voltage_message('not available'), 'Power status unavailable')

    def test_splash_checks_power_without_blocking_first_paint(self):
        spec = importlib.util.spec_from_file_location('kiosk_splash', path)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        gtk, glib = mock.Mock(), mock.Mock()
        module.main(gtk, glib, mock.Mock())
        glib.idle_add.assert_called_once()
        glib.timeout_add_seconds.assert_called_once()

    def test_splash_installs_blank_cursor_on_realize(self):
        spec = importlib.util.spec_from_file_location('kiosk_splash', path)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        gtk, glib, gdk = mock.Mock(), mock.Mock(), mock.Mock()
        module.main(gtk, glib, gdk)
        callbacks = {c.args[0]: c.args[1] for c in gtk.Window.return_value.connect.call_args_list}
        callbacks['realize'](gtk.Window.return_value)
        gdk.Cursor.new_for_display.assert_called_once_with(gtk.Window.return_value.get_display(), gdk.CursorType.BLANK_CURSOR)
        gtk.Window.return_value.get_window.return_value.set_cursor.assert_called_once_with(gdk.Cursor.new_for_display.return_value)

    def test_main_shows_fullscreen_window_and_runs_event_loop(self):
        spec = importlib.util.spec_from_file_location('kiosk_splash', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        gtk = mock.Mock()
        module.main(gtk, mock.Mock(), mock.Mock())
        gtk.Window.assert_called_once()
        gtk.Window.return_value.fullscreen.assert_called_once()
        gtk.Window.return_value.show_all.assert_called_once()
        gtk.main.assert_called_once()

if __name__ == '__main__': unittest.main()
