import asyncio
import os
import socket
from loguru import logger
from typing import cast, Any, List

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.frames.frames import TranscriptionFrame, UserStoppedSpeakingFrame, StartFrame, TextFrame
from pipecat.processors.aggregators.llm_response import LLMUserResponseAggregator, LLMAssistantResponseAggregator
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.openai import OpenAILLMContext
from pipecat.processors.frame_processor import FrameProcessor

# 1. Network Discovery
try:
    # This matches your agent.py logic to find the host from inside Docker
    host_ip = socket.gethostbyname('host.docker.internal')
except:
    # Fallback to the standard Docker bridge IP if internal DNS fails
    host_ip = "172.17.0.1"

LLM_URL = f"http://{host_ip}:8888/v1"

class SimpleLogger(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        f_name = type(frame).__name__
        if f_name in ["TranscriptionFrame", "UserStoppedSpeakingFrame", "LLMMessagesFrame", "TextFrame"]:
            logger.info(f"🕵️  CHECKPOINT: {f_name}")
            if isinstance(frame, TextFrame):
                logger.success(f"🤖 AI SAYS: {frame.text}")

async def main():
    logger.info(f"📡 Testing connection to LLM at: {LLM_URL}")

    # 2. Setup Context & Shared Message List
    context = OpenAILLMContext([{"role": "system", "content": "You are Univox. Reply 'Hello! Test successful.' to greetings."}])
    shared_messages = cast(List[dict[Any, Any]], context.messages)

    # 3. Initialize LLM
    llm = OpenAILLMService(
        base_url=LLM_URL,
        api_key="sk-placeholder",
        model="Qwen/qwen2.5-coder-14b-instruct"
    )

    # 4. Register Event Handlers BEFORE Pipeline creation
    @llm.event_handler("on_llm_response_start")
    async def on_start(service, frame):
        logger.warning("🎯 LLM started generating...")

    # 5. Build Pipeline
    user_aggregator = LLMUserResponseAggregator(shared_messages)
    assistant_aggregator = LLMAssistantResponseAggregator(shared_messages)
    
    pipeline = Pipeline([
        SimpleLogger(),         # Track frames in
        user_aggregator,
        llm,
        assistant_aggregator,
        SimpleLogger()          # Track AI frames out
    ])

    task = PipelineTask(pipeline)
    runner = PipelineRunner()

    # 6. Injection & Execution Logic
    async def run_test():
        # Start the pipeline runner in the background
        pipeline_future = asyncio.create_task(runner.run(task))
        
        # Wait for the StartFrame to propagate
        await asyncio.sleep(2) 
        
        logger.warning("🧪 INJECTING: 'hello'")
        # We queue directly to the task to simulate the STT pushing results
        await task.queue_frame(TranscriptionFrame(text="hello", user_id="user"))
        await task.queue_frame(UserStoppedSpeakingFrame())

        # Give the LLM 10 seconds to respond before we shut down the test
        try:
            await asyncio.wait_for(pipeline_future, timeout=10.0)
        except asyncio.TimeoutError:
            logger.info("⏹️ Test complete. Closing pipeline.")
            await task.cancel()

    await run_test()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
