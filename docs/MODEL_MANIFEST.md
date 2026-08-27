# Model manifest: original repo vs. this Apple Silicon fork

One fact explains every row below: Apple's `container` runtime boots Linux VMs, and
Metal has no passthrough into a Linux guest. No containerized service can reach the
GPU on this host, no matter what architecture the image targets - rebuilding a
container for arm64 does not fix this. So wherever the original repo used a
CUDA-only model, the fix here is not a container change; it's running that model (or
a Metal-native equivalent) as a plain process on the host, reached over a URL exactly
as the container would have been reached.

## Voice and language models

| Role | Original repo | This fork (Apple Silicon) | Status |
| :--- | :--- | :--- | :--- |
| Speech-to-text | [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) (`FunAudioLLM/SenseVoiceSmall`), via FunASR, CUDA container | **MLX Whisper**, `mlx-community/whisper-large-v3-turbo`, native process on Metal | Live, default |
| Speech-to-text (parity path) | — | SenseVoice, same model, native process on MPS via PyTorch | Available, not the default |
| Text-to-speech (primary) | [F5-TTS](https://github.com/SWivid/F5-TTS) (`F5TTS_Base`), CUDA container | Same F5-TTS model and weights, native process on MPS | Live, default |
| Text-to-speech (alt) | [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) (`Fun-CosyVoice3-0.5B`), CUDA container | None yet | Container still CUDA-only, gated behind the `cuda` profile (tracked as `oss-mps-drx`) |
| Text-to-speech (alt) | [ChatTTS](https://github.com/2noise/ChatTTS), CUDA container | None yet | Container still CUDA-only, gated behind the `cuda` profile (tracked as `oss-mps-9d4`) |
| Full-duplex speech | [Moshi](https://github.com/kyutai-labs/moshi), Rust binary built with `--features cuda` | None yet | `sphn`, Moshi's audio codec, has no linux/arm64 wheel and needs a Rust toolchain to build from source - removed from the agent's dependencies rather than left broken (tracked as `oss-mps-0xi`) |
| LLM | Never containerized. README names [vLLM](https://github.com/vllm-project/vllm) as the intended engine; no compose service ever existed for it | **mlx-lm**, serving `mlx-community/Qwen3.6-35B-A3B-4bit`, native process on Metal | Live, newly managed by `run-mps-service.sh llm` |
| Voice activity detection | Silero VAD, via `pipecat-ai[silero]` | Unchanged | No CUDA dependency; runs identically here |
| Wake word | [openwakeword](https://github.com/dscripka/openWakeWord), `hey_jarvis` model, ONNX runtime | Unchanged | No CUDA dependency; runs identically here |

Three rows carry no replacement yet - CosyVoice, ChatTTS, and Moshi. Their compose
services still request an NVIDIA device and stay behind the `cuda` profile, so they
never start on this host and don't block anything that does. F5-TTS already covers
the primary TTS path, so their absence is a documented gap, not a live outage.

## Where each live model actually runs

```
LLM   mlx-lm            mlx-community/Qwen3.6-35B-A3B-4bit     :8888
STT   MLX Whisper       mlx-community/whisper-large-v3-turbo   :9000
TTS   F5-TTS            F5TTS_Base                               :9002
```

All three are host processes, started and Metal-verified by
`scripts/apple-container/run-mps-service.sh`, and reached by the containerized agent
over `host.docker.internal`. See `docs/RUNNING.md` for the full bring-up.

## Everything else in the stack

Nothing below is a model, and none of it changed for Apple Silicon - it was never
CUDA-bound to begin with.

| Service | Role |
| :--- | :--- |
| LiveKit | WebRTC SFU the agent and browser both connect through |
| Redis | Event channel and cache |
| Postgres | Application database |
| FreeSWITCH + Jambonz router | SIP/telephony ingress (behind the `telephony` profile - needs carrier trunk credentials this fork doesn't hold) |
| univox-api | Token minting and call-control HTTP API |
| univox-agent | The Pipecat pipeline that ties STT, LLM, and TTS together |
| univox-web-dev | The browser UI (behind the `dev` profile) |
| OpenTelemetry collector + Jaeger | Tracing (Jaeger only starts under the `monitoring` profile) |
