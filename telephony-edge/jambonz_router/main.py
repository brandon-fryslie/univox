import os
import time
from datetime import datetime
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import redis.asyncio as redis

app = FastAPI(title="Univox Router")

REDIS_URL = os.getenv("REDIS_URL", "redis://univox-redis:6379")

class ToolRequest(BaseModel):
    intent: str
    query: str

@app.post("/api/tools/rag")
async def execute_rag(request: ToolRequest):
    start_time = time.time()
    
    if request.intent != "get_time":
        raise HTTPException(status_code=400, detail="Intent not supported by this tool yet.")

    # 1. Check Redis Cache for the Date ONLY
    r = redis.from_url(REDIS_URL, decode_responses=True)
    cache_key = "current_date_colorado"
    cached_date = await r.get(cache_key)
    
    cache_hit = True
    if not cached_date:
        cache_hit = False
        cached_date = datetime.now().strftime("%A, %B %d, %Y")
        # Cache the date for 24 hours (86400 seconds)
        await r.setex(cache_key, 86400, cached_date)
        
    # 2. Fetch Time Dynamically (Never Cached)
    current_time = datetime.now().strftime("%I:%M %p")
    retrieval_latency = int((time.time() - start_time) * 1000)
    
    # 3. Assemble the strict JSON Schema for Pipecat & Moshi
    llm_latency = retrieval_latency + 450 # Mocking the Qwen 14B format latency
    
    await r.aclose()
    
    return {
      "spoken_text": f"Today is {cached_date}, and it is currently {current_time}.",
      "telemetry": {
        "citations": ["System Clock", f"Redis Cache (Key: {cache_key})"],
        "confidence_score": 0.99,
        "rag_metrics": {
          "retrieval_latency_ms": retrieval_latency,
          "cache_hit_date": cache_hit,
          "llm_format_latency_ms": llm_latency
        }
      }
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": time.time()}
