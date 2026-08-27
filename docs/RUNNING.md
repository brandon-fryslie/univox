# Running Univox on Apple Silicon

```sh
scripts/apple-container/up.sh
```

That is the whole bring-up. It is idempotent - run it again after any restart, and
after anything that recreates a container. Then open <http://localhost:3000> and
talk to the agent.

## What runs where, and why

Inference runs **natively on the host**; everything else runs in containers.

This is not a preference. Apple's `container` runtime boots Linux VMs and Metal has
no passthrough into a Linux guest, so `torch.backends.mps` does not exist in there
and MLX cannot see the GPU. Univox already treats inference as a network service, so
running those services on the host costs nothing architecturally - the containerised
agent reaches them over `host.docker.internal` either way.

| Service | Where | Port | Engine |
|---|---|---|---|
| LLM | host | 8888 | mlx-lm, `LLM_MODEL_NAME` from `.env` |
| STT | host | 9000 | MLX Whisper (`whisper-large-v3-turbo`) |
| TTS | host | 9002 | F5-TTS on MPS |
| LiveKit, Redis, agent, API, collector, web | containers | - | - |

Start one host service by hand with
`scripts/apple-container/run-mps-service.sh <llm|stt-mlx|f5>`. Each refuses to start
unless it can reach the GPU, because a stack that reports acceleration while running
on CPU invites tuning against a number that is not real.

## The order matters

`up.sh` exists because the steps only work in one order:

1. **Host inference first.** The agent probes its dependencies at startup and now
   refuses to start when they do not answer.
2. **Containers except the agent.**
3. **`sync-hosts.py`.** socktainer's DNS forwarder is unreachable from containers, so
   peer names only resolve after this writes them into each `/etc/hosts`. It can only
   do that once the containers exist.
4. **The agent**, then the hosts shim again so it can see its peers.
5. **`sync-browser-urls.sh`, then the web UI** - Next.js bakes `NEXT_PUBLIC_*` into
   the client bundle at startup, so the address has to be settled first.

## Peer hostnames carry a `.univox` suffix

socktainer rewrites any environment value shaped like a URL whose host matches a
container name, substituting one of that container's addresses chosen arbitrarily.
LiveKit and the collector each sit on three networks while the agent sits on one, so
the substitution regularly yields an address the agent cannot route to - which shows
up as a connection timeout with nothing naming the cause, and differs between runs.

`sync-hosts.py` publishes a `.univox` twin of every peer name, resolved against the
network the two containers actually share. A suffixed name matches no container, so
it survives the rewrite. Use the suffixed form for any new container-to-container URL.

## Tests

```sh
# unit - needs nothing running
uv run --with pytest --with pytest-asyncio pytest

# the conversation itself - needs the stack up
uv run --with pytest --with pytest-asyncio --with livekit --with livekit-api \
       --with numpy --with scipy --with requests --with websockets \
       pytest tests/integration -v
```

The integration test speaks to the agent and listens: F5 synthesises the question,
the agent hears it over LiveKit exactly as a browser would, and Whisper transcribes
the reply. Everything else can look healthy while the conversation is broken, and
this is the only check that catches it.

## Profiles

Nothing GPU-bound or telephony-related starts by default.

- `cuda` - the containerised ML services. They reserve NVIDIA devices and cannot
  start on this host; the host-native services above fill those roles.
- `telephony` - freeswitch and the jambonz router. A call cannot arrive without
  carrier trunk credentials, and freeswitch publishes ~10,000 RTP ports on the way up.
- `dev` - the browser UI, which `up.sh` starts.

## Things worth knowing

- **The agent serves one conversation at a time.** When the room empties it leaves and
  replaces its own process to rejoin, which takes about 20 seconds. Watch for
  `Connected to univox-room` in `docker logs univox-agent`.
- **Reach LiveKit by container address, not its published port.** socktainer completes
  the TCP handshake on a published port and then drops the payload, so a WebSocket
  through it hangs while `nc -z` cheerfully reports the port open.
- **Thinking mode is off at the LLM server.** Qwen3.x otherwise returns its answer in
  a `reasoning` field that an OpenAI-compatible client never reads, which reaches the
  pipeline as empty content after a long pause.
- **Re-run `sync-hosts.py` after anything that recreates a container**, or run `up.sh`,
  which does it for you.
