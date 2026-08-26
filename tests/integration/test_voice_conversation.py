"""Does the stack hold a spoken conversation?

Everything else can look healthy while this fails: containers report ready, every
service answers its health probe, and the agent still never says anything back.
The only way to know is to speak to it and listen.

So the stack verifies itself. F5 synthesises the question, the agent hears it over
LiveKit exactly as a browser would, and Whisper transcribes whatever comes back -
which turns "it sounded fine" into a transcript that can be asserted on.

Not part of the default run (pytest.ini points at tests/unit, which needs nothing
running). Bring the stack up with scripts/apple-container/up.sh, then:

    uv run --with pytest --with pytest-asyncio --with livekit --with livekit-api \
           --with numpy --with scipy --with requests --with websockets \
           pytest tests/integration -v
"""
import asyncio
import io
import json
import os
import subprocess
import time
import wave

import numpy as np
import pytest
import requests
from scipy.signal import resample_poly

RATE = 48000                     # LiveKit's native sample rate
TTS_URL = os.getenv("PROBE_TTS_URL", "http://localhost:9002/v1/audio/speech")
STT_WS = os.getenv("PROBE_STT_WS", "ws://localhost:9000/v1/audio/transcriptions/ws")
ROOM = os.getenv("LIVEKIT_ROOM_NAME", "univox-room")
BACKEND_NET = "oss-twilio_univox-backend"

# The agent speaks a filler ("Let's see...") to mask model latency, then pauses while
# the LLM generates and F5 synthesises. The gap that ends a turn therefore has to be
# longer than the pipeline's own worst pause, not longer than a human's.
SILENCE_ENDS_TURN = 8.0
REPLY_DEADLINE = 240.0


def _env(name: str) -> str:
    """Read a setting from the process env, falling back to the repo's .env."""
    if os.getenv(name):
        return os.environ[name]
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(root, ".env")) as fh:
        for line in fh:
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip()
    raise KeyError(f"{name} is set neither in the environment nor in .env")


def _livekit_address() -> str:
    """LiveKit's address on the network this host shares with it.

    Not the published port: socktainer's port forwarding completes the TCP
    handshake and then drops the payload, so a WebSocket through it hangs. The
    bridge address is routable from the host and is what the browser uses too.
    LiveKit is multi-homed, so the network has to be named rather than guessed.
    """
    out = subprocess.run(
        ["docker", "inspect", "-f",
         '{{(index .NetworkSettings.Networks "' + BACKEND_NET + '").IPAddress}}',
         "univox-livekit"],
        capture_output=True, text=True,
        env={**os.environ,
             "DOCKER_HOST": os.getenv("DOCKER_HOST",
                                      f"unix://{os.path.expanduser('~')}/.socktainer/container.sock")},
    )
    ip = out.stdout.strip()
    if out.returncode != 0 or not ip:
        pytest.skip(f"univox-livekit is not running - start the stack first ({out.stderr.strip()})")
    return ip


