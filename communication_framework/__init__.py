from .config_service import ConfigService
from .manager import ChannelManager
from .channels import BaseChannel, EmailChannel, ChatChannel, WhatsAppChannel

# Singleton instance of the manager
channel_manager = ChannelManager()

# Initialize with standard channels
channel_manager.register_channel(EmailChannel())
channel_manager.register_channel(ChatChannel())
channel_manager.register_channel(WhatsAppChannel())
