import logging
from typing import List, Union, Optional
from fastapi import APIRouter, HTTPException

from HITL.hitl_models import HitlReviewItem, SalespersonAction
from HITL.hitl_layer import get_hitl_item, process_salesperson_action

logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/{lead_id}", response_model=Union[HitlReviewItem, dict])
async def fetch_hitl_item(lead_id: str, trip_id: Optional[str] = None):
    """
    Retrieve a pending HITL item for a specific lead, with an optional trip_id filter.
    """
    try:
        item = get_hitl_item(lead_id, trip_id)
        if not item:
            return {"message": "No pending HITL item found", "lead_id": lead_id, "trip_id": trip_id}
        return item
    except Exception as e:
        logger.error(f"Error fetching HITL item for {lead_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch HITL item")

@router.post("/{lead_id}/action")
async def submit_hitl_action(lead_id: str, action_data: SalespersonAction, trip_id: Optional[str] = None):
    """
    Submit a salesperson's decision/action for a pending HITL item.
    This includes editing information or taking specific actions.
    """
    try:
        # Priority check: ensure ID consistency
        if lead_id != action_data.lead_id:
            raise HTTPException(status_code=400, detail="Lead ID in URL does not match Lead ID in payload")
        
        # If trip_id is provided in URL/Query, it should match the payload
        if trip_id and trip_id != action_data.trip_id:
            raise HTTPException(status_code=400, detail="Trip ID in query does not match Trip ID in payload")
            
        success = process_salesperson_action(lead_id, action_data)
        if not success:
            detail_msg = f"No pending HITL item found for lead_id: {lead_id}"
            if action_data.trip_id:
                detail_msg += f" and trip_id: {action_data.trip_id}"
            raise HTTPException(status_code=404, detail=detail_msg)
            
        return {"status": "success", "message": "Action processed successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing HITL action for {lead_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to process HITL action")
