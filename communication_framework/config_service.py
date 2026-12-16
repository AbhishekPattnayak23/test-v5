import os
import logging
from .azure_keyvault_service import AzureKeyVaultService

logger = logging.getLogger(__name__)

class ConfigService:
    """
    Unified Configuration Service to handle parameter retrieval.
    Can toggle between .env (os.getenv) and Azure Key Vault.
    """
    
    # Flag to select configuration source
    # False = Use .env (os.getenv)
    # True = Use Azure Key Vault
    USE_AZURE_VAULT = os.getenv("USE_AZURE_VAULT", "False").lower() == "true"
    
    _kv_service = None

    @classmethod
    def _get_kv_service(cls):
        if cls._kv_service is None:
            cls._kv_service = AzureKeyVaultService()
        return cls._kv_service

    @classmethod
    def get_parameter(cls, key: str, default: str = None) -> str:
        """
        Retrieves a parameter based on the USE_AZURE_VAULT flag.
        """
        if cls.USE_AZURE_VAULT:
            logger.debug(f"Fetching '{key}' from Azure Key Vault")
            value = cls._get_kv_service().get_secret(key)
            return value if value is not None else default
        else:
            logger.debug(f"Fetching '{key}' from environment/.env")
            return os.getenv(key, default)

    @classmethod
    def is_channel_enabled(cls, channel_name: str) -> bool:
        """
        Checks if a specific channel is enabled in the configuration.
        """
        key = f"CHANNEL_{channel_name.upper()}_ENABLED"
        value = cls.get_parameter(key, "False")
        return value.lower() == "true"
