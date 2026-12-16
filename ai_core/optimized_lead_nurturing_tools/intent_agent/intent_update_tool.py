import os
import logging
import json
from datetime import datetime, timezone
from pydantic import BaseModel, Field, create_model
from typing import Optional, List, Dict, Any, Union
from langchain_core.tools import StructuredTool
from utils.timer import timeit
from utils.agent_logs import log_activity

from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.genai_services import instructor_client


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# -----------------------------
# Dynamic Schema
# -----------------------------

def schema_to_pydantic(schema: dict):
    model_name = schema.get("entity_name", "DynamicModel").replace(" ", "_").replace("-", "_")
    fields = {}

    for item in schema.get("subset", []):
        raw_name = item.get("entity_name")
        if not raw_name:
            continue

        field_name = raw_name.lower().replace("-", "_")
        description = item.get("description", "")

        if "subset" in item and isinstance(item["subset"], list):
            sub_model = schema_to_pydantic(item)
            fields[field_name] = (Optional[sub_model], Field(default=None, description=description))
        else:
            output_type = item.get("output_type", "str").lower()

            if output_type == "number":
                fields[field_name] = (Optional[float], Field(default=None, description=description))
            elif output_type == "list":
                fields[field_name] = (Optional[List[str]], Field(default=None, description=description))
            else:
                fields[field_name] = (Optional[str], Field(default=None, description=description))

    return create_model(model_name, **fields)


# -----------------------------
# Base Models
# -----------------------------

class IntentUpdateInput(BaseModel):
    email: str
    query: str


class TravelDate(BaseModel):
    day: Optional[Union[int, str]] = Field(default=None, description="Day (1-31) or 'undecided'")
    month: Optional[Union[int, str]] = Field(default=None, description="Month (1-12) or 'undecided'")
    year: Optional[Union[int, str]] = Field(default=None, description="Year or 'undecided'")

class TravelFields(BaseModel):
    destination: Optional[str] = Field(default=None, description="The destination or 'undecided'")
    start_date: Optional[TravelDate] = Field(default=None, description="The start date details")
    end_date: Optional[TravelDate] = Field(default=None, description="The end date details")
    duration_days: Optional[Union[float, str]] = Field(default=None, description="Duration or 'undecided'")
    group_size: Optional[Union[float, str]] = Field(default=None, description="Group size or 'undecided'")
    budget: Optional[Union[float, str]] = Field(default=None, description="Budget or 'undecided'")
    reason_for_travel: Optional[str] = Field(default=None, description="Primary reason for travel (e.g. Honeymoon)")
    activities: Optional[List[str]] = Field(default=None, description="Consise list of activities")
    destination_type: Optional[str] = Field(default=None, description="Beach, Mountains, etc.")
    theme: Optional[str] = Field(default=None, description="Adventure, Luxury, relaxation, etc.")
    start_location: Optional[str] = Field(default=None, description="The origin or departure location of the user")
    intent_score: Optional[str] = Field(default=None, description="Intent level: low, medium, high")

class ExtractedIntent(BaseModel):
    intent_type: str = Field(..., description="CONTINUE, MODIFY, SWITCH, or REJECT")
    fields: TravelFields

class IntentUpdateResponse(BaseModel):
    tool_worked: bool
    message: str
    extracted_parameters: Dict[str, Any]
    active_trip: Dict[str, Any]
    time_stamp: datetime


# -----------------------------
# Intent Tool
# -----------------------------

