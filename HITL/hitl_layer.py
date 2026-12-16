import os
import json
import logging
import time
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv

from HITL.hitl_models import B2AgentInput, HitlReviewItem, SalespersonAction
from data_connectors.mongo_service import MongoDBService
from utils.nurturing_utils import get_lead_profile, get_trip_recommended_plans

logger = logging.getLogger(__name__)

# -----------------------------
# HITL ENTERPRISE KNOWLEDGE
# -----------------------------
HITL_ENTERPRISE_KNOWLEDGE = {
    "tool": "HITL_Layer",
    "name": "HITL Manager",
    "function": "Manages Human-in-the-Loop workflows for lead nurturing.",
    "enterprise_knowledge": {
        "enterprise_inference_knowledge": {
            "priority_mapping": {
                "Information Gap": "MEDIUM",
                "Ambiguity": "MEDIUM",
                "Sensitivity": "HIGH",
                "Safety & Compliance": "HIGH",
                "Operational Exception": "LOW",
                "Business Rule Override": "LOW"
            },
            "category_action_mapping": {
                "Information Gap": ["Clarify", "Msg Now"],
                "Ambiguity": ["Add Context", "Msg Now"],
                "Sensitivity": ["Review Now", "Call Now"],
                "Safety & Compliance": ["Review Now", "Call Now"],
                "Operational Exception": ["Retry", "Review Now"],
                "Business Rule Override": ["Override", "Review Now"]
            },
            "ui_actions_pool": [
                "Call Now",
                "Msg Now",
                "Clarify",
                "Add Context",
                "Review Now",
                "Retry",
                "Override",
                "Send Email",
                "Follow Up",
                "Meeting Request",
                "Approve Draft"
            ]
        },
        "enterprise_integration_knowledge": [
            {
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "uri": os.getenv("MONGO_URI", ""),
                    "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                    "collections": [{"hitl_queue": "hitl_queue"}]
                }
            }
        ]
    }
}

