# src/main.py
"""
Univox Local Terminal Mode
==========================

Run the voice agent in local terminal mode with:
    - Local audio input/output via sounddevice
    - Push-to-talk (SPACE to talk)
    - Keyword barge-in support (say "stop" to interrupt TTS)

Usage:
    python -m src.main
"""

import os
import sys
import signal
import asyncio
import termios
from loguru import logger
from dotenv import load_dotenv

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

# Import the shared factory
from src.pipeline_factory import create_services

load_dotenv(override=True)


def restore_terminal():
    """Helper to restore terminal state on exit."""
    try:
        fd = sys.stdin.fileno()
        attr = termios.tcgetattr(fd)
        termios.tcsetattr(fd, termios.TCSADRAIN, attr)
        logger.info("✅ Terminal Settings Restored.")
    except Exception:
        pass


async def main():
    """Main entry point for local terminal mode."""
    logger.info("=" * 60)
    logger.info("--- Starting Univox (Local Terminal Mode) ---")
    logger.info("--- Press SPACE to Talk. Press Ctrl+C to Quit. ---")
    logger.info("--- Say 'STOP' to interrupt TTS (Keyword Barge-In) ---")
    logger.info("=" * 60)
    
    # -------------------------------------------------------------------------
    # 1. Setup Transport (Local Audio)
    # -------------------------------------------------------------------------
    in_rate = int(os.getenv("AUDIO_INPUT_SAMPLE_RATE", "16000"))
    out_rate = int(os.getenv("AUDIO_OUTPUT_SAMPLE_RATE", "24000"))
    
    transport = LocalAudioTransport(
        params=LocalAudioTransportParams(
            audio_out_enabled=True,
            audio_out_sample_rate=out_rate,
            audio_in_enabled=True, 
            audio_in_sample_rate=in_rate, 
            audio_in_channels=1,
        )
    )

    # -------------------------------------------------------------------------
    # 2. Create Services (Using Shared Factory)
    # -------------------------------------------------------------------------
    speaking_state = {} 
    
    # create_services now returns 6 values including keyword_interrupter
    stt, tts, llm, user_agg, asst_agg, keyword_interrupter = create_services(speaking_state)

    # -------------------------------------------------------------------------
    # 3. Build Pipeline
    # -------------------------------------------------------------------------
    # Pipeline order:
    #   Transport Input → KeywordInterrupter → STT → User Aggregator → LLM → TTS → Transport Output
    # The KeywordInterrupter is placed BEFORE STT to enable low-latency barge-in
    
    pipeline_processors = [
        transport.input(),
    ]
    
    # Add KeywordInterrupter if enabled (before STT for low-latency barge-in)
    if keyword_interrupter:
        logger.info("🎯 [Pipeline] KeywordInterrupter enabled - barge-in active")
        pipeline_processors.append(keyword_interrupter)
    else:
        logger.info("🔇 [Pipeline] KeywordInterrupter disabled")
    
    # Add remaining processors
    pipeline_processors.extend([
        stt,
        user_agg,
        llm,
        tts,
        transport.output(),
        asst_agg,
    ])
    
    pipeline = Pipeline(pipeline_processors)

    task = PipelineTask(pipeline)
    runner = PipelineRunner()
    
    # -------------------------------------------------------------------------
    # 4. Run Pipeline
    # -------------------------------------------------------------------------
    try:
        await runner.run(task)
    except KeyboardInterrupt:
        logger.warning("👋 User Interrupted")
    finally:
        restore_terminal()


def run():
    """Entry point for the main script."""
    asyncio.run(main())


if __name__ == "__main__":
    run()
