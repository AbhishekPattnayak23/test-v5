import os
import logging
import concurrent.futures
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple, Union
from pydantic import BaseModel, Field
from enum import Enum
from langchain_core.tools import StructuredTool
import uuid

from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.timer import timeit
from utils.agent_logs_v2 import log_activity
from utils.genai_services import instructor_client_41, OPENAI_MODEL_NAME_41
from utils.nurturing_utils_v2 import get_lead_interactions, get_shared_mongo

instructor_client = instructor_client_41
OPENAI_MODEL_NAME = OPENAI_MODEL_NAME_41

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class InfoState(str, Enum):
    KNOWN = "Known"
    UNKNOWN = "Unknown"
    OPEN = "Open"
    IGNORE = "Ignore"

class Confidence(str, Enum):
    HIGH = "high"
    LOW = "low"
    MEDIUM = "medium"

class PlaceType(str, Enum):
    CONTINENT = "continent"
    COUNTRY = "country"
    REGION = "region"
    STATE = "state"
    CITY = "city"
    ATTRACTION = "attraction"
    NATURAL_FEATURE = "natural_feature"
    ISLAND = "island"

class DestinationItem(BaseModel):
    place: str = Field(description="Name of the place")
    place_type: PlaceType = Field(description="Type of the place the user is talking about (continent, country, region, state, city, attraction, natural_feature)")

class DestinationIntentParameter(BaseModel):
    state: InfoState = Field(default=InfoState.UNKNOWN, description="State of the parameter")
    value: Optional[List[DestinationItem]] = Field(default=None, description="The extracted destinations")
    confidence: Optional[Confidence] = Field(default=None, description="Confidence level of extraction")
    asked_count: int = Field(default=0, description="Number of times this parameter was asked")

class IntentParameter(BaseModel):
    state: InfoState = Field(default=InfoState.UNKNOWN, description="State of the parameter")
    value: Optional[Any] = Field(default=None, description="The extracted value")
    confidence: Optional[Confidence] = Field(default=None, description="Confidence level of extraction")
    asked_count: int = Field(default=0, description="Number of times this parameter was asked")
    exclusions: Optional[List[Any]] = Field(default=None, description="The extracted exclusions")

class TravelDate(BaseModel):
    day: Optional[Union[int, str]] = Field(default=None, description="Day (1-31) or 'undecided'")
    month: Optional[Union[int, str]] = Field(default=None, description="Month (1-12) or 'undecided'")
    year: Optional[Union[int, str]] = Field(default=None, description="Year or 'undecided'")

class DateIntentParameter(BaseModel):
    state: InfoState = Field(default=InfoState.UNKNOWN, description="State of the parameter")
    value: Optional[TravelDate] = Field(default=None, description="The extracted date value")
    confidence: Optional[Confidence] = Field(default=None, description="Confidence level of extraction")
    asked_count: int = Field(default=0, description="Number of times this parameter was asked")
    exclusions: Optional[List[Any]] = Field(default=None, description="The extracted exclusions")

class TripIntentExtraction(BaseModel):
    destination: Optional[DestinationIntentParameter] = Field(default=None, description="Destination")
    start_date: Optional[DateIntentParameter] = Field(default=None, description="Start date")
    end_date: Optional[DateIntentParameter] = Field(default=None, description="End date")
    duration: Optional[IntentParameter] = Field(default=None, description="Duration")
    group_size: Optional[IntentParameter] = Field(default=None, description="Group Size")
    budget: Optional[IntentParameter] = Field(default=None, description="Budget")
    reason_for_travel: Optional[IntentParameter] = Field(default=None, description="Reason for travel")
    activities: Optional[IntentParameter] = Field(default=None, description="Activities")
    theme: Optional[IntentParameter] = Field(default=None, description="Theme")
    start_location: Optional[IntentParameter] = Field(default=None, description="Start location")
    is_booking_confirmed: Optional[bool] = Field(default=None, description="Set to true if a user explicitly confirms the booking")

class TripIdentifier(BaseModel):
    identified_trip_id: str = Field(description="The ID of the trip the user is discussing from the provided list, or 'NEW_TRIP' if they are starting a new discussion.")
    reasoning: str = Field(description="Brief explanation of why this trip was selected.")

