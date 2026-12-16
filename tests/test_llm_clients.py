import os
import json
from dotenv import load_dotenv
from openai import AzureOpenAI
import instructor
from pydantic import BaseModel

# 1. Load Environment Variables
load_dotenv()

# GPT-5.2 config
OPENAI_DEPLOYMENT_NAME_52 = os.getenv("OPENAI_DEPLOYMENT_NAME_52")
OPENAI_MODEL_NAME_52 = os.getenv("OPENAI_MODEL_NAME_52")
OPENAI_DEPLOYMENT_ENDPOINT_52 = os.getenv("OPENAI_DEPLOYMENT_ENDPOINT_52") # Base URL
OPENAI_API_KEY_52 = os.getenv("OPENAI_API_KEY_52")
OPENAI_DEPLOYMENT_VERSION_52 = os.getenv("OPENAI_DEPLOYMENT_VERSION_52")

class SimpleResponse(BaseModel):
    message: str

def test_gpt_52():
    print("--- [Testing GPT-5.2] ---")
    
    try:
        # Method: AzureOpenAI (deployment-less, body-model)
        print("Attempting AzureOpenAI (Global/Serverless style)...")
        # Ensure endpoint is the base one (e.g. https://xyz.openai.azure.com/)
        base_url = OPENAI_DEPLOYMENT_ENDPOINT_52.split("/openai")[0]
        
        client = AzureOpenAI(
            api_key=OPENAI_API_KEY_52,
            api_version=OPENAI_DEPLOYMENT_VERSION_52,
            azure_endpoint=base_url
        )
        
        # 1. Standard Chat Call
        print(f"Calling model: {OPENAI_MODEL_NAME_52}...")
        res = client.chat.completions.create(
            model=OPENAI_MODEL_NAME_52,
            messages=[{"role": "user", "content": "Hello via Standard API"}]
        )
        print(f"✅ Standard API Success: {res.choices[0].message.content}")

        # 2. Instructor Call
        print("\nAttempting Instructor (Structured Output)...")
        patch_client = instructor.from_openai(client)
        structured_response = patch_client.chat.completions.create(
            model=OPENAI_MODEL_NAME_52,
            response_model=SimpleResponse,
            messages=[{"role": "user", "content": "Say 'Instructor Test Successful' in the message field"}]
        )
        print(f"✅ Instructor Success: {structured_response.message}")

    except Exception as e:
        print(f"❌ Operation Failed: {str(e)}")

if __name__ == "__main__":
    test_gpt_52()
