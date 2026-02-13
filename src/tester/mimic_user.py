import asyncio
import os
import wave
import numpy as np
from livekit import rtc
from livekit.api import AccessToken, VideoGrants
from loguru import logger

# --- CONFIGURATION ---
LIVEKIT_URL = os.getenv("LIVEKIT_URL", "ws://univox-livekit:7880")
LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "devkey")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "secret")
ROOM_NAME = "univox-room"
PARTICIPANT_IDENTITY = "docker-mimic-user"

# Paths inside the container
TRIGGER_WAV = "src/trigger.wav"
recording_tasks = []

async def record_agent_response(track: rtc.Track, participant_identity: str):
    if participant_identity == PARTICIPANT_IDENTITY:
        return

    output_filename = f"src/{participant_identity.replace(' ', '_')}_output.wav"
    audio_stream = rtc.AudioStream(track)
    
    wf = wave.open(output_filename, 'wb')
    wf.setnchannels(1)
    wf.setsampwidth(2)
    wf.setframerate(48000)
    
    logger.info(f"🧐 [DEBUG] Monitoring {participant_identity} for real audio data...")

    try:
        async for event in audio_stream:
            data = event.frame.data
            # Convert bytes to NumPy array to check the signal
            samples = np.frombuffer(data, dtype=np.int16)
            
            # Use max amplitude to see if the buffer contains actual sound
            peak = np.max(np.abs(samples)) if len(samples) > 0 else 0
            
            if peak > 100:  # Threshold for "audible" signal
                logger.debug(f"🔊 [AUDIO] {participant_identity} | Peak: {peak} | Chunks: {len(data)} bytes")
            elif peak == 0:
                # This confirms the Agent is sending 'digital zero'
                logger.warning(f"🔇 [EMPTY] {participant_identity} sent a block of pure zeros.")
            
            wf.writeframes(data)
    except asyncio.CancelledError:
        pass
    finally:
        wf.close()
        logger.success(f"✅ Finalized {output_filename}")

async def send_wav_file(audio_source: rtc.AudioSource, file_path: str):
    """Streams a WAV file into the LiveKit room in real-time."""
    if not os.path.exists(file_path):
        logger.error(f"❌ Trigger file not found: {file_path}")
        return

    logger.info(f"🎤 [MIMIC] Streaming trigger: {file_path}")
    
    with wave.open(file_path, 'rb') as wf:
        if wf.getframerate() != 48000 or wf.getnchannels() != 1:
            logger.warning("⚠️ WAV is not 48000Hz Mono! STT accuracy may drop.")

        # 480 samples = 10ms at 48kHz
        samples_per_chunk = 480
        
        while True:
            data = wf.readframes(samples_per_chunk)
            if not data:
                break
            
            frame = rtc.AudioFrame(
                data=data,
                sample_rate=48000,
                num_channels=1,
                samples_per_channel=len(data) // 2
            )
            
            await audio_source.capture_frame(frame)
            await asyncio.sleep(0.01) # Maintain real-time pace

    logger.success("✅ [MIMIC] Trigger sent.")

async def create_token():
    """Generates a JWT for the mimic user."""
    grant = VideoGrants(
        room_join=True, 
        room=ROOM_NAME,
        can_publish=True,
        can_subscribe=True
    )
    
    token = AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET) \
        .with_grants(grant) \
        .with_identity(PARTICIPANT_IDENTITY)
    
    return token.to_jwt()

async def main():
    token = await create_token()
    room = rtc.Room()

    @room.on("track_subscribed")
    def on_track_subscribed(track, pub, participant):
        # ✅ FIX: Explicitly ignore YOURSELF to avoid recording echoes/noise
        if participant.identity == PARTICIPANT_IDENTITY:
            return
            
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            logger.success(f"🔥 [MIMIC] Subscribed to {participant.identity}")
            asyncio.create_task(record_agent_response(track, participant.identity))

    await room.connect(LIVEKIT_URL, token)

    # ✅ FIX: We do NOT use rtc.LocalAudioTrack.create_audio_track() 
    # without a specific source. We create the source first.
    audio_source = rtc.AudioSource(48000, 1)
    
    # Force LiveKit to use ONLY this source
    track = rtc.LocalAudioTrack.create_audio_track("mimic-audio", audio_source)
    
    await room.local_participant.publish_track(track)

    # 1. Send the trigger
    await send_wav_file(audio_source, TRIGGER_WAV)

    # 2. Wait 45 seconds (Longer to allow for TTS latency)
    logger.info("⌛ Waiting for Agent response (Mic bypass active)...")
    await asyncio.sleep(45)

    await room.disconnect()
    logger.success("🏁 All done. Check src/ for output files.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass