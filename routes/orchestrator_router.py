from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, Dict, Any
from ai_core.optimized_lead_nurturing_tools.orchestrator import CentralOrchestrator
from ai_core.optimized_lead_nurturing_tools.interaction_engine import InteractionEngine
import logging

logger = logging.getLogger(__name__)

router = APIRouter()
orchestrator = CentralOrchestrator()
interaction_engine = InteractionEngine()

class OrchestratorRequest(BaseModel):
    email: str
    session_id: str
    query: str
    channel: str = "email"

@router.post("/run")
async def orchestrate_message(request: OrchestratorRequest):
    try:
        result = await orchestrator.run(
            email=request.email,
            session_id=request.session_id,
            query=request.query,
            channel=request.channel
        )
        return result
    except Exception as e:
        logger.error(f"Error in orchestrator API: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/interact")
async def interact_message(request: OrchestratorRequest):
    try:
        result = await interaction_engine.run(
            email=request.email,
            session_id=request.session_id,
            query=request.query,
            channel=request.channel
        )
        return result
    except Exception as e:
        logger.error(f"Error in interaction engine API: {e}")
        raise HTTPException(status_code=500, detail=str(e))
