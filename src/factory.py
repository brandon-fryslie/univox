#factory.py       # Logic to switch between llama-server vs local models
import os
from pipecat.services.openai import OpenAILLMService
from pipecat.services.ai_services import LLMService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.llm_service import LLMService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.llm_service import LLMService

# Define a custom Local vLLM Service class if not using the OpenAI protocol
# Note: It is HIGHLY recommended to run vLLM as a server and use OpenAILLMService
# because Python's GIL can block audio processing if running inference in the same process.
# However, here is the logic structure:

def create_llm_service(config: dict) -> LLMService:
    mode = config.get("LLM_MODE", "server")

    if mode == "server":
        print(f"Connecting to Llama-Server at {config['LLM_SERVER_URL']}")
        return OpenAILLMService(
            api_key="sk-no-key-required", # Local server usually doesn't need key
            base_url=config["LLM_SERVER_URL"],
            model=config["LLM_MODEL_NAME"]
        )

    elif mode == "local_python":
        # If you insist on running inference IN-PROCESS (Warning: Blocking!)
        # You would implement a class CustomVLLMService(LLMService) here.
        # But for 'univox', we will assume the local option connects to a local vLLM API
        # as per best practices for real-time audio.
        raise NotImplementedError("For performance, run local models as a server (vLLM/Llama.cpp) and connect via 'server' mode.")
