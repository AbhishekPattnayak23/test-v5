from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Dict, Any
from b1_agent.nourish_phasing_agent import NourishPhasingAgentTool
from b1_agent.b1_schema import enterprise_knowledge

router = APIRouter()

class B1TestInput(BaseModel):
    user_id: str
    trip_intent: Dict[str, Any]

class B1TestResponse(BaseModel):
    Phase: str
    Nurturing_State: str

@router.post("/test-b1-agent", response_model=B1TestResponse)
async def test_b1_agent(input_data: B1TestInput):
    """
    API to test B1 Agent results.
    Input: user_id and trip_intent (dict).
    Output: phase and nurturing state.
    """
    try:
        # Initialize the tool with enterprise knowledge
        tool = NourishPhasingAgentTool(ep_knowledge=enterprise_knowledge)
        
        # Process the trip data directly
        result = tool.process_trip_data(input_data.trip_intent)
        
        return B1TestResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing B1 Agent test: {str(e)}")
