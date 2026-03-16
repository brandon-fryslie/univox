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

REDIS_URL = os.getenv("REDIS_URL", "redis://univox-redis:6379")
REDIS_EVENT_CHANNEL = "univox:events"

print(f"🚀 [Locust Worker {os.getpid()}] Booting up...")

AUDIO_CHUNKS = []
try:
    with wave.open(TRIGGER_WAV, 'rb') as wf:
        samples_per_chunk = 960 
        while True:
            data = wf.readframes(samples_per_chunk)
            if not data: break
            
            samples = np.frombuffer(data, dtype=np.int16)
            samples = np.clip(samples * 3.5, -32768, 32767).astype(np.int16)
            AUDIO_CHUNKS.append(samples.tobytes())
            
        silence_padding = np.zeros(960 * 50, dtype=np.int16)
        for i in range(50):
            AUDIO_CHUNKS.append(silence_padding[i*960:(i+1)*960].tobytes())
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
        
        audio_source = rtc.AudioSource(48000, 1)
        track = rtc.LocalAudioTrack.create_audio_track("mimic-audio", audio_source)
        # ⚡ CLIENT FIX 1: Capture the publication object
        publication = await room.local_participant.publish_track(track)
        
        await asyncio.sleep(3.0)
        
        # ⚡ CLIENT FIX 2: Ensure the mic is UNMUTED right before speaking
        if track.muted:
            print("🔊 [Locust Worker] Ensuring mic is UNMUTED before speaking...")
            track.unmute()
            
        # ⚡ FIX: Restored Mathematical Pacing to prevent VAD from chopping audio
        start_time = time.perf_counter()
        for i, chunk_data in enumerate(AUDIO_CHUNKS):
            frame = rtc.AudioFrame(data=chunk_data, sample_rate=48000, num_channels=1, samples_per_channel=len(chunk_data)//2)
            await audio_source.capture_frame(frame)
            
            target_time = start_time + ((i + 1) * 0.02)
            sleep_duration = target_time - time.perf_counter()
            if sleep_duration > 0.001:
                await asyncio.sleep(sleep_duration)
            else:
                await asyncio.sleep(0)

        audio_finish_time = time.perf_counter()

        # ⚡ CLIENT FIX 3: Drain the Network Buffer!
        # capture_frame() only pushes to a local C++ queue. We MUST wait a 
        # moment for the LiveKit SDK to encode and transmit the final words over UDP.
        # If we mute instantly, we destroy the socket while the final words 
        # are still in the local queue, causing the text to get truncated!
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
                    # ⚡ FIX: Only hang up if BOTH generation is done AND we hit 1.5s of playback silence
                    if gen_complete.is_set():
                        turn_finished.set()
                        break
            else:
                silence_start = None

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fallback.json"
    asyncio.run(main(out_file))