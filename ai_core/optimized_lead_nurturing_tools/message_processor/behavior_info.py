import os
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple
from pydantic import BaseModel, Field
from enum import Enum
from langchain_core.tools import StructuredTool

from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.timer import timeit
from utils.agent_logs_v2 import log_activity
from utils.genai_services import instructor_client_41, OPENAI_MODEL_NAME_41
from utils.nurturing_utils_v2 import get_shared_mongo

instructor_client = instructor_client_41
OPENAI_MODEL_NAME = OPENAI_MODEL_NAME_41

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class PersonaType(str, Enum):
    EXPLORER = "Explorer"
    VALIDATOR = "Validator"
    DELEGATOR = "Delegator"
    DEAL_SEEKER = "Deal Seeker"

class BudgetSegment(str, Enum):
    BUDGET = "Budget"
    MID = "Mid"
    LUXURY = "Luxury"

class EngagementLevel(str, Enum):
    PROACTIVE = "Proactive"
    RESPONSIVE = "Responsive"
    PASSIVE = "Passive"
    NEUTRAL = "Neutral"

class EmotionLabel(str, Enum):
    EXCITED = "excited"
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    CURIOUS = "curious"
    CONFUSED = "confused"
    HESITANT = "hesitant"
    FRUSTRATED = "frustrated"

class SignalCategory(str, Enum):
    PRICE = "price"
    DESTINATION = "destination"
    TIME = "time"
    TRUST = "trust"
    ACCOMMODATION = "accommodation"
    TRANSPORT = "transport"
    EXPERIENCE = "experience"
    SERVICE = "service"

class SignalType(str, Enum):
    OBJECTION = "objection"
    PREFERENCE = "preference"
    CONSTRAINT = "constraint"
    INTENT = "intent"
    FEEDBACK = "feedback"

class ConversationStage(str, Enum):
    DISCOVERY = "Discovery"
    PLANNING = "Planning"
    NEGOTIATION = "Negotiation"
    BOOKING = "Booking"
    POST_PURCHASE = "Post-Purchase"
    CLOSING = "Closing"

class TravelPreferences(BaseModel):
    accommodation: Optional[str] = Field(default=None, description="Preferred accommodation type (e.g., Hotel, Villa, Hostel)")
    flight_class: Optional[str] = Field(default=None, description="Preferred flight class (e.g., Economy, Business, First)")
    preferred_stars: Optional[str] = Field(default=None, description="Preferred hotel star rating")
    destination_type: Optional[str] = Field(default=None, description="Preferred destination type (e.g., Beach, Mountain, City)")
    travel_style: Optional[str] = Field(default=None, description="Travel group composition (e.g., Solo, Family, Group, Couples)")
    meals: Optional[str] = Field(default=None, description="Meal preferences or restrictions")
    comm_channel: Optional[str] = Field(default=None, description="Preferred communication channel")

class Engagement(BaseModel):
    # avg_response_time: Optional[float] = Field(default=None, description="Average response time in seconds (if can be inferred)")
    # is_customer_initiated: Optional[bool] = Field(default=None, description="Whether the interaction was customer initiated")
    engagement_level: Optional[EngagementLevel] = Field(default=None, description="Inferred engagement level (Proactive, Responsive, Passive, Neutral)")

class BehaviorPattern(BaseModel):
    segment: BudgetSegment = Field(description="The Segment to which the user belongs to : Luxury, Mid, Budget")
    confidence: float = Field(description="Confidence score for the inference (0-1)")
    reasoning: str = Field(description="Reasoning for the inferred segment")

class TravelerInsights(BaseModel):
    emotion: Optional[EmotionLabel] = Field(default=None, description="Inferred emotion label")
    persona: Optional[PersonaType] = Field(default=None, description="Inferred traveler persona")
    stage: Optional[ConversationStage] = Field(default=None, description="Current conversation stage")
    behavior_pattern: Optional[BehaviorPattern] = Field(default=None, description="Inferred behavior pattern including segment, confidence, and reasoning. Leave null if no segment can be inferred.")


