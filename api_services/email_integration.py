import os
import logging
from datetime import datetime
from email_read import GmailMailboxReader
from data_connectors.mongo_service import MongoDBService
from api_services.nurturing_api import NurturingService

logger = logging.getLogger(__name__)

class EmailIntegrationService:
    @staticmethod
    async def perform_email_sync(mongo_service: MongoDBService, gmail_reader: GmailMailboxReader):
        """
        Core logic to sync email replies, can be called by API or background task.
        """
        try:
            messages = gmail_reader.fetch_messages(max_results=10, query="is:unread")
            
            new_replies_count = 0
            ignored_emails = ["mailer-daemon@googlemail.com", "no-reply@accounts.google.com"]

            for msg in messages:
                message_id = msg["message_id"]
                lead_email = msg["message"]["from"]
                
                if lead_email in ignored_emails or "no-reply" in lead_email.lower():
                    continue

                if lead_email == "demokuoni@gmail.com":
                     continue

                existing_lead = mongo_service.find_one("lead_profile", {"lead_email": lead_email})
                if not existing_lead:
                    logger.info(f"Skipping email from {lead_email} as they are not in lead_data.")
                    continue

                already_processed = mongo_service.find_one("processed_emails", {"message_id": message_id})
                if already_processed:
                    continue
                    
                try:
                    # Pass primitive types directly to the service
                    await NurturingService.process_email_core(
                        lead_email, 
                        msg["message"]["body"], 
                        msg["message"]["subject"]
                    )
                    
                    mongo_service.insert_one("processed_emails", {
                        "message_id": message_id,
                        "thread_id": msg["thread_id"],
                        "lead_email": lead_email,
                        "processed_at": datetime.utcnow().isoformat(),
                        "full_msg": msg
                    })

                    gmail_reader.mark_as_read(message_id)
                    new_replies_count += 1
                    
                except Exception as e:
                    logger.error(f"Error processing email {message_id}: {str(e)}")
                    continue
                    
            return new_replies_count
            
        except Exception as e:
            logger.exception("Failed to sync emails")
            raise e

    @staticmethod
    async def sync_email_replies(mongo_service: MongoDBService, gmail_reader: GmailMailboxReader):
        try:
            count = await EmailIntegrationService.perform_email_sync(mongo_service, gmail_reader)
            return {
                "status": "success",
                "new_replies_processed": count
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}
