# src/pipeline_factory.py
import os
import logging
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator, LLMAssistantResponseAggregator

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

# Configure logger
logging.basicConfig(level=logging.INFO, format='%(asctime)s | %(levelname)s | %(message)s')
logger = logging.getLogger("pipeline_factory")

def create_services(speaking_state=None):
    """
    Creates and returns the shared STT, TTS, and LLM services.
    Used by both main.py (Local) and bot.py (Daily).
    """
    if speaking_state is None:
        speaking_state = {}

    # 1. Load Config
    stt_url = os.getenv("STT_SERVER_URL", "ws://localhost:10000/v1/audio/transcriptions/ws")
    tts_url = os.getenv("TTS_SERVER_URL", "http://localhost:9001/v1/audio/speech")
    llm_url = os.getenv("LLM_SERVER_URL", "http://localhost:8888/v1")
    llm_model = os.getenv("LLM_MODEL_NAME", "qwen2.5-coder-14b-instruct")
    llm_api_key = os.getenv("LLM_API_KEY", "mock-key")
    system_msg = os.getenv("LLM_SYSTEM_MESSAGE", "You are Univox. Answer in one short sentence.")

    logger.info(f"🔧 Services Init | STT: {stt_url} | TTS: {tts_url} | LLM: {llm_model}")

    # 2. Initialize Services
    stt = SenseVoiceSTTService(url=stt_url, speaking_state=speaking_state)
    tts = CosyVoiceTTSService(api_url=tts_url, speaking_state=speaking_state)
    
    llm = OpenAILLMService(
        api_key=llm_api_key,
        base_url=llm_url,
        model=llm_model,
    )

    # 3. Create Context & Aggregators
    context = OpenAILLMContext(messages=[{"role": "system", "content": system_msg}])
    user_agg = LLMUserContextAggregator(context)
    assistant_agg = LLMAssistantResponseAggregator(context)

    return stt, tts, llm, user_agg, assistant_agg