class KeySignal(BaseModel):
    signal_type: SignalType = Field(..., description="Type of signal")
    category: SignalCategory = Field(..., description="Category of signal")
    value: str = Field(..., description="Value of the signal")

class BehaviorSignals(BaseModel):
    travel_preferences: TravelPreferences = Field(default_factory=TravelPreferences)
    engagement: Engagement = Field(default_factory=Engagement)
    traveler_insights: TravelerInsights = Field(default_factory=TravelerInsights)
    key_signals: List[KeySignal] = Field(default_factory=list)

class BehaviorInfoExtraction(BaseModel):
    behavior_signals: BehaviorSignals = Field(..., description="Lead behavior signals and patterns")

class BehaviorInfoResponse(BaseModel):
    tool_worked: bool
    message: str
    extracted_parameters: Dict[str, Any]
    active_state: Dict[str, Any]
    document_id: Optional[str] = None
    time_stamp: datetime

class BehaviorInfoUpdateTool:
    def __init__(self, agent_object=None, ep_knowledge=None, model: Optional[str] = None):
        self.name = "BehaviorInfoUpdateTool"
        self.llm_client = agent_object.llm_client if agent_object else instructor_client
        self.model = model or OPENAI_MODEL_NAME
        self.mongo_service = get_shared_mongo()
        self.behavior_signals_collection = "lead_behavior_signals"
        self.state_manager = LeadStateManager()
        self.extraction_model = BehaviorInfoExtraction
        
        # Proactive indexing for CosmosDB filter optimization
        if self.mongo_service is not None:
            self.mongo_service.create_index(self.behavior_signals_collection, [("lead_email", 1)])

    def empty_behavior_state(self) -> Dict[str, Any]:
        return {
            "travel_preferences": {
                "accommodation": None,
                "flight_class": None,
                "preferred_stars": None,
                "destination_type": None,
                "travel_style": None,
                "meals": None,
                "comm_channel": None
            },
            "engagement": {
                "engagement_level": None
            },
            "traveler_insights": {
                "emotion": None,
                "persona": None,
                "stage": None,
                "behavior_pattern": None
            },
            "key_signals": []
        }

    def validate_behavior_schema(self, behavior: Dict[str, Any]) -> Dict[str, Any]:
        empty = self.empty_behavior_state()
        for k, v in empty.items():
            if k not in behavior:
                behavior[k] = v
            elif isinstance(v, dict) and isinstance(behavior.get(k), dict):
                for sub_k, sub_v in v.items():
                    if sub_k not in behavior[k]:
                        behavior[k][sub_k] = sub_v
        return behavior

    def _flatten_dict(self, d: Dict[str, Any], parent_key: str = '', sep: str = '.') -> Dict[str, Any]:
        items = []
        for k, v in d.items():
            new_key = f"{parent_key}{sep}{k}" if parent_key else k
            if isinstance(v, dict): items.extend(self._flatten_dict(v, new_key, sep=sep).items())
            else: items.append((new_key, v))
        return dict(items)

    def _extract_info(self, query: str, context: Optional[str] = None) -> Tuple[Dict[str, Any], bool]:
        system_prompt = """
        You are an expert behavioral analyst. Your task is to analyze the user's latest message to extract and infer behavioral signals.

        **EXTRACTION GOALS:**
        1. **Explicit Preferences**: Identify mentions of accommodation, flight class, star ratings, destination types, group composition (travel_style), and meal preferences.
        2. **Traveler Insights (Inference)**:
           - **Emotion**: Infer the user's current sentiment. Allowed values: [excited, positive, neutral, curious, confused, hesitant, frustrated].
           - **Persona**: Infer the traveler persona based on these archetypes:
             - **Explorer**: Open-minded, seeking inspiration, and exploring multiple options.
             - **Validator**: Has firm requirements; seeks proof or validation that specific standards will be met.
             - **Delegator**: Values ease and expertise; prefers the agent to take the lead and handle details.
             - **Deal Seeker**: Primary focus is price, value-for-money, and finding the best deal.
           - **Conversation Stage**: Infer the current stage. Allowed values: [Discovery, Planning, Negotiation, Booking, Post-Purchase, Closing].
           - **Behavior Pattern**:
             - **Segment**: Infer the spending category. Allowed values: [Budget, Mid, Luxury]. 
               **CRITICAL**: Infer the Segment based on strong implicit context or explicit financial/quality evidence (e.g., 'luxury', '5-star'). You must NEVER miss explicit mentions. If you infer a segment, you MUST output the `behavior_pattern` object with ALL THREE fields: `segment`, `confidence` (float 0.0-1.0), and `reasoning`. Otherwise, leave `behavior_pattern` null.
           - **Engagement**: Infer the user's engagement level based on these definitions:
             - **Proactive**: Initiates conversation, volunteers detailed information unprompted, or asks questions.
             - **Responsive**: Answers questions directly and politely when prompted.
             - **Passive**: Gives minimal, short answers and requires heavy prompting.
             - **Neutral**: Standard engagement, neither highly enthusiastic nor dismissive.
        3. **Key Signals**:
           - Identify significant positive or negative cues.
           - **Type**: [objection, preference, constraint, intent, feedback].
           - **Category**: [price, destination, time, trust, accommodation, transport, experience, service].
           - **Value**: A concise summary of the signal.
           - **CRITICAL**: Every signal MUST include all three fields (Type, Category, and Value). Never omit any of them.
           - **AVOID DUPLICATION**: Do not duplicate data between sections. If a detail (like destination, accommodation, flight class, or meal preference) is already captured in Explicit Preferences, do NOT create a redundant Key Signal for it. Key Signals must only capture nuanced objections, constraints, or unique feedback that cannot be represented in the Explicit Preferences section.

        **GUIDELINES:**
        - Focus only on what can be extracted or inferred from the current message.
        - If a field is not present or cannot be inferred, leave it null.
        - Do not hallucinate or invent details not supported by the message.
        """


        try:
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": query}],
                response_model=self.extraction_model,
                max_retries=2
            )
            return response.model_dump(exclude_none=True), False
        except Exception as e:
            logger.error(f"[{self.name}] LLM Error: {e}")
            return {}, True

    def _update_behavior(self, email: str, extracted_data: Dict[str, Any], existing_record: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            signals_data = extracted_data.get("behavior_signals", {})
            update_data = self._flatten_dict(signals_data)

            if existing_record is None:
                existing_record = self.mongo_service.find_one(self.behavior_signals_collection, {"lead_email": email})
            
            is_new = existing_record is None
            active_state = existing_record or self.empty_behavior_state()
            if "_id" in active_state:
                active_state["_id"] = str(active_state["_id"])
            active_state = self.validate_behavior_schema(active_state)
            
            cumulative_list_fields = ["key_signals"]
            changed = False

            for key, value in update_data.items():
                if value is None: continue
                path = key.split(".")
                curr = active_state
                for p in path[:-1]:
                    if p not in curr or not isinstance(curr[p], dict):
                        curr[p] = {}
                    curr = curr[p]
                
                last_key = path[-1]
                if any(key.endswith(f) for f in cumulative_list_fields):
                    if isinstance(value, list):
                        curr_list = curr.get(last_key, [])
                        new_items = [i for i in value if i not in curr_list]
                        if new_items:
                            curr[last_key] = curr_list + new_items
                            changed = True
                else:
                    if curr.get(last_key) != value:
                        curr[last_key] = value
                        changed = True

            if not changed and not is_new:
                return BehaviorInfoResponse(tool_worked=True, message="No changes.", extracted_parameters=extracted_data, active_state=active_state, document_id=str(existing_record.get("_id")) if existing_record else None, time_stamp=datetime.now(timezone.utc)).model_dump()

            now_iso = datetime.now(timezone.utc).isoformat()
            active_state["lead_email"] = email
            active_state["last_updated"] = now_iso
            
            if is_new: active_state["created_at"] = now_iso
            
            update_payload = {k: v for k, v in active_state.items() if k != "_id"}
            self.mongo_service.update_one(self.behavior_signals_collection, {"lead_email": email}, {"$set": update_payload}, upsert=True)
            
            if is_new: existing_record = self.mongo_service.find_one(self.behavior_signals_collection, {"lead_email": email})
            
            self.state_manager.invalidate_lead(email)
            log_activity(self.mongo_service, email, self.name, "BEHAVIORAL_INFO_UPDATE", "SUCCESS", "Updated", {"updates": update_data})

            return BehaviorInfoResponse(tool_worked=True, message="Success", extracted_parameters=extracted_data, active_state=active_state, document_id=str(existing_record.get("_id")) if existing_record else None, time_stamp=datetime.now(timezone.utc)).model_dump()
        except Exception as e:
            logger.error(f"[{self.name}] DB Error: {e}")
            active_state = existing_record or self.empty_behavior_state()
            return BehaviorInfoResponse(tool_worked=False, message=str(e), extracted_parameters=extracted_data, active_state=active_state, time_stamp=datetime.now(timezone.utc)).model_dump()

    @timeit(step_name="Behavior Info Update Tool", timing_type="Run")
    def run(self, email: str, query: str) -> Dict[str, Any]:
        try:
            existing_record = self.mongo_service.find_one(self.behavior_signals_collection, {"lead_email": email})
            context = f"Existing Travel Preferences: {existing_record.get('travel_preferences')}" if existing_record and existing_record.get("travel_preferences") else None
            
            extracted_data, failed = self._extract_info(query, context=context)
            if failed: return BehaviorInfoResponse(tool_worked=False, message="LLM failed", extracted_parameters={}, active_state={}, time_stamp=datetime.now(timezone.utc)).model_dump()
            
            return self._update_behavior(email, extracted_data, existing_record=existing_record)
        except Exception as e:
            logger.error(f"[{self.name}] Error: {e}")
            return BehaviorInfoResponse(tool_worked=False, message=str(e), extracted_parameters={}, active_state={}, time_stamp=datetime.now(timezone.utc)).model_dump()


if __name__ == "__main__":
    extractor = BehaviorInfoUpdateTool()

    email = "deekshitha.p@gmail.com"

    # query = "I'm interested in a trip to Bali."
    # response = extractor.run(email=email, query=query)
    
    test_queries = [
        "I'm a luxury traveler and only stay in 5-star hotels.",
        "I prefer traveling solo to beach destinations like the Maldives.",
        "Can you send the itinerary over WhatsApp? I'm rarely on email.",
        "I'm feeling really frustrated with the slow responses lately.",
        "I'm looking for a family trip with vegetarian meal options.",
        "As a business traveler, I need a flight with a good business class cabin.",
        "I'm mostly interested in adventure activities like hiking and rafting.",
        "I've been comparing your prices with other agencies for a while now.",
        "I'm a budget-conscious traveler looking for decent 3-star stays.",
        "Is there any way to get a customized plan for a group of 15 people?",
        "I love city tours but hate crowded tourist spots.",
        "I'm currently in the research phase, just gathering some ideas.",
        "The last trip you planned for me was amazing! I'm back for more.",
        "I need an accommodation that is pet-friendly.",
        "I'm interested in the spiritual side of India, specifically ashrams and temples."
    ]
    
    for i, q in enumerate(test_queries, 1):
        print(f"\n{'='*20} Test Case {i} {'='*20}")
        print(f"Query: {q}")
        response = extractor.run(email=email, query=q)
        import json
        print(f"Full Response:\n{json.dumps(response, indent=2, default=str)}")

# command: python -m ai_core.optimized_lead_nurturing_tools.message_processor.behavior_info``