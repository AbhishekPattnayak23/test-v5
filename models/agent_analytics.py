from pydantic import BaseModel
from typing import Optional, List, Any

class AgentLogsQuery(BaseModel):
    email: str
    agent: Optional[str] = None

class AgentLogsResponse(BaseModel):
    lead_id: str
    timestamp: Optional[str] = None
    logs: List[Any] = []
    _id: Optional[str] = None
