import os
import sys
import asyncio
import json
from typing import Dict, Any, Optional
from datetime import datetime, timezone
import uuid
from dotenv import load_dotenv

load_dotenv()

# -----------------------------------------------------------------
# LOCAL PATH CONFIG
# -----------------------------------------------------------------
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, "../.."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)


from ai_core.optimized_lead_nurturing_tools.message_processor.message_processor import MessageProcessor
from ai_core.optimized_lead_nurturing_tools.message_processor.personal_info import PersonalInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.behavior_info import BehaviorInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.trip_intent_info import TripIntentUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.question_signals import QuestionSignalExtractor
from ai_core.optimized_lead_nurturing_tools.product_matching_agent.product_matching import ProductMatcher
from b1_agent.nourish_phasing_agent import NourishPhasingAgentTool
from b1_agent.b1_schema import enterprise_knowledge
from ai_core.optimized_lead_nurturing_tools.intent_scoring_engine.intent_engine import KalmanIntentEngine
from B2.b2 import B2Agent
from HITL.hitl_layer import HITL_Layer, HITL_ENTERPRISE_KNOWLEDGE
from HITL.hitl_models import B2AgentInput
from utils.genai_services import llm_41
from utils.timer import timeit
from utils.nurturing_utils_v2 import get_shared_mongo
from communication_framework import channel_manager
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class InteractionEngine:
    def __init__(self):
        # Initialize the tools
        self.personal_tool = PersonalInfoUpdateTool()
        self.behavior_tool = BehaviorInfoUpdateTool()
        self.trip_intent_tool = TripIntentUpdateTool()
        self.question_tool = QuestionSignalExtractor()

        self.product_matcher = ProductMatcher()
        self.phasing_agent = NourishPhasingAgentTool(ep_knowledge=enterprise_knowledge)
        
        # Initialize the message processor with the tools
        self.message_processor = MessageProcessor(
            personal_tool=self.personal_tool,
            behavior_tool=self.behavior_tool,
            trip_intent_tool=self.trip_intent_tool,
            question_tool=self.question_tool
        )
        
        # Store the latest state per email so other blocks can access it easily
        self.latest_state_by_email: Dict[str, Dict[str, Any]] = {}
        
        # Store intent engines per lead (in-memory state tracking)
        self.intent_engines: Dict[str, KalmanIntentEngine] = {}

        # Initialize B2 Agent
        b2_config_path = os.path.join(project_root, "B2", "b2_config.json")
        with open(b2_config_path, 'r') as f:
            b2_config_data = json.load(f)
            
        self.b2_agent = B2Agent(
            llm=llm_41,
            config=b2_config_data.get("config", {}),
            thresholds=b2_config_data.get("thresholds", {})
        )
        
        self.mongo_service = get_shared_mongo()
        self.lead_details_collection = "lead_details"
        self.lead_profile_collection = "lead_personal_data"
        
        # Initialize HITL Layer
        self.hitl_layer = HITL_Layer(HITL_ENTERPRISE_KNOWLEDGE)
        self.hitl_ui_mapping = {
            "INFORMATION_GAP": ["Clarify", "Msg Now", "Send Email"],
            "AMBIGUITY": ["Add Context", "Msg Now", "Call Now"],
            "OPERATIONAL_EXCEPTION": ["Retry", "Review Now", "Override"],
            "SENSITIVITY": ["Review Now", "Call Now"],
            "SAFETY_COMPLIANCE": ["Review Now", "Call Now"]
        }
        
    @timeit(step_name="Process User Message", timing_type="Run")
    async def process_user_message(self, email: str, session_id: str, query: str) -> Dict[str, Any]:
        """
        Calls the MessageProcessor to extract parameters and update the database.
        """
        result = await self.message_processor.process_message(
            email=email, 
            query=query, 
            session_id=session_id
        )
        self.latest_state_by_email[email] = result
        return result

    @timeit(step_name="Get Recommendations", timing_type="Run")
    async def get_recommendations(self, email: str) -> Dict[str, Any]:
        """
        Retrieves the latest state and triggers the ProductMatcher.
        """
        state = self.latest_state_by_email.get(email)
        if not state:
            logger.info(f"[InteractionEngine] No state found for {email}.")
            return {"tool_worked": False, "message": "No state found.", "tool_output": None}

        trip_id = state.get('trip_intent', {}).get('active_trip', {}).get('trip_id')
        recommendations = await self.product_matcher.run(email, trip_id=trip_id, latest_state=state)
        
        if hasattr(recommendations, "model_dump"):
            return recommendations.model_dump()
        elif hasattr(recommendations, "dict"):
            return recommendations.dict()

        return recommendations

    @timeit(step_name="Get Phasing State", timing_type="Run")
    async def get_phasing_state(self, email: str, trip_id: str) -> Dict[str, Any]:
        """
        Retrieves the phase and nurturing state.
        """
        result = await asyncio.to_thread(self.phasing_agent.run, user_id=email, trip_id=trip_id)
        return result

    @timeit(step_name="Background Intent Scoring", timing_type="Run")
    async def _background_intent_scoring(self, email: str, event: str, active_trip: Dict) -> Dict[str, Any]:
        """
        Runs the KalmanIntentEngine in the background.
        """
        try:
            if email not in self.intent_engines:
                self.intent_engines[email] = KalmanIntentEngine()
            engine = self.intent_engines[email]
            score_result = await asyncio.to_thread(engine.run_scoring, event, active_trip)
            return score_result
        except Exception as e:
            logger.error(f"[InteractionEngine] Error in background intent scoring: {e}")
            return {"error": str(e)}

    async def _sync_lead_details(self, email: str, result: Dict[str, Any], intent_engine_output: Dict[str, Any]):
        """
        Maintains basic lead info in 'lead_details' collection.
        """
        try:
            personal_info = result.get('personal', {}).get('active_state', {})
            full_name = f"{personal_info.get('first_name', '')} {personal_info.get('last_name', '')}".strip()
            personal_id = result.get('personal', {}).get('document_id')
            current_trip_id = result.get('trip_intent', {}).get('trip_id')
            lead_category = intent_engine_output.get('lead_category', 'COLD')
            
            lead_details = await asyncio.to_thread(self.mongo_service.find_one, self.lead_details_collection, {"lead_email": email})
            now_iso = datetime.now(timezone.utc).isoformat()
            
            if not lead_details:
                lead_id = str(uuid.uuid4())
                lead_details_doc = {
                    "lead_id": lead_id,
                    "lead_email": email,
                    "lead_name": full_name,
                    "personal_id": personal_id,
                    "trip_id": [{"trip_id": current_trip_id, "timestamp": now_iso}] if current_trip_id else [],
                    "lead_category": lead_category,
                    "created_at": now_iso,
                    "last_updated": now_iso
                }
                await asyncio.to_thread(self.mongo_service.insert_one, self.lead_details_collection, lead_details_doc)
            else:
                update_payload = {"$set": {"personal_id": personal_id, "lead_category": lead_category, "last_updated": now_iso}}
                if full_name and full_name != lead_details.get("lead_name"):
                    update_payload["$set"]["lead_name"] = full_name
                if current_trip_id:
                    existing_trip_ids = [t.get("trip_id") for t in lead_details.get("trip_id", [])]
                    if current_trip_id not in existing_trip_ids:
                        update_payload.setdefault("$push", {})["trip_id"] = {"trip_id": current_trip_id, "timestamp": now_iso}
                await asyncio.to_thread(self.mongo_service.update_one, self.lead_details_collection, {"lead_email": email}, update_payload)
        except Exception as e:
            logger.error(f"[InteractionEngine] Error syncing lead_details: {e}")

    @timeit(step_name="Execute B2 Agent", timing_type="Run")
    async def execute_b2_agent(self, email: str, active_trip: Dict[str, Any], recommendations: Any, phasing_result: Dict[str, Any], query: str, channel: str) -> Dict[str, Any]:
        """
        Executes the B2 Agent.
        """
        recmds_list = []
        if isinstance(recommendations, dict):
            for key in ["recommended_plans", "packages", "recommendations", "results", "products"]:
                if key in recommendations and isinstance(recommendations[key], list):
                    recmds_list = recommendations[key]
                    break
            if not recmds_list and len(recommendations) > 0:
                recmds_list = [recommendations]
        elif isinstance(recommendations, list):
            recmds_list = recommendations
        
        engine = self.intent_engines.get(email)
        velocity_text = engine.get_velocity_text() if engine else "STABLE"
        
        conversation = {
            "is_first_turn_in_phase": phasing_result.get("is_first_turn", True),
            "turns_since_progress": active_trip.get("turns_since_progress", 0),
            "last_user_message": query
        }

        tool_output = recommendations.get("tool_output", [])
        risk_level = tool_output[0].get("risk_level", "safe") if isinstance(tool_output, list) and tool_output else "safe"
        feasibility = {"status": "CLEAR" if str(risk_level).lower() == "safe" else "ISSUE"}

        runtime = {
            "user_query": query,
            "phase": phasing_result.get("Phase"),
            "nurturing_state": phasing_result.get("Nurturing_State"),   
            "ti_parameters": active_trip,
            "recommendation": {"has_results": len(recmds_list) > 0},
            "recommended_plans": recmds_list,
            "intent": {"velocity": velocity_text},
            "conversation": conversation,
            "feasibility": feasibility,
            "channel": channel
        }
        
        return self.b2_agent.run(runtime)

    @timeit(step_name="Interaction Engine Pipeline", timing_type="Run")
    async def run(self, email: str, session_id: str, query: str, channel: str) -> Dict[str, Any]:
        """
        Runs the full pipeline and formats the output for the specified channel.
        """
        logger.info(f"InteractionEngine: Processing message for {email} via {channel}...")
        
        # 1. Message Processing
        result = await self.process_user_message(email, session_id, query)
        active_trip = result.get('trip_intent', {}).get('active_trip', {})
        trip_id = active_trip.get('trip_id')
        
        # 2. Intent Scoring (Background)
        intent_scoring_task = asyncio.create_task(self._background_intent_scoring(email, channel, active_trip))
        
        # 3. Recommendations & Phasing
        recommendations, phasing_result = await asyncio.gather(
            self.get_recommendations(email),
            self.get_phasing_state(email, trip_id)
        )
        
        # 4. B2 Agent
        b2_result = await self.execute_b2_agent(email, active_trip, recommendations, phasing_result, query, channel)
        
        # 5. Intent Scoring Result & Sync
        try:
            intent_engine_output = await intent_scoring_task
        except Exception as e:
            logger.error(f"[InteractionEngine] Intent scoring failed: {e}")
            intent_engine_output = {"error": str(e)}
        
        await self._sync_lead_details(email, result, intent_engine_output)
        
        # 6. HITL Check (Minimal replica)
        hitl_item = None
        if b2_result.get("type") == "HITL":
            # (HITL logic remains similar to Orchestrator)
            pass

        # 7. Channel Formatting
        message = b2_result.get("data", {}).get("message", "")
        formatted_response = message
        
        target_channel = channel_manager.get_channel(channel)
        if target_channel:
            context = {
                "recipient_id": email,
                "session_id": session_id,
                "subject": "Your Custom Journey Update"
            }
            formatted_response = target_channel.format_outgoing(message, context)
            logger.info(f"InteractionEngine: Formatted response for {channel}")
        
            metadata =  {
                "message_processor_output": result,
                "recommendations": recommendations,
                "phasing_result": phasing_result,
                "intent_engine_output": intent_engine_output,
                "b2_result": b2_result,
                "hitl_item": hitl_item
            }

        logger.info(f"Debug :{json.dumps(metadata, indent=2, default=str)}")

        return {
            "message": formatted_response,
        }

if __name__ == "__main__":
    async def test():
        engine = InteractionEngine()
        res = await engine.run("test@example.com", "sess_123", "I want to go to Bali", "email")
        print(json.dumps(res, indent=2, default=str))
    asyncio.run(test())
