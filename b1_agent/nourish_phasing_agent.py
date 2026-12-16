import logging
import os
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any, Union
from langchain_core.tools import StructuredTool
from datetime import datetime, timezone
from b1_agent import b1_schema
from data_connectors.mongo_service import MongoDBService
import time

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# -----------------------------
# Base Models
# -----------------------------

class NourishPhasingInput(BaseModel):
    user_id: str = Field(..., description="The ID of the user to fetch trip intent data for.")
    trip_id: str = Field(..., description="The ID of the trip to fetch intent data for.")

class NourishPhasingResponse(BaseModel):
    Phase: str = Field(description="What sales action to take: DISCOVER, PLAN, BOOK")
    Nurturing_State: str = Field(description="How to communicate: INSPIRE, NARROW, NONE")

# -----------------------------
# Tool Class
# -----------------------------

class NourishPhasingAgentTool:
    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "B1_Nourish_Phase_Classifier"
        self.agent_object = agent_object
        self.ep_knowledge = ep_knowledge
        
        self.ek = ep_knowledge or {}
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)

        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", {})

        self.db_config = next(
            (
                item.get("configuration", {})
                for item in self.ek_integration
                if isinstance(item, dict) and item.get("type") == "database"
                and item.get("configuration", {}).get("db_type") == "mongo"
            ),
            {}
        )
        self.mongo_service = None

        # Resolved collection names
        coll_cfg = {}
        db_cfg = self.db_config if isinstance(self.db_config, dict) else {}
        collections = db_cfg.get("collections", [])
        if isinstance(collections, list) and collections:
            coll_cfg = collections[0] if isinstance(collections[0], dict) else {}

        self.trip_intent_collection = str(coll_cfg.get("trip_intent", "lead_trip_intents"))

        # Immediate DB Initialization
        load_dotenv()
        uri = str(db_cfg.get("uri", "") or os.getenv("MONGO_URI", ""))
        db_name = str(db_cfg.get("db_name", "") or os.getenv("MONGO_DB_NAME", ""))
        if uri and db_name:
            try:
                self.mongo_service = MongoDBService(uri, db_name)
            except Exception as e:
                logger.warning(f"Failed to initialize MongoDBService in {self.name} __init__: {e}")

        # Config fields
        self.mandatory_fields = self.ek_inference.get("mandatory_fields", [])
        self.guiding_fields = self.ek_inference.get("guiding_fields", [])
        thresholds = self.ek_inference.get("thresholds", {})
        self.N = thresholds.get("max_matching_products", 5)
        self.BOOK_SCORE = thresholds.get("book_score", 95)
        self.ASK_THRESHOLD = thresholds.get("ask_threshold", 2)
        
        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description="Determines Phase and Nurturing State by auditing trip intent metadata.",
            args_schema=NourishPhasingInput
        )

    def _normalize_key(self, key: Any) -> str:
        return "".join(ch.lower() for ch in str(key) if ch.isalnum())

    def _resolve_key(self, trip_data: Dict[str, Any], key: str) -> Optional[str]:
        target_key = self._normalize_key(key)
        for existing_key in trip_data:
            if self._normalize_key(existing_key) == target_key:
                return existing_key
        return None

    def _get_field(self, trip_data: Dict[str, Any], key: str, default: Any = None) -> Any:
        resolved = self._resolve_key(trip_data, key)
        return trip_data.get(resolved, default) if resolved is not None else default

    def _get_state(self, field_value: Any) -> str:
        if isinstance(field_value, dict):
            # Case-insensitive key lookup for "state"
            state_val = self._get_field(field_value, "state", "unknown")
            return str(state_val).lower()
        return "unknown"

    def _get_num_asks(self, field_value: Any) -> int:
        if isinstance(field_value, dict):
            # Case-insensitive key lookup for "num_asks"
            num_asks_val = self._get_field(field_value, "num_asks", 0)
            try:
                return int(num_asks_val or 0)
            except (ValueError, TypeError):
                return 0
        return 0

    def _to_bool(self, value: Any) -> bool:
        """
        Converts various types to boolean, handling case-insensitive strings.
        """
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            # Convert to lower case and check for truthy values
            return value.lower() in ["true", "1", "yes", "y", "confirmed"]
        return bool(value)

    # -----------------------------
    # Main Run
    # -----------------------------

    def run(self, user_id: str, trip_id: str) -> Dict[str, str]:
        logger.info(f"[{self.name}] B1 Agent started for user_id: {user_id}, trip_id: {trip_id}")
        start_time = time.perf_counter()
        try:
            mongo = self.mongo_service
            if not mongo:
                elapsed_time = time.perf_counter() - start_time
                logger.error(f"[{self.name}] Database not configured. Time taken: {elapsed_time:.4f}s")
                return {"Phase": "unknown", "Nurturing_State": "none"}
                
            # Fetch trip_data for user_id and trip_id
            query = {"lead_id": user_id, "trip_id": trip_id}
            trip_data = mongo.find_one(self.trip_intent_collection, query)
            
            if not trip_data:
                elapsed_time = time.perf_counter() - start_time
                logger.error(f"No trip data found for user_id: {user_id}, trip_id: {trip_id}. Time taken: {elapsed_time:.4f}s")
                return {"Phase": "unknown", "Nurturing_State": "unknown"}

            result = self.process_trip_data(trip_data)
            
            elapsed_time = time.perf_counter() - start_time
            logger.info(f"[{self.name}] B1 Agent completed for user_id {user_id}. Time taken: {elapsed_time:.4f}s")
            return result

        except Exception as e:
            elapsed_time = time.perf_counter() - start_time
            logger.error(f"[{self.name}] B1 Agent completed with error for user_id {user_id} after {elapsed_time:.4f}s: {e}")
            return {
                "Phase": "unknown",
                "Nurturing_State": "unknown"
            }   

    def process_trip_data(self, trip_data: Dict[str, Any]) -> Dict[str, str]:
        """
        Pure logic to determine Phase and Nurturing State from trip intent data.
        """
        try:
            booking_confirmed = trip_data.get("is_booking_confirmed", None)
            if booking_confirmed is None:
                booking_confirmed = self._get_field(trip_data, "Booking_Confirmed", False)
            booking_confirmed = self._to_bool(booking_confirmed)

            vague_response = trip_data.get("vague_response", None)
            if vague_response is None:
                vague_response = self._get_field(trip_data, "Vague_Response", False)
            vague_response = self._to_bool(vague_response)

            # Local bindings
            mandatory_fields = self.mandatory_fields
            guiding_fields = self.guiding_fields
            N = self.N
            BOOK_SCORE = self.BOOK_SCORE
            ASK_THRESHOLD = self.ASK_THRESHOLD

            # ==========================================================
            # INITIALIZE
            # ==========================================================
            phase = ""
            nurturing_state = ""

            mandatory_incomplete = False
            all_mandatory_known = True
            guiding_incomplete = False
            too_many_asks = False

            matching_count = 0
            max_score = 0

            # ==========================================================
            # RECOMMENDED PLAN
            # ==========================================================
            recommended_plan = []
            recommended_plan_key = self._resolve_key(trip_data, "Recommended Plan")
            if recommended_plan_key is not None:
                recommended_value = trip_data.get(recommended_plan_key)
                if isinstance(recommended_value, list):
                    recommended_plan = recommended_value
                elif isinstance(recommended_value, dict) and recommended_value.get("value"):
                    recommended_plan = recommended_value["value"]

            if isinstance(recommended_plan, list):
                matching_count = len(recommended_plan)
                for item in recommended_plan:
                    if isinstance(item, dict) and "match_score" in item:
                        if item["match_score"] > max_score:
                            max_score = item["match_score"]

            # ==========================================================
            # CHECK MANDATORY FIELDS
            # ==========================================================
            for field_name in mandatory_fields:
                field_value = self._get_field(trip_data, field_name)
                state = self._get_state(field_value).lower()
                if state in ["open", "unknown"]:
                    mandatory_incomplete = True
                if state != "known":
                    all_mandatory_known = False

            # ==========================================================
            # CHECK GUIDING FIELDS
            # ==========================================================
            for field_name in guiding_fields:
                field_value = self._get_field(trip_data, field_name)
                state = self._get_state(field_value).lower()
                if state in ["open", "unknown"]:
                    guiding_incomplete = True

            # ==========================================================
            # CHECK NUM ASKS
            # ==========================================================
            for field_name, field_data in trip_data.items():
                if isinstance(field_data, dict):
                    ask_count = self._get_num_asks(field_data)
                    state = self._get_state(field_data).lower()
                    if ask_count >= ASK_THRESHOLD and state not in ["known", "ignore"]:
                        too_many_asks = True

            # ==========================================================
            # OUTPUT 1 : PHASE
            # ==========================================================
            
            # BOOK
            if phase == "":
                if max_score > BOOK_SCORE and booking_confirmed == True:
                    phase = "BOOK"

            # PLAN
            if phase == "":
                if all_mandatory_known == True and matching_count <= N and booking_confirmed == False:
                    phase = "PLAN"

            # DISCOVER
            if phase == "":
                if mandatory_incomplete == True or matching_count > N or guiding_incomplete == True:
                    phase = "DISCOVER"

            # ==========================================================
            # OUTPUT 2 : NURTURING STATE
            # ==========================================================
            
            # INSPIRE
            if nurturing_state == "":
                if mandatory_incomplete == True or vague_response == True or too_many_asks == True:
                    nurturing_state = "INSPIRE"

            # NONE
            if nurturing_state == "":
                if all_mandatory_known == True and guiding_incomplete == False and matching_count <= N and vague_response == False:
                    nurturing_state = "NONE"

            # NARROW
            if nurturing_state == "":
                if (all_mandatory_known == True and matching_count > N) or guiding_incomplete == True:
                    nurturing_state = "NARROW"


            # ==========================================================
            # FINAL OUTPUT
            # ==========================================================
            return {
                "Phase": phase,
                "Nurturing_State": nurturing_state
            }
        except Exception as e:
            logger.error(f"Error in process_trip_data: {e}")
            return {
                "Phase": "unknown",
                "Nurturing_State": "unknown"
            }


if __name__ == "__main__":
    # Example usage
    tool = NourishPhasingAgentTool(ep_knowledge=b1_schema.enterprise_knowledge)
    input_data = NourishPhasingInput(user_id="my@gmail.com", trip_id="trip_5c31cc86")
    result = tool.run(**input_data.dict())
    print(result)
