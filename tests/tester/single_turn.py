# ==========================================
# File: single_turn.py
# ==========================================

import asyncio
import os
import wave
import sys
import json
import time
import numpy as np
from livekit import rtc, api
import redis.asyncio as redis 

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "ws://univox-livekit:7880")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")
ROOM_NAME = "univox-room"
TRIGGER_WAV = "src/tell_me_a_story.wav"
# TRIGGER_WAV = "src/count_10.wav"

REDIS_URL = os.getenv("REDIS_URL", "redis://univox-redis:6379")
REDIS_EVENT_CHANNEL = "univox:events"

print(f"🚀 [Locust Worker {os.getpid()}] Booting up...")

AUDIO_CHUNKS = []
WAV_SAMPLE_RATE = 48000 # Fallback default
try:
    with wave.open(TRIGGER_WAV, 'rb') as wf:
        WAV_SAMPLE_RATE = wf.getframerate()
        # ⚡ FIX: Strict 20ms chunks (required by Opus encoder)
        samples_per_chunk = int(WAV_SAMPLE_RATE * 0.02) 
        while True:
            data = wf.readframes(samples_per_chunk)
            if not data: break
            
            # ⚡ FIX: Safe Volume Gain. 
            # 1.5x keeps the audio above Pipecat's VAD min_volume threshold 
            # without digitally clipping/distorting the first word.
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
            samples = np.clip(samples * 1.5, -32768, 32767).astype(np.int16)
            AUDIO_CHUNKS.append(samples.tobytes())
            
        # ⚡ FIX: Add leading and trailing silence
        silence_chunk = np.zeros(samples_per_chunk, dtype=np.int16).tobytes()
        
        # ⚡ FIX: Prepend 1.5 seconds (75 chunks) to fully allow WebRTC initialization
        leading_silence = [silence_chunk] * 75 
        # Append 1000ms (50 chunks) to ensure graceful VAD termination
        trailing_silence = [silence_chunk] * 50
        
        AUDIO_CHUNKS = leading_silence + AUDIO_CHUNKS + trailing_silence
except Exception as e:
    print(f"❌ [Locust Worker] FATAL: Failed to load {TRIGGER_WAV}: {e}")
    sys.exit(1)

def write_result(path, status, latency, error):
    with open(path, 'w') as f:
        json.dump({"status": status, "latency": latency, "error": error}, f)

