<div align="center">
  
# Univox

[![Telephony: Jambonz](https://img.shields.io/badge/Telephony-Jambonz%20%7C%20FreeSWITCH-orange?style=for-the-badge)](https://jambonz.org)
[![Orchestration: Pipecat](https://img.shields.io/badge/Orchestration-Pipecat-8A2BE2?style=for-the-badge)](https://github.com/pipecat-ai/pipecat)
[![Deploy: Docker](https://img.shields.io/badge/Deploy-OCI_Containers-2496ED?style=for-the-badge&logo=docker)](https://docker.com)

**A decoupled VoIP stack and WebRTC bridge converging legacy PSTN telephony and local ML inference into a unified, sub-second latency conference environment.**

</div>

---

## Why Univox?

> Direct RTP-to-AI architectures fail because synchronous PSTN streams clash with asynchronous, variable-latency LLM pipelines, causing jitter and dropped frames. Univox eliminates this bottleneck using a decoupled WebRTC bridge, isolating the telecom stack from autonomous AI execution.

---

## 🏛 System Architecture

Univox isolates the synchronous legacy VoIP network from the asynchronous, compute-heavy execution of AI pipelines.

The telephony edge is built on three layers: **Drachtio** handles raw SIP signaling, **FreeSWITCH** anchors RTP media and performs codec transcoding, and **Jambonz** acts as the application control plane — routing calls via webhooks, managing call state, and exposing the REST API used for live call modification. This stack is horizontally scalable by design, supporting cluster deployments from a single node up to unlimited concurrent calls.

By bridging FreeSWITCH into a Go-based WebRTC SFU (LiveKit), the Python AI pipeline dedicates its resources to ML frame orchestration without being bottlenecked by RTP socket management. This allows web users and PSTN callers to occupy the same AI-moderated conference room.

### Service Modules

| Domain | Responsibility | Core Technology |
| :--- | :--- | :--- |
| **`/telephony`** | SIP signaling (Drachtio), RTP media anchoring and Opus transcoding (FreeSWITCH), and call routing/webhook control plane (Jambonz). Horizontally scalable. | Jambonz, Drachtio, FreeSWITCH |
| **`/control-plane`** | Stateful webhook routing, SIP-to-WebRTC session mapping, and worker lifecycle. | FastAPI, Redis, Next.js |
| **`/ai-agent`** | Asynchronous frame pipeline. Handles VAD truncation and stream multiplexing. | Python 3.12, Pipecat |
| **`/ml-inference`** | Decoupled local GPU workers. Bypasses cloud API latency penalties. SenseVoice and F5-TTS handle STT and TTS respectively. Moshi runs in parallel for duplex screening, output filtering, and chat history transcription. | SenseVoice, F5-TTS, Moshi |

---

## 🔄 Call Flow Architectures

The system utilizes Jambonz webhooks to map individual SIP dialogs dynamically into transient WebRTC rooms, preventing blocking operations and enabling advanced carrier-grade B2BUA telecom features.

### 1. Inbound Call Flow

PSTN callers are dynamically bridged into a WebRTC session. The AI worker only connects via WebRTC, completely isolated from SIP.

```mermaid
sequenceDiagram
    autonumber
    participant PSTN as Carrier
    participant JB as Jambonz (Control Plane)
    participant FS as FreeSWITCH (Media Server)
    participant CP as FastAPI Control Plane
    participant Redis as Redis State
    participant LK as LiveKit (SFU / UAS)
    participant Agent as Pipecat Worker

    PSTN->>JB: SIP INVITE (A-Leg Inbound)
    JB->>FS: Anchor RTP, transcode to Opus
    JB->>CP: POST /webhook/voice (Call_SID)
    
    rect rgb(30, 40, 50)
        Note over CP, Redis: Session Provisioning
        CP->>LK: CreateRoom() -> Returns SIP URI & Token
        CP->>Redis: HSET session:{Call_SID} room_id token status
        CP->>Agent: Spawn Worker Container
    end
    
    Agent->>LK: Connect to WebRTC Room (WebSocket/SRTP)
    CP-->>JB: 200 OK -> JSON: {"verb": "dial", "target": "sip:room@livekit"}
    
    JB->>LK: SIP INVITE (B-Leg Outbound)
    LK-->>JB: 200 OK (SDP Answer)
    
    Note over PSTN, Agent: Multi-Party Convergence Achieved
    FS<<->>LK: RTP Media Flow (Opus)
    LK<<->>Agent: WebRTC Media Flow (L16 PCM)
```

---

## 🗺 Roadmap

- **Outbound Call Flow** — AI-initiated dials with pre-provisioned WebRTC rooms to ensure zero audio clipping on answer.
- **Blind Transfer** — AI-detected handoff intent triggering carrier-level B-Leg re-routing with immediate AI pipeline teardown.
- **Attended Transfer** — Caller parking with Music on Hold, AI-to-human consultation bridge, and direct B2BUA handoff upon confirmation.

---

## 💾 State Management & Data Schema

Univox is stateless at the processing edge. Session state is held externally in Redis and PostgreSQL.

**Redis (Session State):** TTL-backed hashes map transient SIP dialogs to active worker resources. Expired entries are automatically evicted, preventing zombie state.

- **Hash Key:** `session:{call_sid}`
- **Fields:**
  - `room_id` — The active LiveKit WebRTC room.
  - `agent_pid` — The container ID of the active Pipecat worker.
  - `status` — Lifecycle state (`provisioning`, `active`, `gracefully_terminating`).

**PostgreSQL (System of Record):** Stores immutable Call Detail Records (CDRs), SIP trace logs, and API credentials. Not in the audio media path.

---

## ⚡ Performance & Observability

Voice AI requires deterministic execution to maintain natural conversational flow.

### Latency Budget — Cascading Pipeline

Targets a TTFB ceiling of **< 800ms**. Components execute sequentially:

$$L_{total} = L_{network} + L_{vad} + L_{stt} + L_{llm} + L_{tts}$$

### Latency Budget — Multimodal Pipeline

Targets a TTFB ceiling of **< 600ms**. STT runs in parallel with the LLM, removing it from the critical path:

$$L_{total} = L_{network} + L_{llm} + L_{stt}^{parallel}$$

Network jitter is absorbed upstream by the RTP jitter buffer and is not a direct additive component of either budget.

### Telemetry (`/observability`)

**OpenTelemetry (OTel):** Distributed tracing injected into the Pipecat frame pipeline. Trace IDs follow an utterance from LiveKit ingress through SenseVoice STT, the local LLM, and F5-TTS synthesis.

**Core Metrics Tracked:**
- Frame drop rates and ring buffer saturation.
- Voice Activity Detection (VAD) truncation timings.
- Sub-system inference duration (P95 and P99 percentiles).

---

## 🚦 Testing

A hybrid approach ([`/tests/tester`](./tests/tester)) simulates real-world concurrency across both network edges:

- **Locust (SIP/Jambonz Load):** Floods the telecom edge with SIP INVITEs to stress-test FreeSWITCH concurrent channel limits, SIP signaling parsers, and Control Plane webhook throughput.
- **Playwright (WebRTC Load):** Spins up headless Chromium instances to join LiveKit rooms en masse, injecting synthetic audio via virtual microphones to stress-test the Python multiplexer and multi-worker GPU saturation.

---

## 🚀 Reference Orchestration & Prerequisites

Univox relies on docker-compose for local testing. Production infrastructure is managed via Terraform, targeting bare VMs to guarantee native network performance for high-volume RTP UDP traffic without Kubernetes ingress overhead.

### System Prerequisites
To run the full end-to-end convergence pipeline locally, your environment must satisfy the following bounds:
* **Compute:** A Linux host with the NVIDIA Container Toolkit installed (Minimum 24GB VRAM required for concurrent local STT/TTS/LLM inference).
* **Telephony Edge:** A provisioned Jambonz instance (Cloud or self-hosted) to act as the SIP B2BUA webhook trigger.
* **WebRTC Edge:** A LiveKit server instance (Cloud or self-hosted) for the multimedia routing mesh.

### Bootstrap Sequence

**1. Environment Provisioning**
Copy the template and supply your Jambonz webhook secrets, LiveKit API keys, and model paths.
```bash
cp .env.example .env
```

**2. Core Infrastructure & Control Plane**
Bring up the state management layer, webhook gateway, and SFU.
```bash
docker compose --profile infra --profile prod up -d redis livekit univox-api
```

**3. Telephony Edge & ML Inference**
Boot the FreeSWITCH media anchor and the isolated GPU inference models. (Note: SenseVoice and CosyVoice will download their base checkpoints on the first run if not explicitly mounted).
```bash
docker compose up -d freeswitch stt-sensevoice tts-cosyvoice
```

**4. Worker Lifecycle Management**
In a production state, worker containers (univox-agent) are spawned dynamically per session by the Control Plane. For local testing, you can attach a static worker to a pre-defined LiveKit room:
```bash
docker compose up -d univox-agent
```

---

## 🙏 Acknowledgements

Univox is built on the shoulders of the following open-source projects. Each retains its own license — operators are responsible for ensuring their use of each component complies with the respective license terms.

### Telephony & Signaling

| Project | Role | License |
| :--- | :--- | :--- |
| [Jambonz](https://jambonz.org) | Telephony application control plane | MIT |
| [Drachtio](https://drachtio.org) | SIP signaling server | MIT |
| [FreeSWITCH](https://github.com/signalwire/freeswitch) | RTP media server and codec transcoding | MPL-1.1 |
| [Sofia-SIP](https://github.com/freeswitch/sofia-sip) | SIP stack (included in FreeSWITCH) | MPL-1.1 |
| [spandsp](https://github.com/freeswitch/spandsp) | DSP and fax processing (included in FreeSWITCH) | MPL-1.1 |

### WebRTC & Real-Time Communication

| Project | Role | License |
| :--- | :--- | :--- |
| [LiveKit](https://livekit.io) | WebRTC SFU / UAS | Apache 2.0 |
| [LiveKit Python SDK](https://github.com/livekit/server-sdk-python) | Client and server SDKs | Apache 2.0 |
| [Daily.co Python SDK](https://github.com/daily-co/daily-python) | Alternative WebRTC transport provider (optional) | MIT |

### AI Voice Agent Framework

| Project | Role | License |
| :--- | :--- | :--- |
| [Pipecat](https://github.com/pipecat-ai/pipecat) | AI voice agent frame pipeline | BSD-2-Clause |
| [vLLM](https://github.com/vllm-project/vllm) | LLM inference engine | Apache 2.0 |
| [OpenAI Python SDK](https://github.com/openai/openai-python) | LLM API client | Apache 2.0 |
| [LlamaIndex](https://github.com/run-llama/llama_index) | LLM data orchestration framework | MIT |

### Speech & Audio Models

| Project | Role | License |
| :--- | :--- | :--- |
| [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) | Speech-to-text inference | Apache 2.0 |
| [FunASR](https://github.com/modelscope/FunASR) | ASR toolkit (underlying SenseVoice) | Apache 2.0 |
| [F5-TTS](https://github.com/SWivid/F5-TTS) | Text-to-speech synthesis | CC-BY-NC-4.0 ⚠️ Non-commercial use only |
| [ChatTTS](https://github.com/2noise/ChatTTS) | Conversational text-to-speech | AGPL-3.0 (code) ⚠️ Copyleft, CC-BY-NC-4.0 (model) ⚠️ Non-commercial use only |
| [Moshi](https://github.com/kyutai-labs/moshi) | Full-duplex speech model for screening and filtering | CC-BY-4.0 |
| [CosyVoice](https://github.com/FunAudioLLM/CosyVoice) | Multilingual TTS with flow matching | Apache 2.0 |
| [openai-whisper](https://github.com/openai/whisper) | Speech recognition backbone | MIT |

### Core Machine Learning

| Project | Role | License |
| :--- | :--- | :--- |
| [PyTorch](https://pytorch.org) | Deep learning framework | BSD-3-Clause |
| [torchaudio](https://github.com/pytorch/audio) | Audio processing for PyTorch | BSD-3-Clause |
| [Transformers](https://github.com/huggingface/transformers) | Model definitions and hub integration | Apache 2.0 |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | Cross-platform inference engine | MIT |
| [diffusers](https://github.com/huggingface/diffusers) | Diffusion models pipeline | Apache 2.0 |
| [lightning](https://github.com/Lightning-AI/pytorch-lightning) | PyTorch model training framework | Apache 2.0 |
| [xformers](https://github.com/facebookresearch/xformers) | High-performance attention ops | Apache 2.0 |

### Audio Processing & Codecs

| Project | Role | License |
| :--- | :--- | :--- |
| [librosa](https://github.com/librosa/librosa) | Audio analysis and feature extraction | BSD-3-Clause |
| [SoundFile](https://github.com/bastibe/SoundFile) | Audio I/O (libsndfile bindings) | MIT |
| [SoundDevice](https://github.com/spatialaudio/python-sounddevice) | Real-time audio I/O | MIT |
| [WebRTC VAD](https://github.com/wiseman/py-webrtcvad) | Voice activity detection | MIT |
| [PyAudio](https://github.com/jleb/pyaudio) | PortAudio bindings for audio I/O | MIT |
| [PyWorld](https://github.com/JeremieWT/pyworld) | Pitch extraction and vocoding | MIT |
| [opuslib](https://github.com/OnBeep/opuslib) | Opus codec bindings | MIT |
| [SoXR](https://github.com/dofuuz/python-soxr) | High-quality sample rate conversion | BSD-3-Clause |
| [resampy](https://github.com/bmcfee/resampy) | Audio resampling library | ISC |
| [scipy](https://github.com/scipy/scipy) | Scientific computing (audio filters) | BSD-3-Clause |
| [pyloudnorm](https://github.com/csteinmetz1/pyloudnorm) | Loudness normalization | MIT |

### Web & API Frameworks

| Project | Role | License |
| :--- | :--- | :--- |
| [Next.js](https://nextjs.org) | React web framework | MIT |
| [React](https://reactjs.org) | UI component library | MIT |
| [FastAPI](https://fastapi.tiangolo.com) | Python API framework | MIT |
| [Uvicorn](https://www.uvicorn.org) | ASGI server | BSD-3-Clause |
| [Starlette](https://www.starlette.io) | ASGI toolkit (FastAPI foundation) | BSD-3-Clause |
| [Pydantic](https://github.com/pydantic/pydantic) | Data validation and serialization | MIT |

### Observability & Monitoring

| Project | Role | License |
| :--- | :--- | :--- |
| [OpenTelemetry](https://opentelemetry.io) | Distributed tracing and observability | Apache 2.0 |
| [Prometheus Python Client](https://github.com/prometheus/client_python) | Metrics collection | Apache 2.0 |
| [Prometheus FastAPI Instrumentator](https://github.com/stephenhillier/prometheus-fastapi-instrumentator) | FastAPI metrics integration | MIT |

### Utilities & Developer Experience

| Project | Role | License |
| :--- | :--- | :--- |
| [Rich](https://github.com/Textualize/rich) | Terminal formatting and styling | MIT |
| [Zustand](https://github.com/pmndrs/zustand) | State management for React | MIT |
| [Tailwind CSS](https://tailwindcss.com) | Utility-first CSS framework | MIT |
| [Framer Motion](https://www.framer.com/motion) | Animation library for React | MIT |
| [Tremor React](https://www.tremor.so) | Dashboard components | MIT |
| [lucide-react](https://lucide.dev) | Icon library | ISC |
| [remixicon](https://remixicon.com) | Icon library | Apache 2.0 |

---

## 📄 License

Copyright 2025 Univox Contributors

Licensed under the Apache License, Version 2.0. You may not use this project except in compliance with the License. A copy of the License is included in the [`LICENSE`](./LICENSE) file, or you may obtain one at:

[https://www.apache.org/licenses/LICENSE-2.0](https://www.apache.org/licenses/LICENSE-2.0)

Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

This license applies to the Univox source code only. Third-party components integrated by this project are subject to their own respective licenses, as listed in the Acknowledgements above.
