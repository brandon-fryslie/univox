# src/gateway.py
import os
import sys
import subprocess
import httpx
import logging
import time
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

if not DAILY_API_KEY:
    logger.critical("❌ CRITICAL: DAILY_API_KEY is missing! Remote access will fail.")
    sys.exit(1)

app = FastAPI(title="Univox Gateway")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.post("/start")
async def start_session(request: Request):
    logger.info("📡 Received request to start new session")
    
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
            if bot_token_resp.status_code != 200:
                raise HTTPException(status_code=500, detail=f"Bot Token Error: {bot_token_resp.text}")
            
            # ✅ FIX: Assign strictly inside the success block
            bot_token = bot_token_resp.json()["token"]

            # 3. Create User Token
            user_token_resp = await client.post(
                f"{DAILY_API_URL}/meeting-tokens",
                headers=headers,
                json={"properties": {"room_name": room_name, "is_owner": False}}
            )
            if user_token_resp.status_code != 200:
                raise HTTPException(status_code=500, detail=f"User Token Error: {user_token_resp.text}")
            
            user_token = user_token_resp.json()["token"]

            # ✅ NEW: Log the token so you can copy it for debugging
            logger.info(f"👤 ====================================================== User Token (for debugging): {user_token}")

        except httpx.RequestError as exc:
            logger.error(f"❌ Network Error: {exc}")
            raise HTTPException(status_code=502, detail=f"Network Error: {exc}")

    # 4. Spawn Bot Process
    # Now bot_token is guaranteed to be bound if we reached here
    logger.info(f"🚀 Spawning bot process for room: {room_name}")
    try:
        subprocess.Popen(
            [
                sys.executable, "-m", "src.bot",
                "-u", room_url,
                "-t", bot_token
            ],
            # Redirect logs to DEVNULL to keep console clean, or None to see them
            # stdout=subprocess.DEVNULL, 
            # stderr=subprocess.DEVNULL
            # 👇 CHANGE THIS: Set stdout and stderr to None (inherits your terminal)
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
    uvicorn.run("src.gateway:app", host="0.0.0.0", port=GNI_GATEWAY_PORT, reload=True)

if __name__ == "__main__":
    run()