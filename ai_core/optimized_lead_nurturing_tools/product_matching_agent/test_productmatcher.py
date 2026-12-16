import asyncio
import logging
import os
import sys

# Setup Path
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, "../../.."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from ai_core.optimized_lead_nurturing_tools.product_matching_agent.product_matching import ProductMatcher

async def test_product_matcher():
    # Setup Logger
    logging.basicConfig(level=logging.INFO)
    
    # Initialize Matcher
    matcher = ProductMatcher()
    
    # Test Lead Email
    # test_email = "kishore.k@gmail.com" 
    test_email = "deekshitha.pp@gmail.com"
    
    print(f"\n{'='*50}")
    print(f"TESTING PRODUCT MATCHER FOR: {test_email}")
    print(f"{'='*50}\n")
    
    try:
        response = await matcher.run(email=test_email)
        
        print(f"Status: {'SUCCESS' if response.tool_worked else 'FAILED'}")
        print(f"Message: {response.message}")
        
        if response.tool_worked and response.tool_output:
            print(f"\nFound {len(response.tool_output)} Recommendations:\n")
            for i, item in enumerate(response.tool_output, 1):
                p_name = item.item_data.get("product_name") or "Unknown Plan"
                print(f"{i}. {p_name}")
                print(f"   ID: {item.item_id}")
                print(f"   Score: {item.match_score}%")
                print(f"   Risk: {item.risk_level.upper()}")
                print(f"   Feasibility: {item.feasibility[:100]}..." if item.feasibility else "   Feasibility: N/A")
                print("-" * 30)
        elif response.tool_fail_reason:
            print(f"Error Detail: {response.tool_fail_reason}")
            
    except Exception as e:
        print(f"Test Execution Failed: {e}")
    
    print(f"\n{'='*50}\n")

if __name__ == "__main__":
    asyncio.run(test_product_matcher())
