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
  "$XH" --timeout=30 -d -q -o "$TMP" get "$1?t=$(date +%s)" &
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

# A real image, not an error page (GitHub's 404 page is several KB of HTML).
is_png() {
  [ "$(wc -c <"$TMP" 2>/dev/null || echo 0)" -ge 3000 ] &&
    dd if="$TMP" bs=4 count=1 2>/dev/null | grep -q PNG
}

# Retries cover stalls; a complete download that is not an image (404) is final.
fetch() {
  for try in 1 2 3; do
    if attempt "$1"; then
      is_png
      return
    fi
    sleep 3
  done
  return 1
}

# First choice: the image made for today's date (Perth, UTC+8). It exists even if
# nothing has been rendered since yesterday, so date and quote are never stale.
TODAY=$(TZ=AWST-8 date +%Y-%m-%d)
if fetch "${URL%/*}/day-$TODAY.png"; then
  SOURCE="day-$TODAY.png"
elif fetch "$URL"; then
  SOURCE="latest image"
else
  echo "$(date) download failed"
  rm -f "$TMP"
  exit 1
fi

SIZE=$(wc -c <"$TMP")
mv "$TMP" "$OUT"
echo "$(date) fetched $SOURCE, ${SIZE} bytes"
