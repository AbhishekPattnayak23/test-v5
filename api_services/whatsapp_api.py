import logging
import json
from datetime import datetime, timezone
import httpx
import os

from utils.lead_state import LeadStateManager
from utils.nurturing_utils import get_lead_interactions, save_lead_interaction, get_lead_profile, get_whatsapp_nurturing_agent
from data_connectors.mongo_service import MongoDBService
from utils.security_patterns import handle_agent_error

logger = logging.getLogger(__name__)
state_manager = LeadStateManager()

class WhatsAppService:

    @staticmethod
    def get_email_from_phone(phone_number: str) -> str:
        """
        Retrieves the email identifier associated with a phone number from the DB.
        Returns a fallback dummy email mapped to the phone if none is found.
        """
        try:
            uri = os.getenv("MONGO_URI", "")
            db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
            if uri:
                mongo = MongoDBService(uri, db_name)
                # Check personal_information.phone_number in lead profile
                res = mongo.find_one("lead_profile", {"personal_information.phone_number": phone_number})
                if res and "lead_email" in res:
                    return res["lead_email"]
                # Try finding based on a direct match just in case
                res2 = mongo.find_one("lead_profile", {"personal_information.primary_phone": phone_number})
                if res2 and "lead_email" in res2:
                    return res2["lead_email"]
        except Exception as e:
            logger.warning(f"Failed to lookup email from phone: {e}")
        
        # Fallback dummy email
        return f"{phone_number}@whatsapp.lead"

    # @staticmethod
    # async def process_whatsapp_core(phone_number: str, message: str):
    #     # Resolve identity based on user request
    #     email = WhatsAppService.get_email_from_phone(phone_number)
    #     logger.info(f"Resolved phone {phone_number} to email {email}")
    #     
    #     agent = get_whatsapp_nurturing_agent(email)
    #     lead_state = state_manager.get_lead_state(email) or {}
    #     
    #     history = lead_state.get("conversations_whatsapp")
    #     if history is None:
    #         history = get_lead_interactions(email, "whatsapp", limit=20)
    #         lead_state["conversations_whatsapp"] = history
    #         
    #     profile_ctx = get_lead_profile(email)
    #     
    #     profile_summary = (
    #         f"CURRENT LEAD KNOWLEDGE (Do not ask for info already known):\n"
    #         f"{json.dumps(profile_ctx)}\n"
    #     )
    # 
    #     recent_history_str = ""
    #     if history:
    #         recent = history[-5:]
    #         recent_history_str = "Recent Interaction History:\n" + "\n".join([f"{m['role'].upper()}: {m['content']}" for m in recent])
    #     
    #     full_input = (
    #         f"LEAD PHONE: {phone_number}\n"
    #         f"LEAD EMAIL: {email}\n"
    #         f"{profile_summary}\n"
    #         f"{recent_history_str}\n"
    #         f"USER MESSAGE (WHATSAPP): {message}"
    #     )
    #     
    #     detailed_result = agent.run_detailed(full_input)
    #     
    #     if "error" in detailed_result:
    #         security_result = handle_agent_error(detailed_result["error"])
    #         if security_result:
    #             return security_result
    #         raise Exception(detailed_result["error"])
    # 
    #     # The tool natively handles sending the output via WhatsAppReplyTool
    #     # We capture the assistant message to store in history.
    #     final_message = ""
    #     if "messages" in detailed_result:
    #         from langchain_core.messages import AIMessage, ToolMessage
    #         for msg in detailed_result["messages"]:
    #             if isinstance(msg, ToolMessage) and getattr(msg, "name", None) == "WhatsAppReplyTool":
    #                 pass # Handled inside the node
    #             elif isinstance(msg, AIMessage) and msg.content:
    #                 final_message = msg.content
    #     else:
    #          final_message = detailed_result.get("final_response", "Processed via WhatsAppReplyTool.")
    # 
    #     if not final_message:
    #          final_message = "Handled implicitly by agent actions."
    # 
    #     history.append({"role": "user", "content": message})
    #     history.append({"role": "system", "content": final_message})
    #     
    #     if len(history) > 20:
    #         history = history[-20:]
    #         
    #     lead_state["conversations_whatsapp"] = history
    #     state_manager.set_lead_state(email, lead_state)
    #     
    #     # Save Interaction with the correct channel
    #     save_lead_interaction(email, "whatsapp", message, final_message)
    #
    #     return {
    #         "status": "success",
    #         "lead_email": email,
    #         "phone_number": phone_number,
    #         "message": "WhatsApp processed and replied.",
    #         "details": detailed_result
    #     }

    @staticmethod
    async def send_whatsapp_template(phone_number: str, template_name: str, language_code: str = "en_US", variables: list = None):
        whatsapp_access_token = os.getenv("WHATSAPP_ACCESS_TOKEN")
        whatsapp_api_url = os.getenv("WHATSAPP_API_URL")
        
        if not whatsapp_access_token or not whatsapp_api_url:
             logger.error("WhatsApp credentials not set for template send.")
             return False

        headers = {
            "Authorization": f"Bearer {whatsapp_access_token}",
            "Content-Type": "application/json"
        }
        payload = {
            "messaging_product": "whatsapp",
            "to": phone_number,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {
                    "code": language_code
                }
            }
        }
        
        if variables:
            parameters = [{"type": "text", "text": v} for v in variables]
            payload["template"]["components"] = [
                {
                    "type": "body",
                    "parameters": parameters
                }
            ]
        
        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(whatsapp_api_url, json=payload, headers=headers)
                response.raise_for_status()
                logger.info(f"Template '{template_name}' sent successfully to {phone_number}")
                return True
            except httpx.HTTPError as e:
                logger.error(f"Failed to send template: {e}")
                if hasattr(e, 'response') and e.response is not None:
                    logger.error(f"Error details: {e.response.text}")
                return False
