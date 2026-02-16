# src/pipeline_factory.py
"""
Pipeline Factory Module
=======================

Factory functions for creating and configuring Pipecat pipeline services.

This module provides a centralized way to create all services needed for the
voice agent pipeline, including STT, TTS, LLM, and the KeywordInterrupter for
barge-in functionality.

Services Created:
    - SenseVoiceSTTService: Speech-to-text using SenseVoice
    - CosyVoiceTTSService: Text-to-speech using CosyVoice
    - OpenAILLMService: LLM for response generation
    - KeywordInterrupter: Keyword-based barge-in detection (optional)

Pipeline Order (when using KeywordInterrupter):
    Transport Input → KeywordInterrupter → STT → User Aggregator → LLM → TTS → Transport Output
"""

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

    # -------------------------------------------------------------------------
    # Keyword Barge-In Processor (Optional)
    # -------------------------------------------------------------------------
    # Create KeywordInterrupter if enabled via environment variable
    # This processor detects keywords like "stop" and triggers immediate TTS interruption
    keyword_interrupter = create_keyword_interrupter()
    
    logger.info(f"🔧 Services Init | STT: {stt_url} | TTS: {tts_url} | LLM: {llm_model}")

    # Return all services including the keyword interrupter
    # Note: keyword_interrupter may be None if disabled
    return stt, tts, llm, user_agg, assistant_agg, keyword_interrupter


def create_keyword_interrupter(
    input_sample_rate: int = 16000,
    enabled: bool = None,  # type: ignore
    threshold: float = None,  # type: ignore
    keywords: list = None  # type: ignore
) -> KeywordInterrupter | None:
    """
    Create a KeywordInterrupter processor for keyword-based barge-in.
    
    This processor uses OpenWakeWord to detect keywords (e.g., "stop", "wait")
    and triggers immediate TTS interruption for low-latency barge-in.
    
    The processor is inserted into the pipeline BEFORE the STT service:
        Transport Input → KeywordInterrupter → STT → ...
    
    Args:
        input_sample_rate: Sample rate of incoming audio (default: 16000)
        enabled: Override KEYWORD_BARGE_IN_ENABLED env var
        threshold: Override KEYWORD_DETECTION_THRESHOLD env var
        keywords: Override KEYWORD_MODELS env var
    
    Returns:
        KeywordInterrupter instance, or None if disabled
    
    Example:
        >>> interrupter = create_keyword_interrupter()
        >>> if interrupter:
        ...     pipeline = Pipeline([
        ...         transport.input(),
        ...         interrupter,  # Add before STT
        ...         stt,
        ...         ...
        ...     ])
    """
    # Check if feature is enabled
    feature_enabled = os.getenv("KEYWORD_BARGE_IN_ENABLED", "true").lower() == "true"
    
    if enabled is None:
        enabled = feature_enabled
    elif not enabled:
        logger.info("🔇 [KeywordInterrupter] Disabled via parameter")
        return None
    
    if not feature_enabled and enabled is None:
        logger.info("🔇 [KeywordInterrupter] Disabled via KEYWORD_BARGE_IN_ENABLED env var")
        return None
    
    # Get configuration from environment
    detection_threshold = float(os.getenv("KEYWORD_DETECTION_THRESHOLD", "0.8"))
    keyword_models = os.getenv("KEYWORD_MODELS", "stop").split(",")
    
    # Override with parameters if provided
    if threshold is not None:
        detection_threshold = threshold
    if keywords is not None:
        keyword_models = keywords
    
    # Create the processor
    try:
        interrupter = KeywordInterrupter(
            input_sample_rate=input_sample_rate,
            enabled=enabled,
            threshold=detection_threshold,
            keywords=keyword_models,
        )
        
        logger.info(
            f"✅ [PipelineFactory] KeywordInterrupter created | "
            f"Keywords: {keyword_models} | Threshold: {detection_threshold}"
        )
        return interrupter
        
    except Exception as e:
        logger.error(f"❌ [PipelineFactory] Failed to create KeywordInterrupter: {e}")
        return None