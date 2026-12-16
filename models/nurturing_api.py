from pydantic import BaseModel
from typing import Optional, List

class ChatRequest(BaseModel):
    email: str
    message: str
    session_id: Optional[str] = None

class SessionRequest(BaseModel):
    email: str
    session_id: Optional[str] = None

class EmailProcessingRequest(BaseModel):
    email: str
    message: str
    subject: str = "Re: Your Custom Journey"

class CreateSessionResponse(BaseModel):
    status: str
    email: str
    session_id: str

class SessionMeta(BaseModel):
    session_id: str
    last_updated: Optional[str]
    preview: str

class ListSessionsResponse(BaseModel):
    status: str
    email: str
    sessions: List[SessionMeta]

class ChatResponse(BaseModel):
    status: str
    lead_email: str
    session_id: str
    response: str

class EngagementAnalysisRequest(BaseModel):
    email: str