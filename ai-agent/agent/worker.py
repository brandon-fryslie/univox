import asyncio
import os
import jwt
from loguru import logger
from dotenv import load_dotenv
# Load variables before calling configure()
load_dotenv()
from pipecat.runner.livekit import configure
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask

# Import your agent logic
from agent import run_agent

async def main():
    # 1. 🟢 The "Runner" Logic: "Automatically" gets URL, Token, and Room
    # Ensure LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET are set in .env
    try:
        url, token, room_name = await configure()
        logger.success(f"🎫 Token generated for room: {room_name}")
    except Exception as e:
        logger.error(f"❌ Configuration failed: {e}")
        return

    try:
        # Decode the token (we don't verify signature here, just read claims)
        decoded = jwt.decode(token, options={"verify_signature": False})
        permissions = decoded.get("video", {})
        
        logger.info("🎫 --- ACTIVE TOKEN VERIFICATION ---")
        logger.info(f"👤 Identity: {decoded.get('sub')}")
        logger.info(f"👤 metadata: {decoded.get('metadata')}")
        logger.info(f"🏠 Video Room: {permissions.get('room')}")
        logger.info(f"📤 Can Publish: {permissions.get('canPublish')}")
        logger.info(f"👂 Can Subscribe: {permissions.get('canSubscribe')}")
        logger.info("-------------------------------------")

        if not permissions.get("canPublish"):
            logger.error("🛑 CRITICAL: Token does NOT have publish permissions. Audio will be silent!")

    except Exception as e:
        logger.error(f"❌ Failed to verify token: {e}")
            
    # 2. 🟢 Initialize the PipelineRunner
    # This is the object that manages the execution of your agent
    runner = PipelineRunner()

    # 3. 🟢 Hand off to your agent logic
    # We pass the url/token/room directly into your agent setup
    await run_agent(runner, url, token, room_name)

if __name__ == "__main__":
    asyncio.run(main())