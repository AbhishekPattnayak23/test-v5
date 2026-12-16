import json
import os
import sys
import logging
from dotenv import load_dotenv

# Add the LeadNurturingBE root directory to path to allow importing modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from b1_agent.nourish_phasing_agent import NourishPhasingAgentTool

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_tests():
    load_dotenv()
    
    file_path = os.path.join(os.path.dirname(__file__), "test_cases.json")
    if not os.path.exists(file_path):
        logger.error(f"Data file not found at {file_path}")
        return

    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    passed = 0
    total = len(data)

    logger.info(f"Starting tests for {total} cases...")

    for i, item in enumerate(data, 1):
        user_id = item.get("user_id")
        expected = item.get("expected_output", {})
        
        ep_knowledge = {
            "enterprise_knowledge": {
                "enterprise_inference_knowledge": {
                    "mandatory_fields": item.get("mandatory_fields", []),
                    "guiding_fields": item.get("guiding_fields", []),
                    "thresholds": item.get("thresholds", {})
                },
                "enterprise_integration_knowledge": [
                    {
                        "type": "database",
                        "configuration": {
                            "db_type": "mongo",
                            "collections": [
                                {
                                    "trip_intent": "trip_intent_dummy"
                                }
                            ]
                        }
                    }
                ]
            }
        }
        
        tool = NourishPlanningAgentTool(ep_knowledge=ep_knowledge)
        
        logger.info(f"--- Running Test {i}/{total} for user_id: {user_id} ---")
        
        try:
            result = tool.run(user_id=user_id)
            
            # Compare results
            phase_match = result.get("Phase") == expected.get("Phase")
            nurturing_match = result.get("Nurturing_State") == expected.get("Nurturing_State")
            
            if phase_match and nurturing_match:
                logger.info(f"✅ PASS: user_id {user_id}")
                logger.info(f"   Expected: {expected}")
                logger.info(f"   Got:      {result}")
                passed += 1
            else:
                logger.error(f"❌ FAIL: user_id {user_id}")
                logger.error(f"   Expected: {expected}")
                logger.error(f"   Got:      {result}")
                
        except Exception as e:
            logger.error(f"❌ FAIL: Exception occurred for user_id {user_id}: {e}")

    logger.info("========================================")
    logger.info(f"Test Summary: {passed}/{total} passed.")
    logger.info("========================================")

if __name__ == "__main__":
    run_tests()
