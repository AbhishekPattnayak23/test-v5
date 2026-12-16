import logging
import os
import sys
import asyncio
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

# Add project root to sys.path to allow running this script directly
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if project_root not in sys.path:
    sys.path.append(project_root)

from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool
from utils.timer import timeit
from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.agent_logs import log_activity

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)

#-------------------------------------------------------------------------
# Enterprise and Inference Knowledge Configuration
#-------------------------------------------------------------------------

enterprise_knowledge = {
    "tool": "EngagementAnalyserTool",
    "name": "Engagement Analyser",
    "function": "Evaluates lead engagement status and recommends follow-up actions.",
    "enterprise_knowledge": {
        "enterprise_inference_knowledge": [
            {
                "inference_description": "Default configuration for engagement analysis.",
                "inference_values": {
                    "reengage_after_days": 2,
                    "max_attempts": 3,
                    "dropout_after_days": 2,
                    "active_window_hours": 2
                }
            }
        ]
    }
}

#-------------------------------------------------------------------------
# Input and Output Models
#-------------------------------------------------------------------------

class EngagementAnalyserInput(BaseModel):
    email: str = Field(..., description="The lead's email address to analyze.")

class EngagementAnalyserOutput(BaseModel):
    engagement_status: str = Field(..., description="ACTIVE, WAITING_REPLY, INACTIVE, DROPOUT_RISK, or DROPPED.")
    recommended_action: str = Field(..., description="WAIT, REENGAGE, or STOP.")
    next_channel: Optional[str] = Field(None, description="The recommended next channel for communication.")
    reason: str = Field(..., description="Detailed explanation for the status and recommended action.")
    dropout_reason: Optional[str] = Field(None, description="The most likely reason why the lead stopped engaging (populated only if DROPPED).")
    dropout_category: Optional[str] = Field(None, description="Category of the dropout (e.g., Price, Timing, Competitor, etc. - populated only if DROPPED).")
    recovery: Optional[str] = Field(None, description="Suggested recovery strategy or response message by LLM (populated only if DROPPED).")

class DropoutAnalysis(BaseModel):
    dropout_reason: str = Field(..., description="Reason for dropout.")
    dropout_category: str = Field(..., description="Category of dropout.")
    recovery: str = Field(..., description="Suggested recovery strategy.")

#-------------------------------------------------------------------------
# Tool Implementation
#-------------------------------------------------------------------------

