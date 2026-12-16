#similar to nurturing_utils.py - uses shared mongo service to reduce latency

import os
import json
import logging
import uuid
import copy
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from ai_core.core_agents.agent import Agent, lead_nurturing_tools
from utils.genai_services import llm, client as instructor_client
from data_connectors.mongo_service import MongoDBService

from utils.pattern_manager import build_dynamic_schema
from enterprise_knowledge_schemas.nurturing_agent import OPTIMIZED_NURTURING_SCHEMA
from enterprise_knowledge_schemas.email_agent import OPTIMIZED_EMAIL_AGENT_SCHEMA
from enterprise_knowledge_schemas.engagement_agent import ENGAGEMENT_AGENT_SCHEMA

logger = logging.getLogger(__name__)

def sanitize_for_json(data: Any) -> Any:
    if isinstance(data, list):
        return [sanitize_for_json(item) for item in data]
    if isinstance(data, dict):
        return {k: sanitize_for_json(v) for k, v in data.items() if k != "_id"}
    
    if hasattr(data, "__str__") and data.__class__.__name__ == "ObjectId":
        return str(data)
    if isinstance(data, datetime):
        return data.isoformat()
    return data

# Shared MongoDB service to avoid repeated pings/handshakes
_mongo_service = None

def get_shared_mongo():
    global _mongo_service
    if _mongo_service is None:
        uri = os.getenv("MONGO_URI", "")
        db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
        if uri:
            _mongo_service = MongoDBService(uri, db_name)
    return _mongo_service

def get_lead_interactions(email: str, channel: str, limit: int = 20, session_id: Optional[str] = None) -> list:
    """
    Optimized fetch from lead_interactions collection.
    Removed redundant create_index call.
    """
    try:
        mongo = get_shared_mongo()
        if not mongo: return []
        
        # Index creation removed from here (should be done once at startup)
        
        query = {"lead_id": email, "channel": channel}
        if session_id:
            query["session_id"] = session_id
            
        interactions = mongo.find(
            "lead_interactions", 
            query, 
            sort=[("user_message_timestamp", -1)],
            limit=limit
        )
        
        history = []
        for interaction in reversed(interactions):
            if interaction.get("user_message"):
                history.append({"role": "user", "content": interaction["user_message"]})
            if interaction.get("system_message"):
                history.append({"role": "assistant", "content": interaction["system_message"]})
        
        return history
    except Exception as e:
        logger.error(f"Failed to fetch interactions from mongo: {e}")
    return []

def get_lead_profile(email: str) -> dict:
    try:
        mongo = get_shared_mongo()
        if not mongo: return {}
        
        profile = mongo.find_one("lead_profile", {"lead_email": email}) or {}
        personal_information = profile.get("personal_information", {})
        behavioral_information = profile.get("behavioral_information", {})
        
        travel_profile = mongo.find_one("lead_travel_profile", {"lead_id": email}) or {}
        if not travel_profile and "travel_profile" in profile:
             travel_profile = profile.get("travel_profile", {})
        
        recommended_plans_doc = mongo.find_one("lead_recommended_plans", {"lead_id": email}) or {}
        recommended_plans = recommended_plans_doc.get("plans", [])
        if not recommended_plans and "recommended_plans" in profile:
            recommended_plans = profile.get("recommended_plans", [])
        
        recommended_plans = recommended_plans[-3:]
        history = travel_profile.get("trip_history", [])
        filtered_travel_profile = {
            "active_trip": travel_profile.get("active_trip", {}),
            "trip_history": history[-2:] if isinstance(history, list) else []
        }

        lead_state = {
            "personal_information": personal_information,
            "behavioral_information": behavioral_information,
            "travel_profile": filtered_travel_profile,
            "recommended_plans": recommended_plans
        }
        
        return sanitize_for_json(lead_state)
    except Exception as e:
        logger.error(f"Failed to fetch profile from mongo: {e}")
    return {}
