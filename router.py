from fastapi import APIRouter, Depends
from routes import data_ingestion, user_login, agent_analytics, email_integration, chat_api, nurturing_api, lead_profile_apis, session_handler, whatsapp_api
from Dummy_Apis.dummy_routes import dummy_router
from routes import data_ingestion, user_login, agent_analytics, email_integration, chat_api, nurturing_api, lead_profile_apis, session_handler, testing_api, dashboard_apis, lead_details_apis, orchestrator_router
from utils.user_login import get_current_user
from HITL.hitl_api import router as hitl_router
from b1_agent.b1_api import router as b1_router

api_router = APIRouter()

# Public Routes
api_router.include_router(user_login.router, tags=["User Login"])

# Secured Routes (Bearer Token)
api_router.include_router(data_ingestion.router, tags=["Data Ingestion"], dependencies=[Depends(get_current_user)])
api_router.include_router(agent_analytics.router, tags=["Agent Analytics"], dependencies=[Depends(get_current_user)])
api_router.include_router(email_integration.router, tags=["Email Integration"], dependencies=[Depends(get_current_user)])
api_router.include_router(nurturing_api.router, tags=["Unified Nurturing Agent"])
api_router.include_router(lead_profile_apis.router, tags=["Lead Profile APIs"], dependencies=[Depends(get_current_user)])
api_router.include_router(session_handler.router, tags=["Session Management"])

# External Integrations
api_router.include_router(whatsapp_api.router, tags=["WhatsApp Integration"])

# Dummy APIs
# api_router.include_router(dummy_router, tags=["Dummy APIs"])

# B1 Agent Test APIs
api_router.include_router(b1_router, prefix="/b1", tags=["B1 Agent"])
# Testing Routes
api_router.include_router(testing_api.router, tags=["Testing"])
api_router.include_router(dashboard_apis.router, tags=["Dashboard APIs"])
api_router.include_router(lead_details_apis.router, tags=["Lead Details APIs"])
api_router.include_router(hitl_router, prefix="/hitl", tags=["HITL"])
api_router.include_router(orchestrator_router.router, prefix="/orchestrator", tags=["Orchestrator"])
