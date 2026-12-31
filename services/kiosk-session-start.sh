#!/bin/sh
# Launched by the labwc XDG autostart, not by a lingering headless user manager.
set -eu
: "${WAYLAND_DISPLAY:?Wayland session required}"
/usr/bin/systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XDG_CURRENT_DESKTOP
/usr/bin/systemctl --user start jeep-kiosk.service
