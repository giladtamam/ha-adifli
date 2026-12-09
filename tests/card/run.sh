#!/bin/sh
# The card's tests: harness.html in headless Chrome. Fails unless all passed.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
chrome="${CHROME:-}"
if [ -z "$chrome" ]; then
  for candidate in google-chrome chromium chromium-browser \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"; do
    if command -v "$candidate" >/dev/null 2>&1; then chrome="$candidate"; break; fi
  done
fi
[ -n "$chrome" ] || { echo "Chrome not found; set CHROME"; exit 2; }
dom="$("$chrome" --headless=new --no-sandbox --disable-gpu \
  --virtual-time-budget=60000 --dump-dom "file://$here/harness.html" 2>/dev/null)"
result="$(printf '%s' "$dom" | tr '\n' '|' | grep -o '<pre id="result">[^<]*' || true)"
printf '%s\n' "${result#*>}" | tr '|' '\n'
case "$result" in *'>PASS '*) ;; *) exit 1 ;; esac
