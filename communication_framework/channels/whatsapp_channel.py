import logging
from typing import Any, Dict
from .base import BaseChannel
from ..config_service import ConfigService

logger = logging.getLogger(__name__)

class WhatsAppChannel(BaseChannel):
    """
    Implementation of the WhatsApp channel using the existing WhatsAppService.
    """
    def __init__(self):
        super().__init__("whatsapp")
        
    def is_enabled(self) -> bool:
        return ConfigService.is_channel_enabled("whatsapp")

    def parse_incoming(self, payload: Any) -> Dict[str, Any]:
        """
        Parses incoming WhatsApp webhook data.
        """
        messages = payload.get("entry", [{}])[0].get("changes", [{}])[0].get("value", {}).get("messages", [])
        if not messages:
            return {}
            
        msg = messages[0]
        return {
            "lead_id": msg.get("from"),
            "message": msg.get("text", {}).get("body"),
            "metadata": payload
        }

    def format_outgoing(self, message: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Formats the message for WhatsApp.
        """
        recipient = context.get("recipient_id") if context else None
        
        return {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "text",
            "text": {"body": message}
        }

    def send(self, payload: Dict[str, Any]) -> bool:
        """
        Sends the WhatsApp message via API.
        """
        whatsapp_access_token = ConfigService.get_parameter("WHATSAPP_ACCESS_TOKEN")
        whatsapp_api_url = ConfigService.get_parameter("WHATSAPP_API_URL")
        
        if not whatsapp_access_token or not whatsapp_api_url:
            logger.error("WhatsApp credentials missing in ConfigService.")
            return False

        import httpx
        headers = {
            "Authorization": f"Bearer {whatsapp_access_token}",
            "Content-Type": "application/json"
        }
        
        try:
            with httpx.Client() as client:
                response = client.post(whatsapp_api_url, json=payload, headers=headers)
                response.raise_for_status()
                logger.info(f"WhatsApp message successfully sent to {payload['to']}")
                return True
        except Exception as e:
            logger.error(f"Failed to send WhatsApp to {payload.get('to')}: {e}")
            return False
