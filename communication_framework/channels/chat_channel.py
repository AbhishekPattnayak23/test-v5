import logging
from typing import Any, Dict
from .base import BaseChannel
from ..config_service import ConfigService

logger = logging.getLogger(__name__)

class ChatChannel(BaseChannel):
    """
    Implementation of the Web Chat channel.
    """
    def __init__(self):
        super().__init__("chat")
        
    def is_enabled(self) -> bool:
        return ConfigService.get_parameter("CHANNEL_CHAT_ENABLED", "True").lower() == "true"

    def parse_incoming(self, payload: Any) -> Dict[str, Any]:
        return {
            "lead_id": payload.get("email"),
            "message": payload.get("message"),
            "session_id": payload.get("session_id"),
            "metadata": payload
        }

    def format_outgoing(self, message: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
        return {
            "status": "success",
            "response": message,
            "session_id": context.get("session_id") if context else None
        }

    def send(self, payload: Dict[str, Any]) -> bool:
        logger.info(f"Sending Chat Response (Session: {payload.get('session_id')})")
        return True