async def main(output_file):
    token = api.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET) \
        .with_grants(api.VideoGrants(room_join=True, room=ROOM_NAME, can_publish=True, can_subscribe=True)) \
        .with_identity(f"locust-{os.getpid()}").to_jwt()

    room = rtc.Room()
    first_audio_event = asyncio.Event()
    generation_complete_event = asyncio.Event()
    turn_finished_event = asyncio.Event()
    redis_client = None

    @room.on("track_subscribed")
    def on_track_subscribed(track, pub, participant):
        if "locust" in participant.identity: return
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.create_task(listen_for_audio(track, first_audio_event, generation_complete_event, turn_finished_event))

    async def listen_to_redis():
        nonlocal redis_client
        redis_client = redis.from_url(REDIS_URL, decode_responses=True)
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(REDIS_EVENT_CHANNEL)
        
        async for message in pubsub.listen():
            if message["type"] == "message":
                try:
                    payload = json.loads(message["data"])
                    if payload.get("event") == "agent_turn_complete":
                        print(f"📡 [Locust Worker] Redis: Generation Complete! Waiting for audio playback to drain...")
                        generation_complete_event.set()
                        break
                except Exception:
                    pass

    try:
        redis_task = asyncio.create_task(listen_to_redis())
        
        await room.connect(LIVEKIT_URL, token)
        print(f"🔌 [Locust Worker] WebRTC Connected.")
        
        # ⚡ FIX: Use the dynamic sample rate extracted from the WAV file
        audio_source = rtc.AudioSource(WAV_SAMPLE_RATE, 1)
        track = rtc.LocalAudioTrack.create_audio_track("mimic-audio", audio_source)
        # ⚡ CLIENT FIX 1: Capture the publication object
        publication = await room.local_participant.publish_track(track)
        
        await asyncio.sleep(3.0)
        
        # ⚡ CLIENT FIX 2: Ensure the mic is UNMUTED right before speaking
        if track.muted:
            print("🔊 [Locust Worker] Ensuring mic is UNMUTED before speaking...")
            track.unmute()
            # Give the SFU 500ms to register the unmute signal before blasting UDP packets
            await asyncio.sleep(0.5)
            
        # ⚡ FIX: Pure 20ms Pacing.
        # We explicitly WANT the drift. If we try to mathematically catch up to 0.000s drift,
        # we flood the UDP socket and LiveKit drops the packets (causing VAD chopping).
        # The WebRTC Jitter Buffer natively handles the slight asyncio drift flawlessly.
        start_time = time.perf_counter()
        for chunk_data in AUDIO_CHUNKS:
            frame = rtc.AudioFrame(data=chunk_data, sample_rate=WAV_SAMPLE_RATE, num_channels=1, samples_per_channel=len(chunk_data)//2)
            await audio_source.capture_frame(frame)
            
            await asyncio.sleep(0.02)

        audio_finish_time = time.perf_counter()
        expected_duration = len(AUDIO_CHUNKS) * 0.02
        actual_duration = audio_finish_time - start_time
        print(f"⏱️ [Locust Worker] Transmission complete. Expected: {expected_duration:.2f}s | Actual: {actual_duration:.2f}s | Drift: {actual_duration - expected_duration:.3f}s")

        # ⚡ CLIENT FIX 3: Drain the Network Buffer!
        print(f"⏳ [Locust Worker] Draining network buffer...")
        await asyncio.sleep(0.8) 

        # Now that the final packets have safely crossed the network, Hardware Mute.
        print(f"🔇 [Locust Worker] Simulating Hardware Mute...")
        try:
            track.mute()
        except Exception as e:
            print(f"⚠️ [Locust Worker] Mute failed, falling back to unpublish: {e}")
            await room.local_participant.unpublish_track(track.sid)

        # Phase 1: Capture TTFB
        await asyncio.wait_for(first_audio_event.wait(), timeout=20.0)
        latency_ms = int((time.perf_counter() - audio_finish_time) * 1000)
        write_result(output_file, "success", latency_ms, None)
        print(f"✅ [Locust Worker] TTFB Captured: {latency_ms}ms! Waiting for story to end...")
        
        # Phase 2: Deterministic wait for physical playback to finish
        try:
            await asyncio.wait_for(turn_finished_event.wait(), timeout=120.0)
            print(f"🏁 [Locust Worker] Playback drained completely. Disconnecting gracefully.")
        except asyncio.TimeoutError:
            print(f"⏳ [Locust Worker] Timeout: Pipeline stalled.")
            write_result(output_file, "error", 0, "Pipeline timeout")
        
    except Exception as e:
        print(f"💥 [Locust Worker] CRASH: {e}")
        write_result(output_file, "error", 0, str(e))
    finally:
        if 'redis_task' in locals(): redis_task.cancel()
        if redis_client: await redis_client.close()
        await room.disconnect()

async def listen_for_audio(track: rtc.Track, first_audio: asyncio.Event, gen_complete: asyncio.Event, turn_finished: asyncio.Event):
    audio_stream = rtc.AudioStream(track)
    is_speaking = False
    silence_start = None
    
    async for frame_event in audio_stream:
        samples = np.frombuffer(frame_event.frame.data, dtype=np.int16)
        amp = np.max(np.abs(samples)) if len(samples) > 0 else 0
        
        if not is_speaking:
            if amp > 300:
                is_speaking = True
                if not first_audio.is_set():
                    first_audio.set()
        else:
            if amp < 150:
                if silence_start is None:
                    silence_start = time.perf_counter()
                elif time.perf_counter() - silence_start > 1.5:
                    if gen_complete.is_set():
                        turn_finished.set()
                        break
            else:
                silence_start = None

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fallback.json"
    asyncio.run(main(out_file))