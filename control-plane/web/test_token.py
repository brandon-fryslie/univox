import os
import asyncio
from livekit import api
from dotenv import load_dotenv

load_dotenv()

# Config matching your .env
API_KEY = "devkey"
API_SECRET = "secret"

async def main():
    token = api.AccessToken(API_KEY, API_SECRET) \
        .with_identity("human-tester") \
        .with_name("Human Tester") \
        .with_grants(api.VideoGrants(
            room_join=True,
            room="test-room",
        ))
    
    jwt = token.to_jwt()
    print(f"\n✅ GENERATED TOKEN:\n{jwt}\n")

if __name__ == "__main__":
    asyncio.run(main())
