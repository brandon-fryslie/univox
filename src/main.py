import os
import sys
from dotenv import load_dotenv

os.environ["CUDA_VISIBLE_DEVICES"] = ""
load_dotenv(override=True)

import asyncio
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

from pipecat.services.openai.llm import OpenAILLMService, OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator, LLMUserResponseAggregator

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

async def main():
    print(f"--- Starting Univox (System Playback Mode) ---")
    
    # 1. Transport (INPUT ONLY)
    # We explicitly DISABLE audio output here. 
    # This prevents ALSA conflicts. The TTS service handles playback externally.
    transport = LocalAudioTransport(
        params=LocalAudioTransportParams(
            audio_out_enabled=False,  # <--- CRITICAL: Disable internal speaker
            audio_in_enabled=True, 
            device_in=13, # PulseAudio Mic ID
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
    # Note: TTS is effectively the "Sink" for audio output now.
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

    try:
        await runner.run(task)
    except KeyboardInterrupt:
        await runner.cancel()

def run():
    asyncio.run(main())

if __name__ == "__main__":
    run()
