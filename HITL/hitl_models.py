from pydantic import BaseModel
from typing import Optional, List, Dict, Any

class B2AgentInput(BaseModel):
    category_code: str
    reason_string: str
    priority_hint: str
    lead_id: str
    message_id: str
    trip_id: str
    contexts_snapshot: Dict[str, Any]
    ui_actions: List[str]

class HitlReviewItem(BaseModel):
    lead_id: str
    category_code: str
    priority: str
    reason_string: str
    lead_personal_info: str
    trip_id: str
    ai_suggested_info: str
    preview: str
    contexts_snapshot: Dict[str, Any]
    ui_actions: List[str]

class SalespersonAction(BaseModel):
    lead_id: str
    category_code: str
    priority: str
    reviewer_id: str
    lead_personal_info: str
    trip_id: str
    suggested_info: str
    preview: str
    reason_string: str
    additional_details: str
    reviewer_notes: str
    ui_action_taken: List[str]
