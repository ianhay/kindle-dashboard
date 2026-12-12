#!/usr/bin/env sh
# One-shot connectivity test. Run it from KUAL BEFORE starting the dashboard:
# it downloads the image once and draws it, without taking over the Kindle.
# Result is written to /mnt/us/dashboard/logs/test.log (readable over USB).
DIR="$(dirname "$0")"
LOG="$DIR/logs/test.log"
mkdir -p "$DIR/logs"
. "$DIR/local/env.sh"
{
  echo "=== test $(date) ==="
  "$DIR/wait-for-wifi.sh" "$WIFI_TEST_IP"
  if "$DIR/local/fetch-dashboard.sh" "$DIR/dash.png"; then
    echo "fetch OK"
    /usr/sbin/eips -f -g "$DIR/dash.png" && echo "drawn OK"
  else
    echo "fetch FAILED"
  fi
} >>"$LOG" 2>&1
