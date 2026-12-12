#!/usr/bin/env sh
# Download the dashboard PNG to "$1". A non-zero exit leaves the screen untouched.
# xh (bundled) speaks modern HTTPS; the Kindle's own wget/curl cannot (ancient OpenSSL).
URL="__DASHBOARD_URL__"
OUT="$1"
TMP="$OUT.tmp"

rm -f "$TMP"
if ! "$(dirname "$0")/../xh" -d -q -o "$TMP" get "$URL?t=$(date +%s)"; then
  echo "$(date) download failed"
  rm -f "$TMP"
  exit 1
fi

SIZE=$(wc -c <"$TMP" 2>/dev/null || echo 0)
if [ "${SIZE:-0}" -lt 3000 ]; then
  echo "$(date) download too small (${SIZE} bytes) - ignoring"
  rm -f "$TMP"
  exit 1
fi

mv "$TMP" "$OUT"
echo "$(date) fetched ${SIZE} bytes"
