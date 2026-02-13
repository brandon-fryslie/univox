# src/pipeline_factory.py
import os
import socket
from urllib.parse import urlparse
from loguru import logger
from dotenv import load_dotenv
# Load .env file
load_dotenv()
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator, LLMAssistantResponseAggregator

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

def is_host_available(url: str, timeout: int = 3) -> bool:
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
        return True
    except (socket.timeout, socket.error):
        return False
    
def create_services(speaking_state=None, enable_local_tts_playback=False):
    if speaking_state is None:
        speaking_state = {}

    # Config

    # 1. Get your service URLs from environment
    # Get host IP (works on Linux)
    
    llm_url = ""
    llm_local_url = os.getenv("LLM_LOCAL_SERVER_URL","---Please configure it in the .env---")
    llm_remote_url = os.getenv("LLM_REMOTE_SERVER_URL","---Please configure it in the .env---")

    stt_url = ""
    stt_local_url = os.getenv("STT_LOCAL_SERVER_URL","---Please configure it in the .env---")
    stt_remote_url = os.getenv("STT_REMOTE_SERVER_URL","---Please configure it in the .env---")

    tts_url = ""
    tts_local_url = os.getenv("TTS_LOCAL_SERVER_URL","---Please configure it in the .env---")
    tts_remote_url = os.getenv("TTS_REMOTE_SERVER_URL","---Please configure it in the .env---")

    # 2. Test LLM connection before starting
    if is_host_available(llm_remote_url):
        llm_url = llm_remote_url
    elif is_host_available(llm_local_url):
        llm_url = llm_local_url
    else:
        llm_url = llm_local_url
        logger.error(f"❌ Error: Could not resolve {llm_local_url} or {llm_remote_url}.")


    if is_host_available(stt_local_url):
        stt_url = stt_local_url
    elif is_host_available(stt_remote_url):
        stt_url = stt_remote_url
    else:
        logger.error(f"❌ Error: Could not resolve {stt_local_url} or {stt_remote_url}.")


    if is_host_available(tts_local_url):
        tts_url = tts_local_url
    elif is_host_available(tts_remote_url):
        tts_url = tts_remote_url
    else:
        logger.error(f"❌ Error: Could not resolve {tts_local_url} or {tts_remote_url}.")
        

    logger.info(f"📡 STT: {stt_url}")
    logger.info(f"🤖 LLM: {llm_url}")
    logger.info(f"🔊 TTS: {tts_url}")

    llm_model = os.getenv("LLM_MODEL_NAME", "qwen2.5-coder-14b-instruct")
    llm_api_key = os.getenv("LLM_API_KEY", "mock-key")
    
    # 🔧 Prompt Engineering for Audio Chat
    system_msg = os.getenv("LLM_SYSTEM_MESSAGE", 
        "You are Univox, a helpful voice assistant. Keep answers brief (1-2 sentences) and conversational."
    )

    logger.info(f"🔧 Services Init | STT: {stt_url} | TTS: {tts_url} | LLM: {llm_model}")

    # Initialize Services
    stt = SenseVoiceSTTService(url=stt_url, speaking_state=speaking_state)
    tts = CosyVoiceTTSService(
        api_url=tts_url,
        speaking_state=speaking_state,
        enable_local_playback=enable_local_tts_playback
    )
    
    llm = OpenAILLMService(
        api_key=llm_api_key,
        base_url=llm_url,
        model=llm_model,
    )

    # Context & Aggregators
    context = OpenAILLMContext(messages=[{"role": "system", "content": system_msg}])
    user_agg = LLMUserContextAggregator(context)
    assistant_agg = LLMAssistantResponseAggregator(context)

    # ✅ FIX: Return 'assistant_agg' (was 'asst_agg')
    return stt, tts, llm, user_agg, assistant_agg