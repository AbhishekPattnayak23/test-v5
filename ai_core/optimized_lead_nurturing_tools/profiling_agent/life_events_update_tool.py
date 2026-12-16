import os
import logging
import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool

# Using relative imports or adjusting sys.path might be tricky, so let's stick to absolute-style imports
# that assume 'services' is in the python path.
from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.timer import timeit
from utils.agent_logs import log_activity

# logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class EventDate(BaseModel):
    day: Optional[int] = None
    month: Optional[int] = None
    year: Optional[int] = None

class LifeEventInput(BaseModel):
    email: str = Field(..., description="Lead email address")
    type: str = Field(..., description="Type of life event (e.g., birthday, anniversary)")
    date: EventDate = Field(..., description="Structured date of the event. Do not hallucinate year if not provided.")
    subject: str = Field(..., description="Subject of the event (e.g., self, partner, child)")

class LifeEventResponse(BaseModel):
    tool_worked: bool
    message: str
    time_stamp: datetime

enterprise_knowledge = {
    "tool": "LifeEventsUpdateTool",
    "name": "LifeEventsUpdateTool",
    "function": "Updates life events like birthdays, anniversaries for a lead.",
    "enterprise_knowledge": {
        "enterprise_integration_knowledge": [
            {
                "description": "Database Integration",
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "uri": os.getenv("MONGO_URI", ""),
                    "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                    "collections": [
                        {
                            "lead_profile": "lead_profile"
                        }
                    ]
                }
            }
        ],
        "enterprise_inference_knowledge":[
            {
                "inference_description": "classes for type",
                "inference_context": {
                    "context": "whenever this tools determined the type of occasion it should only consider these classes."
                },
                "inference_values":{
                    "categprical":{
                        "birthday":"",
                        "anniversary":"",
                        "honeymoon":"",
                        "graduation":"",
                        "retirement":"",
                        "other":""
                    }
                }
            }

        ]
    }
}

class LifeEventsUpdateTool:
    
    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "LifeEventsUpdateTool"
        self.agent_object = agent_object
        
        # Access LLM if needed, though this tool is primarily logic and DB updates
        self.llm_client = agent_object.llm_client if agent_object else None

        self.ek = ep_knowledge or enterprise_knowledge
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])
        
        self.valid_types = []
        if self.ek_inference:
            inference_instance = self.ek_inference[0]
            inference_values = inference_instance.get("inference_values", {})
            # Handle potential typo 'categprical' from schema while supporting 'categorical'
            categorical = inference_values.get("categprical") or inference_values.get("categorical")
            if isinstance(categorical, dict):
                self.valid_types = [k.lower().strip() for k in categorical.keys() if k.strip()]
        
        self.db_config = next(
            (
                item.get("configuration", {})
                for item in self.ek_integration
                if item.get("type") == "database"
                and item.get("configuration", {}).get("db_type") == "mongo"
            ),
            None
        )
        
        self.lead_profile_collection = self._resolve_collection_names()
        self.mongo_service = None

        if self.db_config:
            try:
                self.mongo_service = MongoDBService(
                    self.db_config.get("uri"),
                    self.db_config.get("db_name")
                )
            except Exception as e:
                logger.warning(f"[{self.name}] MongoDB initialization failed: {e}")

        # Initialize LeadStateManager (Singleton)
        self.state_manager = LeadStateManager()

        # Expose as LangChain Tool
        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description=self.ek.get("function", "Updates life events for a lead."),
            args_schema=LifeEventInput
        )

    def _resolve_collection_names(self) -> str:
        lead_profile_collection = "lead_profile"
        if isinstance(self.db_config, dict):
            collections = self.db_config.get("collections")
            if isinstance(collections, list) and len(collections) > 0:
                lead_profile_collection = collections[0].get("lead_profile", lead_profile_collection)
        return lead_profile_collection

    @timeit(step_name="Life Events Update Tool", timing_type="Run")
    def run(self, email: str, type: str, date: EventDate, subject: str) -> LifeEventResponse:
        """
        Updates life events in the lead's behavioral profile using a structured date.
        If an event of the same type and subject exists, it updates the date.
        """
        try:
            date_dict = date.model_dump()
            logger.info(f"[{self.name}] Processing life event for {email}: {type} on {date_dict} for {subject}")
            
            if not email:
                raise ValueError("Lead email is required")
            
            # Use configured types if available, else fallback to defaults
            if not self.valid_types:
                self.valid_types = ["birthday", "anniversary", "honeymoon", "graduation", "retirement", "other"]

            event_type = type.lower().strip()
            if event_type not in self.valid_types:
                logger.warning(f"[{self.name}] Received non-standard event type: {type}. Allowed: {self.valid_types}")
                # For safety, if user says "only these classes", we might want to skip or map to 'other'
                if "other" in self.valid_types:
                    event_type = "other"
                else:
                    return LifeEventResponse(
                        tool_worked=False,
                        message=f"Invalid event type '{type}'. Allowed types are: {', '.join(self.valid_types)}",
                        time_stamp=datetime.now(timezone.utc)
                    )

            if self.mongo_service and self.lead_profile_collection:
                # 1. Fetch current lead data to check for existing events
                lead_data = self.mongo_service.find_one(self.lead_profile_collection, {"lead_email": email}) or {}
                behavioral_profile = lead_data.get("behavioral_profile", {})
                life_events = behavioral_profile.get("life_events", [])

                # 2. Check for existing event of same type and subject
                updated = False
                for event in life_events:
                    if event.get("type") == event_type and event.get("subject", "").lower() == subject.lower():
                        event["date"] = date_dict
                        event["last_updated"] = datetime.now(timezone.utc).isoformat()
                        updated = True
                        break
                
                if not updated:
                    # Add new event if no match was found
                    new_event = {
                        "type": event_type,
                        "date": date_dict,
                        "subject": subject,
                        "last_updated": datetime.now(timezone.utc).isoformat()
                    }
                    life_events.append(new_event)

                # 3. Update the whole list in MongoDB
                update_query = {
                    "$set": {
                        "behavioral_profile.life_events": life_events,
                        "behavioral_profile.last_updated": datetime.now(timezone.utc).isoformat()
                    }
                }
                
                self.mongo_service.update_one(
                    self.lead_profile_collection,
                    {"lead_email": email},
                    update_query,
                    upsert=True
                )
                
                # Invalidate cache
                self.state_manager.invalidate_lead(email)
                msg = f"Successfully {'updated' if updated else 'added'} life event '{event_type}' for '{subject}'."
                logger.info(f"[{self.name}] {msg}")

                result = LifeEventResponse(
                    tool_worked=True,
                    message=msg,
                    time_stamp=datetime.now(timezone.utc)
                )

                # Log success
                log_activity(
                    mongo_service=self.mongo_service,
                    lead_id=email,
                    agent_name=self.name,
                    action_type="LIFE_EVENTS_UPDATE",
                    status="SUCCESS",
                    message=msg,
                    details={
                        "type": type,
                        "date": date_dict,
                        "subject": subject
                    }
                )

                return result
            else:
                raise Exception("MongoDB service not initialized or collection name missing.")

        except Exception as e:
            logger.error(f"[{self.name}] Error during execution: {e}")
            # Log failure
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="LIFE_EVENTS_UPDATE",
                status="FAILURE",
                message=str(e),
                details={"type": type, "subject": subject}
            )

            return LifeEventResponse(
                tool_worked=False,
                message=str(e),
                time_stamp=datetime.now(timezone.utc)
            )
