"""
Custom Services Package for Univox Voice Agent

This package provides custom Pipecat-compatible services for the voice agent:

- TextInputService: Receives text messages from LiveKit data channel and injects
  them into the Pipecat pipeline as user utterances, bypassing STT.

- TextOutputService: Captures LLM responses from the pipeline and publishes them
  to the chat history via LiveKit data channel.

- KeywordInterrupter: Detects keywords like "stop" and triggers immediate TTS
  interruption for low-latency barge-in functionality.

- SenseVoiceSTTService: Speech-to-text service using SenseVoice.

- CosyVoiceTTSService: Text-to-speech service using CosyVoice.
"""

from .text_input_service import TextInputService, TextResponseAggregator
from .text_output_service import TextOutputService
from .keyword_interrupter import KeywordInterrupter
from .stt_sensevoice import SenseVoiceSTTService
from .tts_cosyvoice import CosyVoiceTTSService

__all__ = [
    "TextInputService",
    "TextOutputService",
    "TextResponseAggregator",
    "KeywordInterrupter",
    "SenseVoiceSTTService",
    "CosyVoiceTTSService",
]
