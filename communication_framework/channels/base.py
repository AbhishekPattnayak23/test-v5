from abc import ABC, abstractmethod
from typing import Any, Dict

class BaseChannel(ABC):
    """
    Abstract Base Class for all communication channels.
    """
    
    def __init__(self, channel_type: str):
        self.channel_type = channel_type

    @abstractmethod
    def parse_incoming(self, payload: Any) -> Dict[str, Any]:
        """
        Transforms vendor-specific incoming data into a unified internal format.
        """
        pass

    @abstractmethod
    def format_outgoing(self, message: str, context: Dict[str, Any] = None) -> Any:
        """
        Formats the AI response into the specific structure required by the channel.
        """
        pass

    @abstractmethod
    def send(self, payload: Any) -> bool:
        """
        Executes the actual transport/delivery of the message.
        """
        pass

    @abstractmethod
    def is_enabled(self) -> bool:
        """
        Checks if the channel is enabled.
        """
        pass
