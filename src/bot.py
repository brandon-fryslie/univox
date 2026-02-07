# src/bot.py
import os
import asyncio
import argparse
import logging
from dotenv import load_dotenv

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner

# ✅ FIX: Import from .transport submodule
from pipecat.transports.daily.transport import DailyParams, DailyTransport

from src.pipeline_factory import create_services

load_dotenv(override=True)

logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
logger = logging.getLogger("univox_bot")

async def run_bot(room_url: str, token: str):
    logger.info(f"🤖 Univox Bot joining room: {room_url}")

    # 1. Setup Transport
    transport = DailyTransport(
        room_url,
        token,
        "Univox AI",
        DailyParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            camera_out_enabled=False,
            transcription_enabled=False,
            vad_enabled=True,
            vad_audio_passthrough=True
        )
    )

    # 2. Create Services
    speaking_state = {}
    stt, tts, llm, user_agg, asst_agg = create_services(speaking_state)

    # 3. Build Pipeline
    pipeline = Pipeline([
        transport.input(),
        stt,
        user_agg,
        llm,
        tts,
        transport.output(),
        asst_agg,
    ])

    task = PipelineTask(pipeline)
    runner = PipelineRunner()

    logger.info("🚀 Bot Pipeline Started")
    await runner.run(task)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Univox Daily Bot")
    parser.add_argument("-u", "--url", type=str, required=True, help="Daily Room URL")
    parser.add_argument("-t", "--token", type=str, required=True, help="Daily Room Token")
    args = parser.parse_args()

    asyncio.run(run_bot(args.url, args.token))