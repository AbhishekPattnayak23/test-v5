import os
import json
import logging
from typing import Optional
from fastapi import HTTPException
from ai_core.core_agents.agent import Agent
from utils.genai_services import llm, client as instructor_client
from utils.lead_state import LeadStateManager

logger = logging.getLogger(__name__)

# Global State Manager for Conversation History
state_manager = LeadStateManager()

# LEAD-AGNOSTIC SCHEMA
NURTURING_SCHEMA = {
    "agent_name": "Premium Travel Nurturing Expert",
    "agent_description": "A high-end travel consultant specializing in luxury safaris and personalized nurturing.",
    "orchestration_rules": """
1. IntentUpdateTool is MANDATORY and MUST be used for every user interaction, except greeting-only messages.

2. WebSearch MUST be used whenever the request involves:
   * Time-sensitive information (weather, climate, news, events, visa rules, travel restrictions).
   * Location-specific details (safety, local conditions, entry rules, transportation).
   * Feasibility validation (e.g., "Is it safe to travel?", "Is it possible to visit?", "What is the weather like?", "Are flights available?").
   * Pricing, availability, or deals that may change frequently.
   * Any situation where the model is uncertain or the information may be outdated.

3. WebSearch SHOULD NOT be used for:
   * General travel inspiration or generic knowledge.
   * Questions that can be answered reliably from internal knowledge.

4. RecommendPlans MUST be used when the user:
   * asks for travel packages, deals, itineraries, or pricing options
   * asks for recommendations that should lead to a purchasable plan.

5. If the user expresses clear interest in booking, confirms a destination, or asks for next steps, LeadProfiling MUST mark the lead status as "ready_for_sales" and he should be informed that sales team will contact him soon.

6. If both information validation and planning are required, WebSearch MUST run BEFORE RecommendPlans to ensure the recommendations are feasible and up to date.
    """,
    "tools": [
        {
            "tool": "LeadProfiling",
            "enterprise_knowledge": {
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "uri": os.getenv("MONGO_URI", ""),
                            "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                            "collections": [{"lead_data": "lead_data", "lead_events": "lead_events", "lead_profile": "lead_profile"}]
                        }
                    }
                ],
                "enterprise_data_knowledge": {
                    "enterprise_api_knowledge": [],
                    "enterprise_extraction_knowledge": [
                        {
                            "extraction_description": "structured representation of important data points to be extracted",
                            "schema_type": "json",
                            "extraction_schema": "d:/Projects/Lead Nurturing/implementation/Code/LeadNurturingBE/services/lead_generalized_tools/schemas/behavioral_points.json"
                        },
                        {
                            "extraction_description": "structured representation of intention analysis points",
                            "schema_type": "json",
                            "extraction_schema": "d:/Projects/Lead Nurturing/implementation/Code/LeadNurturingBE/services/lead_generalized_tools/schemas/intent_points.json"
                        }
                    ]
                }
            }
        },
        {
            "tool": "RecommendPlans",
            "enterprise_knowledge": {
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "description": "Mongo db integration",
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI", ""),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"lead_data": "lead_data", "lead_events": "lead_events", "lead_profile": "lead_profile","travel_plans":"travel_plans"}]
                            }
                        }
                    ]
                }
            }
        },
        {
            "tool": "WebSearch",
            "enterprise_knowledge": {
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "description": "searches from web",
                            "type": "external",
                            "configuration": {
                                "service": "gemini",
                                "model_name": "gemini-2.5-flash",
                                "api_key": os.getenv("GEMINI_API_KEY", "")
                            }
                        }
                    ]
                },
                "enterprise_data_knowledge": {
                    "enterprise_api_knowledge": [],
                    "enterprise_extraction_knowledge": [
                        {
                            "extraction_description": "structured representation of web search result points to be extracted",
                            "schema_type": "json",
                            "extraction_schema": "d:/Projects/Lead Nurturing/implementation/Code/LeadNurturingBE/services/lead_generalized_tools/schemas/web_search_parameters.json"
                        }
                    ]
                }
            }
        }
    ]
}

# AGENT STORE
_agent_store = {}

# class ChatService:
#     @staticmethod
#     def get_agent_for_user(email: str):
#         global _agent_store
#         if email not in _agent_store:
#             logger.info(f"Initializing NEW Agent instance for lead: {email}")
#             _agent_store[email] = Agent(
#                 llm=llm, 
#                 agent_schema=NURTURING_SCHEMA, 
#                 instructor_client=instructor_client
#             )
#         return _agent_store[email]
# 
#     @staticmethod
#     async def run_chat(email: str, message: str):
#         try:
#             lead_state = state_manager.get_lead_state(email) or {}
#             history = lead_state.get("conversations", [])
#             
#             last_assistant_msg = ""
#             if history:
#                 for msg in reversed(history):
#                     if msg["role"] == "assistant":
#                         last_assistant_msg = msg["content"]
#                         break
# 
#             if last_assistant_msg:
#                 anchored_event = f"USER REPLY TO: {last_assistant_msg}\nCURRENT USER MESSAGE: {message}"
#             else:
#                 anchored_event = message
# 
#             history.append({"role": "user", "content": message})
#             
#             agent = ChatService.get_agent_for_user(email)
#             
#             payload = {
#                 "email": email,
#                 "event_data": anchored_event,
#                 "history": history[-10:]
#             }
#             
#             response = await agent.execute(json.dumps(payload))
#             
#             history.append({"role": "assistant", "content": response})
#             
#             lead_state["conversations"] = history
#             state_manager.set_lead_state(email, lead_state)
#             
#             return {
#                 "status": "success",
#                 "lead_email": email,
#                 "response": response,
#                 "context_anchor": bool(last_assistant_msg)
#             }
# 
#         except Exception as e:
#             logger.exception("Error in ChatService.run_chat execution")
#             raise HTTPException(status_code=500, detail=str(e))
