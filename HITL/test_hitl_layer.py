import sys
import os
import json
from types import ModuleType

# ---------------------------------------------------------
# 1. MANUAL MOCKING (Before importing the tested layer)
# ---------------------------------------------------------
# Mock the mongo_service module to avoid DB dependency
db_mod = ModuleType('data_connectors.mongo_service')
class MockMongoDBService:
    def __init__(self, uri=None, db_name=None):
        self.uri = uri
        self.db_name = db_name
        self.storage = {}

    def insert_one(self, collection, item):
        lead_id = item.get('lead_id', 'unknown')
        # Store using lead_id and status to simulate a queryable DB
        key = f"{lead_id}_{item.get('status')}"
        self.storage[key] = item
        return f"id_{lead_id}"

    def find_one(self, collection, query):
        lead_id = query.get('lead_id')
        status = query.get('status')
        key = f"{lead_id}_{status}"
        return self.storage.get(key)

db_mod.MongoDBService = MockMongoDBService
sys.modules['data_connectors.mongo_service'] = db_mod

# Mock the nurturing_utils module
util_mod = ModuleType('utils.nurturing_utils')
util_mod.get_lead_profile = lambda x: {"personal_info": {"name": "Test User"}, "email": "test@example.com"}
util_mod.get_trip_recommended_plans = lambda x: [{"plan_id": "P1", "name": "Mock Plan"}]
sys.modules['utils.nurturing_utils'] = util_mod

# Add current directory and project root to sys.path for imports to work
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, ".."))
if project_root not in sys.path:
    sys.path.append(project_root)

# ---------------------------------------------------------
# 2. IMPORTS
# ---------------------------------------------------------
# Now we can import the actual code we want to test
try:
    from HITL.hitl_layer import HITL_Layer, HITL_ENTERPRISE_KNOWLEDGE
    from HITL.hitl_models import B2AgentInput
except ImportError as e:
    print(f"Import Error: {e}")
    print(f"Current sys.path: {sys.path}")
    sys.exit(1)

# ---------------------------------------------------------
# 3. TEST RUNNER
# ---------------------------------------------------------
def run_tests():
    print("="*60)
    print("RUNNING HITL LAYER TESTS (STANDALONE)")
    print("="*60)

    # Load test scenarios from JSON
    data_path = os.path.join(current_dir, "example_data.json")
    if not os.path.exists(data_path):
        print(f"Error: {data_path} not found.")
        return

    with open(data_path, "r") as f:
        scenarios = json.load(f)

    # Initialize HITL Layer
    # It will use our MockMongoDBService because we patched it in sys.modules
    layer = HITL_Layer(HITL_ENTERPRISE_KNOWLEDGE)
    
    # Ensure mongo_service is initialized (might have failed if env vars missing)
    if not layer.mongo_service:
        layer.mongo_service = MockMongoDBService()

    passed = 0
    failed = 0

    for scenario in scenarios:
        scenario_id = scenario.get("id", "Unknown")
        description = scenario.get("description", "No description")
        
        print(f"\n[Scenario: {scenario_id}] {description}")
        
        try:
            # 1. Prepare Input (Augmenting missing fields as requested)
            hitl_data = scenario.get("output", {}).get("data", {})
            
            # Using defaults for fields not present in the simplified B2 output JSON
            b2_input = B2AgentInput(
                category_code=hitl_data.get("category_code", "UNKNOWN"),
                reason_string=hitl_data.get("reason_string", "No reason provided"),
                priority_hint=hitl_data.get("priority_hint", "LOW"),
                lead_id=scenario.get("lead_id", "lead_test_001"),
                message_id=scenario.get("message_id", "msg_test_001"),
                trip_id=scenario.get("trip_id", "trip_test_001"),
                contexts_snapshot=scenario.get("input", {}),
                ui_actions=scenario.get("ui_actions", ["Call Now", "Msg Now"])
            )

            # 2. Test Enqueue
            print("  - Action: Enqueueing HITL item...")
            inserted_id = layer.enqueue_hitl_item(b2_input)
            print(f"  - Result: Success, inserted_id={inserted_id}")

            # 3. Test Fetching (Up to fetching the data from the DB)
            print("  - Action: Fetching HITL item from Mock DB...")
            fetched_item = layer.get_hitl_item(b2_input.lead_id)
            
            if not fetched_item:
                raise AssertionError("Failed to fetch item from DB")
            
            # Verify fields
            assert fetched_item.lead_id == b2_input.lead_id, f"Lead ID mismatch: {fetched_item.lead_id} != {b2_input.lead_id}"
            assert fetched_item.category_code == b2_input.category_code, f"Category mismatch: {fetched_item.category_code} != {b2_input.category_code}"
            
            print(f"  - Result: Success, fetched item for {fetched_item.lead_id}")
            print(f"  - Item Content: {fetched_item.model_dump_json(indent=4)}")
            passed += 1

        except Exception as e:
            print(f"  - Result: FAILED! Error: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    print("\n" + "="*60)
    print(f"TEST SUMMARY: {passed} PASSED, {failed} FAILED")
    print("="*60)

if __name__ == "__main__":
    run_tests()
