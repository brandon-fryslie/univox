import os
import sys
import signal
import asyncio
import termios
import warnings
from dotenv import load_dotenv

# Suppress deprecation warnings BEFORE any other imports
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=PendingDeprecationWarning)

os.environ["CUDA_VISIBLE_DEVICES"] = ""
load_dotenv(override=True)

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator, LLMUserResponseAggregator

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

try:
    ORIGINAL_TERM_SETTINGS = termios.tcgetattr(sys.stdin.fileno())
except:
    ORIGINAL_TERM_SETTINGS = None

def force_exit_handler(sig, frame):
    print("\n\n🛑 Force Exit Detected.")
    if ORIGINAL_TERM_SETTINGS:
        try:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, ORIGINAL_TERM_SETTINGS)
            print("✅ Terminal Settings Restored.")
        except Exception as e:
            print(f"⚠️ Terminal Restore Failed: {e}")
    print("👋 Goodbye.")
    os._exit(0)

signal.signal(signal.SIGINT, force_exit_handler)

async def main():
    print(f"--- Starting Univox (Docker Mode) ---")
    print(f"--- Press SPACE to Talk. Press Ctrl+C to Quit. ---")
    
    # Fetch Audio Params from Env
    in_rate = int(os.getenv("AUDIO_INPUT_SAMPLE_RATE", "16000"))
    out_rate = int(os.getenv("AUDIO_OUTPUT_SAMPLE_RATE", "24000"))
    channels = int(os.getenv("AUDIO_INPUT_CHANNELS", "1"))

    transport = LocalAudioTransport(
        params=LocalAudioTransportParams(
            audio_out_enabled=True,
            audio_out_sample_rate=out_rate,
            audio_in_enabled=True, 
            audio_in_sample_rate=in_rate, 
            audio_in_channels=channels,
        )
    )

    # Create shared speaking state for VAD suppression (in-memory lock)
    speaking_state = {}
    
    # Fetch Service URLs from Env
    stt_url = os.getenv("STT_SERVER_URL", "ws://localhost:10000/v1/audio/transcriptions/ws")
    tts_url = os.getenv("TTS_SERVER_URL", "http://localhost:9001/v1/audio/speech")
    
    print(f"\n🔌 STT URL: {stt_url}")
    print(f"🔌 TTS URL: {tts_url}")

    # Initialize Services
    stt = SenseVoiceSTTService(url=stt_url, speaking_state=speaking_state)
    tts = CosyVoiceTTSService(api_url=tts_url, speaking_state=speaking_state)

    # Fetch LLM Config from Env
    llm_url = os.getenv("LLM_SERVER_URL", "http://localhost:8888/v1")
    llm_model = os.getenv("LLM_MODEL_NAME", "qwen2.5-coder-14b-instruct")
    llm_api_key = os.getenv("LLM_API_KEY", "mock-key")
    system_msg = os.getenv("LLM_SYSTEM_MESSAGE", "You are Univox. Answer in one short sentence.")

    llm = OpenAILLMService(
        api_key=llm_api_key,
        base_url=llm_url, 
        model=llm_model, 
    )

    # Create context aggregator
    context = OpenAILLMContext(
        messages=[
            {"role": "system", "content": system_msg}
        ]
    )
    context_aggregator = LLMUserContextAggregator(context)
    response_aggregator = LLMUserResponseAggregator()
    
    # Pipeline: STT -> LLM Context -> LLM -> Response Aggregator -> TTS
    pipeline = Pipeline([
        transport.input(),              
        stt,                            
        context_aggregator,             
        llm, 
        response_aggregator, 
        tts,                            
        transport.output(),             
    ])

    task = PipelineTask(pipeline)
    runner = PipelineRunner()
    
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