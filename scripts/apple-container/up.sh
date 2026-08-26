#!/usr/bin/env bash
# Bring the full Univox stack up on an Apple Silicon host.
#
# The order is the substance of this script, not a detail of it. Three facts about
# this host force it, and none of them are visible from docker-compose.yml alone:
#
#   1. Metal does not pass through into a Linux guest, so STT, TTS and the LLM run
#      natively and the containers reach them over host.docker.internal.
#   2. socktainer's DNS forwarder is unreachable from containers, so that name only
#      exists after sync-hosts.py writes it into each container's /etc/hosts - which
#      it can only do once the containers exist.
#   3. The agent resolves its dependencies at startup and now refuses to start when
#      they do not answer. Correctly: a dependency that is missing should stop the
#      agent, not produce a puzzling failure at first speech.
#
# Together those mean the agent cannot come up in the same pass as everything else.
# Hence: host services, then containers without the agent, then the hosts shim, then
# the agent. Every step verifies before the next begins, because a step that quietly
# half-succeeds here shows up much later as "the agent just doesn't answer".
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO"
export DOCKER_HOST="${DOCKER_HOST:-unix://$HOME/.socktainer/container.sock}"
RUN_DIR="$REPO/.run"
mkdir -p "$RUN_DIR"

say()  { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

wait_for_http() {   # url label [seconds]
  local url="$1" label="$2" limit="${3:-240}" waited=0
  while [ "$waited" -lt "$limit" ]; do
    if curl -fsS --max-time 3 "$url" >/dev/null 2>&1; then
      note "$label ready"
      return 0
    fi
    sleep 2; waited=$((waited + 2))
  done
  die "$label never answered at $url within ${limit}s (see $RUN_DIR for logs)"
}

start_host_service() {   # name port health-path
  local svc="$1" port="$2" path="$3"
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    note "$svc already listening on $port"
  else
    note "starting $svc (log: $RUN_DIR/$svc.log)"
    nohup "$REPO/scripts/apple-container/run-mps-service.sh" "$svc" \
      >"$RUN_DIR/$svc.log" 2>&1 &
  fi
  # The model weights load after the port opens, so a listening socket is not
  # readiness. Only the health endpoint knows.
  wait_for_http "http://localhost:$port$path" "$svc"
}

say "Checking the container runtime"
container system status >/dev/null 2>&1 || {
  note "apiserver not running - starting it"
  container system start >/dev/null || die "could not start container apiserver"
}
note "apiserver running"

if ! curl -fsS --max-time 3 --unix-socket "$HOME/.socktainer/container.sock" \
     http://localhost/_ping >/dev/null 2>&1; then
  note "socktainer not responding - starting it"
  # The compatibility check pins an exact `container` version and refuses a newer
  # one; the API it actually uses is unchanged, and the docker calls below are the
  # real check either way.
  nohup socktainer --no-check-compatibility >"$RUN_DIR/socktainer.log" 2>&1 &
  sleep 4
fi
docker version >/dev/null 2>&1 || die "docker API not reachable via $DOCKER_HOST"
note "docker API reachable"

say "Starting host-native inference (Metal)"
start_host_service llm     8888 /v1/models
start_host_service stt-mlx 9000 /health
start_host_service f5      9002 /health

say "Starting containers (all but the agent)"
OTHERS="$(docker compose config --services | grep -v '^univox-agent$' | tr '\n' ' ')"
[ -n "$OTHERS" ] || die "docker compose reported no services"
docker compose up -d $OTHERS || die "compose up failed for: $OTHERS"

say "Publishing peer names into the containers"
python3 scripts/apple-container/sync-hosts.py || die "sync-hosts failed"

say "Starting the agent"
docker compose up -d univox-agent || die "compose up failed for univox-agent"
# The agent needs the same shim as its peers, and it did not exist a moment ago.
python3 scripts/apple-container/sync-hosts.py || die "sync-hosts failed after agent start"

say "Pointing the browser at LiveKit"
scripts/apple-container/sync-browser-urls.sh || die "sync-browser-urls failed"

say "Starting the browser UI"
# Next.js bakes NEXT_PUBLIC_* into the client bundle at startup, so this has to
# follow sync-browser-urls - and a container started against an older LiveKit
# address keeps serving that address to browsers no matter what .env now says.
# Compare what the running container holds against what was just written, and
# replace it only when they disagree.
want="$(sed -n 's/^NEXT_PUBLIC_LIVEKIT_URL=//p' "$REPO/.env" | tail -1)"
have="$(docker exec univox-web-dev sh -c 'printf %s "$NEXT_PUBLIC_LIVEKIT_URL"' 2>/dev/null || true)"
if [ "$have" != "$want" ]; then
  note "browser LiveKit address changed (was '${have:-none}', now '$want') - recreating"
  # A plain recreate trips over the runtime keeping the old hostname registered.
  docker rm -f univox-web-dev >/dev/null 2>&1 || true
fi
docker compose --profile dev up -d univox-web-dev || die "compose up failed for univox-web-dev"
python3 scripts/apple-container/sync-hosts.py || die "sync-hosts failed after web start"

say "Verifying"
for svc in llm:8888:/v1/models stt-mlx:9000:/health f5:9002:/health; do
  name="${svc%%:*}"; rest="${svc#*:}"; port="${rest%%:*}"; path="${rest#*:}"
  curl -fsS --max-time 5 "http://localhost:$port$path" >/dev/null \
    || die "$name stopped answering on $port"
  note "host $name OK"
done

# An agent that cannot reach its dependencies now exits rather than lingering, so
# "is it running" is a meaningful question. Joining the room takes a while after
# that - models and processors initialise first - so wait for the event itself
# rather than guessing a sleep long enough to cover it.
# "Has it ever joined" is the wrong question: the agent replaces its own process
# to rejoin after a conversation ends, which leaves the earlier join in the log and
# does not move the container's start time. Ask instead whether the most recent
# thing that happened was a join rather than a departure.
in_room() {
  case "$(docker logs univox-agent 2>&1 \
          | grep -E 'Connected to univox-room|Left the room' | tail -1)" in
    *"Connected to univox-room"*) return 0 ;;
    *) return 1 ;;
  esac
}

waited=0
until in_room; do
  state="$(docker inspect -f '{{.State.Status}}' univox-agent 2>/dev/null || echo missing)"
  [ "$state" = "running" ] \
    || die "univox-agent is '$state' - check: docker logs univox-agent"
  [ "$waited" -lt 180 ] \
    || die "univox-agent never joined the room in ${waited}s - check: docker logs univox-agent"
  sleep 3; waited=$((waited + 3))
done
note "agent joined the room (${waited}s)"
wait_for_http "http://localhost:3000/" "browser UI" 120

say "Up. Room: ${LIVEKIT_ROOM_NAME:-univox-room}"
docker compose ps --format 'table {{.Name}}\t{{.Status}}' 2>/dev/null || docker ps
