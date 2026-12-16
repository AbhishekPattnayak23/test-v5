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

class QuestionCategory(str, Enum):
    PRICING = "pricing"
    DETAILS = "details"
    ACTIVITIES = "activities"
    ACCOMMODATION = "accommodation"
    LOGISTICS = "logistics"
    DESTINATION = "destination"
    COMPARISON = "comparison"
    POLICY = "policy"
    GENERAL = "general"

class QuestionSource(str, Enum):
    INTERNAL = "internal"
    PRODUCT = "product"
    WEB = "web"

class QuestionItem(BaseModel):
    user_question: str = Field(description="The specific question or part of the message containing the inquiry")
    category: QuestionCategory = Field(description="Category of the question")
    source: QuestionSource = Field(description="Likely source which will be used to answer the question")

class QuestionInsights(BaseModel):
    is_question: bool = Field(description="Whether the message contains any questions or inquiries")
    items: List[QuestionItem] = Field(default_factory=list, description="List of extracted questions/insights")

class QuestionSignalInput(BaseModel):
    email: str
    query: str

class QuestionSignalResponse(BaseModel):
    tool_worked: bool
    message: str
    extracted_parameters: Dict[str, Any]
    active_state: Dict[str, Any]
    document_id: Optional[str] = None
    time_stamp: datetime

class QuestionSignalExtractor:
    def __init__(self):
        self.name = "QuestionSignalExtractor"
        self.llm_client = instructor_client
        self.model = OPENAI_MODEL_NAME
        self.mongo_service = get_shared_mongo()
        self.collection_name = "lead_question_insights"
        self.state_manager = LeadStateManager()
        self.extraction_model = QuestionInsights
        
        # Proactive indexing for CosmosDB filter optimization
        if self.mongo_service is not None:
            self.mongo_service.create_index(self.collection_name, [("lead_email", 1)])

    def empty_question_state(self) -> Dict[str, Any]:
        return {
            "question_history": [],
            "last_question_at": None,
            "is_active_inquirer": False
        }

    def validate_question_schema(self, state: Dict[str, Any]) -> Dict[str, Any]:
        empty = self.empty_question_state()
        for k, v in empty.items():
            if k not in state:
                state[k] = v
        return state

    def _extract_info(self, query: str) -> Tuple[Dict[str, Any], bool]:
        system_prompt = """You are an information extraction assistant for a Lead Nurturing System.
        Your task is to identify if the given message contains any questions or inquires.
        If the message contains MULTIPLE questions, you MUST extract each one as a separate item.
        Classify them into the categories mentioned below and identify the source.
        Make sure that the user_question field is capturing all the data that is required to answer the given user message.
        
        Sources available :
        - web : Information from the web, that the user wants to know.
        - product : Information from the product, that the user wants to know.
        - internal : Information from the internal knowledge base, that the user wants to know.
        
        Categories available :
        - pricing : Questions related to price
        - details : Questions related to details
        - activities : Questions related to activities
        - accommodation : Questions related to accommodation
        - logistics : Questions related to logistics
        - destination : Questions related to destination
        - comparison : Questions related to comparison
        - policy : Questions related to policy
        - general : Questions related to general
        """
        try:
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": query}],
                response_model=self.extraction_model,
                max_retries=2
            )
            return response.model_dump(), False
        except Exception as e:
            logger.error(f"[{self.name}] LLM Error: {e}")
            return {}, True

    def _update_insights(self, email: str, extracted_data: Dict[str, Any]) -> Dict[str, Any]:
        try:
            existing_record = self.mongo_service.find_one(self.collection_name, {"lead_email": email})
            is_new = existing_record is None
            
            active_state = existing_record or self.empty_question_state()
            if "_id" in active_state:
                active_state["_id"] = str(active_state["_id"])
            active_state = self.validate_question_schema(active_state)

            if not extracted_data.get("is_question") or not extracted_data.get("items"):
                return QuestionSignalResponse(tool_worked=True, message="No questions identified.", extracted_parameters=extracted_data, active_state=active_state, document_id=str(existing_record.get("_id")) if existing_record else None, time_stamp=datetime.now(timezone.utc)).model_dump()

            now_iso = datetime.now(timezone.utc).isoformat()
            new_items = extracted_data["items"]
            for item in new_items: item["timestamp"] = now_iso

            active_state["question_history"].extend(new_items)
            active_state["last_question_at"] = now_iso
            active_state["is_active_inquirer"] = True
            active_state["lead_email"] = email
            
            if is_new: active_state["created_at"] = now_iso
            
            update_payload = {k: v for k, v in active_state.items() if k != "_id"}
            self.mongo_service.update_one(self.collection_name, {"lead_email": email}, {"$set": update_payload}, upsert=True)
            
            if is_new: existing_record = self.mongo_service.find_one(self.collection_name, {"lead_email": email})
            doc_id = str(existing_record.get("_id")) if existing_record else None
            
            msg = f"Captured {len(new_items)} questions."
            log_activity(self.mongo_service, email, self.name, "QUESTION_SIGNAL_EXTRACTION", "SUCCESS", msg, {"new_questions": new_items})

            return QuestionSignalResponse(tool_worked=True, message=msg, extracted_parameters=extracted_data, active_state=active_state, document_id=doc_id, time_stamp=datetime.now(timezone.utc)).model_dump()
        except Exception as e:
            logger.error(f"[{self.name}] DB Error: {e}")
            active_state = existing_record or self.empty_question_state() if 'existing_record' in locals() else self.empty_question_state()
            return QuestionSignalResponse(tool_worked=False, message=str(e), extracted_parameters=extracted_data, active_state=active_state, time_stamp=datetime.now(timezone.utc)).model_dump()

    @timeit(step_name="Question Signal Extractor", timing_type="Run")
    def run(self, email: str, query: str) -> Dict[str, Any]:
        try:
            extracted_data, failed = self._extract_info(query)
            if failed: return QuestionSignalResponse(tool_worked=False, message="LLM failed", extracted_parameters={}, active_state={}, time_stamp=datetime.now(timezone.utc)).model_dump()
            return self._update_insights(email, extracted_data)
        except Exception as e:
            logger.error(f"[{self.name}] Error: {e}")
            return QuestionSignalResponse(tool_worked=False, message=str(e), extracted_parameters={}, active_state={}, time_stamp=datetime.now(timezone.utc)).model_dump()


