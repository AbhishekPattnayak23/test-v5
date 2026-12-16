import os
import json
import logging
from datetime import datetime, timezone
from typing import Optional, Dict
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool
import httpx

from data_connectors.mongo_service import MongoDBService
from utils.timer import timeit
from utils.agent_logs import log_activity, get_mongo_service

logger = logging.getLogger(__name__)

class WhatsAppReplyInput(BaseModel):
    phone_number: str = Field(..., description="The lead's phone number to send the WhatsApp message to.")
    reply_text: str = Field(..., description="The message or reply text to send to the lead via WhatsApp. Use appropriate emojis and keep it concise.")

class WhatsAppReplyResponse(BaseModel):
    tool_worked: bool
    message: str
    sent_content: Dict[str, str]
    timestamp: datetime

class WhatsAppReplyTool:

    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "WhatsAppReplyTool"
        self.agent_object = agent_object
        self.llm_client = agent_object.llm_client if agent_object else None
        
        self.ek = ep_knowledge or {}
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])

        self.db_config = next(
            (item.get("configuration", {}) for item in self.ek_integration if item.get("type") == "database"),
            None
        )
        
        self.wa_config = next(
            (item.get("configuration", {}) for item in self.ek_integration if item.get("type") == "whatsapp"),
            {}
        )
        
        self.whatsapp_access_token = self.wa_config.get("whatsapp_access_token")
        self.whatsapp_api_url = self.wa_config.get("whatsapp_api_url")
        
        self.mongo_service = None
        if self.db_config:
            self.mongo_service = MongoDBService(
                self.db_config.get("uri"),
                self.db_config.get("db_name", "lead_nurturing")
            )
        
        if not self.mongo_service:
            self.mongo_service = get_mongo_service()
            
        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description="Generates a luxury-themed WhatsApp reply and sends it to the lead via WhatsApp Graph API.",
            args_schema=WhatsAppReplyInput
        )

    def _sync_send_whatsapp_message(self, phone_number: str, message: str) -> bool:
        """
        Sends a message back to the user via WhatsApp Graph API synchronously since tools are synchronous.
        """
        if not self.whatsapp_access_token or not self.whatsapp_api_url:
            logger.warning("WhatsApp API credentials missing. Simulating send.")
            return True
            
        headers = {
            "Authorization": f"Bearer {self.whatsapp_access_token}",
            "Content-Type": "application/json"
        }
        payload = {
            "messaging_product": "whatsapp",
            "to": phone_number,
            "type": "text",
            "text": {"body": message}
        }
        
        try:
            with httpx.Client() as client:
                response = client.post(self.whatsapp_api_url, json=payload, headers=headers)
                response.raise_for_status()
                logger.info(f"WhatsApp message sent successfully to {phone_number}")
                return True
        except Exception as e:
            logger.error(f"Failed to send WhatsApp message: {e}")
            return False

    def _get_email_from_phone(self, phone_number: str) -> str:
        """
        Retrieves the email identifier associated with a phone number.
        Returns a fallback dummy email mapped to the phone if none is found.
        """
        if self.mongo_service:
            try:
                res = self.mongo_service.find_one("lead_profile", {"personal_information.phone_number": phone_number})
                if res and "lead_email" in res:
                    return res["lead_email"]
                
                res2 = self.mongo_service.find_one("lead_profile", {"personal_information.primary_phone": phone_number})
                if res2 and "lead_email" in res2:
                    return res2["lead_email"]
            except Exception as e:
                logger.warning(f"Failed to lookup email from phone in WhatsAppReplyTool: {e}")
        return f"{phone_number}@whatsapp.lead"

    @timeit(step_name="WhatsApp Reply Tool", timing_type="Run")
    def run(self, phone_number: str, reply_text: str) -> WhatsAppReplyResponse:
        email = self._get_email_from_phone(phone_number)
        try:
            logger.info(f"[{self.name}] Sending WhatsApp reply to {phone_number} (Lead: {email})")
            
            # Send via WhatsApp API
            success = self._sync_send_whatsapp_message(phone_number, reply_text)
            
            if success:
                status_msg = f"WhatsApp message successfully sent to {phone_number}"
                tool_worked = True
            else:
                status_msg = f"Failed to send WhatsApp message to {phone_number}."
                tool_worked = False

            res = WhatsAppReplyResponse(
                tool_worked=tool_worked,
                message=status_msg,
                sent_content={"body_snippet": reply_text[:100] + "..."},
                timestamp=datetime.now(timezone.utc)
            )

            # Log success/failure
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="WHATSAPP_REPLY",
                status="SUCCESS" if success else "FAILURE",
                message=status_msg,
                details={"phone_number": phone_number, "body_preview": reply_text[:500]}
            )

            return res

        except Exception as e:
            logger.exception(f"[{self.name}] execution error")
            if self.mongo_service:
                log_activity(
                    mongo_service=self.mongo_service,
                    lead_id=email,
                    agent_name=self.name,
                    action_type="WHATSAPP_REPLY",
                    status="FAILURE",
                    message=str(e),
                    details={"phone_number": phone_number, "reply_text": reply_text[:500]}
                )

            return WhatsAppReplyResponse(
                tool_worked=False,
                message=str(e),
                sent_content={},
                timestamp=datetime.now(timezone.utc)
            )
