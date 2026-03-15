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
            
            samples = np.frombuffer(data, dtype=np.int16)
            samples = np.clip(samples * 3.5, -32768, 32767).astype(np.int16)
            AUDIO_CHUNKS.append(samples.tobytes())
            
        # 1.0s Trailing Silence (Digital Breath) to prevent VAD chopping
        silence_padding = np.zeros(960 * 50, dtype=np.int16)
        for i in range(50):
            AUDIO_CHUNKS.append(silence_padding[i*960:(i+1)*960].tobytes())
            
    print(f"🎵 [Locust Worker] Loaded {len(AUDIO_CHUNKS)} frames of audio.")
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
    turn_finished_event = asyncio.Event()

    @room.on("track_subscribed")
    def on_track_subscribed(track, pub, participant):
        if "locust" in participant.identity: return
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            print(f"👂 [Locust Worker] Subscribed to Agent Audio Track. Ears open.")
            asyncio.create_task(listen_for_audio(track, first_audio_event, turn_finished_event))

    try:
        await room.connect(LIVEKIT_URL, token)
        print(f"🔌 [Locust Worker] WebRTC Connected.")
        
        audio_source = rtc.AudioSource(48000, 1)
        track = rtc.LocalAudioTrack.create_audio_track("mimic-audio", audio_source)
        await room.local_participant.publish_track(track)
        
        print(f"⏳ [Locust Worker] Waiting 3.0s for Agent VAD to initialize...")
        await asyncio.sleep(3.0)
        print(f"🗣️ [Locust Worker] Injecting audio payload...")

        # ⚡ FIX: Strict static pacing to prevent the audio bursting that caused "kill me"
        for chunk_data in AUDIO_CHUNKS:
            frame = rtc.AudioFrame(data=chunk_data, sample_rate=48000, num_channels=1, samples_per_channel=len(chunk_data)//2)
            await audio_source.capture_frame(frame)
            await asyncio.sleep(0.02) 

        audio_finish_time = time.perf_counter()
        print(f"⏱️ [Locust Worker] Finished speaking. Waiting for TTFB...")

        # Phase 1: Capture TTFB
        await asyncio.wait_for(first_audio_event.wait(), timeout=20.0)
        latency_ms = int((time.perf_counter() - audio_finish_time) * 1000)
        print(f"✅ [Locust Worker] TTFB Captured: {latency_ms}ms!")
        
        write_result(output_file, "success", latency_ms, None)
        
        # Phase 2: Wait for full story completion
        print(f"🎧 [Locust Worker] Listening to the story...")
        try:
            # Wait up to 60 seconds total for the entire multi-paragraph story to finish
            await asyncio.wait_for(turn_finished_event.wait(), timeout=60.0)
            print(f"🏁 [Locust Worker] Story complete. Disconnecting gracefully.")
        except asyncio.TimeoutError:
            print(f"⏳ [Locust Worker] Story exceeded 60s maximum. Cutting off.")
        
    except asyncio.TimeoutError:
        print(f"⏳ [Locust Worker] TIMEOUT: Agent never responded.")
        write_result(output_file, "timeout", 20000, "Agent failed to respond within 20 seconds.")
    except Exception as e:
        print(f"💥 [Locust Worker] CRASH: {e}")
        write_result(output_file, "error", 0, str(e))
    finally:
        await room.disconnect()

async def listen_for_audio(track: rtc.Track, first_audio: asyncio.Event, turn_finished: asyncio.Event):
    audio_stream = rtc.AudioStream(track)
    is_speaking = False
    silence_start = None
    
    async for frame_event in audio_stream:
        samples = np.frombuffer(frame_event.frame.data, dtype=np.int16)
        amp = np.max(np.abs(samples)) if len(samples) > 0 else 0
        
        if not is_speaking:
            if amp > 300:
                print(f"🔊 [Locust Worker] Agent began speaking! (Amplitude: {amp})")
                is_speaking = True
                first_audio.set()
        else:
            if amp < 150:
                if silence_start is None:
                    silence_start = time.perf_counter()
                # ⚡ FIX: Increased silence duration to 8.5s to bridge the gaps between F5-TTS chunks
                elif time.perf_counter() - silence_start > 8.5:
                    turn_finished.set()
                    break
            else:
                if silence_start is not None:
                    print(f"🔊 [Locust Worker] Agent resumed speaking. Resetting silence timer.")
                silence_start = None

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fallback.json"
    asyncio.run(main(out_file))