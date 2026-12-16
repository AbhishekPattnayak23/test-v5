import os
import logging
import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool

from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.timer import timeit
from utils.agent_logs import log_activity

# logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class PreferenceItem(BaseModel):
    category: str = Field(..., description="Preference category (e.g., flight_class, accommodation, communication_channel)")
    value: Any = Field(..., description="The value to set or add for this preference category.")

class PreferenceUpdateInput(BaseModel):
    email: str = Field(..., description="Lead email address")
    information: List[PreferenceItem] = Field(..., description="List of preferences to update")

class PreferenceUpdateResponse(BaseModel):
    tool_worked: bool
    message: str
    time_stamp: datetime

enterprise_knowledge = {
    "tool": "PreferenceUpdateTool",
    "name": "PreferenceUpdateTool",
    "function": "Captures and updates core user preferences: flight class, accommodation type, communication channel, destination types (e.g., safari, beach, pleasant), travel style (e.g., adventure, luxury), and pace. Essential for building comprehensive behavioral profiles and enabling hyper-personalized recommendations.",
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
                "inference_description": "classes for field",
                "inference_context": {
                    "context": "whenever this tools determined the field of occasion it should only consider these classes."
                },
                "inference_values":{
                    "categorical": {
                        "flight_class": "",
                        "accommodation": "",
                        "communication_channel": "",
                        "destination_type": "",
                        "travel_style": "",
                        "pace": ""
                    }
                }
            }
        ]
    }
}

class PreferenceUpdateTool:
    
    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "PreferenceUpdateTool"
        self.agent_object = agent_object
        self.llm_client = agent_object.llm_client if agent_object else None

        self.ek = ep_knowledge or enterprise_knowledge
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])

        self.valid_categories = []
        if self.ek_inference:
            inference_instance = self.ek_inference[0]
            inference_values = inference_instance.get("inference_values", {})
            categorical = inference_values.get("categprical") or inference_values.get("categorical")
            if isinstance(categorical, dict):
                # Filter out empty string keys which might appear in placeholders
                self.valid_categories = [k.lower().strip() for k in categorical.keys() if k.strip()]
        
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

        self.state_manager = LeadStateManager()

        # Expose as LangChain Tool
        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description=self.ek.get("function", "Updates user preferences for a lead."),
            args_schema=PreferenceUpdateInput
        )

    def _resolve_collection_names(self) -> str:
        lead_profile_collection = "lead_profile"
        if isinstance(self.db_config, dict):
            collections = self.db_config.get("collections")
            if isinstance(collections, list) and len(collections) > 0:
                lead_profile_collection = collections[0].get("lead_profile", lead_profile_collection)
        return lead_profile_collection

    @timeit(step_name="Preference Update Tool", timing_type="Run")
    def run(self, email: str, information: List[PreferenceItem]) -> Dict[str, Any]:
        """
        Updates multiple preference categories for a lead in MongoDB.
        Stores a history of values with timestamps to track changes.
        """
        try:
            if not email:
                raise ValueError("Lead email is required")
            
            if not information:
                raise ValueError("Information list is empty")

            logger.info(f"[{self.name}] Processing {len(information)} preference updates for {email}")
            
            if not self.mongo_service or not self.lead_profile_collection:
                 raise Exception("MongoDB service not initialized.")

            # 1. Fetch current lead state once
            lead_query = {"lead_email": email}
            lead_doc = self.mongo_service.find_one(self.lead_profile_collection, lead_query) or {}
            behavioral_profile = lead_doc.get("behavioral_profile", {})
            preferences = behavioral_profile.get("preferences", {})

            if not self.valid_categories:
                self.valid_categories = ["flight_class", "accommodation", "communication_channel", "destination_type", "travel_style", "pace"]

            applied_categories = []
            
            for item in information:
                category = item.category
                value = item.value
                
                # Standardize
                pref_category = category.lower().strip()
                
                # Removed hard validation check here to allow dynamic tracking 
                # (e.g. LLM can natively invent categories like 'travel_interest')

                # 2. Get existing history for this category
                existing_history = preferences.get(pref_category, [])
                
                if not isinstance(existing_history, list):
                    existing_history = [{"value": existing_history, "timestamp": datetime.now(timezone.utc).isoformat()}]
                
                processed_history = []
                for h_item in existing_history:
                    if isinstance(h_item, dict) and "value" in h_item:
                        processed_history.append(h_item)
                    else:
                        processed_history.append({"value": h_item, "timestamp": datetime.now(timezone.utc).isoformat()})

                # 3. Add new entries
                new_vals = value if isinstance(value, list) else [value]
                for v in new_vals:
                    last_val = processed_history[-1].get("value") if processed_history else None
                    if v != last_val:
                        processed_history.append({
                            "value": v,
                            "timestamp": datetime.now(timezone.utc).isoformat()
                        })
                
                preferences[pref_category] = processed_history
                applied_categories.append(pref_category)

            if not applied_categories:
                return PreferenceUpdateResponse(
                    tool_worked=False,
                    message="No valid categories were provided for update.",
                    time_stamp=datetime.now(timezone.utc)
                )

            # 4. Save entire preference block back
            preferences["last_updated"] = datetime.now(timezone.utc).isoformat()
            update_query = {
                "$set": {
                    "behavioral_profile.preferences": preferences
                }
            }

            self.mongo_service.update_one(
                self.lead_profile_collection,
                lead_query,
                update_query,
                upsert=True
            )
            
            # Invalidate cache
            self.state_manager.invalidate_lead(email)
            
            msg = f"Successfully updated categories: {', '.join(applied_categories)}"
            logger.info(f"[{self.name}] {msg}")

            # Log activity
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="PREFERENCE_UPDATE",
                status="SUCCESS",
                message=msg,
                details={"updates": [vars(i) for i in information]}
            )

            return PreferenceUpdateResponse(
                tool_worked=True,
                message=msg,
                time_stamp=datetime.now(timezone.utc)
            ).model_dump()

        except Exception as e:
            logger.error(f"[{self.name}] Error during execution: {e}")
            # Log failure
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="PREFERENCE_UPDATE",
                status="FAILURE",
                message=str(e),
                details={"updates": [vars(i) for i in information] if 'information' in locals() else {}}
            )

            return PreferenceUpdateResponse(
                tool_worked=False,
                message=str(e),
                time_stamp=datetime.now(timezone.utc)
            ).model_dump()
