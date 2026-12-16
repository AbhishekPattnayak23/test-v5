import os
import logging
from azure.identity import DefaultAzureCredential
from azure.keyvault.secrets import SecretClient

logger = logging.getLogger(__name__)

class AzureKeyVaultService:
    """
    Service to interact with Azure Key Vault.
    """
    def __init__(self, vault_url: str = None):
        self.vault_url = vault_url or os.getenv("AZURE_KEYVAULT_URL")
        self.client = None
        
        if self.vault_url:
            try:
                self.credential = DefaultAzureCredential()
                self.client = SecretClient(vault_url=self.vault_url, credential=self.credential)
                logger.info(f"Azure Key Vault client initialized for {self.vault_url}")
            except Exception as e:
                logger.error(f"Failed to initialize Azure Key Vault client: {e}")
        else:
            logger.warning("AZURE_KEYVAULT_URL not provided. AzureKeyVaultService will not be functional.")

    def get_secret(self, secret_name: str) -> str:
        """
        Fetches a secret from Azure Key Vault.
        """
        if not self.client:
            logger.error("Azure Key Vault client is not initialized.")
            return None
            
        try:
            # Azure Key Vault secret names only allow alphanumeric and dashes
            sanitized_name = secret_name.replace("_", "-")
            secret = self.client.get_secret(sanitized_name)
            return secret.value
        except Exception as e:
            logger.error(f"Error fetching secret '{secret_name}' from Key Vault: {e}")
            return None
