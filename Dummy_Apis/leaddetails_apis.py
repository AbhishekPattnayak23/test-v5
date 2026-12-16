import os
import json
from fastapi import APIRouter, HTTPException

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

@router.get("/leads/{lead_name}/full-details")
async def get_lead_full_details(lead_name: str):
    return load_json_data("lead_details.json")
