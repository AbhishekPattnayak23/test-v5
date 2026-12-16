import os
import logging
from datetime import datetime
from data_connectors.mongo_service import MongoDBService

logger = logging.getLogger(__name__)

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

def log_activity(mongo_service, lead_id, agent_name, action_type, status, message, details=None):
    try:
        now = datetime.utcnow().isoformat()
        log_entry = {
            "agent": agent_name,
            "action_type": action_type,
            "status": status,
            "message": message,
            "details": details or {}
        }
        mongo_service.update_one(
            "agent_logs",
            {"lead_id": lead_id},
            {
                "$set": {"timestamp": now},
                "$push": {"logs": log_entry}
            },
            upsert=True
        )
    except Exception as e:
        logger.error(f"Failed to log activity: {str(e)}")