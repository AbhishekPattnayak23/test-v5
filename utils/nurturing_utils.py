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
from enterprise_knowledge_schemas.whatsapp_agent import OPTIMIZED_WHATSAPP_AGENT_SCHEMA

logger = logging.getLogger(__name__)

def sanitize_for_json(data: Any) -> Any:
    """
    Recursively sanitize dictionary or list to handle BSON ObjectIds, 
    datetimes and other non-JSON-serializable types.
    """
    if isinstance(data, list):
        return [sanitize_for_json(item) for item in data]
    if isinstance(data, dict):
        return {k: sanitize_for_json(v) for k, v in data.items() if k != "_id"}
    
    # Handle specific types
    if hasattr(data, "__str__") and data.__class__.__name__ == "ObjectId":
        return str(data)
    if isinstance(data, datetime):
        return data.isoformat()
    return data

from utils.lead_state import LeadStateManager
state_manager = LeadStateManager()

# AGENT CACHE
_nurturing_agents = {}
_email_nurturing_agents = {}
_engagement_agents = {}
_whatsapp_nurturing_agents = {}

def get_nurturing_agent(email: str):
    # 1. Fetch current profile state
    profile = get_lead_profile(email)
    
    # 2. Check if we need to initialize the agent
    cache_key = f"agent_nurturing:{email}"
    agent = state_manager.get(cache_key)
    
    if not agent:
        logger.info(f"Initializing NEW Agent for lead: {email}")
        lead_schema = copy.deepcopy(OPTIMIZED_NURTURING_SCHEMA)
        lead_schema["lead_id"] = email
        agent = Agent(
            llm=llm,
            agent_schema=lead_schema,
            instructor_client=instructor_client
        )
        state_manager.set(cache_key, agent, ttl=3600, local_only=True)
        
    return agent

def get_email_nurturing_agent(email: str):
    global _email_nurturing_agents
    cache_key = f"agent_email:{email}"
    agent = state_manager.get(cache_key)
    
    if not agent:
        logger.info(f"Initializing NEW Email Agent for lead: {email}")
        lead_schema = copy.deepcopy(OPTIMIZED_EMAIL_AGENT_SCHEMA)
        lead_schema["lead_id"] = email
        agent = Agent(
            llm=llm,
            agent_schema=lead_schema,
            instructor_client=instructor_client
        )
        state_manager.set(cache_key, agent, ttl=3600, local_only=True)
    return _email_nurturing_agents[email]

def get_whatsapp_nurturing_agent(email: str):
    global _whatsapp_nurturing_agents
    if email not in _whatsapp_nurturing_agents:
        logger.info(f"Initializing NEW WhatsApp Agent for lead: {email}")
        lead_schema = copy.deepcopy(OPTIMIZED_WHATSAPP_AGENT_SCHEMA)
        lead_schema["lead_id"] = email
        _whatsapp_nurturing_agents[email] = Agent(
            llm=llm,
            agent_schema=lead_schema,
            instructor_client=instructor_client
        )
    return _whatsapp_nurturing_agents[email]


def get_whatsapp_nurturing_agent(email: str):
    global _whatsapp_nurturing_agents
    if email not in _whatsapp_nurturing_agents:
        logger.info(f"Initializing NEW WhatsApp Agent for lead: {email}")
        lead_schema = copy.deepcopy(OPTIMIZED_WHATSAPP_AGENT_SCHEMA)
        lead_schema["lead_id"] = email
        _whatsapp_nurturing_agents[email] = Agent(
            llm=llm,
            agent_schema=lead_schema,
            instructor_client=instructor_client
        )
    return _whatsapp_nurturing_agents[email]


def get_engagement_agent(email: str):
    global _engagement_agents

    cache_key = f"agent_engagement:{email}"
    agent = state_manager.get(cache_key)
    
    if not agent:
        logger.info(f"Initializing NEW Engagement Agent for lead: {email}")
        lead_schema = copy.deepcopy(ENGAGEMENT_AGENT_SCHEMA)
        lead_schema["lead_id"] = email
        agent = Agent(
            llm=llm,
            agent_schema=lead_schema,
            instructor_client=instructor_client
        )
        state_manager.set(cache_key, agent, ttl=3600, local_only=True)
    return _engagement_agents[email]

