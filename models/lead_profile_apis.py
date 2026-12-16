from pydantic import BaseModel

class OTPRequest(BaseModel):
    email: str

class OTPVerify(BaseModel):
    email: str
    otp: str

class PaginationQuery(BaseModel):
    page: int = 1
    limit: int = 10

class LeadEmailQuery(BaseModel):
    lead_email: str

class LeadEmailPaginationQuery(PaginationQuery):
    lead_email: str