class IntentUpdateTool:

    def __init__(self, agent_object=None, ep_knowledge=None):

        self.name = "IntentUpdateTool"
        self.agent_object = agent_object
        self.ep_knowledge = ep_knowledge
        self.llm_client = instructor_client

        self.mongo_service = MongoDBService(
            os.getenv("MONGO_URI"),
            os.getenv("MONGO_DB_NAME", "lead_nurturing")
        )

        self.lead_profile_collection = "lead_travel_profile"
        self.mongo_service.create_index(self.lead_profile_collection, [("lead_id", 1)])

        self.state_manager = LeadStateManager()

        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description="Extracts and manages travel intent for leads.",
            args_schema=IntentUpdateInput
        )

    # -----------------------------
    # LLM Extraction + Intent Type
    # -----------------------------

    def extract_parameters(self, query: str, active_trip: Dict[str, Any], history: Optional[List[Dict[str, str]]] = None):

        history_str = json.dumps(history, indent=2) if history else "No previous history."
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        system_prompt = f"""
You are an intelligent travel intent parser for a luxury concierge.

CURRENT DATE/TIME: {now}
(Use this to resolve relative dates like "next month", "in 10 days", etc.)

CONVERSATION HISTORY (Last 20):
{history_str}

Current Active Trip:
{json.dumps(active_trip, indent=2)}

User Query:
"{query}"

Your job:
1. Extract travel fields from the query and history:
   - destination, start_location (departure/origin), start_date, end_date, duration_days,
   - group_size, budget, reason_for_travel, activities, destination_type, theme,
   - start_location, intent_score ('low', 'medium', 'high')

New Rules for Missing/Uncertain Data:
1. NO REFERENCE: If a parameter has never been mentioned in the history or current query, leave it as null (None).
2. EXPLICIT UNCERTAINTY: If the system asked a question (in history) and the user says "not sure", "don't know", or "not decided yet", set that field to "undecided".
3. IGNORED QUESTION: If the system asked a question (in history) about a specific field but the user ignored it in their subsequent message, set that field to "undecided".
4. SUGGESTIONS: If the user asks for suggestions for a field, DO NOT mark it as "undecided" yet. Keep existing values or leave null.
2. Classify intent_type:
   - CONTINUE: Adding info to the same trip.
   - MODIFY: Updating existing info on the same trip.
   - SWITCH: User wants a different destination.
   - REJECT: User wants to cancel or drop the current trip.

Rules:
- "not interested", "cancel" → REJECT
- Different destination → SWITCH
- Same destination → CONTINUE/MODIFY
"""

        try:
            # Use instructor-powered extraction
            response = self.llm_client.chat.completions.create(
                model="gpt-5.2",
                messages=[{"role": "system", "content": system_prompt}],
                response_model=ExtractedIntent
            )
            
            return response.model_dump()

        except Exception as e:
            logger.error(f"LLM extraction failed: {e}")
            return {"intent_type": "CONTINUE", "fields": {}}

    # -----------------------------
    # Merge
    # -----------------------------

    def merge_parameters(self, active_trip, new_data):
        for k, v in new_data.items():
            if v is not None:
                active_trip[k] = v
        return active_trip

    # -----------------------------
    # Empty Trip
    # -----------------------------

    def empty_trip(self):
        return {
            "destination": None,
            "plan_name": None,
            "start_date": {"day": None, "month": None, "year": None},
            "end_date": {"day": None, "month": None, "year": None},
            "group_size": None,
            "budget": None,
            "duration_days": None,
            "activities": None,
            "destination_type": None,
            "theme": None,
            "start_location": None,
            "intent_score": "low",
            "confidence": 0,
            "stage": "exploration"
        }

    def calculate_confidence(self, trip: Dict[str, Any]) -> float:
        """
        Calculates confidence score based on filled fields.
        """
        score = 0.0
        fields_to_check = ["destination", "start_date", "group_size", "budget"]
        for f in fields_to_check:
            val = trip.get(f)
            if val and val != "undecided":
                # For nested date objects, check if any sub-key is present and not undecided
                if isinstance(val, dict):
                    if any(v for v in val.values() if v and v != "undecided"):
                        score += 0.25
                else:
                    score += 0.25
        return round(score, 2)

    def validate_trip_schema(self, trip: Dict[str, Any]) -> Dict[str, Any]:
        """
        Ensures all keys from empty_trip are present.
        """
        empty = self.empty_trip()
        for k, v in empty.items():
            if k not in trip:
                trip[k] = v
        return trip


    # -----------------------------
    # Main Run
    # -----------------------------

    @timeit(step_name="Intent Update Tool", timing_type="Run")
    def run(self, email: str, query: str):

        try:
            mongo = self.mongo_service

            doc = mongo.find_one(
                self.lead_profile_collection,
                {"lead_id": email}
            ) or {}

            active_trip = doc.get("active_trip") or self.empty_trip()
            trip_history = doc.get("trip_history", [])

            # 🛑 Fetch History (Last 20 interactions)
            from utils.nurturing_utils import get_lead_interactions
            history = get_lead_interactions(email, channel="chat", limit=20)

            # 🔥 LLM CALL
            parsed = self.extract_parameters(query, active_trip, history)

            intent_type = parsed.get("intent_type", "CONTINUE")
            extracted_fields = parsed.get("fields", {})

            new_destination = extracted_fields.get("destination")

            # -----------------------------
            # DECISION ENGINE
            # -----------------------------

            if intent_type == "REJECT":

                if active_trip:
                    active_trip = self.validate_trip_schema(active_trip)
                    trip_history.append(active_trip)

                active_trip = self.empty_trip()

            elif intent_type == "SWITCH":

                if active_trip:
                    active_trip = self.validate_trip_schema(active_trip)
                    trip_history.append(active_trip)

                active_trip = self.empty_trip()
                active_trip["destination"] = new_destination

                active_trip = self.merge_parameters(active_trip, extracted_fields)

            elif intent_type in ["CONTINUE", "MODIFY"]:

                active_trip = self.merge_parameters(active_trip, extracted_fields)

            # 🔥 Calculate Confidence
            active_trip["confidence"] = self.calculate_confidence(active_trip)

            # -----------------------------
            # Save
            # -----------------------------

            active_trip = self.validate_trip_schema(active_trip)
            active_trip["last_updated"] = datetime.now(timezone.utc).isoformat()

            mongo.update_one(
                self.lead_profile_collection,
                {"lead_id": email},
                {
                    "$set": {
                        "lead_id": email,
                        "active_trip": active_trip,
                        "trip_history": trip_history,
                        "last_updated": datetime.now(timezone.utc).isoformat()
                    }
                },
                upsert=True
            )

            self.state_manager.invalidate_lead(email)

            return IntentUpdateResponse(
                tool_worked=True,
                message="Intent updated successfully",
                extracted_parameters=extracted_fields,
                active_trip=active_trip,
                time_stamp=datetime.now(timezone.utc)
            ).model_dump()

        except Exception as e:

            logger.error(f"[IntentUpdateTool] Error: {e}")

            return IntentUpdateResponse(
                tool_worked=False,
                message=str(e),
                extracted_parameters={},
                active_trip={},
                time_stamp=datetime.now(timezone.utc)
            ).model_dump()