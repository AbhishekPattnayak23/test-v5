import os
import json
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Any, Dict

router = APIRouter()

def load_json_data(filename: str):
    base_path = os.path.dirname(__file__)
    file_path = os.path.join(base_path, "example_data", filename)
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Data file {filename} not found")
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail=f"Error parsing data file {filename}")

# GET endpoints to fetch details for actions
@router.get("/actions/send-now/{lead_name}")
async def get_send_now(lead_name: str):
    return load_json_data("sendnow.json")

@router.get("/actions/follow-up/{lead_name}")
async def get_follow_up(lead_name: str):
    return load_json_data("followup_meetingreq.json")

@router.get("/actions/send-meeting-request/{lead_name}")
async def get_send_meeting_request(lead_name: str):
    return load_json_data("followup_meetingreq.json")

@router.get("/actions/call-now/{lead_name}")
async def get_call_now(lead_name: str):
    return load_json_data("callnow.json")


# POST endpoints to trigger actions
@router.post("/actions/send-now/{lead_name}")
async def post_send_now(lead_name: str, payload: Dict[str, Any] = None):
    return {"status": "success", "message": f"Send now action triggered successfully for {lead_name}"}

@router.post("/actions/follow-up/{lead_name}")
async def post_follow_up(lead_name: str, payload: Dict[str, Any] = None):
    return {"status": "success", "message": f"Follow up action triggered successfully for {lead_name}"}

@router.post("/actions/send-meeting-request/{lead_name}")
async def post_send_meeting_request(lead_name: str, payload: Dict[str, Any] = None):
    return {"status": "success", "message": f"Meeting request sent successfully to {lead_name}"}

@router.post("/actions/call-now/{lead_name}")
async def post_call_now(lead_name: str, payload: Dict[str, Any] = None):
    return {"status": "success", "message": f"Call logged successfully for {lead_name}"}
