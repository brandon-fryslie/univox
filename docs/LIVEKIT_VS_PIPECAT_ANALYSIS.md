# LiveKit vs Pipecat Evaluation for Univox

**Date:** 2026-02-02  
**Purpose:** Evaluate LiveKit and Pipecat frameworks for the Univox voice AI system

---

## Executive Summary

This analysis compares Pipecat (current framework) and LiveKit for the Univox real-time voice AI project. The goal is to determine whether migrating to or adding LiveKit support is worthwhile.

**Recommendation:** Keep Pipecat for local/single-user deployments; add LiveKit support for multi-user/scalable scenarios. The existing backend abstraction already supports both.

---

## Current Architecture Context

Your project currently uses **Pipecat** as the primary framework:

- **Pipeline architecture**: `src/main.py` - STT → LLM Context → LLM → Response Aggregator → TTS
- **Backend abstraction**: `src/backends/abstract.py` - Already designed for both Pipecat and LiveKit
- **Configuration**: `src/config/settings.py` - `framework: Literal["pipecat", "livekit"]`
- **Current use case**: Local audio transport with Dockerized TTS/STT services

---

## Detailed Comparison

### Pipecat (Current Choice)

| Aspect | Details |
|--------|---------|
| **Philosophy** | Pipeline-centric, async-native Python framework |
| **Architecture** | Frame-based processing pipeline with processors/aggregators |
| **Transports** | Local audio, WebSocket, Daily.co (built-in) |
| **Best For** | AI voice agents, prototyping, local development |

#### Pros

1. **Simpler mental model** - Pipeline is linear and explicit (`src/main.py`)
2. **Already integrated** - Custom services (`SenseVoiceSTTService`, `CosyVoiceTTSService`) are built for it
3. **Great for local development** - `LocalAudioTransport` works well for testing
4. **Python-native** - No separate server to deploy for basic use
5. **Active community** - Growing ecosystem of examples

#### Cons

1. **Limited SFU capabilities** - Not designed for multi-party conferencing at scale
2. **Transport limitations** - WebRTC support is newer/experimental
3. **Self-hosted complexity** - You manage the pipeline lifecycle
4. **Smaller ecosystem** - Fewer third-party integrations than LiveKit

### LiveKit

| Aspect | Details |
|--------|---------|
| **Philosophy** | Full-featured WebRTC SFU + AI agent framework |
| **Architecture** | Room-based with pub/sub tracks + agent SDK |
| **Transports** | WebRTC (primary), SIP, WebSocket |
| **Best For** | Production conferencing, scalable deployments |

#### Pros

1. **Production-grade SFU** - Battle-tested for 1000+ participant rooms
2. **WebRTC-native** - Lower latency, better quality for remote users
3. **Scalable by design** - Cloud or self-hosted with automatic load balancing
4. **Ecosystem** - Phone integration (SIP), live streaming (RTMP), recording
5. **Agents framework** - `livekit-agents` for AI voice bots
6. **Backend abstraction is ready** - `src/backends/factory.py` already supports it

#### Cons

1. **Infrastructure overhead** - Requires LiveKit server deployment
2. **Learning curve** - Room/track/pub-sub model vs simple pipeline
3. **Cost** - Cloud hosted pricing vs free self-hosted (but infrastructure costs)
4. **Re-architecture needed** - Pipeline approach changes significantly

---

## Decision Matrix

### Use LiveKit If

| Scenario | Why LiveKit Wins |
|----------|------------------|
| **Multi-user conferencing** | Native SFU handles mixing/forwarding efficiently |
| **Remote deployment** | WebRTC beats WebSocket for internet voice quality |
| **Phone integration** | Built-in SIP support for PSTN calling |
| **Scalability priority** | Designed for horizontal scaling from day one |
| **Mobile clients** | Excellent SDKs for iOS/Android/Web |

### Stick with Pipecat If

| Scenario | Why Pipecat is Better |
|----------|----------------------|
| **Single-user agents** | Pipeline model is simpler and sufficient |
| **Local/edge deployment** | No server infrastructure needed |
| **Rapid prototyping** | Less boilerplate for MVPs |
| **Containerized TTS/STT** | Current Docker services work great |
| **Cost-sensitive** | No separate SFU to host |

---

## Recommendation

### Short Term: Stay with Pipecat

The current implementation is well-architected:
- `BackendConfig` already abstracts both frameworks
- The pipeline is clean and working
- Dockerized services integrate well

### Long Term: Hybrid Approach

```
┌──────────────────────────────────────────────────────────────┐
│                    RECOMMENDED ARCHITECTURE                  │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│   Local/Edge Deployment          Cloud/Scalable Deployment  │
│   ┌──────────────────┐          ┌──────────────────────┐    │
│   │   Pipecat        │          │   LiveKit SFU        │    │
│   │   (LocalAudio)   │          │   (WebRTC Rooms)     │    │
│   └────────┬─────────┘          └──────────┬───────────┘    │
│            │                                │                │
│            └────────┬───────────────────────┘                │
│                     ▼                                        │
│         ┌──────────────────────┐                            │
│         │   Unified Backend    │  ← Your factory.py         │
│         │   (TTS/STT/LLM)      │                            │
│         │   Same Docker Svcs   │                            │
│         └──────────────────────┘                            │
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

### Implementation Path

1. **Keep current Pipecat** for local development and single-user agents
2. **Implement LiveKit backend** using the existing `src/backends/` abstraction
3. **Use same Docker services** - TTS/STT don't change, only the transport layer does
4. **Choose per-deployment**: Local runs use Pipecat, cloud deployments use LiveKit

---

## Key Code References

| File | Purpose |
|------|---------|
| `src/backends/abstract.py` | Interface both frameworks implement |
| `src/backends/factory.py` | Runtime backend selection |
| `src/config/settings.py` | LiveKit config ready |
| `src/main.py` | Current Pipecat pipeline (would need LiveKit equivalent) |
| `ARCHITECTURE_REVIEW.md` | Already mentions LiveKit in target architecture |

---

## Summary Table

| Question | Answer |
|----------|--------|
| Is LiveKit better? | **For multi-user/conferencing: Yes.** For single-user local setup: No immediate benefit |
| Should you switch now? | **No urgency.** The abstraction layer lets you add it incrementally |
| When to add LiveKit? | When you need: (1) Multi-user rooms, (2) Remote WebRTC, (3) Phone/SIP |
| Migration effort? | **Medium** - Transport layer rewrite, but TTS/STT services stay the same |

---

## Conclusion

LiveKit is worth **adding as an option** (which the architecture already supports) but not worth **migrating to exclusively** unless the use case demands its conferencing strengths. The existing backend factory pattern allows both frameworks to coexist, enabling flexible deployment options.