def _speak(text: str) -> np.ndarray:
    """The question, as audio, from the stack's own TTS."""
    reply = requests.post(TTS_URL, json={"text": text, "speaker_id": "default"}, timeout=300)
    reply.raise_for_status()
    with wave.open(io.BytesIO(reply.content)) as handle:
        source_rate = handle.getframerate()
        pcm = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    pcm = resample_poly(pcm.astype(np.float32), RATE, source_rate)
    # The agent gates on voice activity: the clip has to sit clearly above the noise
    # floor, and be followed by silence for end-of-speech to fire.
    pcm = np.clip(pcm * 1.5, -32768, 32767).astype(np.int16)
    return np.concatenate([np.zeros(RATE // 2, dtype=np.int16), pcm,
                           np.zeros(RATE, dtype=np.int16)])


def _voiced_only(pcm: np.ndarray, threshold: int = 250) -> np.ndarray:
    """Drop the silence between utterances.

    Whisper invents text when handed long silence, and the agent's reply is mostly
    silence - it pauses while the model generates. Transcribing the gaps produces
    confident nonsense in the middle of a real answer, which would make any
    assertion here flaky for reasons that have nothing to do with the agent.
    """
    frame = RATE // 50                                  # 20 ms
    frames = pcm[:len(pcm) - len(pcm) % frame].reshape(-1, frame)
    loud = np.abs(frames).max(axis=1) > threshold
    # Keep a frame either side of each voiced frame so words are not clipped.
    keep = loud | np.roll(loud, 1) | np.roll(loud, -1)
    return frames[keep].reshape(-1) if keep.any() else np.array([], dtype=np.int16)


async def _transcribe(pcm: np.ndarray) -> str:
    import websockets
    pcm16 = resample_poly(pcm.astype(np.float32), 16000, RATE)
    frames = np.clip(pcm16, -32768, 32767).astype(np.int16).tobytes()
    async with websockets.connect(STT_WS, max_size=None) as socket:
        await socket.send(frames)
        return json.loads(await asyncio.wait_for(socket.recv(), timeout=300))["text"]


async def _await_quiet(captured: list, settle: float, deadline: float) -> bool:
    """Wait until the agent has spoken and then stayed quiet for `settle` seconds.

    Returns whether it spoke at all. Used both to let the greeting play out and to
    catch the end of the answer, which is the same question asked twice.
    """
    end = time.time() + deadline
    last_voice, spoke = None, False
    while time.time() < end:
        await asyncio.sleep(0.25)
        if not captured:
            continue
        if np.max(np.abs(np.concatenate(captured[-12:]))) > 250:
            last_voice, spoke = time.time(), True
        if spoke and time.time() - last_voice > settle:
            return True
    return spoke


async def _ask(question: str) -> str:
    """Join the room, say the question aloud, return what the agent said back."""
    from livekit import rtc, api

    captured: list[np.ndarray] = []
    room = rtc.Room()

    @room.on("track_subscribed")
    def _on_track(track, publication, participant):
        if track.kind != rtc.TrackKind.KIND_AUDIO:
            return

        async def drain():
            async for event in rtc.AudioStream(track):
                captured.append(np.frombuffer(event.frame.data, dtype=np.int16).copy())

        asyncio.create_task(drain())

    audio = _speak(question)

    token = (api.AccessToken(_env("LIVEKIT_API_KEY"), _env("LIVEKIT_API_SECRET"))
             .with_identity("pytest-probe").with_name("pytest probe")
             .with_grants(api.VideoGrants(room_join=True, room=ROOM)).to_jwt())
    await room.connect(f"ws://{_livekit_address()}:7880", token)
    try:
        if not room.remote_participants:
            pytest.skip("no agent in the room - check: docker logs univox-agent")

        source = rtc.AudioSource(RATE, 1)
        track = rtc.LocalAudioTrack.create_audio_track("probe-mic", source)
        await room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        await asyncio.sleep(2.0)          # let the agent see the track before audio

        # The agent greets whoever joins. Asking over the top of that greeting and
        # then treating the pause after it as end-of-turn returns "How can I help
        # you today?" as though it were the answer, so let the greeting finish
        # first and record exactly one turn.
        await _await_quiet(captured, settle=4.0, deadline=90.0)
        captured.clear()

        step = RATE // 50                 # 20 ms frames, what the Opus encoder wants
        for start in range(0, len(audio) - step, step):
            chunk = audio[start:start + step]
            await source.capture_frame(rtc.AudioFrame(chunk.tobytes(), RATE, 1, len(chunk)))
            await asyncio.sleep(0.02)
        # Drop whatever leaked in while the question was still being spoken.
        captured.clear()

        spoke = await _await_quiet(captured, SILENCE_ENDS_TURN, REPLY_DEADLINE)
        assert spoke, "the agent never produced audible audio"
        return await _transcribe(_voiced_only(np.concatenate(captured)))
    finally:
        # Leaving the room empty tells the agent to shut down, so always disconnect
        # cleanly rather than letting a failed assertion strand the session.
        await room.disconnect()


@pytest.mark.asyncio
async def test_agent_answers_a_spoken_question():
    """A spoken question comes back as a spoken answer that contains the fact."""
    said = await _ask("Hello. In one short sentence, what is the capital of Japan?")
    assert said.strip(), "the agent spoke, but nothing intelligible came back"
    assert "tokyo" in said.lower(), f"expected the answer to name Tokyo, heard: {said!r}"
