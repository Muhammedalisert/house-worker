#!/usr/bin/env bash
set -euo pipefail

export DISPLAY=:0
SCREEN_RES="${SCREEN_RESOLUTION:-1280x820x24}"
APP_MODE="${APP_MODE:-frontend}"

rm -f /tmp/.X0-lock

Xvfb :0 -screen 0 "${SCREEN_RES}" &
sleep 1

fluxbox >/tmp/fluxbox.log 2>&1 &
x11vnc -display :0 -forever -nopw -shared -rfbport 5900 >/tmp/x11vnc.log 2>&1 &
websockify --web=/usr/share/novnc/ 6080 localhost:5900 >/tmp/novnc.log 2>&1 &

sleep 1

if [ "${APP_MODE}" = "designer" ]; then
    export QT_SELECT=qt5
    DESIGNER_BIN="$(find /usr/lib -path '*/qt5/bin/designer' -type f 2>/dev/null | head -n 1)"
    if [ -z "${DESIGNER_BIN}" ]; then
        DESIGNER_BIN="$(command -v designer)"
    fi
    while true; do
        "${DESIGNER_BIN}" /app/frontend/ui/main_window.ui || true
        sleep 1
    done
else
    while true; do
        python3 -m frontend.app || true
        sleep 2
    done
fi