class EngagementAnalyserTool:
    """
    Evaluates a lead's engagement history and returns status and recommended next steps.
    Architectural Note: Time complexity is O(1) as it involves simple timestamp comparisons.
    """
    
    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "EngagementAnalyserTool"
        self.llm_client = agent_object.llm_client if agent_object else None
        
        # Load from Enterprise/Inference Knowledge
        self.ek = ep_knowledge or enterprise_knowledge
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek) if self.ek else {}
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])
        
        # Default Parameters
        self.reengage_after_days = 2
        self.max_attempts = 3
        self.dropout_after_days = 7

        if self.ek_inference:
            item = self.ek_inference[0]
            if isinstance(item, dict):
                inf_values = item.get("inference_values", {})
                self.reengage_after_days = inf_values.get("reengage_after_days", self.reengage_after_days)
                self.max_attempts = inf_values.get("max_attempts", self.max_attempts)
                self.dropout_after_days = inf_values.get("dropout_after_days", self.dropout_after_days)
                self.active_window_hours = inf_values.get("active_window_hours", 2)

        self.regards_from = "Kuoni Travel Concierge"
        
        self.mongo_service = None
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        self.db_config = next(
            (item.get("configuration", {}) for item in self.ek_integration if isinstance(item, dict) and item.get("type") == "database"),
            {}
        )

        # Immediate DB Initialization
        db_cfg = self.db_config if isinstance(self.db_config, dict) else {}
        # Resolved collection names (Strictly derived from integrated knowledge)
        self.lead_interactions_collection = None
        self.lead_travel_profile_collection = None
        self.lead_profile_collection = None
        uri = str(db_cfg.get("uri", "") or os.getenv("MONGO_URI", ""))
        db_name = str(db_cfg.get("db_name", "") or os.getenv("MONGO_DB_NAME", "lead_nurturing"))

        self.lead_interactions_collection = "lead_interactions"
        self.lead_travel_profile_collection = "lead_travel_profile"
        self.lead_profile_collection = "lead_profile"

        coll_cfg = {}
        collections = self.db_config.get("collections", []) if self.db_config else []
        if isinstance(collections, list) and collections:
            coll_cfg = collections[0] if isinstance(collections[0], dict) else {}
            self.lead_interactions_collection = coll_cfg.get("lead_interactions", self.lead_interactions_collection)
            self.lead_travel_profile_collection = coll_cfg.get("lead_travel_profile", self.lead_travel_profile_collection)
            self.lead_profile_collection = coll_cfg.get("lead_profile", self.lead_profile_collection)

        if uri and db_name:
            try:
                self.mongo_service = MongoDBService(uri, db_name)
                # Pre-emptive indexing for O(log N) lookups in init, not run
                mongo = self.mongo_service
                if mongo is not None:
                    # Single-field indices for split queries in run()
                    mongo.create_index(self.lead_interactions_collection, [("lead_id", 1)])
                    mongo.create_index(self.lead_interactions_collection, [("user_message_timestamp", -1)])
                    mongo.create_index(self.lead_interactions_collection, [("system_message_timestamp", -1)])
                    
                    mongo.create_index(self.lead_travel_profile_collection, [("lead_id", 1)])
                    mongo.create_index(self.lead_profile_collection, [("lead_email", 1)])
            except Exception as e:
                logger.warning(f"[{self.name}] Mongo init failed: {e}")

        self.state_manager = LeadStateManager()

        # Fallback for LLM client if not provided by agent
        if not self.llm_client:
            try:
                from utils.genai_services import client as instructor_client
                self.llm_client = instructor_client
            except ImportError:
                logger.warning(f"[{self.name}] Could not load fallback instructor_client.")

        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description=self.ek_root.get("function") or "Evaluates lead engagement status.",
            args_schema=EngagementAnalyserInput
        )

    def _parse_time(self, time_str: Optional[str]) -> Optional[datetime]:
        if not time_str:
            return None
        try:
            # Handle ISO format strings
            return datetime.fromisoformat(time_str.replace('Z', '+00:00'))
        except Exception as e:
            logger.error(f"Error parsing timestamp {time_str}: {e}")
            return None

    def _generate_dropout_analysis(self, email: str, profile: Dict[str, Any], last_interactions: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Uses an LLM to analyze why a lead dropped out and suggest a recovery strategy.
        """
        try:
            # Prepare context for the LLM
            interactions_text = "\n".join([
                f"- {'User' if 'user_message' in i else 'System'}: {i.get('user_message') or i.get('system_message')}"
                for i in last_interactions
            ])
            
            prompt = f"""
            Analyze the following lead interaction history and profile. Determine the dropout reason and category.
            Lead Email: {email}
            Profile Information: {profile}
            
            Recent Interactions:
            {interactions_text}
            
            Based on this history, tell me:
            1. The most likely reason the lead stopped responding (Keep it very short and concise).
            2. The category of this dropout (Price, Timing, Competitor, Destination Change, Budget, Response Delay or Other).
            3. A specific recovery strategy or draft message to bring them back.
            """
            
            analysis = self.llm_client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL_NAME_41_MINI", "gpt-4.1-mini"),
                response_model=DropoutAnalysis,
                messages=[
                    {"role": "system", "content": "You are an expert sales engagement analyst for a travel concierge service you need to analyze the lead interaction history and profile to determine the Dropout reason, category and Recovery strategy for the lead, Just keep the response short and concise"},
                    {"role": "user", "content": prompt}
                ]
            )
            
            return {
                "dropout_reason": analysis.dropout_reason,
                "dropout_category": analysis.dropout_category,
                "recovery": analysis.recovery
            }
        except Exception as e:
            logger.error(f"LLM Dropout analysis failed: {str(e)}")
            return {
                "dropout_reason": "Analysis failed due to error.",
                "dropout_category": "Unknown",
                "recovery": "Manual follow-up recommended."
            }

    @timeit(step_name="Engagement Analyser", timing_type="Run")
    def run(self, email: str) -> Dict[str, Any]:
        """
        Calculates engagement status based on silence duration since last user interaction.
        Architectural Note: This logic prevents automation during 'Live' windows (Active).
        """
        mongo = self.mongo_service
        if mongo is None:
            return {"error": "Database not configured"}

        # 1. Fetch Necessary Data
        last_user = mongo.find_one(self.lead_interactions_collection, {"lead_id": email}, sort=[("user_message_timestamp", -1)])
        profile = mongo.find_one(self.lead_profile_collection, {"lead_email": email}) or {}
        
        last_user_time_str = last_user.get("user_message_timestamp") if last_user else None
        engagement_attempts = int(profile.get("engagement_attempts", 0))
        channels_val = profile.get("channels_available")
        channels_available: List[str] = list(channels_val) if isinstance(channels_val, list) else ["email", "chat"]
        
        # Determine Next Channel priority: email > chat
        next_channel = 'email' if 'email' in channels_available else ('chat' if 'chat' in channels_available else None)

        now = datetime.now(timezone.utc)
        user_time = self._parse_time(last_user_time_str) or now # Fallback to now for extremely new leads

        # 2. Calculate Silence Duration
        diff = now - user_time
        silence_hours = diff.total_seconds() / 3600
        silence_days = diff.days

        # 3. Engagement Matrix Logic (Duration Based)
        result = {}

        # ACTIVE: Interacted within the last active_window_hours (Configurable window)
        if silence_hours <= self.active_window_hours:
            result = {
                "engagement_status": "ACTIVE",
                "recommended_action": "WAIT",
                "next_channel": next_channel,
                "reason": f"Lead interacted {silence_hours:.1f} hours ago; conversation is live."
            }

        # DROPPED: Silence exceeds total dropout day threshold
        elif silence_days >= self.dropout_after_days:
            # 3.1 Fetch last 5 interactions for LLM context
            last_inters = mongo.find(
                self.lead_interactions_collection,
                {"lead_id": email},
                sort=[("user_message_timestamp", -1)],
                limit=5
            )
            
            # 3.2 Generate LLM Analysis
            dropout_analysis = self._generate_dropout_analysis(email, profile, last_inters)
            
            result = {
                "engagement_status": "DROPPED",
                "recommended_action": "STOP",
                "next_channel": None,
                "reason": f"Final silence threshold ({self.dropout_after_days} days) exceeded.",
                "dropout_reason": dropout_analysis.get("dropout_reason"),
                "dropout_category": dropout_analysis.get("dropout_category"),
                "recovery": dropout_analysis.get("recovery")
            }

            # Persist dropout analysis into lead profile (Background Threading - ProductMatcher pattern)
            def _async_update_lead_data():
                try:
                    if mongo:
                        mongo.update_one(
                            self.lead_profile_collection,
                            {"lead_email": email},
                            {"$set": {"engagement_analysis": result}}
                        )
                        logger.info(f"[{self.name}] Dropout analysis persisted to {self.lead_profile_collection} (background thread).")
                except Exception as e:
                    logger.error(f"[{self.name}] Background DB update failed: {e}")

            import threading
            threading.Thread(target=_async_update_lead_data, daemon=True).start()

        # Logic based on engagement attempts performed so far
        elif engagement_attempts < self.max_attempts:
            if silence_days >= self.reengage_after_days:
                result = {
                    "engagement_status": "INACTIVE",
                    "recommended_action": "REENGAGE",
                    "next_channel": next_channel,
                    "reason": f"Silence ({silence_days} days) exceeded re-engagement threshold."
                }
            else:
                result = {
                    "engagement_status": "WAITING_REPLY",
                    "recommended_action": "WAIT",
                    "next_channel": None,
                    "reason": "Currently in wait-period between attempts."
                }
        else:
            # max_attempts reached but not yet dropout_after_days
            result = {
                "engagement_status": "DROPOUT_RISK",
                "recommended_action": "WAIT",
                "next_channel": next_channel,
                "reason": f"Max nudges ({self.max_attempts}) sent. Awaiting final user response."
            }

        # 4. Log Activity
        if mongo:
            log_activity(
                mongo_service=mongo,
                lead_id=email,
                agent_name=self.name,
                action_type="Engagement Analysis",
                status="success",
                message=result.get("reason", "Analyzed engagement status."),
                details=result
            )

        return result

# --- Testing Code ---

# if __name__ == "__main__":
#     import json
#     from dotenv import load_dotenv
#     load_dotenv()

#     # ----------------------------
#     # Manual Test Execution
#     # ----------------------------
#     print("Testing EngagementAnalyserTool...")
    
#     # Simple manual mock knowledge for testing
#     test_knowledge = {
#         "enterprise_knowledge": {
#             "enterprise_integration_knowledge": [
#                 {
#                     "type": "database",
#                     "configuration": {
#                         "db_type": "mongo",
#                         "uri": os.getenv("MONGO_URI", ""),
#                         "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
#                         "collections": [
#                             {"lead_interactions": "lead_interactions"},
#                             {"lead_profile": "lead_profile"},
#                             {"lead_travel_profile": "lead_travel_profile"}
#                         ]
#                     }
#                 }
#             ],
#             "enterprise_inference_knowledge": [
#                 {
#                     "inference_description": "Default configuration for engagement analysis.",
#                     "inference_values": {
#                         "reengage_after_days": 2,
#                         "max_attempts": 3,
#                         "dropout_after_days": 2 #changed to 2 days for testing
#                     }
#                 }
#             ]
#         }
#     }

#     from utils.genai_services import client as instructor_client

#     def setup_test_data(mongo_service, email):
#         """
#         Cleans the database for this specific lead and inserts an old message
#         to trigger the DROPPED status (3+ days silence).
#         """
#         print(f"Cleaning existing test data for {email}...")
#         mongo_service.delete_many("lead_interactions", {"lead_id": email})
        
#         old_interaction = {
#             "lead_id": email,
#             "channel": "chat",
#             "user_message": "Is there any luxury stay available in Switzerland for next month?",
#             "user_message_timestamp": "2026-03-31T10:13:40Z",
#             "system_message": "Yes, we have several exclusive properties in St. Moritz and Zermatt. Would you like me to share some options?",
#             "system_message_timestamp": "2026-03-31T10:13:40Z"
#         }
        
#         print(f"Inserting old interaction (March 31st) to simulate dropout...")
#         mongo_service.insert_one("lead_interactions", old_interaction)

#     # Test parameters
#     test_email = "userkuoni@gmail.com"

#     try:
#         # Mock agent to provide LLM client for dropout analysis
#         class MockAgent:
#             def __init__(self, client):
#                 self.llm_client = client
        
#         agent_obj = MockAgent(instructor_client)

#         # Initialize tool
#         analyser = EngagementAnalyserTool(agent_object=agent_obj, ep_knowledge=test_knowledge)
        
#         # SETUP DATA FOR TEST: Trigger DROPPED status manually
#         if analyser.mongo_service:
#             setup_test_data(analyser.mongo_service, test_email)
        
#         # Test parameters
#         print(f"Testing analysis for: {test_email}")
#         results = analyser.run(email=test_email)
#         print("results-->", json.dumps(results, indent=4))
        
#     except Exception as e:
#         print(f"Test run failed with error: {e}")
#         import traceback
#         traceback.print_exc()
