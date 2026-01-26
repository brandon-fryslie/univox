import os
import sys
import signal
import asyncio
import termios
import tty
from dotenv import load_dotenv

os.environ["CUDA_VISIBLE_DEVICES"] = ""
load_dotenv(override=True)

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

from pipecat.services.openai.llm import OpenAILLMService, OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator, LLMUserResponseAggregator

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

# --- GLOBAL TERMINAL PROTECTION ---
# Save the original terminal settings immediately.
try:
    ORIGINAL_TERM_SETTINGS = termios.tcgetattr(sys.stdin.fileno())
except:
    ORIGINAL_TERM_SETTINGS = None

def force_exit_handler(sig, frame):
    """
    Called when Ctrl+C is pressed. 
    1. Restores terminal (fixes Up Arrow/History).
    2. Kills process immediately (fixes hanging).
    """
    print("\n\n🛑 Force Exit Detected.")
    
    # 1. Restore Terminal
    if ORIGINAL_TERM_SETTINGS:
        try:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, ORIGINAL_TERM_SETTINGS)
            print("✅ Terminal Settings Restored.")
        except Exception as e:
            print(f"⚠️ Terminal Restore Failed: {e}")

    # 2. Hard Kill
    print("👋 Goodbye.")
    os._exit(0)

# Register the handler immediately
signal.signal(signal.SIGINT, force_exit_handler)

async def main():
    print(f"--- Starting Univox (System Playback Mode) ---")
    print(f"--- Press SPACE to Talk. Press Ctrl+C to Quit. ---")
    
    # 1. Transport (INPUT ONLY)
    transport = LocalAudioTransport(
        params=LocalAudioTransportParams(
            audio_out_enabled=False, 
            audio_in_enabled=True, 
            device_in=13, 
            audio_in_sample_rate=16000, 
            audio_in_channels=1,
        )
    )

    # 2. Services
    stt = SenseVoiceSTTService(model_id="FunAudioLLM/SenseVoiceSmall", device="cpu")
    tts = CosyVoiceTTSService(model_id="FunAudioLLM/CosyVoice-300M-SFT", device="cpu")

    # 3. LLM
    llm = OpenAILLMService(
        api_key="mock-key",
        base_url="http://127.0.0.1:8888/v1", 
        model="qwen", 
    )

    context = OpenAILLMContext(
        messages=[
            {"role": "system", "content": "You are Univox. Answer in one short sentence."}
        ]
    )
    context_aggregator = LLMUserContextAggregator(context)
    response_aggregator = LLMUserResponseAggregator()

    # 4. Pipeline
    pipeline = Pipeline([
        transport.input(),              
        stt,                            
        context_aggregator,             
        llm, 
        response_aggregator, 
        tts,                            
    ])

    task = PipelineTask(pipeline)
    runner = PipelineRunner()
    
    # Re-register signal handler here just in case Runner overwrote it
    signal.signal(signal.SIGINT, force_exit_handler)

    try:
        await runner.run(task)
    except KeyboardInterrupt:
        force_exit_handler(None, None)

def run():
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        force_exit_handler(None, None)

if __name__ == "__main__":
    run()
