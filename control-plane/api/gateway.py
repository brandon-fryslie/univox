# src/gateway.py
import os
import sys
import subprocess
import httpx
import logging
import time
import socket
import signal
import asyncio
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

# Load Environment Variables
load_dotenv(override=True)

# Configure Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
logger = logging.getLogger("univox_gateway")

# Configuration
DAILY_API_KEY = os.getenv("DAILY_API_KEY")
DAILY_API_URL = os.getenv("DAILY_API_URL", "https://api.daily.co/v1")
GNI_GATEWAY_PORT = int(os.getenv("GNI_GATEWAY_PORT", "7860"))

# Global reference to the bot process for cleanup
BOT_PROCESS = None

if not DAILY_API_KEY:
    logger.critical("❌ CRITICAL: DAILY_API_KEY is missing!")
    sys.exit(1)

app = FastAPI(title="Univox Gateway")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- CLEAN EXIT HANDLING ---
def cleanup_handler(signum, frame):
    """Catches Ctrl+C and kills the bot subprocess."""
    global BOT_PROCESS
    logger.info("\n🛑 Received Shutdown Signal (Ctrl+C). Cleaning up...")
    
    if BOT_PROCESS:
        if BOT_PROCESS.poll() is None: # If still running
            logger.info(f"🔪 Killing Bot Process (PID: {BOT_PROCESS.pid})...")
            BOT_PROCESS.terminate()
            try:
                BOT_PROCESS.wait(timeout=2)
            except subprocess.TimeoutExpired:
                BOT_PROCESS.kill()
            logger.info("✅ Bot Process terminated.")
    
    logger.info("👋 Gateway exiting.")
    sys.exit(0)

# Register the signal listener
signal.signal(signal.SIGINT, cleanup_handler)
signal.signal(signal.SIGTERM, cleanup_handler)


def send_udp_ping():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        msg = b"PING from Gateway /start"
        sock.sendto(msg, ("127.0.0.1", 10010)) 
        logger.info("📡 Sent UDP Ping to 127.0.0.1:10010")
    except Exception as e:
        logger.error(f"❌ Failed to send UDP Ping: {e}")

@app.post("/start")
async def start_session(request: Request):
    # ✅ FIX: Tell Python we are using the global variable
    global BOT_PROCESS
    
    logger.info("📡 Received request to start new session")
    send_udp_ping()

    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        headers = {"Authorization": f"Bearer {DAILY_API_KEY}"}

        # 1. Create Room
        expiration_time = int(time.time()) + 3600
        try:
            room_resp = await client.post(
                f"{DAILY_API_URL}/rooms",
                headers=headers,
                json={"properties": {"exp": expiration_time}}
            )
            if room_resp.status_code != 200:
                raise HTTPException(status_code=500, detail=f"Daily API Error: {room_resp.text}")
            
            room_data = room_resp.json()
            room_url = room_data["url"]
            room_name = room_data["name"]
            logger.info(f"✅ Created Room: {room_name}")

            # 2. Create Bot Token
            bot_token_resp = await client.post(
                f"{DAILY_API_URL}/meeting-tokens",
                headers=headers,
                json={"properties": {"room_name": room_name, "is_owner": True}}
            )
            bot_token = bot_token_resp.json()["token"]

            # 3. Create User Token
            user_token_resp = await client.post(
                f"{DAILY_API_URL}/meeting-tokens",
                headers=headers,
                json={"properties": {"room_name": room_name, "is_owner": False}}
            )
            user_token = user_token_resp.json()["token"]

        except httpx.RequestError as exc:
            logger.error(f"❌ Network Error: {exc}")
            raise HTTPException(status_code=502, detail=f"Network Error: {exc}")

    # 4. Spawn Bot Process
    # Kill previous bot if it exists (Single session mode)
    if BOT_PROCESS and BOT_PROCESS.poll() is None:
        logger.info("⚠️  Killing previous bot session...")
        BOT_PROCESS.terminate()
        BOT_PROCESS.wait()

    env = os.environ.copy()
    env["HEADLESS_BOT"] = "true"

    logger.info(f"🚀 Spawning bot process for room: {room_name}")
    try:
        BOT_PROCESS = subprocess.Popen(
            [
                # ⚡ FIX: Updated to point to the correct runner location
                sys.executable, "-m", "src.agent.worker",
                "-u", room_url,
                "-t", bot_token
            ],
            env=env,
            stdout=None, 
            stderr=None
        )
    except Exception as e:
        logger.error(f"❌ Failed to spawn bot process: {e}")
        raise HTTPException(status_code=500, detail="Failed to spawn bot process")

    return JSONResponse({
        "room_url": room_url,
        "token": user_token
    })

def run():
    import uvicorn
    uvicorn.run("api.gateway:app", host="0.0.0.0", port=GNI_GATEWAY_PORT, reload=True, log_config=None)

if __name__ == "__main__":
    run()