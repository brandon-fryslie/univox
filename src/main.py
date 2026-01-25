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
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator
from pipecat.processors.logger import FrameLogger # <--- Logger Restored

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

async def main():
    print(f"--- Starting Univox (Pass-Through Fix) ---")
    
    transport = LocalAudioTransport(
        params=LocalAudioTransportParams(
            audio_out_sample_rate=22050, 
            audio_in_sample_rate=16000, 
            audio_out_enabled=True,
            audio_in_enabled=True, 
            device_in=13,  
            device_out=13, 
        )
    )

    stt = SenseVoiceSTTService(model_id="FunAudioLLM/SenseVoiceSmall", device="cpu")
    tts = CosyVoiceTTSService(model_id="FunAudioLLM/CosyVoice-300M-SFT", device="cpu")

    llm = OpenAILLMService(
        api_key="mock-key",
        base_url="http://127.0.0.1:8888/v1",
        model="gpt-3.5-turbo",
    )

    context = OpenAILLMContext(
        messages=[
            {"role": "system", "content": "You are Univox, a concise voice assistant."}
        ]
    )
    context_aggregator = LLMUserContextAggregator(context)

    pipeline = Pipeline([
        transport.input(),              
        stt,                            
        FrameLogger("Text_Log"),    # <--- Now safely restored
        context_aggregator,             
        llm,                            
        tts,                            
        transport.output()              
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
