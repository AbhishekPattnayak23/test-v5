import os
import copy
from enterprise_knowledge_schemas.nurturing_agent import OPTIMIZED_NURTURING_SCHEMA

# 1. Initialize from shared schema
OPTIMIZED_WHATSAPP_AGENT_SCHEMA = copy.deepcopy(OPTIMIZED_NURTURING_SCHEMA)

# 2. Append whatsapp-specific description
WHATSAPP_DESCRIPTION_ADDON = (
    "\n\n8. **WhatsAppReplyTool**: Because the user communicated via WHATSAPP, you MUST ALWAYS invoke this tool to send your reply as a WhatsApp message. "
    "Do NOT just output plain text. Always formulate an engaging, luxury WhatsApp response and pass it to the WhatsAppReplyTool. "
    "Keep responses concise and natural for WhatsApp. Feel free to use emojis appropriate for luxury travel."
    "\n\nCRITICAL INSTRUCTION: You MUST call the WhatsAppReplyTool exactly ONCE per interaction. DO NOT execute it multiple times for the same user message."
)
OPTIMIZED_WHATSAPP_AGENT_SCHEMA["agent_description"] = str(OPTIMIZED_WHATSAPP_AGENT_SCHEMA.get("agent_description", "")) + WHATSAPP_DESCRIPTION_ADDON

# 3. Add WhatsAppReplyTool to the toolset
WHATSAPP_REPLY_TOOL_DEF = {
    "tool": "WhatsAppReplyTool",
    "function": "Generates personalized luxury WhatsApp responses and sends them via WhatsApp API. Ensures professional tone and appropriate length for mobile devices.",
    "name": "whatsapp_reply_tool",
    "config": {},
    "enterprise_knowledge": {
        "enterprise_integration_knowledge": [
            {
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "uri": os.getenv("MONGO_URI", ""),
                    "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                    "collections": [{"lead_profile": "lead_profile", "lead_recommended_plans": "lead_recommended_plans"}]
                }
            },
            {
                "type": "whatsapp",
                "configuration": {
                    "whatsapp_verify_token": os.getenv("WHATSAPP_VERIFY_TOKEN", ""),
                    "whatsapp_access_token": os.getenv("WHATSAPP_ACCESS_TOKEN", ""),
                    "whatsapp_phone_number_id": os.getenv("WHATSAPP_PHONE_NUMBER_ID", ""),
                    "whatsapp_api_url": os.getenv("WHATSAPP_API_URL", ""),
                    "whatsapp_webhook_url": os.getenv("WEBHOOK_URL", ""),
                }
            }
        ],
        
    }
}

tools_list = OPTIMIZED_WHATSAPP_AGENT_SCHEMA.get("tools", [])[:]
tools_list.append(WHATSAPP_REPLY_TOOL_DEF)
OPTIMIZED_WHATSAPP_AGENT_SCHEMA["tools"] = tools_list