class TripIntentInput(BaseModel):
    email: str = Field(description="Lead email address")
    session_id: str = Field(description="Current session ID")
    user_msg: str = Field(description="User message to process")

class TripIntentResponse(BaseModel):
    tool_worked: bool
    message: str
    extracted_parameters: Dict[str, Any]
    active_trip: Dict[str, Any]
    trip_id: Optional[str] = None
    time_stamp: datetime

enterprise_knowledge = {
    "tool": "TripIntentUpdateTool",
    "name": "TripIntentUpdateTool",
    "function": "Extracts trip intent information from user messages.",
    "enterprise_knowledge": {
        "enterprise_integration_knowledge": [
            {
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "uri": os.getenv("MONGO_URI", ""),
                    "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                    "collections": [{"trip_intents": "lead_trip_intents"}]
                }
            }
        ]
    }
}

class TripIntentUpdateTool:
    def __init__(self, agent_object=None, ep_knowledge=None, model: Optional[str] = None):
        self.name = "TripIntentUpdateTool"
        self.llm_client = agent_object.llm_client if agent_object else instructor_client
        self.model = model or OPENAI_MODEL_NAME
        self.ek = ep_knowledge or enterprise_knowledge
        
        # Optimized: Reuse shared mongo service
        self.mongo_service = get_shared_mongo()
        self.trip_intents_collection = "lead_trip_intents"
        
        self.state_manager = LeadStateManager()
        self.extraction_model = TripIntentExtraction
        
        # Proactive indexing for CosmosDB sort/filter optimization
        if self.mongo_service is not None:
            self.mongo_service.create_index(self.trip_intents_collection, [("lead_id", 1)])
            self.mongo_service.create_index(self.trip_intents_collection, [("last_updated", -1)])
            
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)

    def empty_trip_intent(self) -> Dict[str, Any]:
        return {
            "destination": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0},
            "start_date": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "end_date": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "duration": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "group_size": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "budget": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "reason_for_travel": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "activities": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "theme": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "start_location": {"state": "Unknown", "value": None, "confidence": None, "asked_count": 0, "exclusions": None},
            "is_booking_confirmed": None,
            "current_turn": 0,
            "last_progress_turn": 0,
            "turns_since_progress": 0
        }

    def validate_trip_schema(self, trip: Dict[str, Any]) -> Dict[str, Any]:
        empty = self.empty_trip_intent()
        for k, v in empty.items():
            if k not in trip:
                trip[k] = v
        return trip

    def _extract_info(self, user_msg: str, context: Optional[str] = None) -> Tuple[Dict[str, Any], bool]:
        current_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        system_prompt = f"""
        You are a specialized Trip Intent data extraction tool for a Lead Nurturing system.
        CURRENT DATE: {current_time}
        (Use this to resolve relative dates like "next month", "in 10 days", etc.)
        
        Extract trip intent fields accurately from user messages. Capturing multiple destinations if mentioned.
        If a field is not mentioned in the current message, return null (None).
        
        CRITICAL GUIDELINES FOR DESTINATION:
        - Do NOT extract specific neighborhoods, hotel locations, or intra-city areas as a trip `destination`.
        - Only extract primary cities, countries, or regions as destinations but not accommodation preferences.
        - If the user is just specifying where they want their hotel to be, do NOT extract that as a new trip destination.
        
        Consider the previous context from conversation history and Lead data to make accurate extractions.
        """
        
        if context:
            system_prompt += f"\n\nConversation History Context:\n{context}"
            
        try:
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg}
                ],
                response_model=self.extraction_model,
                max_retries=2 # Reduce retries for speed if needed
            )
            return response.model_dump(exclude_none=True), False
        except Exception as e:
            logger.error(f"[{self.name}] LLM Extraction Error: {e}")
            return {}, True

    def _identify_trip_id(self, user_msg: str, history_context: str, recent_trips: List[Dict[str, Any]]) -> Tuple[str, bool]:
        """
        Identifies which trip the user is discussing from a list of recent trips.
        """
        trips_summary = "\n".join([
            f"- ID: {t.get('trip_id')}, Destination: {t.get('destination', {}).get('value')}, Date: {t.get('start_date', {}).get('value')}"
            for t in recent_trips
        ])
        
        system_prompt = (
            "You are a Trip Identification agent.\n"
            "Given the user message and history, identify which trip from the list below they are discussing.\n"
            "If they are starting a new trip discussion not in the list, return 'NEW_TRIP'.\n\n"
            f"RECENT TRIPS:\n{trips_summary}\n\n"
            f"CONVERSATION HISTORY:\n{history_context}"
        )
        
        try:
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg}
                ],
                response_model=TripIdentifier,
                max_retries=1
            )
            return response.identified_trip_id, False
        except Exception as e:
            logger.error(f"[{self.name}] LLM Identification Error: {e}")
            return "NEW_TRIP", True

    def _update_trip_intent(self, email: str, active_trip_intent_id: str, extracted_data: Dict[str, Any], existing_record: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            update_data = {}
            for field, param_obj in extracted_data.items():
                if param_obj:
                    if field == "destination" and isinstance(param_obj.get("value"), list):
                        dest_list = param_obj["value"]
                        param_obj["value"] = ", ".join([f"({d.get('place', 'unknown')}, {d.get('place_type').value if d.get('place_type') and hasattr(d.get('place_type'), 'value') else d.get('place_type', 'unknown')})" for d in dest_list])
                    update_data[field] = param_obj

            if existing_record is None:
                existing_record = self.mongo_service.find_one(self.trip_intents_collection, {"lead_id": email, "trip_id": active_trip_intent_id})
            
            active_trip = existing_record or self.empty_trip_intent()
            if "_id" in active_trip:
                active_trip["_id"] = str(active_trip["_id"])
            active_trip = self.validate_trip_schema(active_trip)
            
            is_new = existing_record is None
            is_progress = is_new

            # Increment turn for this specific trip discussion
            active_trip["current_turn"] = active_trip.get("current_turn", 0) + 1

            for k, v in update_data.items():
                existing_val = active_trip.get(k)
                
                # Check for progress
                if existing_val is None:
                    is_progress = True
                elif isinstance(v, dict) and isinstance(existing_val, dict):
                    # State transition to Known or Open from Unknown
                    if existing_val.get("state") == "Unknown" and v.get("state") in ["Known", "Open"]:
                        is_progress = True
                    # Value changed to something meaningful
                    elif v.get("value") is not None and v.get("value") != existing_val.get("value"):
                        is_progress = True
                elif k == "is_booking_confirmed" and v is not None and v != existing_val:
                    is_progress = True

                active_trip[k] = v
                
            if is_progress:
                active_trip["last_progress_turn"] = active_trip["current_turn"]
                
            active_trip["turns_since_progress"] = active_trip["current_turn"] - active_trip.get("last_progress_turn", 0)

            now_iso = datetime.now(timezone.utc).isoformat()
            active_trip.update({"lead_id": email, "trip_id": active_trip_intent_id, "last_updated": now_iso})
            if is_new:
                active_trip["created_at"] = now_iso
                
            update_payload = {k: v for k, v in active_trip.items() if k != "_id"}
            
            self.mongo_service.update_one(self.trip_intents_collection, {"lead_id": email, "trip_id": active_trip_intent_id}, {"$set": update_payload}, upsert=True)
            self.state_manager.invalidate_lead(email)
            
            if update_data:
                log_activity(self.mongo_service, email, self.name, "TRIP_INTENT_UPDATE", "SUCCESS", "Updated", {"updates": update_data})

            msg = "Success" if (update_data or is_new) else "No TI changes, updated turn counters."
            return TripIntentResponse(tool_worked=True, message=msg, extracted_parameters=extracted_data, active_trip=active_trip, time_stamp=datetime.now(timezone.utc)).model_dump()
        except Exception as e:
            logger.error(f"[{self.name}] DB Error: {e}")
            active_trip = existing_record or self.empty_trip_intent()
            return TripIntentResponse(tool_worked=False, message=str(e), extracted_parameters=extracted_data, active_trip=active_trip, time_stamp=datetime.now(timezone.utc)).model_dump()

    @timeit(step_name="Trip Intent Update Tool", timing_type="Run")
    def run(self, email: str, session_id: str, user_msg: str) -> Dict[str, Any]:
        try:
            # 1. Fetch History and Recent Trips
            history = get_lead_interactions(email, "chat", limit=15, session_id=session_id)
            context = "\n".join([f"{msg.get('role', 'unknown')}: {msg.get('content', '')}" for msg in history]) if history else ""
            
            recent_trips = self.mongo_service.find(
                self.trip_intents_collection, 
                {"lead_id": email}, 
                sort=[("last_updated", -1)], 
                limit=5
            )

            # 2. Parallel LLM Identification and Extraction
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                id_future = executor.submit(self._identify_trip_id, user_msg, context, recent_trips)
                extract_future = executor.submit(self._extract_info, user_msg, context)
                
                identified_id, id_failed = id_future.result()
                extracted_data, extraction_failed = extract_future.result()

            if extraction_failed: 
                return TripIntentResponse(tool_worked=False, message="LLM failed", extracted_parameters={}, active_trip={}, time_stamp=datetime.now(timezone.utc)).model_dump()
            
            # Resolve the final ID: Use identified ID or create a new one
            target_trip_id = identified_id
            if identified_id == "NEW_TRIP":
                target_trip_id = f"trip_{uuid.uuid4().hex[:8]}"
                logger.info(f"[{self.name}] Creating new trip ID: {target_trip_id}")

            # Fetch existing record for the target ID specifically for change detection
            existing_record = self.mongo_service.find_one(self.trip_intents_collection, {"lead_id": email, "trip_id": target_trip_id})
            
            result = self._update_trip_intent(email, target_trip_id, extracted_data, existing_record=existing_record)
            result["trip_id"] = target_trip_id
            return result
        except Exception as e:
            logger.error(f"[{self.name}] Orchestration Error: {e}")
            return TripIntentResponse(tool_worked=False, message=str(e), extracted_parameters={}, active_trip={}, time_stamp=datetime.now(timezone.utc)).model_dump()


if __name__ == "__main__":
    extractor = TripIntentUpdateTool()
    email = "deekshitha.p@gmail.com"
    session_id = "Session_580858"

    # query = "Looking for a trip to Europe in June 2025 for 10 days"
    # response = extractor.run(email=email, session_id=session_id, user_msg=query)
    # print(response)

    test_queries = [
        # Trip 1: European Adventure 
        "I'm flying out of New York for a 3-week trip to Europe starting on September 1st and returning September 22nd. My friends and I (4 people total) are celebrating a graduation.",
        "We want to visit Paris, Rome, and Barcelona! Our total budget is $10,000 for the group.",
        "We really want to focus on historical sightseeing, wine tasting, and exploring local museums. Our main theme is culture and gastronomy.",

        # Trip 2: Asian Backpacking
        "Looking to start my solo backpacking journey from London to Southeast Asia. I'll be going from November 10th to December 10th.",
        "I'm planning to hit up Bangkok and Chiang Mai in Thailand, and then head over to Hanoi in Vietnam. My budget is pretty tight, around $1500.",
        "I'm traveling just for fun and adventure. Hoping to do some jungle trekking, street food tours, and visiting temples.",

        # Trip 3: South American Luxury 
        "My wife and I (2 of us) want a luxury honeymoon starting from Miami. We're thinking a 10-day trip from February 14th to February 24th.",
        "We'd love to split our time between Buenos Aires and Rio de Janeiro. We have a generous budget of $20,000.",
        "We're interested in private tango lessons, fine dining, and relaxing on the beach."
    ]

    for i, q in enumerate(test_queries, 1):
        print(f"\n{'='*20} Test Case {i} {'='*20}")
        print(f"Query: {q}")
        response = extractor.run(email=email, session_id=session_id, user_msg=q)
        import json
        print(f"Full Response:\n{json.dumps(response, indent=2, default=str)}")

# command: python -m ai_core.optimized_lead_nurturing_tools.message_processor.trip_intent_info
