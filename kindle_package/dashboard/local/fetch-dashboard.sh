#!/usr/bin/env sh
# Download the dashboard PNG to "$1". A non-zero exit leaves the screen untouched.
# xh (bundled) speaks modern HTTPS; the Kindle's own wget/curl cannot (ancient OpenSSL).
# On the Kindle 4 xh occasionally stalls on its first DNS lookup and ignores
# --timeout, so each attempt runs under a watchdog and is retried.
URL="__DASHBOARD_URL__"
OUT="$1"
TMP="$OUT.tmp"
XH="$(dirname "$0")/../xh"

attempt() {
  rm -f "$TMP"
  "$XH" --timeout=30 -d -q -o "$TMP" get "$URL?t=$(date +%s)" &
  pid=$!
  n=0
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$n" -ge 45 ]; then
      kill "$pid" 2>/dev/null
      wait "$pid" 2>/dev/null
      echo "$(date) attempt timed out"
      return 1
    fi
    sleep 1
    n=$((n + 1))
  done
  wait "$pid"
}

ok=0
for try in 1 2 3; do
  if attempt; then ok=1; break; fi
  sleep 3
done

if [ "$ok" -ne 1 ]; then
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
