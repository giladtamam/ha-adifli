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
# The card is modules, and file:// blocks those: the repository is served
# on a free local port for the run.
root="$(cd "$here/../.." && pwd)"
port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
python3 -m http.server "$port" --bind 127.0.0.1 --directory "$root" >/dev/null 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT
page="http://127.0.0.1:$port/tests/card/harness.html"
tries=0
until python3 -c "import urllib.request; urllib.request.urlopen('$page')" 2>/dev/null; do
  tries=$((tries + 1))
  [ "$tries" -lt 50 ] || { echo "The local server did not start"; exit 2; }
  sleep 0.1
done
dom="$("$chrome" --headless=new --no-sandbox --disable-gpu \
  --virtual-time-budget=60000 --dump-dom "$page" 2>/dev/null)"
result="$(printf '%s' "$dom" | tr '\n' '|' | grep -o '<pre id="result">[^<]*' || true)"
printf '%s\n' "${result#*>}" | tr '|' '\n'
case "$result" in *'>PASS '*) ;; *) exit 1 ;; esac
