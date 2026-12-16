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

class PersonalInfoItem(BaseModel):
    field: str = Field(..., description="The field to update (e.g., first_name, last_name, phone, location, job_title, company)")
    value: Any = Field(..., description="The new value for the field.")

class PersonalInfoInput(BaseModel):
    email: str = Field(..., description="Lead email address")
    information: List[PersonalInfoItem] = Field(..., description="List of personal info updates")
    

class PersonalInfoResponse(BaseModel):
    tool_worked: bool
    message: str
    time_stamp: datetime

enterprise_knowledge = {
    "tool": "PersonalInfoUpdateTool",
    "name": "PersonalInfoUpdateTool",
    "function": "Updates personal information for a lead like name, phone, location, job, etc.",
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
                    "categprical":{
                        "first_name":"",
                        "last_name":"",
                        "phone_number":"",
                        "location":"",
                        "martial_status":"",
                        "gender":"",
                    }
                }
            }
        ]
    }
}

class PersonalInfoUpdateTool:
    
    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "PersonalInfoUpdateTool"
        self.agent_object = agent_object
        self.llm_client = agent_object.llm_client if agent_object else None

        self.ek = ep_knowledge or enterprise_knowledge
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])

        self.valid_fields = []
        if self.ek_inference:
            inference_instance = self.ek_inference[0]
            inference_values = inference_instance.get("inference_values", {})
            categorical = inference_values.get("categprical") or inference_values.get("categorical")
            if isinstance(categorical, dict):
                self.valid_fields = [k.lower().strip() for k in categorical.keys() if k.strip()]
        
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
            description=self.ek.get("function", "Updates personal information for a lead."),
            args_schema=PersonalInfoInput
        )

    def _resolve_collection_names(self) -> str:
        lead_profile_collection = "lead_profile"
        if isinstance(self.db_config, dict):
            collections = self.db_config.get("collections")
            if isinstance(collections, list) and len(collections) > 0:
                lead_profile_collection = collections[0].get("lead_profile", lead_profile_collection)
        return lead_profile_collection

    @timeit(step_name="Personal Info Update Tool", timing_type="Run")
    def run(self, email: str, information: List[PersonalInfoItem]) -> Dict[str, Any]:
        """
        Updates basic lead information in the lead profile for multiple fields.
        """
        try:
            if not email:
                raise ValueError("Lead email is required")
            
            if not information:
                raise ValueError("Information list is empty")

            logger.info(f"[{self.name}] Processing {len(information)} updates for {email}")
            
            # 1. Prepare Update Object
            update_data = {}
            applied_fields = []
            
            # Map for field standardization
            field_map = {
                "name": "first_name",
                "phone": "phone_number",
                "job": "job_title",
                "company": "company_name"
            }

            if not self.valid_fields:
                self.valid_fields = ["first_name", "last_name", "phone_number", "location", "job_title", "company_name"]

            for item in information:
                field = item.field
                value = item.value
                
                # Standardize
                target_field = field.lower().strip()
                mapped_field = field_map.get(target_field, target_field)

                if mapped_field in self.valid_fields:
                    update_data[f"personal_information.{mapped_field}"] = value
                    applied_fields.append(mapped_field)
                else:
                    logger.warning(f"[{self.name}] Skipping invalid field: {field}")

            if not update_data:
                return PersonalInfoResponse(
                    tool_worked=False,
                    message="No valid fields were provided for update.",
                    time_stamp=datetime.now(timezone.utc)
                )

            # 2. Execute DB Update
            if self.mongo_service and self.lead_profile_collection:
                update_data["personal_information.last_updated"] = datetime.now(timezone.utc).isoformat()
                
                self.mongo_service.update_one(
                    self.lead_profile_collection,
                    {"lead_email": email},
                    {"$set": update_data},
                    upsert=True
                )
                
                # Invalidate state
                self.state_manager.invalidate_lead(email)
                
                msg = f"Successfully updated fields: {', '.join(applied_fields)}"
                logger.info(f"[{self.name}] {msg}")

                # Log activity
                log_activity(
                    mongo_service=self.mongo_service,
                    lead_id=email,
                    agent_name=self.name,
                    action_type="PERSONAL_INFO_UPDATE",
                    status="SUCCESS",
                    message=msg,
                    details={"updates": update_data}
                )

                return PersonalInfoResponse(
                    tool_worked=True,
                    message=msg,
                    time_stamp=datetime.now(timezone.utc)
                ).model_dump()
            else:
                raise Exception("MongoDB service not initialized.")

        except Exception as e:
            logger.error(f"[{self.name}] Error during execution: {e}")
            # Log failure
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="PERSONAL_INFO_UPDATE",
                status="FAILURE",
                message=str(e),
                details={"updates": [vars(i) for i in information] if 'information' in locals() else {}}
            )

            return PersonalInfoResponse(
                tool_worked=False,
                message=str(e),
                time_stamp=datetime.now(timezone.utc)
            ).model_dump()
