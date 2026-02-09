# worker.py
import asyncio
import os
from loguru import logger
from livekit.agents import WorkerOptions, cli, JobContext
from livekit import api

# ✅ Import your agent's main function
from agent import run_agent

async def entrypoint(ctx: JobContext):
    """
    Called by LiveKit when a participant joins a room.
    
    ctx provides:
    - ctx.room: LiveKit room object
    - ctx.job: Job information
    """
    
    logger.info(f"🚀 Agent dispatched to room: {ctx.room.name}")
    
    # ✅ Generate a token for the Pipecat agent
    # The agent needs its own token to connect as a participant
    token = api.AccessToken(
        os.getenv("LIVEKIT_API_KEY"),
        os.getenv("LIVEKIT_API_SECRET")
    )
    token.with_identity("pipecat-agent") \
         .with_name("Univox Voice Agent") \
         .with_grants(api.VideoGrants(
             room_join=True,
             room=ctx.room.name,
             agent=True
         ))
    
    agent_token = token.to_jwt()
    
    # ✅ Pass connection info to agent
    livekit_url = os.getenv("LIVEKIT_URL")
    if not livekit_url:
        raise ValueError("LIVEKIT_URL environment variable is not set")
    
    await run_agent(
        url=livekit_url,
        token=agent_token,
        room_name=ctx.room.name
    )
    
    logger.info(f"✅ Agent finished for room: {ctx.room.name}")

if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name="pipecat-agent"
        )
    )