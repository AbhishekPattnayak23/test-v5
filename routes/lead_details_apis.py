from fastapi import APIRouter, Depends, Query
from data_connectors.mongo_service import AsyncMongoDBService
import os
from dotenv import load_dotenv
import logging
from api_services.lead_details_apis import LeadDetailsService

load_dotenv()

logger = logging.getLogger(__name__)

router = APIRouter()

def get_async_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return AsyncMongoDBService(uri, db_name)

@router.get("/leads/{lead_id}/full-details")
async def get_lead_full_details(
    lead_id: str,
    trip_id: str = Query(None),
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Returns the complete structured lead details page for a specific lead and trip.
    """
    return await LeadDetailsService.get_full_details(lead_id, trip_id, mongo_service)
