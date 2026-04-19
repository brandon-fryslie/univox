from fastapi import APIRouter, Request
from typing import List, Dict, Any

# Define the router with the exact prefix expected by Jambonz
router = APIRouter(prefix="/api/v1/jambonz", tags=["Jambonz Webhooks"])

@router.post("/incoming")
async def handle_incoming_call(request: Request) -> List[Dict[str, Any]]:
    """
    Handles the initial SIP INVITE webhook from Jambonz Feature Server.
    Must return a JSON array of Jambonz verbs.
    """
    # Parse the incoming payload from Jambonz (call_sid, direction, from, to)
    payload = await request.json()
    
    # Construct the Telephony Execution Plan
    lcc = [
        {
            "verb": "say",
            "text": "Welcome to the Univox AI routing engine. Please wait.",
            "synthesizer": {
                "vendor": "google",
                "language": "en-US"
            }
        },
        {
            "verb": "dial",
            "target": [
                {
                    "type": "sip",
                    "sipUri": "sip:agent@univox.local"
                }
            ]
        }
    ]
    return lcc

@router.post("/status")
async def handle_call_status(request: Request):
    """
    Handles asynchronous call state updates (ringing, answered, completed).
    """
    payload = await request.json()
    # Log or process the call status here (no LCC response required)
    return {"status": "ok"}