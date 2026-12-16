import logging
from typing import Dict, Any, Optional
from .channels.base import BaseChannel

logger = logging.getLogger(__name__)

class ChannelManager:
    """
    Dispatcher to manage and interact with various communication channels.
    """
    def __init__(self):
        self._channels: Dict[str, BaseChannel] = {}

    def register_channel(self, channel: BaseChannel):
        """
        Registers a channel implementation.
        """
        self._channels[channel.channel_type] = channel
        logger.info(f"Channel '{channel.channel_type}' registered.")

    def get_channel(self, channel_type: str) -> Optional[BaseChannel]:
        """
        Retrieves a registered channel.
        """
        return self._channels.get(channel_type)

    def send(self, channel_type: str, message: str, recipient_id: str, context: Dict[str, Any] = None) -> bool:
        """
        Dispatches a message to the specified channel.
        """
        channel = self.get_channel(channel_type)
        if not channel:
            logger.error(f"Channel '{channel_type}' not registered.")
            return False
            
        if not channel.is_enabled():
            logger.warning(f"Channel '{channel_type}' is currently disabled.")
            return False
            
        try:
            # Merge recipient_id into context for adapters that need it in format_outgoing
            full_context = context or {}
            full_context["recipient_id"] = recipient_id
            
            formatted_payload = channel.format_outgoing(message, full_context)
            return channel.send(formatted_payload)
        except Exception as e:
            logger.error(f"Failed to send message via {channel_type}: {e}")
            return False

    def parse_incoming(self, channel_type: str, payload: Any) -> Dict[str, Any]:
        """
        Parses an incoming payload from a specific channel.
        """
        channel = self.get_channel(channel_type)
        if not channel:
            raise ValueError(f"Channel '{channel_type}' not registered.")
            
        return channel.parse_incoming(payload)
