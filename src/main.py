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
    
    transport = LocalAudioTransport(
        params=LocalAudioTransportParams(
            audio_out_enabled=True,  # Enable audio output
            audio_in_enabled=True, 
            audio_in_sample_rate=16000, 
            audio_in_channels=1,
        )
    )

    # Create shared speaking state for VAD suppression (in-memory lock)
    # This allows TTS to signal STT not to process microphone input
    speaking_state = {}
    
    # --- DYNAMIC TTS SELECTOR ---
    engine_name = os.getenv("TTS_ENGINE", "cosyvoice").lower()
    
    port_map = {
        "cosyvoice": 9001,
        "f5tts":     9002,
        "chattts":   9003
    }
    
    tts_port = port_map.get(engine_name, 9001)
    tts_url = f"http://localhost:{tts_port}/v1/audio/speech"

    print(f"\n🎛️  Selected Engine: {engine_name.upper()}")
    print(f"🔌 Connecting to Port: {tts_port} ({tts_url})")

    stt = SenseVoiceSTTService(speaking_state=speaking_state)
    
    # CHANGED: Pass the dynamic URL and shared speaking state here
    tts = CosyVoiceTTSService(api_url=tts_url, speaking_state=speaking_state)

    llm_url = os.getenv("LLM_SERVER_URL", "http://127.0.0.1:8888/v1")
    llm_model = os.getenv("LLM_MODEL_NAME", "qwen")
    
    llm = OpenAILLMService(
        api_key="mock-key",
        base_url=llm_url, 
        model=llm_model, 
    )

    system_message = "You are Univox, a helpful AI assistant. Answer in one short sentence."
    
    # Create context aggregator with initial messages
    context = OpenAILLMContext(
        messages=[
            {"role": "system", "content": system_message}
        ]
    )
    context_aggregator = LLMUserContextAggregator(context)
    response_aggregator = LLMUserResponseAggregator()
    
    # Simplified pipeline: STT -> LLM Context -> LLM -> Response Aggregator -> TTS
    pipeline = Pipeline([
        transport.input(),              
        stt,                            
        context_aggregator,             # Set up LLM context
        llm, 
        response_aggregator, 
        tts,                            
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
