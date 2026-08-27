#!/usr/bin/env bash
# Point the web UI's browser-facing LiveKit URL at an address the browser can reach.
#
# NEXT_PUBLIC_* values are resolved by the browser on macOS, not inside the compose
# network, so the shipped default (ws://univox-livekit:7880) can never resolve there.
# The obvious fix — the published host port — does not work either: socktainer
# accepts the TCP connection on 7880 but does not proxy the payload, so requests
# hang (the same weakness that breaks gRPC over published ports).
#
# The host *can* route to the container's bridge address directly, so that is what
# the browser is given. That address changes whenever the livekit container is
# recreated, which is why this is a script rather than a constant in .env.
#
# Usage: scripts/apple-container/sync-browser-urls.sh [--check]
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PATH="/opt/homebrew/bin:$PATH"
export DOCKER_HOST="${DOCKER_HOST:-unix:///opt/homebrew/var/run/socktainer/.socktainer/container.sock}"

IP="$(docker inspect --format '{{index .NetworkSettings.Networks "oss-twilio_univox-backend" "IPAddress"}}' univox-livekit 2>/dev/null || true)"
[ -n "$IP" ] || { echo "ERROR: univox-livekit is not running; start it first" >&2; exit 1; }

# Prove the address actually serves before writing it anywhere, so a stale or
# unroutable value can never be baked into the client bundle.
code="$(curl -s -m 8 -o /dev/null -w '%{http_code}' "http://$IP:7880/" || true)"
[ "$code" = "200" ] || { echo "ERROR: http://$IP:7880/ returned '$code', expected 200" >&2; exit 1; }

URL="ws://$IP:7880"
if [ "${1:-}" = "--check" ]; then
  current="$(grep -E '^NEXT_PUBLIC_LIVEKIT_URL=' "$REPO/.env" | cut -d= -f2- || true)"
  [ "$current" = "$URL" ] && { echo "OK — NEXT_PUBLIC_LIVEKIT_URL is current ($URL)"; exit 0; }
  echo "STALE — .env has '$current', livekit is at '$URL'"; exit 1
fi

# The repo path is passed in: python reading from a heredoc has no meaningful
# __file__, so deriving the path inside the script silently targets $HOME.
python3 - "$URL" "$REPO" <<'PY'
import re, sys, pathlib
url, repo = sys.argv[1], sys.argv[2]
p = pathlib.Path(repo) / ".env"
s = p.read_text()
s, n = re.subn(r'(?m)^NEXT_PUBLIC_LIVEKIT_URL=.*$', f'NEXT_PUBLIC_LIVEKIT_URL={url}', s)
if n == 0:
    s += f"NEXT_PUBLIC_LIVEKIT_URL={url}\n"
p.write_text(s)
print(f"set NEXT_PUBLIC_LIVEKIT_URL={url}")
PY

echo "Recreate univox-web-dev to bake the new value into the client bundle:"
echo "  docker compose --profile dev up -d --force-recreate --no-deps --no-build univox-web-dev"
