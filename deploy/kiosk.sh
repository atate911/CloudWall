#!/bin/sh
# Kept for panels whose autostart (~/.config/labwc/autostart) runs this from a checkout;
# defers to the installed cloudwall-kiosk when there is one.
[ -x /usr/local/bin/cloudwall-kiosk ] && [ -r /etc/cloudwall/panel.conf ] && exec /usr/local/bin/cloudwall-kiosk
DIR=$(cd "$(dirname "$0")/.." && pwd)
if [ -z "$CLOUDWALL_URL" ] && [ -x "$DIR/.venv/bin/cloudwall" ]; then
  CLOUDWALL_URL=$(cd "$DIR" && .venv/bin/cloudwall --private-link url 2>/dev/null)
fi
URL=${CLOUDWALL_URL:-http://localhost:5050}/kiosk
until curl -sf "${URL%/kiosk}/api/state" >/dev/null; do sleep 2; done
BROWSER=$(command -v chromium || command -v chromium-browser)
exec "$BROWSER" --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble \
  --overscroll-history-navigation=0 --disable-pinch --autoplay-policy=no-user-gesture-required "$URL"
