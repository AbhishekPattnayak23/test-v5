import argparse
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any

from dotenv import load_dotenv
from bson import ObjectId
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Add the parent directory to sys.path to resolve imports relative to root
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from data_connectors.mongo_service import MongoDBService
from ai_core.optimized_lead_nurturing_tools.engagement_agent.engagement_analyser_tool import EngagementAnalyserTool
from utils.genai_services import llm, client as instructor_client

load_dotenv()
base_url=os.getenv("TRACKING_URL")

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

async def check_and_process_pending_actions(days_threshold: int):
    """
    Scans all leads and checks the last message in their conversations.
    If the last message has role='system', triggers the dropout classifier pipeline.
    Otherwise, does nothing.
    """
    logger.info(f"--- [Scheduler] Running Conversation Check (Threshold: {days_threshold} days) ---")
    
    mongo_service = get_mongo_service()

    # Get all leads
    leads = mongo_service.find("lead_events", {})
    logger.info(f"Total leads to scan: {len(leads)}")
    
    processed_count = 0
    
    for lead in leads:
        lead_email = lead.get("lead_email")
        
        if not lead_email:
            continue
        
        # Get lead_events document for this lead
        lead_events_doc = mongo_service.find_one("lead_events", {"lead_id": lead_email})
        
        # If not found by email, try by lead_id
        if not lead_events_doc:
            lead_id = lead.get("lead_id")
            if lead_id:
                lead_events_doc = mongo_service.find_one("lead_events", {"lead_id": lead_id})
        
        if not lead_events_doc:
            logger.info(f"Lead {lead_email}: No lead_events found. Skipping.")
            continue
        
        # Get conversations array
        conversations = lead_events_doc.get("conversations", [])
        
        if not conversations:
            logger.info(f"Lead {lead_email}: No conversations found. Skipping.")
            continue
        
        # Get the LAST message in conversations
        last_message = conversations[-1]
        last_message_role = last_message.get("role", "")
        
        logger.info(f"Lead {lead_email}: Last conversation role = '{last_message_role}'")
        
        # ONLY trigger if last message role is 'system'
        if last_message_role != "system":
            logger.info(f"  -> Last message is not from system. Skipping.")
            continue
         # Check if last system message is older than 3 minutes
        last_message_timestamp = last_message.get("timestamp")
        if last_message_timestamp:
            try:
                msg_time = datetime.fromisoformat(last_message_timestamp)
                time_diff = datetime.utcnow() - msg_time
                if time_diff < timedelta(minutes=5):
                    logger.info(f"  -> Last system message is only {time_diff.total_seconds():.0f}s old. Waiting for 3 min threshold. Skipping.")
                    continue
            except Exception as e:
                logger.info(f"  -> Could not parse timestamp: {e}. Proceeding anyway.")
        
        # Last message is from system and older than 3 mins - trigger dropout classifier
 
        # Last message is from system - trigger dropout classifier
        logger.info(f"  -> TRIGGERING DROPOUT CLASSIFIER for {lead_email}")
        
        # Call the dropout recovery API
        try:
            import httpx
            async with httpx.AsyncClient(timeout=60) as client:
                api_url=base_url+"/process_dropout_recovery"
                response = await client.post(
                    api_url,
                    json={"lead_email": lead_email}
                )
                if response.status_code == 200:
                    processed_count += 1
                    logger.info(f"  -> Successfully triggered dropout recovery for {lead_email}")
                else:
                    logger.info(f"  -> Failed to trigger dropout recovery: {response.text}")
        except Exception as e:
            logger.info(f"  -> Failed to trigger dropout recovery: {e}")

    logger.info(f"--- [Scheduler] Scan Complete. Triggered {processed_count} dropout checks. ---")


async def daily_engagement_status_update():
    """
    Background task: Runs every 24h to update engagement_status and recommended_action for all leads.
    Includes a 24h throttling check to avoid redundant updates on server restarts.
    """
    logger.info("--- [Scheduler] Starting Daily Engagement Status Update ---")
    
    mongo_service = get_mongo_service()
    engagement_tool = EngagementAnalyserTool()
    
    try:
        leads = mongo_service.find("lead_profile", {})
        logger.info(f"Scanning {len(leads)} leads for engagement updates.")
        
        updated_count = 0
        skipped_count = 0
        now = datetime.now(timezone.utc)
        
        for lead in leads:
            email = lead.get("lead_email")
            if not email:
                continue
                
            # 24h Throttling Check
            analysis_data = lead.get("engagement_analysis") or {}
            last_updated_str = analysis_data.get("last_updated_at")
            
            if last_updated_str:
                try:
                    last_updated = datetime.fromisoformat(last_updated_str.replace('Z', '+00:00'))
                    if (now - last_updated) < timedelta(hours=24):
                        skipped_count += 1
                        continue
                except Exception:
                    pass # Proceed if timestamp is malformed

            try:
                # 1. Evaluate engagement status
                result = engagement_tool.run(email)
                
                # 2. Enrich result with timestamp
                result["last_updated_at"] = now.isoformat()
                
                # 3. Update lead_profile (Store as a structured dictionary)
                mongo_service.update_one(
                    "lead_profile",
                    {"lead_email": email},
                    {"$set": {"engagement_analysis": result}}
                )
                updated_count += 1
                logger.debug(f"Updated engagement for {email}")
            except Exception as e:
                logger.error(f"Failed to update engagement for {email}: {e}")
                
        logger.info(f"--- [Scheduler] Daily Update Complete: {updated_count} updated, {skipped_count} skipped (24h limit). ---")
    except Exception as e:
        logger.error(f"Error in daily_engagement_status_update: {e}")



