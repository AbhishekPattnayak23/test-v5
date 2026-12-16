import logging
from fastapi import APIRouter, HTTPException
from typing import Dict

from models.nurturing_api import (
    CreateSessionResponse, ListSessionsResponse, 
    SessionRequest
)
from api_services.session_handler import SessionService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/session")

@router.post("/create", response_model=CreateSessionResponse)
async def create_session_api(request: SessionRequest):
    """Generates a new session ID for the lead."""
    return await SessionService.create_session(request.email)

@router.post("/list", response_model=ListSessionsResponse)
async def list_sessions_api(request: SessionRequest):
    """Lists all unique sessions for the lead."""
    return await SessionService.list_sessions(request.email)

@router.post("/delete")
async def delete_session_api(request: SessionRequest):
    """Removes a session from local state and DB history."""
    if not request.session_id:
        raise HTTPException(status_code=400, detail="session_id is required for deletion")
    return await SessionService.delete_session(request.email, request.session_id)

@router.post("/history")
async def get_chat_history_api(request: SessionRequest):
    """Fetches the full chat history for a specific session ID."""
    if not request.session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    return await SessionService.get_history(request.email, request.session_id)
