import logging
from fastapi import HTTPException
from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager

logger = logging.getLogger(__name__)
state_manager = LeadStateManager()

class AgentAnalyticsService:
    @staticmethod
    async def get_agent_logs(email: str, agent: str, mongo_service: MongoDBService):
        try:
            email = email.strip().lower() if email else "anonymous"
            agent_filter = agent if agent else "all"
            
            # 1. Check Cache
            cache_key = f"api_cache:agent_logs:{email}:{agent_filter}"
            cached_data = state_manager.get(cache_key)
            if cached_data:
                return cached_data

            logger.info(f"Fetching agent logs for lead_id: {email} (Agent: {agent_filter})")
            db_query = {"lead_id": email}
            log_doc = mongo_service.find_one("agent_logs", db_query)
            
            if not log_doc:
                result = {"lead_id": email, "timestamp": None, "logs": []}
            else:
                if "_id" in log_doc:
                    log_doc["_id"] = str(log_doc["_id"])

                if agent:
                    log_doc["logs"] = [log for log in log_doc["logs"] if log.get("agent") == agent]
                
                result = log_doc
            
            # 2. Store in Cache (10 minutes TTL)
            state_manager.set(cache_key, result, ttl=600)
            return result

        except Exception as e:
            logger.error(f"Error fetching agent logs for {email}: {e}")
            raise HTTPException(status_code=500, detail=str(e))
