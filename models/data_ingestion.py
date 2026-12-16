from pydantic import BaseModel, Field
from typing import Dict, Any
import uuid

class EventRegistration(BaseModel):
    data: Dict[str, Any] = Field(..., description="The payload data for the event")

class TravelPlan(BaseModel):
    data: Dict[str, Any] = Field(..., description="The payload data for the travel details")

class LeadData(BaseModel):
    data: Dict[str, Any] = Field(..., description="The payload data for the lead details")

class BulkInsertRequest(BaseModel):
    collection_name: str = Field(..., description="The name of the collection to insert into")
    data: list[Dict[str, Any]] = Field(..., description="List of documents to insert")