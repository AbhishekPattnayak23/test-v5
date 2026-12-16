import asyncio
import logging
import concurrent.futures
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from ai_core.optimized_lead_nurturing_tools.message_processor.personal_info import PersonalInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.behavior_info import BehaviorInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.trip_intent_info import TripIntentUpdateTool
from ai_core.optimized_lead_nurturing_tools.message_processor.question_signals import QuestionSignalExtractor
from utils.nurturing_utils_v2 import get_shared_mongo

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class MessageProcessor:
    def __init__(
        self, 
        personal_tool: PersonalInfoUpdateTool, 
        behavior_tool: BehaviorInfoUpdateTool, 
        trip_intent_tool: TripIntentUpdateTool,
        question_tool: QuestionSignalExtractor,
        mongo_service: Optional[Any] = None
    ):
        self.personal_tool = personal_tool
        self.behavior_tool = behavior_tool
        self.trip_intent_tool = trip_intent_tool
        self.question_tool = question_tool
        self.mongo_service = mongo_service or get_shared_mongo()
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)

    async def process_message(
        self, 
        email: str, 
        query: str, 
        session_id: str
    ) -> Dict[str, Any]:
        logger.info(f"[MessageProcessor] Starting parallel extraction for: {email}")
        loop = asyncio.get_running_loop()
        try:
            tasks = [
                loop.run_in_executor(self.executor, self.personal_tool.run, email, query),
                loop.run_in_executor(self.executor, self.behavior_tool.run, email, query),
                loop.run_in_executor(self.executor, self.trip_intent_tool.run, email, session_id, query),
                loop.run_in_executor(self.executor, self.question_tool.run, email, query)
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            personal_res = self._handle_task_result(results[0], "Personal Info")
            behavior_res = self._handle_task_result(results[1], "Behavior Info")
            trip_intent_res = self._handle_task_result(results[2], "Trip Intent")
            question_res = self._handle_task_result(results[3], "Question Insights")
            
            behavior_id = behavior_res.get("document_id")
            question_id = question_res.get("document_id")
            resolved_trip_id = trip_intent_res.get("trip_id")
            
            if resolved_trip_id and trip_intent_res.get("tool_worked"):
                if behavior_id or question_id:
                    await self._link_documents_to_trip(email, resolved_trip_id, behavior_id, question_id)
            
            return {
                "personal": personal_res,
                "behavior": behavior_res,
                "trip_intent": trip_intent_res,
                "question_insights": question_res,
                "metadata": {
                    "lead_email": email,
                    "session_id": session_id,
                    "processed_at": datetime.now(timezone.utc).isoformat()
                }
            }
        except Exception as e:
            logger.error(f"[MessageProcessor] Fatal orchestration error: {e}")
            return {"status": "error", "message": str(e), "timestamp": datetime.now(timezone.utc).isoformat()}

    def _handle_task_result(self, result: Any, tool_name: str) -> Dict[str, Any]:
        if isinstance(result, Exception):
            logger.error(f"[MessageProcessor] {tool_name} failed: {result}")
            return {"tool_worked": False, "message": str(result), "extracted_parameters": {}}
        return result

    async def _link_documents_to_trip(self, email: str, trip_id: str, behavior_id: Optional[str] = None, question_id: Optional[str] = None):
        try:
            logger.info(f"[MessageProcessor] Linking documents to trip {trip_id} (Behavior: {behavior_id}, Questions: {question_id})")
            
            update_fields = {"last_linked_at": datetime.now(timezone.utc).isoformat()}
            if behavior_id:
                update_fields["behavior_id"] = behavior_id
            if question_id:
                update_fields["question_insights_id"] = question_id

            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                self.executor,
                self.mongo_service.update_one,
                "lead_trip_intents",
                {"lead_id": email, "trip_id": trip_id},
                {"$set": update_fields}
            )
        except Exception as e:
            logger.error(f"[MessageProcessor] Linkage failed: {e}")
