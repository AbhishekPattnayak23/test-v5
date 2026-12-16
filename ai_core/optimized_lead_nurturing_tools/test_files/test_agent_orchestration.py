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
root_dir = os.path.abspath(os.path.join(current_dir, "..", "..", ".."))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from dotenv import load_dotenv
load_dotenv(os.path.join(root_dir, ".env"))

# Import Agent and the tools map
from ai_core.core_agents.agent import Agent, lead_nurturing_tools
from utils.genai_services import llm, client as instructor_client
from ipdb import set_trace as st
# Import the new tools
from ai_core.optimized_lead_nurturing_tools.profiling_agent.life_events_update_tool import LifeEventsUpdateTool
from ai_core.optimized_lead_nurturing_tools.profiling_agent.preference_update_tool import PreferenceUpdateTool
from ai_core.optimized_lead_nurturing_tools.profiling_agent.personal_info_update_tool import PersonalInfoUpdateTool
from ai_core.optimized_lead_nurturing_tools.profiling_agent.behavior_signal_update_tool import BehaviorSignalUpdateTool

# Register the new tools in the agent's map
lead_nurturing_tools["LifeEventsUpdateTool"] = LifeEventsUpdateTool
lead_nurturing_tools["PreferenceUpdateTool"] = PreferenceUpdateTool
lead_nurturing_tools["PersonalInfoUpdateTool"] = PersonalInfoUpdateTool
lead_nurturing_tools["BehavioralSignalUpdateTool"] = BehaviorSignalUpdateTool

async def test_agent_orchestration():
    print("\n--- Testing Profiling Agent Orchestration (LifeEvents & Preferences) ---")
    
    # Define Agent Schema
    agent_schema = {
        "agent_description": (
            "You are a helpful Profiling Agent. Your role is to help maintain lead profiles using your available tools. "
            "You can update life events with LifeEventsUpdateTool, set travel preferences via PreferenceUpdateTool, "
            "record personal details using PersonalInfoUpdateTool, and synchronize behavioral signals through BehavioralSignalUpdateTool "
            "when a user asks to refresh or sync the latest activity logs."
        ),
        "tools": [
            {
                "tool": "LifeEventsUpdateTool",
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI"),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"lead_profile": "lead_profile"}]
                            }
                        }
                    ]
                }
            },
            {
                "tool": "PreferenceUpdateTool",
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI"),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"lead_profile": "lead_profile"}]
                            }
                        }
                    ]
                }
            },
            {
                "tool": "PersonalInfoUpdateTool",
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI"),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"lead_profile": "lead_profile"}]
                            }
                        }
                    ]
                }
            },
            {
                "tool": "BehavioralSignalUpdateTool",
                "enterprise_knowledge": {
                    "enterprise_integration_knowledge": [
                        {
                            "description": "Source database for behavioral signals",
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI"),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"behavioral_signals": "lead_dynamics"}]
                            }
                        },
                        {
                            "description": "Target database for lead profile",
                            "type": "database",
                            "configuration": {
                                "db_type": "mongo",
                                "uri": os.getenv("MONGO_URI"),
                                "db_name": os.getenv("MONGO_DB_NAME", "lead_nurturing"),
                                "collections": [{"lead_profile": "lead_profile"}]
                            }
                        }
                    ]
                }
            }
        ]
    }

    # Initialize Agent
    profiling_agent = Agent(llm, agent_schema, instructor_client)
    
    # Test Interaction
    email = "agent_orchestration_test@example.com"
    user_input = (
        f"Hi, for this {email}. "
           "this person is interested in economy class in flights"
        ""
    )

    print(f"\nUser Query: {user_input}")
    print("\n--- Agent Execution Start ---")
    
    # Run the agent
    response = profiling_agent.run(user_input)
    
    print("\n--- Agent Response ---")
    print(response)
    print("\n--- Test Completed ---")
    st()

if __name__ == "__main__":
    asyncio.run(test_agent_orchestration())
