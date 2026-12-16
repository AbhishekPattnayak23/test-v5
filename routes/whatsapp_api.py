import logging
import os
from fastapi import APIRouter, Request, HTTPException, Query
from fastapi.responses import PlainTextResponse

from models.whatsapp_api import ProactiveMessageRequest
from api_services.nurturing_api import NurturingService

logger = logging.getLogger(__name__)
router = APIRouter()

WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN")

@router.get("/webhook")
async def verify_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
    hub_verify_token: str = Query(None, alias="hub.verify_token")
):
    """
    Handles the webhook verification request from WhatsApp/Facebook.
    """
    if hub_mode == "subscribe" and hub_verify_token == WHATSAPP_VERIFY_TOKEN:
        logger.info("Webhook verified successfully!")
        return PlainTextResponse(content=hub_challenge)
    
    logger.warning("Webhook verification failed. Token mismatch or missing parameters.")
    raise HTTPException(status_code=403, detail="Verification failed")

@router.post("/webhook")
async def receive_message(body: dict):
    """
    Receives incoming WhatsApp messages via webhook.
    """
    logger.debug(f"Incoming webhook body: {body}")

    if body.get("object") != "whatsapp_business_account":
        raise HTTPException(status_code=404, detail="Not a WhatsApp event")

    try:
        for entry in body.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                
                if "messages" in value:
                    for message in value["messages"]:
                        if message.get("type") == "text":
                            user_phone = message.get("from")
                            text_body = message.get("text", {}).get("body")
                            
                            logger.info(f"Received WHATSAPP text '{text_body}' from {user_phone}")
                            
                            # Fire logic synchronously to test it out
                            await NurturingService.process_whatsapp_core(user_phone, text_body)                            
    except Exception as e:
        logger.error(f"Error parsing webhook payload: {e}")
        return {"status": "error", "message": "Failed to parse payload"}

    return {"status": "ok"}

@router.post("/send_proactive_message")
async def send_proactive_message(req: ProactiveMessageRequest):
    """
    API endpoint for internal systems to trigger an outbound template message to a user.
    """
    logger.info(f"--- Triggering proactive template '{req.template_name}' to {req.phone_number} ---")
    
    success = await WhatsAppService.send_whatsapp_template(
        phone_number=req.phone_number,
        template_name=req.template_name,
        language_code=req.language_code,
        variables=req.variables
    )
    
    if success:
        return {"status": "success", "message": "Proactive template message delivered"}
    else:
        raise HTTPException(status_code=500, detail="Failed to deliver template message")
