import os
import uuid
import logging
from typing import Optional, List, Dict, Any
from fastapi import HTTPException

from utils.lead_state import LeadStateManager
from utils.nurturing_utils import get_lead_interactions
from data_connectors.mongo_service import MongoDBService

logger = logging.getLogger(__name__)
state_manager = LeadStateManager()

class SessionService:
    @staticmethod
    async def create_session(email: str):
        """Generates a new session ID for the lead."""
        new_id = str(uuid.uuid4())
        return {"status": "success", "session_id": new_id, "email": email}

    @staticmethod
    async def list_sessions(email: str):
        """Lists all unique sessions for the lead from the database."""
        try:
            uri = os.getenv("MONGO_URI", "")
            db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
            mongo = MongoDBService(uri, db_name)
            
            pipeline = [
                {"$match": {"lead_id": email, "session_id": {"$exists": True, "$ne": None}}},
                {"$sort": {"user_message_timestamp": 1}},
                {"$group": {
                    "_id": "$session_id",
                    "preview": {"$first": "$user_message"},
                    "last_updated": {"$last": "$user_message_timestamp"},
                    "started_at": {"$first": "$user_message_timestamp"}
                }},
                {"$sort": {"started_at": -1}}
            ]
            
            results = list(mongo.db["lead_interactions"].aggregate(pipeline))
            
            sessions = [
                {
                    "session_id": r["_id"],
                    "preview": r["preview"] or "Empty Session",
                    "last_updated": r["last_updated"].isoformat() if hasattr(r["last_updated"], "isoformat") else str(r["last_updated"]),
                    "started_at": r["started_at"]
                }
                for r in results
            ]
            
            return {"status": "success", "email": email, "sessions": sessions}
        except Exception as e:
            logger.exception(f"Failed to list sessions for {email}")
            raise HTTPException(status_code=500, detail=str(e))


    @staticmethod
    async def delete_session(email: str, session_id: str):
        """Removes a session from local state cache and MongoDB history."""
        try:
            # 1. Clear from State Manager (Cache)
            session_key = f"conversations_chat_{session_id}"
            lead_state = state_manager.get_lead_state(email) or {}
            if session_key in lead_state:
                del lead_state[session_key]
                state_manager.set_lead_state(email, lead_state)
                
            # 2. Clear from DB
            uri = os.getenv("MONGO_URI", "")
            db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
            mongo = MongoDBService(uri, db_name)
            mongo.db["lead_interactions"].delete_many({"lead_id": email, "session_id": session_id})
            
            return {"status": "success", "message": f"Session {session_id} deleted"}
        except Exception as e:
            logger.exception(f"Failed to delete session {session_id} for {email}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_history(email: str, session_id: str):
        """Fetches the full interaction history for a specific session."""
        history = get_lead_interactions(email, "chat", limit=50, session_id=session_id)
        return {
            "status": "success",
            "email": email,
            "session_id": session_id,
            "history": history
        }
