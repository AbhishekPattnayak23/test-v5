import sys
import os
import asyncio
import logging
from datetime import datetime

# Add root directory to sys.path
current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.abspath(os.path.join(current_dir, "..", "..", ".."))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from dotenv import load_dotenv
load_dotenv(os.path.join(root_dir, ".env"))

from ai_core.optimized_lead_nurturing_tools.profiling_agent.behavior_signal_update_tool import BehaviorSignalUpdateTool
from data_connectors.mongo_service import MongoDBService

async def test_behavior_signal_sync():
    print("\n--- Testing Behavioral Signal Update Tool ---")
    
    email = "test_lead_signals@example.com"
    
    # 1. Setup Mock Signal Data in Source Collection
    mongo_uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME", "lead_nurturing")
    
    mongo_service = MongoDBService(mongo_uri, db_name)
    source_col = "lead_dynamics"
    
    mock_signals = {
        "lead_email": email,
        "booking_frequency": {"trips_per_year": 3},
        "advance_purchase_window": {"avg_days": 60},
        "historical_spending": {"avg_trip_cost": 3000},
        "response_latency_in_seconds": {"email": 12, "chat": 1}
    }
    
    print(f"Creating mock signals in '{source_col}' for {email}...")
    mongo_service.update_one(source_col, {"lead_email": email}, {"$set": mock_signals}, upsert=True)
    
    # 2. Run the Tool
    # Using default enterprise_knowledge which points to the same DB but different collections
    tool = BehaviorSignalUpdateTool()
    
    print(f"Running BehavioralSignalUpdateTool for {email}...")
    response = tool.run(email=email)
    
    print(f"Tool Worked: {response.tool_worked}")
    print(f"Message: {response.message}")
    print(f"Updated Signals: {json.dumps(response.updated_signals, indent=2)}")
    
    # 3. Verify in Target Collection (lead_profile)
    print("\nVerifying update in 'lead_profile'...")
    profile_col = "lead_profile"
    updated_profile = mongo_service.find_one(profile_col, {"lead_email": email})
    
    if updated_profile:
        behavioral_profile = updated_profile.get("behavioral_profile", {})
        signals = behavioral_profile.get("behavioral_signals", {})
        print("Signal sync check:")
        print(f" - trips_per_year: {signals.get('booking_frequency', {}).get('trips_per_year')}")
        print(f" - avg_trip_cost: {signals.get('historical_spending', {}).get('avg_trip_cost')}")
    else:
        print("Error: Lead profile not found dopo update.")

    print("\n--- Test Completed ---")

if __name__ == "__main__":
    import json
    asyncio.run(test_behavior_signal_sync())
