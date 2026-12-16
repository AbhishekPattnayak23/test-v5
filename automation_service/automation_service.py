import logging
import json
from datetime import datetime, timezone
from typing import Dict, Any, List
from utils.genai_services import llm, client as instructor_client
from data_connectors.mongo_service import MongoDBService
from ai_core.core_agents.agent import Agent
import os

from enterprise_knowledge_schemas.nurturing_agent import OPTIMIZED_NURTURING_SCHEMA
from enterprise_knowledge_schemas.engagement_agent import ENGAGEMENT_AGENT_SCHEMA
from enterprise_knowledge_schemas.email_agent import EMAIL_REPLY_TOOL_DEF

logger = logging.getLogger(__name__)

#-------------------------------------------------------------------------
# Agent Schemas
#-------------------------------------------------------------------------

# Agent definitions reference the master schemas from nurturing_api 
# to maintain production consistency across profiling and engagement.

# We create a specific schema for the automation engagement flow 
# that combines analysis with the ability to reply.
WELCOME_ENGAGEMENT_SCHEMA = {
    "agent_name": "Welcome Engagement Specialist",
    "agent_description": (
        "You are an expert Luxury Travel Concierge. A new lead has just been ingested into our system. "
        "Your task is to: (1) Use the EngagementAnalyserTool to evaluate the lead's current state, "
        "and (2) if appropriate (e.g., they are a new lead), use the EmailReplyTool to send a "
        "highly personalized, warm, and professional welcome email that reflects their travel interests. ask if he is interested in current travel interest"
        "When writing content make sure it written in HTML format because it email rendering",
        "In the Mail at the bottom mention Regards, Kuoni"
    ),
    "tools": ENGAGEMENT_AGENT_SCHEMA["tools"] + [EMAIL_REPLY_TOOL_DEF]
}

#-------------------------------------------------------------------------
# Automation Service
#-------------------------------------------------------------------------

class LeadAutomationService:
    def __init__(self):
        # We'll initialize these later in the process_new_lead if needed, 
        # but here we follow the ParallelAgent constructor pattern.
        self._profiling_agent = None
        self._engagement_agent = None
        
    def get_profiling_agent(self, email: str):
         """Creates a profiling agent using the master production schema."""
         return Agent(llm, OPTIMIZED_NURTURING_SCHEMA, instructor_client)

    def get_engagement_agent(self, email: str):
         """Creates an engagement agent equipped with both analysis and reply tools."""
         return Agent(llm, WELCOME_ENGAGEMENT_SCHEMA, instructor_client)

    async def process_new_lead(self, lead_data: Dict[str, Any]):
        """
        Runs the full profiling and engagement pipeline for a single new lead.
        """
        email = lead_data.get("email") or lead_data.get("lead_email")
        if not email:
            logger.error("Automation: Missing email for new lead processing.")
            return

        # Secondary safety check: Only process if tagged as new
        if lead_data.get("is_new") is False:
            logger.info(f"Automation: Skipping existing lead {email}")
            return

        logger.info(f"--- [Automation] Starting pipeline for {email} ---")

        # 1. Profiling Stage
        # Pass the full raw row data to the agent for intelligence extraction
        profile_msg = f"Task: Extract profiling data for lead {email} from this ingestion row: {json.dumps(lead_data)}"
        
        try:
            # Invoke Profiling
            p_agent = self.get_profiling_agent(email)
            logger.info(f"Invoking Profiling Agent for {email}")
            p_agent.run(profile_msg) # Agent.run is synchronous
            
            # 2. Engagement Stage
            # The agent analyzes current state and sends the first premium follow-up
            engagement_msg = (
                f"Task: Analyze engagement status and send the first welcome email for lead {email}. "
                "Ensure the email is warm, luxury-themed, and references their travel interests."
                f"Current Lead Data:  {json.dumps(lead_data)}"
            )
            e_agent = self.get_engagement_agent(email)
            logger.info(f"Invoking Engagement Agent for {email}")
            e_agent.run(engagement_msg)

            logger.info(f"--- [Automation] Pipeline completed for {email} ---")
            
        except Exception as e:
            logger.error(f"Error in LeadAutomation pipeline for {email}: {e}")

# Global singleton
lead_automation_service = LeadAutomationService()
