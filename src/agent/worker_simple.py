import asyncio
import os
from loguru import logger
from pipecat.runner.livekit import configure
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask

# Import your agent logic
from agent_simple import run_agent

async def main():
    # 1. 🟢 The "Runner" Logic: "Automatically" gets URL, Token, and Room
    # Ensure LIVEKIT_URL, LIVEKIT_API_KEY, and LIVEKIT_API_SECRET are set in .env
    try:
        url, token, room_name = await configure()
    except Exception as e:
        logger.error(f"❌ Configuration failed: {e}")
        return

    # 2. 🟢 Initialize the PipelineRunner
    # This is the object that manages the execution of your agent
    runner = PipelineRunner()

    # 3. 🟢 Hand off to your agent logic
    # We pass the url/token/room directly into your agent setup
    await run_agent(runner, url, token, room_name)

if __name__ == "__main__":
    asyncio.run(main())