import os
import logging
from fastapi import APIRouter, Depends
from email_read import GmailMailboxReader
from data_connectors.mongo_service import MongoDBService
from api_services.email_integration import EmailIntegrationService

logger = logging.getLogger(__name__)

router = APIRouter()

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

def get_gmail_reader():
    token_path = os.path.abspath("token.pickle")
    return GmailMailboxReader(token_path)

@router.get("/sync_email_replies")
async def sync_email_replies(
    mongo_service: MongoDBService = Depends(get_mongo_service),
    gmail_reader: GmailMailboxReader = Depends(get_gmail_reader)
):
    """
    Syncs email replies via API call.
    """
    return await EmailIntegrationService.sync_email_replies(mongo_service, gmail_reader)
