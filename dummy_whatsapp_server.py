import logging
from typing import Dict, Any
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import httpx
import os
from dotenv import load_dotenv

load_dotenv()

# --- Logging Setup ---
logging.basicConfig(level=logging.INFO, format="%(asctime)s - DUMMY SERVER - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(title="Dummy WhatsApp Server")

# In a real app, you would retrieve these securely.
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")

# --- Dummy Templates ---
DUMMY_TEMPLATES = {
    "tripnour_welcome": "Hi {0}! 👋\n\nWelcome to TRIPNOUR — we’re excited to help you plan your next trip.\n\nI see you're interested in {1} travel. Could you share your preferred travel dates and budget so we can suggest the best options for you?\n\nLooking forward to helping you create an amazing journey! ✈️🌍"
}

class SimulateMessageRequest(BaseModel):
    message: str
    sender_phone: str

@app.post("/v18.0/{phone_number_id}/messages")
async def receive_outgoing_message(phone_number_id: str, payload: Dict[Any, Any]):
    """
    Simulates the WhatsApp Graph API receiving a message from our backend to send to a user.
    """
    logger.info(f"Received outgoing request to simulate sending via Graph API for phone ID: {phone_number_id}")
    
    if payload.get("type") == "template":
        template_name = payload.get("template", {}).get("name")
        components = payload.get("template", {}).get("components", [])
        
        # Extract variables
        variables = []
        if components and components[0].get("type") == "body":
            variables = [param.get("text", "") for param in components[0].get("parameters", [])]
            
        if template_name in DUMMY_TEMPLATES:
            try:
                rendered_text = DUMMY_TEMPLATES[template_name].format(*variables)
                logger.info(f"\n--- ✨ RENDERING TEMPLATE: {template_name} ✨ ---\n{rendered_text}\n-----------------------------------\n")
            except IndexError:
                logger.error(f"Template '{template_name}' formatting failed: Not enough variables provided!")
        else:
            logger.info(f"Received undocumented template '{template_name}' with variables: {variables}")
            logger.info(f"Raw dummy payload: {payload}")
    else:
        if payload.get("type") == "text":
            text_body = payload.get("text", {}).get("body", "")
            logger.info(f"\n--- 📤 OUTGOING MESSAGE to {payload.get('to')} ------------------------------------\n{text_body}\n-----------------------------------\n")
        else:
            logger.info(f"Payload received: {payload}")
    
    # We could simulate failure here based on some property if needed.
    # Standard graph API returns a message ID if successful.
    
    return {
        "messaging_product": "whatsapp",
        "contacts": [
            {
                "input": payload.get("to", "unknown"),
                "wa_id": payload.get("to", "unknown")
            }
        ],
        "messages": [
            {
                "id": "wamid.DUMMY_MESSAGE_ID_STUB"
            }
        ]
    }

@app.post("/simulate_user_message")
async def simulate_user_message(req: SimulateMessageRequest):
    """
    Helper endpoint to generate a fake webhook payload and send it to our business webhook.
    Simulates a user typing a message in WhatsApp and sending it to our business.
    """
    logger.info(f"Simulating user message '{req.message}' from {req.sender_phone} to webhook at {WEBHOOK_URL}")
    logger.info(f"\n--- 📥 INCOMING MESSAGE from {req.sender_phone} -------------------------------------------\n{req.message}\n-----------------------------------\n")

    
    # Standard text message WhatsApp webhook payload
    webhook_payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": WHATSAPP_PHONE_NUMBER_ID,
                "changes": [
                    {
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "1234567890", # Business phone
                                "phone_number_id": WHATSAPP_PHONE_NUMBER_ID
                            },
                            "contacts": [
                                {
                                    "profile": {
                                        "name": "Test User"
                                    },
                                    "wa_id": req.sender_phone
                                }
                            ],
                            "messages": [
                                {
                                    "from": req.sender_phone,
                                    "id": "wamid.DUMMY_INCOMING_MESSAGE_ID",
                                    "timestamp": "1700000000",
                                    "text": {
                                        "body": req.message
                                    },
                                    "type": "text"
                                }
                            ]
                        },
                        "field": "messages"
                    }
                ]
            }
        ]
    }

    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            response = await client.post(WEBHOOK_URL, json=webhook_payload)
            response.raise_for_status()
            logger.info("Successfully pushed simulated message to webhook.")
            return {"status": "success", "webhook_response": response.text}
        except httpx.HTTPError as e:
            logger.error(f"Failed to push message to webhook: {e}")
            if hasattr(e, 'response') and e.response is not None:
                logger.error(f"Webhook error response: {e.response.text}")
            raise HTTPException(status_code=500, detail="Failed to reach webhook")