def get_lead_interactions(email: str, channel: str, limit: int = 20, session_id: Optional[str] = None) -> list:
    """
    Fetch last N interactions from lead_interactions collection.
    """
    try:
        uri = os.getenv("MONGO_URI", "")
        db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
        if not uri: return []
        mongo = MongoDBService(uri, db_name)
        
        # Ensure Index exists for performance
        mongo.create_index("lead_interactions", [("lead_id", 1), ("user_message_timestamp", -1)])
        
        # Fetch individual interactions sorted by time descending
        query = {"lead_id": email, "channel": channel}
        if session_id:
            query["session_id"] = session_id
            
        interactions = mongo.find(
            "lead_interactions", 
            query, 
            sort=[("user_message_timestamp", -1)],
            limit=limit
        )
        
        # Convert to history format [{"role": "user", "content": "..."}, ...]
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

def save_lead_interaction(email: str, channel: str, user_msg: str, sys_msg: str, session_id: Optional[str] = None):
    """
    Save a single interaction document.
    """
    try:
        uri = os.getenv("MONGO_URI", "")
        db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
        if not uri: return
        mongo = MongoDBService(uri, db_name)
        
        interaction = {
            "lead_id": email,
            "channel": channel,
            "session_id": session_id,
            "user_message": user_msg,
            "user_message_timestamp": datetime.now(timezone.utc).isoformat(),
            "system_message": sys_msg,
            "system_message_timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        mongo.insert_one("lead_interactions", interaction)
    except Exception as e:
        logger.error(f"Failed to save interaction to mongo: {e}")

def get_lead_profile(email: str) -> dict:
    """
    Aggregates profile information from multiple fragmented collections.
    """
    try:
        uri = os.getenv("MONGO_URI", "")
        db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
        if not uri: return {}
        mongo = MongoDBService(uri, db_name)
        
        # 1. Fetch Core Profile
        profile = mongo.find_one("lead_profile", {"lead_email": email}) or {}
        personal_information = profile.get("personal_information", {})

        behavioral_information = profile.get("behavioral_information", {})
        
        # 2. Fetch Travel Profile
        travel_profile = mongo.find_one("lead_travel_profile", {"lead_id": email}) or {}
        if not travel_profile and "travel_profile" in profile:
             travel_profile = profile.get("travel_profile", {})
        
        # 3. Fetch Recommended Plans
        recommended_plans_doc = mongo.find_one("lead_recommended_plans", {"lead_id": email}) or {}
        recommended_plans = recommended_plans_doc.get("plans", [])
        if not recommended_plans and "recommended_plans" in profile:
            recommended_plans = profile.get("recommended_plans", [])
        
        # Truncate to last 4 plans to keep context window small
        recommended_plans = recommended_plans[-3:]

        # Filter Travel Profile: Only active_trip and last 4 history
        history = travel_profile.get("trip_history", [])
        filtered_travel_profile = {
            "active_trip": travel_profile.get("active_trip", {}),
            "trip_history": history[-2:] if isinstance(history, list) else []
        }

        # Construct Aggregated Object
        lead_state = {}
        lead_state["personal_information"] = personal_information
        lead_state["behavioral_information"] = behavioral_information
        lead_state["travel_profile"] = filtered_travel_profile
        lead_state["recommended_plans"] = recommended_plans
        
        return sanitize_for_json(lead_state)
    except Exception as e:
        logger.error(f"Failed to fetch profile from mongo: {e}")
    return {}

def get_lead_personal_info(email: str) -> dict:
    """
    Fetches only the personal information from the lead_profile collection.
    """
    try:
        uri = os.getenv("MONGO_URI", "")
        db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
        if not uri: return {}
        mongo = MongoDBService(uri, db_name)
        
        profile = mongo.find_one("lead_profile", {"lead_email": email}) or {}
        return sanitize_for_json(profile.get("personal_information", {}))
    except Exception as e:
        logger.error(f"Failed to fetch lead personal info for {email}: {e}")
    return {}

def get_trip_recommended_plans(trip_id: str) -> list:
    """
    Fetches the recommended plans based on the given trip_id.
    """
    if not trip_id:
        return []
    try:
        uri = os.getenv("MONGO_URI", "")
        db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
        if not uri: return []
        mongo = MongoDBService(uri, db_name)
        
        # Depending on schema, check if there's a document with this trip_id
        # Assuming lead_recommended_plans collection stores plans array
        doc = mongo.find_one("lead_recommended_plans", {"trip_id": trip_id})
        if doc and "plans" in doc:
            return sanitize_for_json(doc["plans"])
            
        # If schema is different, e.g., plans is an array containing trip_id
        doc = mongo.find_one("lead_recommended_plans", {"plans.trip_id": trip_id})
        if doc and "plans" in doc:
            # Filter the exact plan
            plans = [p for p in doc["plans"] if p.get("trip_id") == trip_id]
            return sanitize_for_json(plans)
            
        return []
    except Exception as e:
        logger.error(f"Failed to fetch recommended plans for trip {trip_id}: {e}")
    return []
