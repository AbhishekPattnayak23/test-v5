import os
import copy
from enterprise_knowledge_schemas.nurturing_agent import OPTIMIZED_NURTURING_SCHEMA

# 1. Initialize from shared schema
OPTIMIZED_EMAIL_AGENT_SCHEMA = copy.deepcopy(OPTIMIZED_NURTURING_SCHEMA)

# 2. Append email-specific description
EMAIL_DESCRIPTION_ADDON = (
    "\n\n8. **EmailReplyTool**: Because the user communicated via EMAIL, you MUST ALWAYS invoke this tool to send your reply as an email. "
    "Do NOT just output plain text. Always formulate an engaging, luxury email response and pass it to the EmailReplyTool. "
    "\n\nCRITICAL INSTRUCTION: You MUST call the EmailReplyTool exactly ONCE per interaction. DO NOT execute it multiple times for the same user message."
)
OPTIMIZED_EMAIL_AGENT_SCHEMA["agent_description"] = str(OPTIMIZED_EMAIL_AGENT_SCHEMA.get("agent_description", "")) + EMAIL_DESCRIPTION_ADDON

# 3. Add EmailReplyTool to the toolset
EMAIL_REPLY_TOOL_DEF = {
    "tool": "EmailReplyTool",
    "function": "Generates personalized luxury email responses and sends them via Gmail SMTP. Ensures consistent branding, professional tone, and engagement tracking through email communications.the email content should be in HTML format",
    "name": "email_reply_tool",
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
            }
        ],
        "enterprise_inference_knowledge": [
            {
                "inference_description": "Email Signature and Chatbot config",
                "inference_values": {
                    "regards_from": "Kuoni Travel Concierge",
                    "chatbot_link": f"{os.getenv('TRACKING_URL', 'http://localhost:8000').rstrip('/')}/chatbot",
                    "heading": "KUONI"
                }
            }
        ]
    }
}

tools_list = OPTIMIZED_EMAIL_AGENT_SCHEMA.get("tools", [])[:]
tools_list.append(EMAIL_REPLY_TOOL_DEF)
OPTIMIZED_EMAIL_AGENT_SCHEMA["tools"] = tools_list
