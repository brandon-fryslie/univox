# ==========================================
# File: src/tester/playwright_turn.py
# ==========================================
import asyncio
import os
import sys
import json
import time
import redis.asyncio as redis 
from playwright.async_api import async_playwright

# Configuration from Environment
TARGET_URL = os.getenv("TARGET_WEB_URL", "http://univox-web-dev:3000")
# ⚡ FIX: Default to standard container path if ENV is missing
TRIGGER_WAV = os.getenv("TRIGGER_WAV_PATH", "/app/src/count_10.wav") 
REDIS_URL = os.getenv("REDIS_URL", "redis://univox-redis:6379")
REDIS_EVENT_CHANNEL = "univox:events"

async def main(output_file):
    start_time = time.time()
    redis_client = None
    gen_complete_event = asyncio.Event()

    async def listen_to_redis():
        nonlocal redis_client
        try:
            redis_client = redis.from_url(REDIS_URL, decode_responses=True)
            pubsub = redis_client.pubsub()
            await pubsub.subscribe(REDIS_EVENT_CHANNEL)
            async for message in pubsub.listen():
                if message["type"] == "message":
                    payload = json.loads(message["data"])
                    if payload.get("event") == "agent_turn_complete":
                        print(f"📡 [Playwright] Redis: Turn Complete. Terminating browser...")
                        gen_complete_event.set()
                        break
        except Exception as e:
            print(f"⚠️ [Playwright] Redis Error: {e}")

    try:
        redis_task = asyncio.create_task(listen_to_redis())

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True, 
                args=[
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required",
                    "--disable-web-security",
                    "--mute-audio",
                    # ⚡ CRITICAL FIX: Docker Stability Flags
                    "--no-sandbox", 
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage", # Bypasses the 64MB Docker RAM limit
                    "--disable-gpu",           # Prevents GPU process memory leaks
                    "--js-flags=--expose-gc",  # Forces aggressive garbage collection
                    f"--unsafely-treat-insecure-origin-as-secure={TARGET_URL}"
                ]
            )
            context = await browser.new_context(permissions=['microphone'])
            page = await context.new_page()

            # Enhanced Logging for Docker monitoring
            page.on("console", lambda msg: print(f"🖥️ [Browser {msg.type}] {msg.text}"))
            page.on("pageerror", lambda exc: print(f"❌ [Browser Error] {exc}"))

            # ⚡ STEP 1: Force Secure Context and Mock GUM
            await page.add_init_script("""
                // Force secure context flag for non-localhost Docker URLs
                if (window.isSecureContext === false) {
                    Object.defineProperty(window, 'isSecureContext', { get: () => true });
                }

                // Ensure mediaDevices exists even if the browser tries to hide it
                if (!navigator.mediaDevices) {
                    Object.defineProperty(navigator, 'mediaDevices', { value: new EventTarget() });
                }

                window.setupInjectedStream = (stream) => {
                    window.injectedStream = stream;
                    console.log("🚀 [Browser] Hijack target registered.");
                };

                navigator.mediaDevices.getUserMedia = async (constraints) => {
                    if (constraints.audio && window.injectedStream) {
                        console.log("🚀 [Browser] Redirecting LiveKit to Injected Stream");
                        return window.injectedStream;
                    }
                    console.warn("⚠️ [Browser] GUM called before injectedStream was ready.");
                    return new MediaStream();
                };
            """)

            print(f"🌐 [Playwright] Navigating to {TARGET_URL}...")
            await page.goto(TARGET_URL, wait_until="networkidle")
            
            # Read WAV bytes
            if not os.path.exists(TRIGGER_WAV):
                raise FileNotFoundError(f"Missing WAV: {TRIGGER_WAV}")
            with open(TRIGGER_WAV, "rb") as f:
                audio_bytes = list(f.read())

            # ⚡ STEP 2: Fully prepare the stream and audio buffer
            print(f"🎤 [Playwright] Preparing AudioContext...")
            await page.evaluate("""async (audioData) => {
                const audioContext = new (window.AudioContext || window.webkitAudioContext)();
                if (audioContext.state === 'suspended') await audioContext.resume();
                
                const arrayBuffer = new Uint8Array(audioData).buffer;
                const audioBuffer = await audioContext.decodeAudioData(arrayBuffer);
                const destination = audioContext.createMediaStreamDestination();
                
                window.setupInjectedStream(destination.stream);
                
                // ⚡ FIX: Added 1.5s leading silence to prevent VAD fragmentation
                window.playInjectedAudio = async () => {
                    if (audioContext.state === 'suspended') await audioContext.resume();
                    
                    const silenceDuration = 1.5; 
                    const sampleRate = audioBuffer.sampleRate;
                    const silenceFrames = silenceDuration * sampleRate;
                    const newBuffer = audioContext.createBuffer(
                        audioBuffer.numberOfChannels, 
                        audioBuffer.length + silenceFrames, 
                        sampleRate
                    );

                    for (let channel = 0; channel < audioBuffer.numberOfChannels; channel++) {
                        const newData = newBuffer.getChannelData(channel);
                        newData.set(audioBuffer.getChannelData(channel), silenceFrames);
                    }

                    const source = audioContext.createBufferSource();
                    source.buffer = newBuffer;
                    source.connect(destination);
                    source.connect(audioContext.destination);
                    source.start(0);
                    console.log("✅ [Browser] Stabilized playback started (1.5s padding).");
                };
                console.log("✅ [Browser] Audio tools ready for trigger.");
            }""", audio_bytes)

            # ⚡ STEP 3: Established WebRTC Connection
            print(f"🖱️ [Playwright] Clicking Connect...")
            await page.click("#genie-connect-btn") 
            await page.wait_for_selector("#genie-mic-btn", state="visible")
            
            print(f"🎤 [Playwright] Activating Mic...")
            await page.click("#genie-mic-btn")

            # ⚡ STEP 4: Fire the audio data
            # We wait 500ms to ensure the LiveKit track publication is fully active
            await asyncio.sleep(0.5)
            await page.evaluate("window.playInjectedAudio()")

            print("⏳ [Playwright] Waiting for any bot response...")
            try:
                # ⚡ Increased timeout for safety in Docker
                await page.wait_for_selector("[data-testid='message-bot']", state="visible", timeout=60000)
                latency_ms = int((time.time() - start_time) * 1000)
                print(f"✅ [Playwright] Bot responded. E2E Latency: {latency_ms}ms")
            except Exception as e:
                await page.screenshot(path="/app/src/tester/timeout_debug.png")
                print(f"❌ [Playwright] Response timeout: {e}")
                raise
            
            # 5. Deterministic Wait for Redis signal
            try:
                await asyncio.wait_for(gen_complete_event.wait(), timeout=60.0)
            except asyncio.TimeoutError:
                print("⚠️ [Playwright] Timeout waiting for Redis 'agent_turn_complete'")

            with open(output_file, 'w') as f:
                json.dump({"status": "success", "latency": latency_ms, "error": None}, f)
            
            # ⚡ CRITICAL FIX: Explicit teardown to prevent Zombie memory
            await page.close()
            await context.close()
            await browser.close()
            
    except Exception as e:
        print(f"❌ [Playwright] FATAL: {e}")
        with open(output_file, 'w') as f:
            json.dump({"status": "error", "latency": 0, "error": str(e)}, f)
    finally:
        if 'redis_task' in locals(): redis_task.cancel()
        if redis_client: await redis_client.aclose() 

if __name__ == "__main__":
    out_file = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fallback.json"
    asyncio.run(main(out_file))