#similar to agent_logs.py - here we use backgroun logging to reduce latency

import os
import logging
import concurrent.futures
from datetime import datetime, timezone
from data_connectors.mongo_service import MongoDBService

logger = logging.getLogger(__name__)

# Shared executor for background logging
executor = concurrent.futures.ThreadPoolExecutor(max_workers=5)

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

def log_activity(mongo_service, lead_id, agent_name, action_type, status, message, details=None):
    """
    Logs activity to MongoDB in the background.
    """
    try:
        now = datetime.now(timezone.utc).isoformat()
        log_entry = {
            "agent": agent_name,
            "action_type": action_type,
            "status": status,
            "message": message,
            "details": details or {}
        }
        
        # Fire and forget using the thread pool
        executor.submit(
            _perform_db_log,
            mongo_service,
            lead_id,
            log_entry,
            now
        )
        
    except Exception as e:
        logger.error(f"Failed to submit background log activity: {str(e)}")

def _perform_db_log(mongo_service, lead_id, log_entry, now):
    try:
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
        logger.error(f"Background logging failed: {str(e)}")
