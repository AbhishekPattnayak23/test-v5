import json
import sys
import os

# Add parent directory to path for imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# =====================================================
# MOCK LLM
# =====================================================
class MockLLM:
    def invoke(self, prompt: str):
        # Look for the objective in the prompt
        if "Ask clearly about" in prompt:
            return "I've noted your destination. To help narrow down the best options, could you share your budget range for this trip?"
        if "Explore preferences around" in prompt:
            return "Thinking about your next escape — what kind of destinations or experiences usually excite you the most?"
        if "Help user narrow options" in prompt:
            return "Would you prefer a relaxing island vacation or something more adventure-driven?"
        if "Present recommendations clearly" in prompt:
            return "I've found some great options for your trip! Here are a few curated plans that match your preferences..."
        if "Handle recommendation or feasibility issue" in prompt:
            return "It looks like we might need to adjust a few preferences to find the perfect fit. Should we look at different dates or perhaps a different budget?"
        if "Push decision toward convergence" in prompt:
            return "Which of these options feels closest to your ideal trip?"
        return "I'm here to help with your travel planning. What's on your mind?"

try:
    from models import llm
except ImportError:
    llm = MockLLM()

from b2 import B2Agent

# =====================================================
# CONFIGURATION
# =====================================================
config = {
    "core_dimensions": ["destination", "budget", "dates"],
    "progress_threshold": 4,
    "priority_order": ["destination", "budget", "dates", "group_size", "reason", "activities", "start_location"],
    "channel_map": {
        "whatsapp": "short conversational",
        "email": "structured detailed"
    },
    "prompt_templates": {
        "direct_elicitation": {"job": "Ask clearly about {dimension}", "example": "Could you share your budget range?"},
        "indirect_elicitation": {"job": "Explore preferences around {dimension}", "example": "What kind of destinations excite you?"},
        "guided_narrowing": {"job": "Help user narrow options for {dimension}", "example": "Would you prefer luxury or adventure?"},
        "present": {"job": "Present recommendations clearly", "example": "Here are a few options you may like..."},
        "bridge": {"job": "Handle recommendation or feasibility issue", "example": "We may need to adjust a few preferences..."},
        "drive": {"job": "Push decision toward convergence", "example": "Which option feels closest to your ideal trip?"},
        "respond": {"job": "Respond to user query naturally", "example": "Absolutely — here's what I suggest..."}
    }
}

thresholds = {
    "destination": 2, "budget": 2, "dates": 2, "group_size": 2, "reason": 2, "activities": 2, "start_location": 2
}

# =====================================================
# TEST RUNNER
# =====================================================
def run_demo():
    agent = B2Agent(llm=llm, config=config, thresholds=thresholds)
    
    with open("b2_test_cases.json", "r") as f:
        scenarios = json.load(f)
        
    print("\n" + "="*80)
    print(" B2 AGENT ORCHESTRATION DEMO")
    print("="*80 + "\n")
    
    results = []
    
    for scenario in scenarios:
        print(f"ID: {scenario['id']}")
        print(f"DESCRIPTION: {scenario['description']}")
        print(f"EXPECTATION: {scenario['expectation']}")
        print("-" * 40)
        
        output = agent.run(scenario['runtime'])
        
        # Collect for JSON export
        results.append({
            "id": scenario["id"],
            "description": scenario["description"],
            "expectation": scenario["expectation"],
            "input": scenario["runtime"],
            "output": output
        })
        
        if output["type"] == "HITL":
            print(">>> [HITL ESCALATION TRIGGERED]")
            print(f"Category: {output['data']['category_code']}")
            print(f"Reason:   {output['data']['reason_string']}")
            
        else:
            print(">>> [B2 MESSAGE GENERATED]")
            directive = output['data']['focus_directive']
            print(f"Focus:    {directive['focus_tone']} ({directive['target_dimension']})")
            if directive.get("user_query"):
                print(f"Query:    \"{directive['user_query']}\"")
            print(f"Message:  \"{output['data']['message']}\"")
            
            # Progress tracking display
            metrics = output['data'].get('updated_metrics', {})
            print(f"Metrics:  turns_since_progress: {metrics.get('turns_since_progress')} | Time taken: {metrics.get('execution_time_ms')}ms")
            
        print("\n" + "."*80 + "\n")
    
    # Save results to JSON
    with open("b2_demo_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=4)
        
    print(f"Results successfully saved to b2_demo_results.json")

if __name__ == "__main__":
    run_demo()
