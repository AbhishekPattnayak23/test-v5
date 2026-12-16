from fastapi import APIRouter, Depends, Query, HTTPException
from data_connectors.mongo_service import MongoDBService, AsyncMongoDBService
import os
from dotenv import load_dotenv
import logging
from models.lead_profile_apis import OTPRequest, OTPVerify, PaginationQuery, LeadEmailQuery, LeadEmailPaginationQuery
from api_services.lead_profile_apis import LeadProfileService

load_dotenv()

logger = logging.getLogger(__name__)

router = APIRouter()

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

def get_async_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return AsyncMongoDBService(uri, db_name)

@router.get("/lead-management/summary")
async def get_lead_management_summary(
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    KPI Overview: Total leads, high intent, medium intent, at risk, and negotiation.
    """
    return await LeadProfileService.get_summary(mongo_service)

@router.get("/lead-management/lead-details")
async def get_lead_management_details(
    query: PaginationQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Paginated lead details including lead name, email, company, intent score, journey state, risk level, and last activity.
    """
    return await LeadProfileService.get_lead_details(query.page, query.limit, mongo_service)

@router.get("/lead-management/lead-info/{lead_email}")
async def get_lead_info(
    query: LeadEmailQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Returns core lead identity and meta information for a given lead email.
    Includes: personal_information, lead_meta, journey_stage, travel_profile.
    """
    return await LeadProfileService.get_lead_info(query.lead_email, mongo_service)

@router.get("/lead-management/export-leads")
async def export_leads(
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Exports the current leads into an Excel file.
    """
    return await LeadProfileService.export_leads(mongo_service)

@router.get("/lead-management/overview/{lead_email}")
async def get_overview(
    query: LeadEmailQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Returns a flattened overview combining personal_information and preferences from behavioral_profile.
    """
    return await LeadProfileService.get_overview(query.lead_email, mongo_service)

@router.get("/lead-management/intent-analysis/{lead_email}")
async def get_intent_analysis(
    query: LeadEmailQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Returns the travel_profile for a lead to be used for Intent Analysis.
    """
    return await LeadProfileService.get_intent_analysis(query.lead_email, mongo_service)

@router.get("/lead-management/recommendations/{lead_email}")
async def get_recommendations(
    query: LeadEmailQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Returns the recommended_plans for a specific lead to be displayed on the UI.
    """
    return await LeadProfileService.get_recommendations(query.lead_email, mongo_service)

@router.get("/lead-management/email-actions/{lead_email}")
async def get_email_actions(
    query: LeadEmailPaginationQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Returns the paginated list of email messages sent by the Agent (system) from lead_conversations.
    """
    return await LeadProfileService.get_email_actions(query.lead_email, query.page, query.limit, mongo_service)

@router.get("/lead-management/interactions/{lead_email}")
async def get_lead_interactions(
    query: LeadEmailQuery = Depends(),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """
    Returns all interactions for a specific lead, categorized by 'email' and 'chat' channels.
    """
    return await LeadProfileService.get_lead_interactions(query.lead_email, mongo_service)

@router.get("/lead-management/engagement-analysis/{lead_email}")
async def get_engagement_analysis(
    query: LeadEmailQuery = Depends()
):
    """
    Returns the engagement analysis for a given lead email.
    """
    return await LeadProfileService.get_engagement_analysis(query.lead_email)

@router.get("/lead-management/hot-leads")
async def get_hot_leads(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Returns all leads with high intent score from lead_travel_profile, 
    enriched with personal info from lead_profile and plans from lead_recommended_plans.
    """
    return await LeadProfileService.get_hot_leads(mongo_service)

@router.get("/lead-management/high-prospects")
async def get_high_prospects(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Returns leads associated with high-value plans (price > 200,000).
    Includes personal info, location, active trip, and the filtered high-value plans.
    """
    return await LeadProfileService.get_high_prospects(mongo_service)

@router.get("/lead-management/dropouts")
async def get_dropouts(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Returns all leads with 'DROPPED' status, enriched with travel profile
    and the AI-generated dropout/recovery analysis.
    """
    return await LeadProfileService.get_dropouts(mongo_service)

@router.get("/lead-management/ongoing-leads")
async def get_ongoing_leads(
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Returns all 'Ongoing' leads: leads that are not Hot, not High Prospects, and not Dropouts.
    """
    return await LeadProfileService.get_ongoing_leads(mongo_service)

# @router.get("/lead-management/resolve-hash/{hashed_email}")
# async def resolve_hash(
#     hashed_email: str,
#     mongo_service: MongoDBService = Depends(get_mongo_service)
# ):
#     """
#     Resolves a hashed email to the actual lead's email.
#     """
#     return await LeadProfileService.get_lead_email_by_hash(hashed_email)

# @router.get("/lead-management/get-hash/{lead_email}")
# async def get_hash(
#     lead_email: str
# ):
#     """
#     Generates a hash (Base64) for the given lead email.
#     """
#     from utils.email_hashing import generate_email_hash
#     return {"hashed_email": generate_email_hash(lead_email)}

@router.delete("/lead-management/{lead_email}")
async def delete_lead(
    lead_email: str,
    mongo_service: AsyncMongoDBService = Depends(get_async_mongo_service)
):
    """
    Deletes a lead and all associated data from the database.
    """
    return await LeadProfileService.delete_lead(lead_email, mongo_service)
