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
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class CentralOrchestrator:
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
        Calls the MessageProcessor to extract parameters and update the database,
        then caches the complete active schema result.
        """
        result = await self.message_processor.process_message(
            email=email, 
            query=query, 
            session_id=session_id
        )
        
        # Save the results to a variable so other blocks can use it
        self.latest_state_by_email[email] = result
        return result

    # def get_latest_state(self, email: str) -> Optional[Dict[str, Any]]:
    #     """Retrieves the latest processed state for a given email."""
    #     return self.latest_state_by_email.get(email)

    @timeit(step_name="Get Recommendations", timing_type="Run")
    async def get_recommendations(self, email: str) -> Dict[str, Any]:
        """
        Retrieves the latest state and triggers the ProductMatcher 
        to get recommendations based on active trip intent and behavior signals.
        """
        state = self.latest_state_by_email.get(email)
        if not state:
            logger.info(f"[Orchestrator] No state found for {email}. Cannot get recommendations.")
            return {
                "tool_worked": False,
                "message": "No state found for this lead. Please process a message first.",
                "tool_output": None
            }

        # Extract trip_id from the latest state's active_trip
        trip_id = state.get('trip_intent', {}).get('active_trip', {}).get('trip_id')
        logger.info(f"[Orchestrator] Found trip_id: {trip_id} for {email}")

        logger.info(f"[Orchestrator] Triggering ProductMatcher for {email} (Trip: {trip_id})...")
        recommendations = await self.product_matcher.run(email, trip_id=trip_id, latest_state=state)
        
        # If it's a pydantic model, convert to dict
        if hasattr(recommendations, "model_dump"):
            return recommendations.model_dump()
        elif hasattr(recommendations, "dict"):
            return recommendations.dict()

        logger.info(f"[Orchestrator] Recommendations for {email}: {recommendations}")  
        return recommendations

    @timeit(step_name="Get Phasing State", timing_type="Run")
    async def get_phasing_state(self, email: str, trip_id: str) -> Dict[str, Any]:
        """
        Retrieves the phase and nurturing state from the NourishPhasingAgent.
        Runs synchronously but wrapped in an async method.
        """
        logger.info(f"[Orchestrator] Triggering NourishPhasingAgent for {email} (Trip: {trip_id})...")
        # run in thread to avoid blocking event loop with synchronous DB call
        result = await asyncio.to_thread(self.phasing_agent.run, user_id=email, trip_id=trip_id)
        return result

    @timeit(step_name="Background Intent Scoring", timing_type="Run")
    async def _background_intent_scoring(self, email: str, event: str, active_trip: Dict) -> Dict[str, Any]:
        """
        Runs the KalmanIntentEngine in the background for a lead.
        Returns the scoring result 
        """
        try:
            if email not in self.intent_engines:
                self.intent_engines[email] = KalmanIntentEngine()
                
            engine = self.intent_engines[email]
            
            # Run the scoring engine (CPU bound) in a separate thread
            print(f"[IntentEngine] Running scoring for {email} | Event: {event}")
            score_result = await asyncio.to_thread(engine.run_scoring, event, active_trip)
            
            logger.info(f"[Orchestrator] Background Intent Scoring completed for {email}: Score={score_result['composite_score']}, Category={score_result['lead_category']}")
            print(f"[IntentEngine] Result for {email}: Score={score_result['composite_score']}, Category={score_result['lead_category']}")
            
            # Optional: Save the score_result to the DB here
            return score_result
        except Exception as e:
            logger.error(f"[Orchestrator] Error in background intent scoring for {email}: {e}")
            return {
                "error": str(e)
            }
            
    async def _sync_lead_details(self, email: str, result: Dict[str, Any], intent_engine_output: Dict[str, Any]):
        """
        Maintains basic lead info in 'lead_details' collection.
        Tracks lead_id (uuid), personal_id, trip_id (list), and lead_category.
        """
        try:
            # 1. Fetch personal info and document ID
            personal_info = result.get('personal', {}).get('active_state', {})
            first_name = personal_info.get('first_name', '')
            last_name = personal_info.get('last_name', '')
            full_name = f"{first_name} {last_name}".strip()
            
            # 2. Get personal_id (document ID from lead_profile_data)
            personal_id = result.get('personal', {}).get('document_id')
            
            # 3. Get current trip_id and lead_category
            current_trip_id = result.get('trip_intent', {}).get('trip_id')
            lead_category = intent_engine_output.get('lead_category', 'COLD')
            
            # 4. Find or create lead_details record
            lead_details = await asyncio.to_thread(
                self.mongo_service.find_one,
                self.lead_details_collection,
                {"lead_email": email}
            )
            
            now_iso = datetime.now(timezone.utc).isoformat()
            
            if not lead_details:
                # Create new record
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
                await asyncio.to_thread(
                    self.mongo_service.insert_one,
                    self.lead_details_collection,
                    lead_details_doc
                )
                logger.info(f"[Orchestrator] Created new lead_details for {email} with ID: {lead_id}")
            else:
                # Update existing record
                update_payload = {
                    "$set": {
                        "personal_id": personal_id,
                        "lead_category": lead_category,
                        "last_updated": now_iso
                    }
                }
                
                # Update name if we have it and it's different
                if full_name and full_name != lead_details.get("lead_name"):
                    update_payload["$set"]["lead_name"] = full_name
                
                # Append trip_id if it's new
                if current_trip_id:
                    existing_trip_ids = [t.get("trip_id") for t in lead_details.get("trip_id", [])]
                    if current_trip_id not in existing_trip_ids:
                        if "$push" not in update_payload:
                            update_payload["$push"] = {}
                        update_payload["$push"]["trip_id"] = {"trip_id": current_trip_id, "timestamp": now_iso}
                
                await asyncio.to_thread(
                    self.mongo_service.update_one,
                    self.lead_details_collection,
                    {"lead_email": email},
                    update_payload
                )
                logger.info(f"[Orchestrator] Updated lead_details for {email}")
                
        except Exception as e:
            logger.error(f"[Orchestrator] Error syncing lead_details for {email}: {e}")
    
    @timeit(step_name="Execute B2 Agent", timing_type="Run")
    async def execute_b2_agent(self, email: str, active_trip: Dict[str, Any], recommendations: Any, phasing_result: Dict[str, Any],query: str, channel :str) -> Dict[str, Any]:
        """
        Constructs the runtime payload and executes the B2 Agent.
        """
        logger.info(f"[Orchestrator] Triggering B2 Agent for {email}...")
        
        # Build runtime dict for B2
        has_recmds = False
        recmds_list = []
        if isinstance(recommendations, dict):
            for key in ["recommended_plans", "packages", "recommendations", "results", "products"]:
                if key in recommendations and isinstance(recommendations[key], list):
                    recmds_list = recommendations[key]
                    break
            if not recmds_list and len(recommendations) > 0:
                recmds_list = [recommendations] # fallback
        elif isinstance(recommendations, list):
            recmds_list = recommendations
        
        has_recmds = len(recmds_list) > 0
        
        engine = self.intent_engines.get(email)
        velocity_text = engine.get_velocity_text()
        print(f"[Orchestrator] B2 Agent Payload - Velocity: {velocity_text}")
        
        turns_since = active_trip.get("turns_since_progress", 0)
        is_first = phasing_result.get("is_first_turn", True)
        
        conversation = {
            "is_first_turn_in_phase": is_first,
            "turns_since_progress": turns_since,
            "last_message_type": None,
            "last_message_dimension": None,
            "last_user_message": query,
            "last_asked_dimension": None
        }

        # Safely extract risk_level from recommendations
        tool_output = recommendations.get("tool_output", [])
        if not tool_output:
            tool_output = []
        
        risk_level = "safe"  # Default to safe if no recommendations
        if isinstance(tool_output, list) and len(tool_output) > 0:
            risk_level = tool_output[0].get("risk_level", "safe")

        feasibility = {
            "status": "CLEAR"
        } if str(risk_level).lower() == "safe" else {
            "status": "ISSUE"
        }

        # Reformat ti_parameters slightly if needed, but active_trip should be fine

        runtime = {
            "user_query": query,
            "phase": phasing_result.get("Phase"),
            "nurturing_state": phasing_result.get("Nurturing_State"),   
            "ti_parameters": active_trip,
            "recommendation": {"has_results": has_recmds},
            "recommended_plans": recmds_list,
            "intent": {"velocity": velocity_text},
            "conversation": conversation,
            "feasibility": feasibility,
            "channel": channel
        }
        # with open('b2_runtime_debug.json', 'w') as f:
        #     json.dump(runtime, f, indent=2, default=str)
        
        return self.b2_agent.run(runtime)

    @timeit(step_name="Full Orchestrator Pipeline", timing_type="Run")
    async def run(self, email: str, session_id: str, query: str, channel:str) -> Dict[str, Any]:
        """
        Runs the full lead nurturing pipeline for a user message.
        """
        print(f"Processing message for {email}...")
        result = await self.process_user_message(email, session_id, query)
        
        # Run intent scoring concurrently and capture the result for final output
        active_trip = result.get('trip_intent', {}).get('active_trip', {})
        intent_scoring_task = asyncio.create_task(self._background_intent_scoring(email, channel, active_trip))
        
        print("\n=== Triggering Recommendations ===")
        recommendations = await self.get_recommendations(email)

        print("\n=== Triggering Phasing Agent ===")
        trip_id = result.get('trip_intent', {}).get('active_trip', {}).get('trip_id')
        phasing_result = await self.get_phasing_state(email, trip_id)
        print(f"Phasing result for {email}: {phasing_result}")
        print("\n=== Triggering B2 Agent ===")
        b2_result = await self.execute_b2_agent(email, active_trip, recommendations, phasing_result, query, channel)

        try:
            intent_engine_output = await intent_scoring_task
        except Exception as e:
            logger.error(f"[Orchestrator] Error awaiting intent scoring result for {email}: {e}")
            intent_engine_output = {
                "error": str(e)
            }
        
        # Sync lead_details collection
        await self._sync_lead_details(email, result, intent_engine_output)
        
        # Check for HITL Escalation
        hitl_item = None
        if b2_result.get("type") == "HITL":
            logger.info(f"[Orchestrator] HITL escalation triggered for {email}")
            
            hitl_data = b2_result.get("data", {})
            category = hitl_data.get("category_code", "UNKNOWN")
            
            # Prepare B2AgentInput
            b2_input = B2AgentInput(
                category_code=category,
                reason_string=hitl_data.get("reason_string", "No reason provided."),
                priority_hint=hitl_data.get("priority_hint", "No priority hint provided"),
                lead_id=email,
                message_id=session_id,
                trip_id=trip_id or "unknown",
                contexts_snapshot= "conversation history placeholder",
                ui_actions=self.hitl_ui_mapping.get(category, ["Review Now", "Msg Now"])
            )
            
            # Enqueue and Retrieve
            try:
                await asyncio.to_thread(self.hitl_layer.enqueue_hitl_item, b2_input)
                hitl_item_obj = await asyncio.to_thread(self.hitl_layer.get_hitl_item, email, trip_id)
                if hitl_item_obj:
                    hitl_item = hitl_item_obj.model_dump()
            except Exception as e:
                logger.error(f"[Orchestrator] HITL processing failed: {e}")

        return {
            "message": b2_result.get("data", {}).get("message"),
            "message_processor_output": result,
            "recommendations": recommendations,
            "phasing_result": phasing_result,
            "intent_engine_output": intent_engine_output,
            "b2_result": b2_result,
            "hitl_item": hitl_item
        }


if __name__ == "__main__":
    async def main():
        orchestrator = CentralOrchestrator()
        email = "deekshitha.p@gmail.com"
        session_id = "Session_512345t"
        channel = "email"
        
        queries = [
            "I want to change my destination to Bali and I'm not sure about the dates yet. Also my budget is 5000.",
            # "Can we add scuba diving to the activities? And maybe increase the budget to 7000.",
            # "Actually, let's finalize the dates for first week of September."       
        ]

        
        for i, query in enumerate(queries, 1):
            print(f"\n{'='*50}\nRUNNING QUERY {i}: {query}\n{'='*50}")
            final_res = await orchestrator.run(email, session_id, query, channel)
            print(f"\n=== Final Result for Query {i} ===")
            print(json.dumps(final_res, indent=2, default=str))

    asyncio.run(main())

# command to run : python -m ai_core.optimized_lead_nurturing_tools.orchestrator