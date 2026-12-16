import requests
import json
import time

BASE_URL = "http://127.0.0.1:8000"
EMAIL = "unified_test_lead@example.com"

def test_chat(message):
    print(f"\nUser: {message}")
    payload = {
        "email": EMAIL,
        "message": message
    }
    response = requests.post(f"{BASE_URL}/chat", json=payload)
    if response.status_code == 200:
        res_json = response.json()
        print(f"Agent: {res_json.get('response')}")
    else:
        print(f"Error: {response.status_code} - {response.text}")

if __name__ == "__main__":
    print("--- Testing Unified Nurturing API ---")
    
    # 1. Provide personal info
    test_chat("Hi, my name is Bruce Wayne and I live in Gotham. My phone is 555-0123. I work as CEO of Wayne Enterprises.")
    
    time.sleep(2)
    
    # 2. Provide travel intent and preferences
    test_chat("I'm looking for a luxury safari trip to South Africa. I prefer first class flights and 5-star lodges.")
    
    time.sleep(2)
    
    # 3. Mention a life event
    test_chat("Actually, I want to travel in December because it's my son's graduation on December 15th.")
    
    print("\n--- Test Completed. Check MongoDB lead_profile collection for updates. ---")
