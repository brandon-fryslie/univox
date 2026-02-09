import asyncio
import os
import sys
from loguru import logger
from livekit.agents import AutoSubscribe, JobContext, WorkerOptions, cli

# Import the main agent module using relative import
from . import main as agent_main

async def entrypoint(ctx: JobContext):
    """
    This function is called by LiveKit when a participant joins a room.
    ctx contains room info, participant info, etc.
    """
    logger.info(f"Agent worker started for room: {ctx.room.name}")
    
    # Connect to the LiveKit room
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    logger.info(f"Agent connected to room: {ctx.room.name}")
    
    # Run the Pipecat agent
    try:
        await agent_main.main()
    except Exception as e:
        logger.error(f"Error running agent: {e}", exc_info=True)
        raise

if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            # Optional: specify which rooms to handle
            # room_prefix="univox-",
        )
    )