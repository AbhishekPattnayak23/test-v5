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

class BehaviorSignalUpdateInput(BaseModel):
    email: str = Field(..., description="Lead email address")

class BehaviorSignalUpdateResponse(BaseModel):
    tool_worked: bool
    message: str
    updated_signals: Dict[str, Any]
    time_stamp: datetime

# Default configuration for standalone usage/fallback
enterprise_knowledge = {
    "tool": "BehavioralSignalUpdateTool",
    "name": "BehavioralSignalUpdateTool",
    "function": "Fetches raw behavioral signals for a lead and updates their behavioral profile.",
    "enterprise_knowledge": {
        "enterprise_integration_knowledge": [
            {
                "description": "Source database for behavioral signals",
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "uri": os.getenv("MONGO_URI", ""),
                    "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                    "collections": [
                        {
                            "behavioral_signals": "lead_dynamics"
                        }
                    ]
                }
            },
            {
                "description": "Target database for lead profile",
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
        ]
    }
}

class BehaviorSignalUpdateTool:
    
    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "BehavioralSignalUpdateTool"
        self.agent_object = agent_object
        self.llm_client = agent_object.llm_client if agent_object else None

        self.ek = ep_knowledge or enterprise_knowledge
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])

        # Filter database configurations
        self.db_configs = [
            item.get("configuration", {}) 
            for item in self.ek_integration 
            if item.get("type") == "database"
        ]

        # Identify Source (Behavioral Signals) and Target (Lead Profile)
        self.source_config = None
        self.target_config = None

        for conf in self.db_configs:
            collections = conf.get("collections", [])
            if collections and isinstance(collections, list):
                col_item = collections[0]
                if "behavioral_signals" in col_item:
                    self.source_config = conf
                if "lead_profile" in col_item:
                    self.target_config = conf

        # Resolve services
        self.source_service = None
        self.target_service = None

        if self.source_config:
            self.source_service = MongoDBService(
                self.source_config.get("uri"),
                self.source_config.get("db_name")
            )
        
        if self.target_config:
            self.target_service = MongoDBService(
                self.target_config.get("uri"),
                self.target_config.get("db_name")
            )

        self.state_manager = LeadStateManager()

        # Expose as LangChain Tool
        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description=self.ek.get("function", "Updates behavioral signals for a lead based on external activity logs."),
            args_schema=BehaviorSignalUpdateInput
        )

    def _get_collection_name(self, config, key):
        if config and "collections" in config:
            cols = config["collections"]
            if isinstance(cols, list) and len(cols) > 0:
                return cols[0].get(key)
        return key

    @timeit(step_name="Behavioral Signal Update Tool", timing_type="Run")
    def run(self, email: str) -> BehaviorSignalUpdateResponse:
        """
        Synchronizes behavioral signals from the signals database to the lead profile behavioral profile.
        """
        try:
            logger.info(f"[{self.name}] Syncing behavioral signals for {email}")
            
            if not email:
                raise ValueError("Lead email is required")

            if not self.source_service or not self.target_service:
                raise Exception("Databases for source/target not correctly configured in tool EK.")

            source_col = self._get_collection_name(self.source_config, "behavioral_signals")
            target_col = self._get_collection_name(self.target_config, "lead_profile")

            # 1. Fetch Signals from Source
            signals_doc = self.source_service.find_one(source_col, {"lead_email": email})
            
            if not signals_doc:
                res = BehaviorSignalUpdateResponse(
                    tool_worked=True,
                    message=f"No new behavioral signals found for {email}.",
                    updated_signals={},
                    time_stamp=datetime.now(timezone.utc)
                )

                # Log success (no signals found is still a successful execution)
                log_activity(
                    mongo_service=self.target_service,
                    lead_id=email,
                    agent_name=self.name,
                    action_type="BEHAVIOR_SIGNAL_UPDATE",
                    status="SUCCESS",
                    message=res.message,
                    details={"signals_found": False}
                )

                return res

            # 2. Filter for only the requested fields
            allowed_fields = [
                "booking_frequency", 
                "advance_purchase_window", 
                "historical_spending", 
                "response_latency_in_seconds"
            ]
            
            filtered_signals = {
                k: v for k, v in signals_doc.items() 
                if k in allowed_fields
            }

            if not filtered_signals:
                return BehaviorSignalUpdateResponse(
                    tool_worked=True,
                    message=f"No relevant behavioral signals (freq, window, spending, latency) found for {email}.",
                    updated_signals={},
                    time_stamp=datetime.now(timezone.utc)
                )

            # 3. Update Lead Profile
            update_query = {
                "$set": {
                    "behavioral_profile.behavioral_signals": filtered_signals,
                    "behavioral_profile.last_updated": datetime.now(timezone.utc).isoformat()
                }
            }

            self.target_service.update_one(
                target_col,
                {"lead_email": email},
                update_query,
                upsert=True
            )

            # Invalidate state
            self.state_manager.invalidate_lead(email)
            
            logger.info(f"[{self.name}] Successfully updated behavioral signals for {email}")

            res = BehaviorSignalUpdateResponse(
                tool_worked=True,
                message="Behavioral signals synchronized successfully.",
                updated_signals=signals_doc,
                time_stamp=datetime.now(timezone.utc)
            )

            # Log success
            log_activity(
                mongo_service=self.target_service,
                lead_id=email,
                agent_name=self.name,
                action_type="BEHAVIOR_SIGNAL_UPDATE",
                status="SUCCESS",
                message=res.message,
                details={"signals_count": len(filtered_signals)}
            )

            return res

        except Exception as e:
            logger.error(f"[{self.name}] Error during execution: {e}")
            # Log failure
            if self.target_service:
                log_activity(
                    mongo_service=self.target_service,
                    lead_id=email,
                    agent_name=self.name,
                    action_type="BEHAVIOR_SIGNAL_UPDATE",
                    status="FAILURE",
                    message=str(e)
                )

            return BehaviorSignalUpdateResponse(
                tool_worked=False,
                message=str(e),
                updated_signals={},
                time_stamp=datetime.now(timezone.utc)
            )
