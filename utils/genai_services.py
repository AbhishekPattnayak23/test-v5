import os
import json
from dotenv import load_dotenv
from openai import AzureOpenAI
from langchain_openai import AzureChatOpenAI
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

# 2. Initialize Clients
# Sanitize endpoint: extract base URL if full URL is provided in .env
base_url_52 = OPENAI_DEPLOYMENT_ENDPOINT_52.split("/openai")[0] if OPENAI_DEPLOYMENT_ENDPOINT_52 else None

llm = AzureChatOpenAI(
    azure_deployment=OPENAI_DEPLOYMENT_NAME_52,
    model=OPENAI_MODEL_NAME_52,
    azure_endpoint=base_url_52,
    openai_api_version=OPENAI_DEPLOYMENT_VERSION_52,
    openai_api_key=OPENAI_API_KEY_52
)

client = AzureOpenAI(
    api_key=OPENAI_API_KEY_52,
    api_version=OPENAI_DEPLOYMENT_VERSION_52,
    azure_endpoint=base_url_52
)

instructor_client = instructor.from_openai(client)

# GPT-41 config
OPENAI_DEPLOYMENT_NAME_41 = os.getenv("OPENAI_DEPLOYMENT_NAME_41_MINI")
OPENAI_MODEL_NAME_41 = os.getenv("OPENAI_MODEL_NAME_41_MINI")
OPENAI_DEPLOYMENT_ENDPOINT_41 = os.getenv("OPENAI_DEPLOYMENT_ENDPOINT_41_MINI") # Base URL
OPENAI_API_KEY_41 = os.getenv("OPENAI_API_KEY_41_MINI")
OPENAI_DEPLOYMENT_VERSION_41 = os.getenv("OPENAI_DEPLOYMENT_VERSION_41_MINI")


llm_41 = AzureChatOpenAI(
    azure_deployment=OPENAI_DEPLOYMENT_NAME_41,
    model=OPENAI_MODEL_NAME_41,
    azure_endpoint=OPENAI_DEPLOYMENT_ENDPOINT_41,
    openai_api_version=OPENAI_DEPLOYMENT_VERSION_41,
    openai_api_key=OPENAI_API_KEY_41
)

base_url_41 = OPENAI_DEPLOYMENT_ENDPOINT_41.split("/openai")[0] if OPENAI_DEPLOYMENT_ENDPOINT_41 else None

client_41 = AzureOpenAI(
    api_key=OPENAI_API_KEY_41,
    api_version=OPENAI_DEPLOYMENT_VERSION_41,
    azure_endpoint=base_url_41
)

instructor_client_41 = instructor.from_openai(client_41)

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

        # 3. Langchain LLM Call
        print("\nAttempting Langchain (llm.invoke)...")
        langchain_res = llm.invoke("what is capital of india")
        print(f"✅ Langchain Success: {langchain_res.content}")

    except Exception as e:
        print(f"❌ Operation Failed: {str(e)}")

if __name__ == "__main__":
    test_gpt_52()
 