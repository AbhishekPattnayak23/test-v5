from fastapi import APIRouter, Depends
from data_connectors.mongo_service import AsyncMongoDBService
import os
from dotenv import load_dotenv
import logging
from api_services.dashboard_apis import DashboardLeadService

load_dotenv()

logger = logging.getLogger(__name__)

router = APIRouter()

def get_async_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return AsyncMongoDBService(uri, db_name)

@router.get("/dashboard/hot-leads")
async def get_hot_leads_dashboard(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Dashboard API: Returns Hot Leads with enriched AI insights and metrics.
    """
    return await DashboardLeadService.get_hot_leads_dashboard(mongo_service)

@router.get("/dashboard/high-prospects")
async def get_high_prospects_dashboard(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Dashboard API: Returns High Value Prospects (price > 200k) with enriched AI insights and metrics.
    """
    return await DashboardLeadService.get_high_prospects_dashboard(mongo_service)

@router.get("/dashboard/dropouts")
async def get_dropouts_dashboard(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Dashboard API: Returns Dropout Leads with enriched AI insights and metrics.
    """
    return await DashboardLeadService.get_dropouts_dashboard(mongo_service)

@router.get("/dashboard/inprogress-leads")
async def get_inprogress_leads_dashboard(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Dashboard API: Returns In-Progress Leads with enriched AI insights and metrics.
    """
    return await DashboardLeadService.get_inprogress_leads_dashboard(mongo_service)
