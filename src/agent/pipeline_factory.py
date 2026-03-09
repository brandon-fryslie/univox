"""
Pipeline Factory Module
Centralized Dependency Injection for STT, TTS, LLM, and Barge-In Services.
"""
import os
import socket
from urllib.parse import urlparse
from loguru import logger
from dotenv import load_dotenv

load_dotenv()

from pipecat.services.openai.llm import OpenAILLMService
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator, LLMAssistantResponseAggregator

# Custom Services
from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService
from src.custom_services.tts_f5 import F5TTSService
from src.custom_services.tts_elevenlabs import DiagnosticElevenLabsTTS
from src.custom_services.keyword_interrupter import KeywordInterrupter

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

def resolve_url(local_url: str, remote_url: str, name: str) -> str:
    if is_host_available(remote_url):
        return remote_url
    elif is_host_available(local_url):
        return local_url
    logger.error(f"❌ [{name}] Could not resolve {local_url} or {remote_url}")
    return local_url

def create_tts_service(speaking_state: dict):
    """Routes to the correct TTS engine based on .env"""
    provider = os.getenv("TTS_PROVIDER", "f5").lower()
    
    if provider == "elevenlabs":
        logger.info("🔊 [Factory] Routing to ElevenLabs")
        return DiagnosticElevenLabsTTS(
            api_key=os.getenv("ELEVENLABS_API_KEY"),
            voice_id=os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"),
            model=os.getenv("ELEVENLABS_MODEL_ID", "eleven_turbo_v2_5")
        )
    elif provider == "f5":
        tts_url = resolve_url(os.getenv("TTS_LOCAL_SERVER_URL", ""), os.getenv("TTS_REMOTE_SERVER_URL", ""), "F5-TTS")
        logger.info(f"🔊 [Factory] Routing to F5-TTS at {tts_url}")
        return F5TTSService(api_url=tts_url, speaking_state=speaking_state)
    else:
        tts_url = resolve_url(os.getenv("TTS_LOCAL_SERVER_URL", ""), os.getenv("TTS_REMOTE_SERVER_URL", ""), "CosyVoice")
        logger.info(f"🔊 [Factory] Routing to CosyVoice at {tts_url}")
        return CosyVoiceTTSService(
            api_url=tts_url,
            speaking_state=speaking_state,
            enable_local_playback=os.getenv("TTS_ENABLE_LOCAL_PLAYBACK", "true").lower() == "true"
        )

def create_services(speaking_state=None):
    if speaking_state is None:
        speaking_state = {}

    # 1. Resolve URLs
    llm_url = resolve_url(os.getenv("LLM_LOCAL_SERVER_URL", ""), os.getenv("LLM_REMOTE_SERVER_URL", ""), "LLM")
    stt_url = resolve_url(os.getenv("STT_LOCAL_SERVER_URL", ""), os.getenv("STT_REMOTE_SERVER_URL", ""), "STT")

    # 2. LLM Configuration (Merged from old factory.py)
    llm_mode = os.getenv("LLM_MODE", "server")
    llm_model = os.getenv("LLM_MODEL_NAME", "qwen2.5-coder-14b-instruct")
    
    if llm_mode != "server":
        logger.warning("⚠️ Local Python LLM inference is highly discouraged due to GIL blocking. Use vLLM server.")

    llm = OpenAILLMService(
        api_key=os.getenv("LLM_API_KEY", "sk-placeholder"),
        base_url=llm_url,
        model=llm_model,
    )

    # 3. Initialize Services
    stt = SenseVoiceSTTService(url=stt_url, speaking_state=speaking_state)
    tts = create_tts_service(speaking_state)

    # Context & Aggregators
    system_msg = os.getenv("LLM_SYSTEM_MESSAGE", "You are a helpful voice assistant. Keep answers brief.")
    context = OpenAILLMContext(messages=[{"role": "system", "content": system_msg}])
    user_agg = LLMUserContextAggregator(context)
    assistant_agg = LLMAssistantResponseAggregator(context)

    # Keyword Barge-In
    keyword_interrupter = None
    if os.getenv("KEYWORD_BARGE_IN_ENABLED", "true").lower() == "true":
        keyword_interrupter = KeywordInterrupter(
            input_sample_rate=16000,
            threshold=float(os.getenv("KEYWORD_DETECTION_THRESHOLD", "0.8")),
            keywords=os.getenv("KEYWORD_MODELS", "stop").split(",")
        )

    return stt, tts, llm, user_agg, assistant_agg, keyword_interrupter