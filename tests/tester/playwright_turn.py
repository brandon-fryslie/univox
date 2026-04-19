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
# ⚡ FIX: Environment-agnostic path. Works in container via volume mount 
# and on host via standard directory structure.
TRIGGER_WAV = os.getenv("TRIGGER_WAV_PATH", "src/count_10.wav")
REDIS_URL = os.getenv("REDIS_URL", "redis://univox-redis:6379")
REDIS_EVENT_CHANNEL = "univox:events"

# ⚡ FIX: Dynamically support Headless (Docker) and Headed (Local) modes
HEADLESS_MODE = os.getenv("PLAYWRIGHT_HEADLESS", "true").lower() == "true"

async def main(output_file):
    start_time = time.time()
    redis_client = None
    gen_complete_event = asyncio.Event()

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
            browser = await p.firefox.launch(
                headless=HEADLESS_MODE, 
                firefox_user_prefs={
                    "media.navigator.permission.disabled": True,
                    "media.navigator.streams.fake": True,
                    "media.autoplay.default": 0,
                    "media.volume_scale": "0.0" 
                }
            )
            context = await browser.new_context() 
            page = await context.new_page()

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

            # ⚡ FIX: Complete Firefox Hardware Spoofing (Adding enumerateDevices)
            await page.add_init_script("""
                // 1. Force Secure Context
                if (window.isSecureContext === false) {
                    Object.defineProperty(window, 'isSecureContext', { get: () => true });
                }
                
                // 2. Bruteforce Permissions API Mocking
                const mockPermissions = {
                    query: async (desc) => {
                        console.log("🛡️ [Permissions] Intercepted query for:", desc?.name);
                        return { state: 'granted', onchange: null };
                    }
                };
                Object.defineProperty(navigator, 'permissions', { value: mockPermissions, configurable: true });

                // 3. Polyfill navigator.mediaDevices if missing
                if (!navigator.mediaDevices) {
                    Object.defineProperty(navigator, 'mediaDevices', { value: new EventTarget(), configurable: true });
                }

                // 4. Mock enumerateDevices (CRITICAL for LiveKit SDK)
                const mockDevices = [{
                    deviceId: "default",
                    kind: "audioinput",
                    label: "Injected Firefox Mic",
                    groupId: "default"
                }];
                navigator.mediaDevices.enumerateDevices = async () => {
                    console.log("🛡️ [Hardware] Spoofed enumerateDevices() for LiveKit.");
                    return mockDevices;
                };

                // 5. Prepare the ARMORED and MOCKED injected stream
                window.setupInjectedStream = (stream) => { 
                    stream.getTracks().forEach(track => {
                        console.log("🛠️ [Track Armoring] Initializing synthetic track:", track.kind);
                        
                        track.applyConstraints = async () => {
                            console.log("🛡️ [Track] Blocked applyConstraints");
                        };
                        
                        track.stop = () => { 
                            console.log("🛡️ [Track] Blocked track.stop()."); 
                        };
                        
                        track.getSettings = () => {
                            return { 
                                deviceId: 'default', 
                                groupId: 'default', 
                                sampleRate: 48000, 
                                channelCount: 1, 
                                echoCancellation: false, 
                                autoGainControl: false, 
                                noiseSuppression: false 
                            };
                        };
                        
                        track.getCapabilities = () => { return {}; };
                    });
                    window.injectedStream = stream; 
                };
                
                // 6. Safely Intercept getUserMedia
                const origGUM = navigator.mediaDevices.getUserMedia;
                navigator.mediaDevices.getUserMedia = async (constraints) => {
                    console.log("🚀 [GUM Intercept] Triggered by LiveKit!");
                    if (constraints?.audio && window.injectedStream) {
                        console.log("🚀 [GUM Intercept] Returning ARMORED stream.");
                        return window.injectedStream;
                    }
                    if (origGUM) return origGUM.call(navigator.mediaDevices, constraints);
                    throw new Error("No fake hardware available.");
                };
            """)

            print(f"🌐 [Playwright] Navigating to {TARGET_URL}...")
            await page.goto(TARGET_URL, wait_until="networkidle")
            
            import base64
            if not os.path.exists(TRIGGER_WAV):
                raise FileNotFoundError(f"Missing WAV: {TRIGGER_WAV}")
            
            with open(TRIGGER_WAV, "rb") as f:
                # ⚡ FIX: Define audio_b64 here so it is available for the next step
                audio_b64 = base64.b64encode(f.read()).decode('utf-8')

            print(f"🎤 [Playwright] Preparing AudioContext (Base64)...")

            # ⚡ FIX: Synchronous AudioContext execution to bypass Firefox Autoplay hangs
            print(f"🎤 [Playwright] Preparing AudioContext (Base64 + Hardware Dummy)...")
            await page.evaluate("""async (b64Data) => {
                window.audioDataReady = false;
                const byteString = atob(b64Data);
                const ab = new ArrayBuffer(byteString.length);
                const ia = new Uint8Array(ab);
                for (let i = 0; i < byteString.length; i++) { ia[i] = byteString.charCodeAt(i); }
                
                const audioContext = new (window.AudioContext || window.webkitAudioContext)();
                const audioBuffer = await audioContext.decodeAudioData(ab);
                const msDestination = audioContext.createMediaStreamDestination();
                
                const silentGain = audioContext.createGain();
                silentGain.gain.value = 0.001; // ⚡ Slightly non-zero to keep engine pressure
                silentGain.connect(audioContext.destination);
                
                window.setupInjectedStream(msDestination.stream);
                window.audioDataReady = true;

                document.addEventListener('click', () => {
                    if (audioContext.state === 'suspended') {
                        audioContext.resume().then(() => console.log("🔊 [Browser] AudioContext State: " + audioContext.state));
                    }
                });
                
                window.playInjectedAudio = () => {
                    console.log("🎤 [Browser] Current AudioContext State: " + audioContext.state);
                    const source = audioContext.createBufferSource();
                    source.buffer = audioBuffer;
                    source.connect(msDestination);
                    source.connect(silentGain);
                    source.start(0);
                    console.log("✅ [Browser] Audio playback physically started.");
                };
            }""", audio_b64)

            print(f"🖱️ [Playwright] Clicking Connect...")
            await page.click("#genie-connect-btn") 
            await page.wait_for_selector("#genie-mic-btn", state="visible")
            
            # ⚡ FIX: Give the LiveKit SDK time to establish the WebSocket and Participant SID
            # before attempting to publish the injected hardware track.
            print("⏳ [Playwright] Waiting 3.0s for LiveKit Room connection...")
            await asyncio.sleep(3.0)
            
            print(f"🎤 [Playwright] Activating Mic...")
            # ⚡ FIX: Force a "User Gesture" that Firefox Headless recognizes
            await page.mouse.move(100, 100)
            await page.mouse.down()
            await page.mouse.up()
            await page.click("#genie-mic-btn")

            # ⚡ FIX: Ensure browser-side decoding is 100% finished
            await page.wait_for_function("window.audioDataReady === true")

            print("⏳ [Playwright] Waiting 1.5s for WebRTC track stabilization...")
            await asyncio.sleep(1.5)
            
            gen_complete_event.clear()
            
            print("🚀 [Playwright] Triggering audio injection...")
            await page.evaluate("window.playInjectedAudio()")

            print("⏳ [Playwright] Waiting for any bot response (polling UI every 5s)...")
            bot_responded = False
            for i in range(12): # 12 intervals of 5s = 60s total
                try:
                    await page.wait_for_selector("[data-testid='message-bot']", state="visible", timeout=5000)
                    bot_responded = True
                    break
                except Exception:
                    # ⚡ FIX: Extract and print the live chat history from the React UI
                    chat_history = await page.evaluate("""() => {
                        const msgs = document.querySelectorAll('[data-testid^="message-"]');
                        return Array.from(msgs).map(m => m.innerText).join(' | ');
                    }""")
                    print(f"⏱️ [Playwright] {5 * (i + 1)}s elapsed. UI Chat State: [{chat_history}]")
            
            if not bot_responded:
                current_dir = os.path.dirname(os.path.abspath(__file__))
                screenshot_path = os.path.join(current_dir, "timeout_debug.png")
                await page.screenshot(path=screenshot_path)
                raise TimeoutError("FATAL: Bot never responded within 60 seconds.")
                
            latency_ms = int((time.time() - start_time) * 1000)
            print(f"✅ [Playwright] Bot responded. E2E Latency: {latency_ms}ms")
            
            try:
                print("🏁 [Playwright] Waiting for Redis 'agent_turn_complete'...")
                await asyncio.wait_for(gen_complete_event.wait(), timeout=60.0)
                
                print("⏳ [Playwright] Backend complete. Waiting for browser audio buffer to drain...")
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