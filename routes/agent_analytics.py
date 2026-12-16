from fastapi import APIRouter, Depends
from data_connectors.mongo_service import MongoDBService
import os
from dotenv import load_dotenv
import logging
from models.agent_analytics import AgentLogsQuery, AgentLogsResponse
from api_services.agent_analytics import AgentAnalyticsService

load_dotenv()

logger = logging.getLogger(__name__)

router = APIRouter()

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)
    
@router.get("/agent-logs", response_model=AgentLogsResponse)
async def get_agent_logs(
    query: AgentLogsQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Fetches raw execution logs from the Agent (Mongo agent_logs collection).
    """
    return await AgentAnalyticsService.get_agent_logs(query.email, query.agent, mongo_service)
