import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ai_core.optimized_lead_nurturing_tools.message_processor.personal_info import PersonalInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.behavior_info import BehaviorInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.trip_intent_info import TripIntentUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.question_signals import QuestionSignalExtractor
from ai_core.optimized_lead_nurturing_tools.message_processor.message_processor import MessageProcessor

logger = logging.getLogger(__name__)

router = APIRouter()

# Initialize tools globally so they are ready for requests
logger.info("Initializing Message processor Tools for Testing API...")
try:
    personal_tool = PersonalInfoUpdateTool()
    behavior_tool = BehaviorInfoUpdateTool()
    trip_intent_tool = TripIntentUpdateTool()
    question_tool = QuestionSignalExtractor()
    
    processor = MessageProcessor(
        personal_tool=personal_tool,
        behavior_tool=behavior_tool,
        trip_intent_tool=trip_intent_tool,
        question_tool=question_tool
    )
    logger.info("MessageProcessor and tools initialized successfully.")
except Exception as e:
    logger.error(f"Failed to initialize tools: {e}")

class ProcessRequest(BaseModel):
    email: str
    session_id: str
    query: str

@router.post("/process")
async def process_message(request: ProcessRequest):
    try:
        logger.info(f"Processing query for {request.email} in session {request.session_id}...")
        results = await processor.process_message(
            email=request.email,
            query=request.query,
            session_id=request.session_id
        )
        return {"status": "success", "results": results}
    except Exception as e:
        logger.error(f"Error processing message: {e}")
        raise HTTPException(status_code=500, detail=str(e))