if __name__ == "__main__":
    import json
    extractor = QuestionSignalExtractor()
    email = "deekshitha.p@gmail.com"

    # query =  "What is the price of the product?"
    # response = extractor.run(email,query)

    
    test_queries = [
        "i was looking at the bali 10 day deal and was wondering about the total cost for two people...",
        "The europe tour looks cool but i need to know what exactly is included in the price... also is the flight covered?",
        "was thinking about maldives but only if there are water sports like scuba included",
        "hey about the rajasthan trip... i hope the hotels are at least 4 star. i'm a bit picky about that lol",
        "I'm fine with the itinerary but i'm curious if you guys handle the airport pickups and stuff",
        # "planning a solo trip to iceland in dec. i'm a girl so just checking if it's safe that time of year",
        # "Thomas Cook has a similar thailand package for 50k. why should i choose yours instead",
        # "so if i get sick and can't make it... do i get my money back or is it gone",
        # "May seems like a good time for switzerland but i'm not sure about the weather then",
        # "the safari sounds great! i'm curious about the game drive timings... hope they aren't too early in the morning",
        # "i'm a strict vegan so i'm worried if i'll find food in japan during the tour",
        # "About vietnam... i have an indian passport. i assume i'll need a visa right? and how long does that process take",
        # "is the price you mentioned the final one? just don't want any surprises or hidden fees later on",
        # "the 10 day plan is good but i'd love to spend 2 extra days in paris. is that possible or is it fixed",
        # "Wait the price for the maldives package just went up! it was cheaper yesterday... what happened?"
    ]

    
    for i, q in enumerate(test_queries, 1):
        print(f"\n{'='*20} Test Case {i} {'='*20}")
        print(f"Query: {q}")
        response = extractor.run(email, q)
        print(f"Result: {json.dumps(response.get('extracted_parameters', {}), indent=2)}")


# command: python -m ai_core.optimized_lead_nurturing_tools.message_processor.question_signals
