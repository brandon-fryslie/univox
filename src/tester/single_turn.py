import asyncio
import os
import wave
import sys
import json
import time
import numpy as np
from livekit import rtc, api

LIVEKIT_URL = os.getenv("LIVEKIT_URL", "ws://univox-livekit:7880")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")
ROOM_NAME = "univox-room"
TRIGGER_WAV = "src/tell_me_a_story.wav"

print(f"🚀 [Locust Worker {os.getpid()}] Booting up...")

AUDIO_CHUNKS = []
try:
    with wave.open(TRIGGER_WAV, 'rb') as wf:
        samples_per_chunk = 960 
        while True:
            data = wf.readframes(samples_per_chunk)
            if not data: break
            
            # ⚡ FIX 1: The Volume Boost. 
            # Multiplies amplitude by 3.5 (matching your SoX recommendation) to trigger STT properly.
            samples = np.frombuffer(data, dtype=np.int16)
            samples = np.clip(samples * 3.5, -32768, 32767).astype(np.int16)
            AUDIO_CHUNKS.append(samples.tobytes())
            
    print(f"🎵 [Locust Worker] Successfully loaded and boosted {len(AUDIO_CHUNKS)} frames of audio.")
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
    response_received = asyncio.Event()

    @room.on("track_subscribed")
    def on_track_subscribed(track, pub, participant):
        if "locust" in participant.identity: return
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            print(f"👂 [Locust Worker] Subscribed to Agent Audio Track. Ears open.")
            asyncio.create_task(listen_for_audio(track, response_received))

    try:
        await room.connect(LIVEKIT_URL, token)
        print(f"🔌 [Locust Worker] WebRTC Connected.")
        
        audio_source = rtc.AudioSource(48000, 1)
        track = rtc.LocalAudioTrack.create_audio_track("mimic-audio", audio_source)
        await room.local_participant.publish_track(track)
        
        print(f"⏳ [Locust Worker] Waiting 3.0s for Agent VAD to initialize...")
        await asyncio.sleep(3.0)
        print(f"🗣️ [Locust Worker] Injecting audio payload...")

        # ⚡ FIX 2: Strict Mathematical Cadence.
        # Prevents asyncio.sleep() from drifting, guaranteeing zero micro-gaps in the stream.
        start_time = time.perf_counter()
        for i, chunk_data in enumerate(AUDIO_CHUNKS):
            frame = rtc.AudioFrame(data=chunk_data, sample_rate=48000, num_channels=1, samples_per_channel=len(chunk_data)//2)
            await audio_source.capture_frame(frame)
            
            target_time = start_time + ((i + 1) * 0.02)
            sleep_duration = target_time - time.perf_counter()
            if sleep_duration > 0:
                await asyncio.sleep(sleep_duration)

        audio_finish_time = time.perf_counter()
        print(f"⏱️ [Locust Worker] Finished speaking. Stopwatch started. Waiting for Agent...")

        response_received.clear()
        await asyncio.wait_for(response_received.wait(), timeout=10.0)
        
        latency_ms = int((time.perf_counter() - audio_finish_time) * 1000)
        print(f"✅ [Locust Worker] Agent responded in {latency_ms}ms!")
        
        write_result(output_file, "success", latency_ms, None)
        
    except asyncio.TimeoutError:
        print(f"⏳ [Locust Worker] TIMEOUT: Agent never responded.")
        write_result(output_file, "timeout", 10000, "Agent failed to respond within 10 seconds.")
    except Exception as e:
        print(f"💥 [Locust Worker] CRASH: {e}")
        write_result(output_file, "error", 0, str(e))
    finally:
        await room.disconnect()

async def listen_for_audio(track: rtc.Track, event: asyncio.Event):
    audio_stream = rtc.AudioStream(track)
    async for frame_event in audio_stream:
        samples = np.frombuffer(frame_event.frame.data, dtype=np.int16)
        if len(samples) > 0 and np.max(np.abs(samples)) > 1000:
            print(f"🔊 [Locust Worker] Audio detected from Agent! (Amplitude: {np.max(np.abs(samples))})")
            event.set()
            break

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fallback.json"
    asyncio.run(main(out_file))