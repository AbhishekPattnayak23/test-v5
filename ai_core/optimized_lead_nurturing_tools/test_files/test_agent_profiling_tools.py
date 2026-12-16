import sys
import os
import json
import asyncio
import logging
from datetime import datetime

# Add root directory to sys.path
current_dir = os.path.dirname(os.path.abspath(__file__))
# services/optimized_lead_nurturing_tools/profiling_agent -> profiling_agent -> optimized -> services -> parent
root_dir = os.path.abspath(os.path.join(current_dir, "..", "..", ".."))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from dotenv import load_dotenv
load_dotenv(os.path.join(root_dir, ".env"))

from utils.genai_services import client as llm_client
from ai_core.optimized_lead_nurturing_tools.profiling_agent.life_events_update_tool import LifeEventsUpdateTool, EventDate
from ai_core.optimized_lead_nurturing_tools.profiling_agent.preference_update_tool import PreferenceUpdateTool

# Mock Agent Object to provide llm_client to tools
class MockAgent:
    def __init__(self, client):
        self.llm_client = client

async def test_profiling_tools():
    print("\n--- Testing Profiling Tools with Agent Inputs ---")
    
    agent = MockAgent(llm_client)
    email = "test_lead_agent@example.com"
    
    life_tool = LifeEventsUpdateTool(agent)
    pref_tool = PreferenceUpdateTool(agent)
    
    # 1. Test Life Events (Birthday)
    print("\n[LifeEventTool] Simulating birthday update...")
    resp1 = life_tool.run(
        email=email,
        type="birthday",
        date=EventDate(day=15, month=5, year=1990),
        subject="self"
    )
    print(f"Response: {resp1.message}")

    # 2. Test Life Events (Anniversary - Different Subject)
    print("\n[LifeEventTool] Simulating partner anniversary update...")
    resp2 = life_tool.run(
        email=email,
        type="anniversary",
        date=EventDate(day=20, month=10, year=2015),
        subject="partner"
    )
    print(f"Response: {resp2.message}")

    # 3. Test Preference Update (List Merging - flight_class)
    print("\n[PreferenceTool] Simulating preference update (Economy)...")
    resp3 = pref_tool.run(
        email=email,
        category="flight_class",
        value="economy"
    )
    print(f"Response: {resp3.message}")

    print("\n[PreferenceTool] Simulating preference update (Business - Should append)...")
    resp4 = pref_tool.run(
        email=email,
        category="flight_class",
        value=["business", "first"]
    )
    print(f"Response: {resp4.message}")

    # 4. Test Preference Update (Single Value - comms)
    print("\n[PreferenceTool] Simulating communication channel update...")
    resp5 = pref_tool.run(
        email=email,
        category="communication_channel",
        value="whatsapp"
    )
    print(f"Response: {resp5.message}")

    print("\n--- Test Completed ---")

if __name__ == "__main__":
    asyncio.run(test_profiling_tools())
