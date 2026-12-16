import sys
import os
import asyncio
import json
import logging

# logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Add root directory to sys.path
current_dir = os.path.dirname(os.path.abspath(__file__))
# services/optimized_lead_nurturing_tools/intent_agent -> intent_agent -> optimized -> services -> parent
root_dir = os.path.abspath(os.path.join(current_dir, "..", "..", ".."))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from dotenv import load_dotenv
load_dotenv(os.path.join(root_dir, ".env"))

# Import Agent and the tools map
from ai_core.core_agents.agent import Agent, lead_nurturing_tools
from utils.genai_services import llm, client as instructor_client

# Import the Intent tool
from ai_core.optimized_lead_nurturing_tools.intent_agent.intent_update_tool import IntentUpdateTool

# Register the tool in the agent's map
lead_nurturing_tools["IntentUpdateTool"] = IntentUpdateTool

async def test_intent_orchestration():
    print("\n--- Testing Intent Agent Orchestration ---")
    
    # Define Agent Schema
    agent_schema = {
        "agent_description": (
            "You are an Intent Agent responsible for managing lead travel intent. "
            "You must use the IntentUpdateTool to process user messages about destinations, trip dates, budget, etc. "
            "Pass the email and the raw user query to the tool. "
            "The tool will calculate confidence and planning stage automatically."
        ),
        "tools": [
            {
                "tool": "IntentUpdateTool",
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI"),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"lead_data": "lead_data"}]
                            }
                        }
                    ]
                }
            }
        ]
    }

    # Initialize Agent
    intent_agent = Agent(llm, agent_schema, instructor_client)
    
    # Test Interaction
    email = "agent_orchestration_test@example.com"
    user_input = (
        f"no no lets look for europe"
    )
    input = {
        "email": email,
        "query": user_input
    }
    combined_input=json.dumps(input)
    print(f"\nUser Query: {user_input}")
    print("\n--- Agent Execution Start ---")
    
    # Run the agent
    response = intent_agent.run(combined_input)
    
    print("\n--- Agent Response ---")
    print(response)
    print("\n--- Test Completed ---")

if __name__ == "__main__":
    asyncio.run(test_intent_orchestration())
