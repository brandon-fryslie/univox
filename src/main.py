# src/main.py
import os
import sys
import signal
import asyncio
import termios
import logging
from dotenv import load_dotenv

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

# Import the new shared factory
from src.pipeline_factory import create_services

load_dotenv(override=True)

# Configure Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
logger = logging.getLogger("univox_local")

def restore_terminal():
    """Helper to restore terminal state on exit."""
    try:
        fd = sys.stdin.fileno()
        attr = termios.tcgetattr(fd)
        termios.tcsetattr(fd, termios.TCSADRAIN, attr)
        logger.info("✅ Terminal Settings Restored.")
    except:
        pass

async def main():
    logger.info("--- Starting Univox (Local Terminal Mode) ---")
    logger.info("--- Press SPACE to Talk. Press Ctrl+C to Quit. ---")
    
    # 1. Setup Transport (Local Specific)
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

    # 2. Create Services (Using Shared Factory)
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
    
    try:
        await runner.run(task)
    except KeyboardInterrupt:
        logger.warning("👋 User Interrupted")
    finally:
        restore_terminal()

def run():
    asyncio.run(main())

if __name__ == "__main__":
    run()