# -----------------------------
# HITL LAYER CLASS
# -----------------------------
class HITL_Layer:
    def __init__(self, ep_knowledge: Dict[str, Any]):
        self.name = "HITL_Layer_Manager"
        self.ep_knowledge = ep_knowledge
        
        ek_root = self.ep_knowledge.get("enterprise_knowledge", self.ep_knowledge)
        self.ek_integration = ek_root.get("enterprise_integration_knowledge", [])
        self.ek_inference = ek_root.get("enterprise_inference_knowledge", {})

        # DB Configuration
        self.db_config = next(
            (
                item.get("configuration", {})
                for item in self.ek_integration
                if isinstance(item, dict) and item.get("type") == "database"
                and item.get("configuration", {}).get("db_type") == "mongo"
            ),
            {}
        )
        
        # Priority Mapping and UI Actions Pool
        self.priority_mapping = self.ek_inference.get("priority_mapping", {})
        self.category_action_mapping = self.ek_inference.get("category_action_mapping", {})
        self.ui_actions_pool = self.ek_inference.get("ui_actions_pool", [])

        # Resolved collection name
        coll_cfg = {}
        collections = self.db_config.get("collections", [])
        if isinstance(collections, list) and collections:
            coll_cfg = collections[0] if isinstance(collections[0], dict) else {}
        self.hitl_queue_collection = str(coll_cfg.get("hitl_queue", "hitl_queue"))

        # Initialize Mongo Service
        load_dotenv()
        uri = str(self.db_config.get("uri", "") or os.getenv("MONGO_URI", ""))
        db_name = str(self.db_config.get("db_name", "") or os.getenv("MONGO_DB_NAME", ""))
        self.mongo_service = None
        if uri and db_name:
            try:
                self.mongo_service = MongoDBService(uri, db_name)
            except Exception as e:
                logger.warning(f"Failed to initialize MongoDBService in {self.name}: {e}")

    def _get_mongo(self) -> MongoDBService:
        if not self.mongo_service:
            raise Exception("Database configuration missing or service not initialized.")
        return self.mongo_service

    def enqueue_hitl_item(self, b2_data: B2AgentInput) -> str:
        """
        Enqueues an item for human review based on B2 agent input.
        """
        start_time = time.perf_counter()
        logger.info(f"[{self.name}] Enqueue HITL item started for lead_id: {b2_data.lead_id}")
        
        try:
            mongo = self._get_mongo()
            
            # Calculate priority based on category mapping from schema
            priority = self.priority_mapping.get(b2_data.category_code, "LOW")
            
            # Fetch Full Lead Profile
            lead_profile = get_lead_profile(b2_data.lead_id)
            lead_profile_str = json.dumps(lead_profile, default=str)
            
            # Fetch Recommended Plans
            recommended_plans = get_trip_recommended_plans(b2_data.trip_id)
            recommended_plans_str = json.dumps(recommended_plans, default=str)
            
            # Use UI actions provided in the B2 input
            ui_actions = b2_data.ui_actions
                
            item = {
                "lead_id": b2_data.lead_id,
                "trip_id": b2_data.trip_id,
                "category_code": b2_data.category_code,
                "priority": priority,
                "reason_string": b2_data.reason_string,
                "lead_personal_info": lead_profile_str,  # Now contains full profile
                "ai_suggested_info": f"Based on the reason: {b2_data.reason_string}\nRecommended Plans: {recommended_plans_str}",
                "preview": "Draft preview...",
                "contexts_snapshot": b2_data.contexts_snapshot,
                "ui_actions": ui_actions,
                "status": "PENDING",
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            
            inserted_id = mongo.insert_one(self.hitl_queue_collection, item)
            elapsed_time = time.perf_counter() - start_time
            logger.info(f"[{self.name}] Enqueued HITL item for lead {b2_data.lead_id} with ID {inserted_id}. Time taken: {elapsed_time:.4f}s")
            return inserted_id
        except Exception as e:
            elapsed_time = time.perf_counter() - start_time
            logger.error(f"[{self.name}] Failed to enqueue HITL item for lead {b2_data.lead_id} after {elapsed_time:.4f}s: {e}")
            raise

    def get_hitl_item(self, lead_id: str, trip_id: Optional[str] = None) -> Optional[HitlReviewItem]:
        """
        Retrieves a single pending item for a specific lead, optionally filtered by trip_id.
        """
        start_time = time.perf_counter()
        try:
            mongo = self._get_mongo()
            query = {"lead_id": lead_id, "status": "PENDING"}
            if trip_id:
                query["trip_id"] = trip_id
                
            item = mongo.find_one(self.hitl_queue_collection, query)
            
            if not item:
                elapsed_time = time.perf_counter() - start_time
                logger.info(f"[{self.name}] No pending HITL item found for lead {lead_id} (trip: {trip_id}). Time taken: {elapsed_time:.4f}s")
                return None
                
            result = HitlReviewItem(**item)
            elapsed_time = time.perf_counter() - start_time
            logger.info(f"[{self.name}] Retrieved HITL item for lead {lead_id}. Time taken: {elapsed_time:.4f}s")
            return result
        except Exception as e:
            elapsed_time = time.perf_counter() - start_time
            logger.error(f"[{self.name}] Failed to parse HITL queue item for lead {lead_id} after {elapsed_time:.4f}s: {e}")
            return None

    def process_salesperson_action(self, lead_id: str, action_data: SalespersonAction) -> bool:
        """
        Processes the action submitted by the salesperson.
        """
        start_time = time.perf_counter()
        trip_id = action_data.trip_id
        try:
            mongo = self._get_mongo()
            
            update_data = {
                "status": "RESOLVED",
                "reviewer_id": action_data.reviewer_id,
                "suggested_info": action_data.suggested_info,
                "preview": action_data.preview,
                "additional_details": action_data.additional_details,
                "reviewer_notes": action_data.reviewer_notes,
                "ui_action_taken": action_data.ui_action_taken,
                "resolved_at": datetime.now(timezone.utc).isoformat()
            }
            
            query = {"lead_id": lead_id, "status": "PENDING"}
            if trip_id:
                query["trip_id"] = trip_id
                
            modified_count = mongo.update_one(
                self.hitl_queue_collection,
                query,
                update_data
            )
            
            if modified_count == 0:
                elapsed_time = time.perf_counter() - start_time
                logger.warning(f"[{self.name}] No pending HITL item found for Lead: {lead_id} (trip: {trip_id}). Time taken: {elapsed_time:.4f}s")
                return False
                
            # Trigger placeholders
            if action_data.additional_details:
                self._trigger_b2_message_generator(lead_id, action_data.additional_details)
                
            if action_data.ui_action_taken:
                self._trigger_channel_action(lead_id, action_data.ui_action_taken)
                
            elapsed_time = time.perf_counter() - start_time
            logger.info(f"[{self.name}] Successfully processed HITL action for Lead: {lead_id}. Time taken: {elapsed_time:.4f}s")
            return True
        except Exception as e:
            elapsed_time = time.perf_counter() - start_time
            logger.error(f"[{self.name}] Error processing HITL action for Lead: {lead_id} after {elapsed_time:.4f}s: {e}")
            return False

    def _trigger_b2_message_generator(self, lead_id: str, additional_details: str):
        logger.info(f"[MOCK TRIGGER] B2 Message Generator called for Lead: {lead_id} with details: {additional_details}")

    def _trigger_channel_action(self, lead_id: str, ui_actions: List[str]):
        logger.info(f"[MOCK TRIGGER] Channel Action called for Lead: {lead_id} with actions: {ui_actions}")

# -----------------------------
# GLOBAL SERVICE INSTANCE & EXPORTS
# -----------------------------
hitl_layer_instance = HITL_Layer(HITL_ENTERPRISE_KNOWLEDGE)

def enqueue_hitl_item(b2_data: B2AgentInput) -> str:
    return hitl_layer_instance.enqueue_hitl_item(b2_data)

def get_hitl_item(lead_id: str, trip_id: Optional[str] = None) -> Optional[HitlReviewItem]:
    return hitl_layer_instance.get_hitl_item(lead_id, trip_id)

def process_salesperson_action(lead_id: str, action_data: SalespersonAction) -> bool:
    return hitl_layer_instance.process_salesperson_action(lead_id, action_data)
