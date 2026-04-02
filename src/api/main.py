import os
import json
import datetime
from fastapi import FastAPI
from src.api.routers import jambonz
from fastapi.middleware.cors import CORSMiddleware
import livekit.api
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Univox API")
# Mount the Jambonz webhook router
app.include_router(jambonz.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True, # ⚡ FIX: Must be False when origins is "*" to avoid CORS (Cross-Origin Resource Sharing) or allow_origins can't be '*'
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    return {"status": "Univox API Online"}

@app.get("/token")
async def get_token(room: str = "univox-room", username: str = "guest", codec: str = "opus"):
    api_key = os.getenv("LIVEKIT_API_KEY") or "devkey"
    api_secret = os.getenv("LIVEKIT_API_SECRET") or "secret"

    grant = livekit.api.VideoGrants(
        room_join=True,
        room=room,
    )

    # Store codec preference in participant metadata so agent can read it
    metadata = json.dumps({"preferred_codec": codec.lower()})

    # Create the Token
    token = livekit.api.AccessToken(api_key, api_secret) \
        .with_identity(username) \
        .with_name(username) \
        .with_grants(grant) \
        .with_metadata(metadata) \
        .with_ttl(datetime.timedelta(hours=1))  # <--- FIX: Use timedelta, not int
    
    return {"token": token.to_jwt()}