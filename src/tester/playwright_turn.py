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

TARGET_URL = os.getenv("TARGET_WEB_URL", "http://univox-web-dev:3000")
TRIGGER_WAV = os.getenv("TRIGGER_WAV_PATH", "/app/src/count_10.wav") 
REDIS_URL = os.getenv("REDIS_URL", "redis://univox-redis:6379")
REDIS_EVENT_CHANNEL = "univox:events"

async def main(output_file):
    start_time = time.time()
    redis_client = None
    gen_complete_event = asyncio.Event()

    # ⚡ FIX: State tracker for the physical browser audio buffer
    bot_speaking_state = {
        "is_speaking": False, 
        "last_stop": time.time(), 
        "has_spoken": False
    }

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
                        print(f"📡 [Playwright] Redis: Backend processing complete.")
                        gen_complete_event.set()
                        break
        except Exception as e:
            print(f"⚠️ [Playwright] Redis Error: {e}")

    try:
        redis_task = asyncio.create_task(listen_to_redis())

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True, # Set to True for pure Docker background testing
                args=[
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required",
                    "--disable-web-security",
                    "--mute-audio",
                    "--no-sandbox", 
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--js-flags=--expose-gc",
                    f"--unsafely-treat-insecure-origin-as-secure={TARGET_URL}"
                ]
            )
            context = await browser.new_context(permissions=['microphone'])
            page = await context.new_page()

            # ⚡ FIX: Hook into the RTVI console logs to track physical playback
            def handle_console_msg(msg):
                text = msg.text
                print(f"🖥️ [Browser {msg.type}] {text}")
                if "bot-started-speaking" in text:
                    bot_speaking_state["is_speaking"] = True
                    bot_speaking_state["has_spoken"] = True
                elif "bot-stopped-speaking" in text:
                    bot_speaking_state["is_speaking"] = False
                    bot_speaking_state["last_stop"] = time.time()

            page.on("console", handle_console_msg)
            page.on("pageerror", lambda exc: print(f"❌ [Browser Error] {exc}"))

            await page.add_init_script("""
                if (window.isSecureContext === false) {
                    Object.defineProperty(window, 'isSecureContext', { get: () => true });
                }
                if (!navigator.mediaDevices) {
                    Object.defineProperty(navigator, 'mediaDevices', { value: new EventTarget() });
                }
                window.setupInjectedStream = (stream) => { window.injectedStream = stream; };
                navigator.mediaDevices.getUserMedia = async (constraints) => {
                    if (constraints.audio && window.injectedStream) return window.injectedStream;
                    return new MediaStream();
                };
            """)

            print(f"🌐 [Playwright] Navigating to {TARGET_URL}...")
            await page.goto(TARGET_URL, wait_until="networkidle")
            
            if not os.path.exists(TRIGGER_WAV):
                raise FileNotFoundError(f"Missing WAV: {TRIGGER_WAV}")
            with open(TRIGGER_WAV, "rb") as f:
                audio_bytes = list(f.read())

            print(f"🎤 [Playwright] Preparing AudioContext...")
            await page.evaluate("""async (audioData) => {
                const audioContext = new (window.AudioContext || window.webkitAudioContext)();
                if (audioContext.state === 'suspended') await audioContext.resume();
                const arrayBuffer = new Uint8Array(audioData).buffer;
                const audioBuffer = await audioContext.decodeAudioData(arrayBuffer);
                const destination = audioContext.createMediaStreamDestination();
                
                window.setupInjectedStream(destination.stream);
                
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
                };
            }""", audio_bytes)

            print(f"🖱️ [Playwright] Clicking Connect...")
            await page.click("#genie-connect-btn") 
            await page.wait_for_selector("#genie-mic-btn", state="visible")
            
            print(f"🎤 [Playwright] Activating Mic...")
            await page.click("#genie-mic-btn")

            await asyncio.sleep(0.5)
            await page.evaluate("window.playInjectedAudio()")

            print("⏳ [Playwright] Waiting for any bot response...")
            try:
                await page.wait_for_selector("[data-testid='message-bot']", state="visible", timeout=60000)
                latency_ms = int((time.time() - start_time) * 1000)
                print(f"✅ [Playwright] Bot responded. E2E Latency: {latency_ms}ms")
            except Exception as e:
                await page.screenshot(path="/app/src/tester/timeout_debug.png")
                raise
            
            # ⚡ FIX: The Dual-Lock Teardown
            try:
                print("🏁 [Playwright] Waiting for Redis 'agent_turn_complete'...")
                await asyncio.wait_for(gen_complete_event.wait(), timeout=60.0)
                
                print("⏳ [Playwright] Backend complete. Waiting for browser audio buffer to drain...")
                # Wait until the bot stops speaking and stays silent for 2 seconds (handles pauses)
                timeout_counter = 0
                while timeout_counter < 40: # Max 20s drain time
                    if bot_speaking_state["has_spoken"] and not bot_speaking_state["is_speaking"]:
                        if (time.time() - bot_speaking_state["last_stop"]) > 2.0:
                            print("✅ [Playwright] Audio playback physically completed on client.")
                            break
                    await asyncio.sleep(0.5)
                    timeout_counter += 1

            except asyncio.TimeoutError:
                print("⚠️ [Playwright] Timeout waiting for Turn to complete")

            with open(output_file, 'w') as f:
                json.dump({"status": "success", "latency": latency_ms, "error": None}, f)
            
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