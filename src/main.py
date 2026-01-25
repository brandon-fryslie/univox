import os
import sys
from dotenv import load_dotenv

# Force CPU mode
os.environ["CUDA_VISIBLE_DEVICES"] = ""
load_dotenv(override=True)

import asyncio
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.task import PipelineTask
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

from pipecat.services.openai.llm import OpenAILLMService, OpenAILLMContext
from pipecat.processors.aggregators.llm_response import LLMUserContextAggregator
from pipecat.processors.logger import FrameLogger

from src.custom_services.stt_sensevoice import SenseVoiceSTTService
from src.custom_services.tts_cosyvoice import CosyVoiceTTSService

async def main():
    print(f"--- Starting Univox (Debug Mode) ---")
    
    # 1. Transport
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

    # 2. Services
    stt = SenseVoiceSTTService(model_id="FunAudioLLM/SenseVoiceSmall", device="cpu")
    tts = CosyVoiceTTSService(model_id="FunAudioLLM/CosyVoice-300M-SFT", device="cpu")

    # 3. LLM Configuration (FIXED URL)
    # We use 127.0.0.1 to ensure we hit the local llama-server correctly.
    llm = OpenAILLMService(
        api_key="mock-key",
        base_url="http://127.0.0.1:8888/v1", 
        model="qwen", # Name doesn't matter much for llama-server, but 'qwen' is safe
    )

    # 4. Context & Aggregator
    context = OpenAILLMContext(
        messages=[
            {"role": "system", "content": "You are Univox, a helpful voice assistant. Answer in one short sentence."}
        ]
    )
    context_aggregator = LLMUserContextAggregator(context)

    # 5. Pipeline
    # We add loggers BEFORE and AFTER the LLM to trace the data flow.
    pipeline = Pipeline([
        transport.input(),              
        stt,                            
        FrameLogger("1_STT_Output"),    # Log what STT produces
        context_aggregator,             
        FrameLogger("2_Aggregator_Output"), # Log what goes INTO the LLM
        llm,                            
        FrameLogger("3_LLM_Output"),    # Log what comes OUT of the LLM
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
