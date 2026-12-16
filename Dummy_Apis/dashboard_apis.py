import os
import json
from fastapi import APIRouter, Query, HTTPException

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

@router.get("/hot-leads")
async def get_hot_leads(
    email: str = Query(None, description="User email")
):
    return load_json_data("hotleads.json")

@router.get("/high-value-prospects")
async def get_high_value_prospects(
    email: str = Query(None, description="User email")
):
    return load_json_data("highvalueprospects.json")

@router.get("/in-progress")
async def get_in_progress(
    email: str = Query(None, description="User email")
):
    return load_json_data("inprogress.json")

@router.get("/leads/dropout")
async def get_dropout_leads(
    email: str = Query(None, description="User email")
):
    return load_json_data("dropout.json")
