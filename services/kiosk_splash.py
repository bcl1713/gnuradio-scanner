#!/usr/bin/python3
"""A quiet Wayland session backdrop beneath the kiosk browser."""

import subprocess


def voltage_message(output):
    try:
        if not output.strip().startswith('throttled='):
            raise ValueError('unexpected response')
        flags = int(output.strip().split('=', 1)[1], 0)
    except ValueError:
        return 'Power status unavailable'
    if flags & 1:
        return 'Low voltage now — check the power supply.'
    if flags & (1 << 16):
        return 'Low voltage occurred since boot — check the power supply.'
    return ''


CSS = b'''
window { background: #181926; color: #cdd6f4; }
#card { background: #212333; border: 1px solid #343852; border-radius: 10px; padding: 32px; }
#eyebrow { color: #7aa2f7; font-size: 12px; font-weight: bold; }
#title { color: #cdd6f4; font-size: 24px; font-weight: bold; }
#message { color: #939ab7; font-size: 16px; }
#warning { color: #e0af68; font-size: 14px; font-weight: bold; }
'''

def main(Gtk, GLib, Gdk):
    window = Gtk.Window()
    window.set_title('Jeep Scanner startup backdrop')
    window.set_decorated(False)
    window.connect('destroy', Gtk.main_quit)
    def hide_cursor(widget):
        cursor = Gdk.Cursor.new_for_display(widget.get_display(), Gdk.CursorType.BLANK_CURSOR)
        widget.get_window().set_cursor(cursor)
    window.connect('realize', hide_cursor)
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(window.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    card.set_name('card')
    card.set_halign(Gtk.Align.CENTER)
    card.set_valign(Gtk.Align.CENTER)
    card.set_size_request(500, -1)
    for name, text in [('eyebrow', 'JEEP SDR'), ('title', 'Jeep Scanner'), ('message', 'Preparing scanner display…')]:
        label = Gtk.Label(label=text)
        label.set_name(name)
        label.set_xalign(0)
        card.pack_start(label, False, False, 0)
    warning = Gtk.Label(label='')
    warning.set_name('warning')
    warning.set_xalign(0)
    warning.set_line_wrap(True)
    card.pack_start(warning, False, False, 0)
    def check_power():
        try:
            output = subprocess.check_output(['/usr/bin/vcgencmd', 'get_throttled'], text=True, timeout=1)
        except (OSError, subprocess.SubprocessError):
            output = ''
        warning.set_text(voltage_message(output))
        return True
    window.add(card)
    window.fullscreen()
    window.show_all()
    GLib.idle_add(lambda: (check_power(), False)[1])
    GLib.timeout_add_seconds(5, check_power)
    Gtk.main()

if __name__ == '__main__':
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, GLib, Gdk
    main(Gtk, GLib, Gdk)
