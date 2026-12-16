from pydantic import BaseModel
from typing import Optional, List

class ProactiveMessageRequest(BaseModel):
    phone_number: str
    template_name: str
    language_code: str = "en_US"
    variables: Optional[List[str]] = None

class SimulateMessageRequest(BaseModel):
    message: str
    sender_phone: str
