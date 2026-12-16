import os
import sys

# Support direct script execution by adding project root to sys.path
if __name__ == "__main__":
    _current_dir = os.path.dirname(os.path.abspath(__file__))
    _project_root = os.path.abspath(os.path.join(_current_dir, "..", ".."))
    if _project_root not in sys.path:
        sys.path.insert(0, _project_root)

from dotenv import load_dotenv
from datetime import datetime
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field

from google import genai
from google.genai import types
import re
import json
from pydantic import BaseModel, Field, create_model
from typing import Optional, List
import logging
import asyncio
from langchain_core.tools import StructuredTool
from utils.timer import timeit
from utils.agent_logs import log_activity, get_mongo_service
from datetime import datetime, timezone

def schema_to_pydantic(schema: dict):
    """
    Convert the provided schema into a Pydantic model dynamically.
    """
    model_name = schema.get("entity_name", "DynamicModel").replace(" ", "_").replace("-", "_")

    fields = {}

    for item in schema.get("subset", []):
        raw_name = item.get("entity_name")
        if not raw_name:
            continue
            
        field_name = raw_name.lower().replace("-", "_")
        description = item.get("description", "")
        
        if "subset" in item and isinstance(item["subset"], list):
            # Recursively create nested pydantic model for this subset
            sub_model = schema_to_pydantic(item)
            fields[field_name] = (Optional[sub_model], Field(default=None, description=description))
        else:
            output_type = item.get("output_type", "str").lower()

            if output_type == "number":
                fields[field_name] = (Optional[float], Field(default=None, description=description))
            elif output_type == "list":
                fields[field_name] = (List[str], Field(default=[], description=description))
            else:
                fields[field_name] = (str, Field(default="", description=description))

    model = create_model(model_name, **fields)

    return model

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv()

gemini_api_key = os.getenv("GEMINI_API_KEY")

# ----------------------------
# Pydantic Models
# ----------------------------
enterprise_knowledge = {
    "tool": "WebSearchTool",
    "name": "websearch tool",
    "function": "Searches the web for real-time information like weather, climate, visa requirements, or news.",
    "enterprise_knowledge": {
        "enterprise_integration_knowledge": [
            {
                "description": "searches from web",
                "type": "external",
                "configuration": {
                    "service": "<service name>",
                    "model_name": "<model name>",
                    "api_key": "<API key>"
                }
            },
        ],
    }
}
class WebSearchToolInput(BaseModel):
    email: str = Field(..., description="Lead email address.")
    query: str = Field(
        description="Search query (general, news, finance, etc.)"
    )


class WebSearchResponse(BaseModel):
    content: Any = Field(
        description="Response of the Google search with Gemini"
    )


class WebSearchToolOutput(BaseModel):
    time_stamp: str = Field(
        description="Timestamp when the tool produced this output."
    )
    tool_output: WebSearchResponse = Field(
        description="The response from the web search tool."
    )
    tool_worked: bool = Field(
        description="Boolean flag indicating if the tool executed successfully."
    )
    message: str = Field(
        default="",
        description="Log message describing the execution status."
    )


from utils.lead_state import LeadStateManager

# ----------------------------
# Tool Implementation
# ----------------------------
# @timeit("WebSearchTool: ")
class GoogleWebSearch:
    """
    Search the web for real-time information like weather, climate, visa requirements, or news.
    """
    name = "WebSearchTool"
    input_model = WebSearchToolInput
    output_model = WebSearchToolOutput

    def __init__(self, agent_object=None, ep_knowledge=None):
        self.state_manager = LeadStateManager()
        self.agent_object = agent_object
        # Resolve the actual root of the knowledge (handle nested or flat structure)
        self.ep_knowledge = ep_knowledge or enterprise_knowledge
        self.ek = self.ep_knowledge # Consistency with other tools
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        
        # Extract API key/model from config if available, otherwise use defaults
        config = self.ek_root.get("enterprise_integration_knowledge", [])
        ext_config = next((item.get("configuration", {}) for item in config if isinstance(item, dict) and item.get("type") == "external"), {})
        self.db_config = next((item.get("configuration", {}) for item in config if isinstance(item, dict) and item.get("type") == "database"), {})
        
        # API Key comes from external config, whereas collections come from db config
        self.api_key = ext_config.get("api_key")
        self.model_name = ext_config.get("model_name")
        
        # Singleton/Cached Client for Google Search using StateManager
        cache_key = f"genai_client:{self.api_key}"
        self.client = self.state_manager.get(cache_key)
        
        if not self.client:
            logger.info(f"Establishing new Google GenAI client for API Key: {self.api_key[:5] if self.api_key else 'None'}...")
            if not self.api_key:
                logger.error(f"[{self.name}] GEMINI_API_KEY is missing!")
            self.client = genai.Client(api_key=self.api_key) if self.api_key else None
            if self.client:
                self.state_manager.set(cache_key, self.client, ttl=None, local_only=True) # Clients must stay in local memory
        
        self.mongo_service = get_mongo_service()

        # Resolved collection names
        coll_cfg = {}
        db_cfg = self.db_config if isinstance(self.db_config, dict) else {}
        collections = db_cfg.get("collections", [])
        if isinstance(collections, list) and collections:
            coll_cfg = collections[0] if isinstance(collections[0], dict) else {}
        
        self.lead_travel_profile_collection = str(coll_cfg.get("lead_travel_profile", "lead_travel_profile"))
        
        # Determine search parameters from inference knowledge if available
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])
        
        # Expose as LangChain Tool
        self.tool = StructuredTool.from_function(
            func=self.run,
            name="WebSearch",
            description=self.ek.get("function", "Searches the web for real-time information."),
            args_schema=WebSearchToolInput
        )


    def google_search_with_gemini(self, query: str):
        grounding_tool = types.Tool(
            google_search=types.GoogleSearch()
        )

        config = types.GenerateContentConfig(
            tools=[grounding_tool]
        )
                        
        prompt = f"Analyze the following query and return a 2-3 lines short summary :\nQuery: {query}"

        response = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=config
        )
        return response

    def extract_summary(self, response) -> str:
        text = ""
        parts = response.candidates[0].content.parts
        for part in parts:
            if hasattr(part, "text"):
                text += part.text
        return text.strip()

    # def extract_urls(self, response) -> List[str]:
    #     urls = []

    #     for candidate in response.candidates:
    #         metadata = getattr(candidate, "grounding_metadata", None)
    #         if not metadata:
    #             continue

    #         for chunk in metadata.grounding_chunks:
    #             web = getattr(chunk, "web", None)
    #             if web and web.uri:
    #                 urls.append(web.uri)

    #     return urls

    @timeit(step_name="Web Search Tool", timing_type="Run")
    def run(self, email: str, query: str) -> WebSearchToolOutput:
        try:
            logger.info(f"[{self.name}] Processing web search for {email}: {query}")
            response = self.google_search_with_gemini(query)
            summarized_content = self.extract_summary(response)

            # -------------------------------
            # STORE IN LEAD TRAVEL PROFILE (ASYNC INNER FUNC)
            # -------------------------------
            async def update_db_async():
                if self.mongo_service:
                    # New result entry for the list
                    new_result_entry = {
                        "query": query,
                        "risks_feasibility": summarized_content,
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    }
                    
                    update_query = {
                        "$push": {
                            "web_search_history": new_result_entry
                        }
                    }
                    # Perform the update
                    self.mongo_service.update_one(
                        self.lead_travel_profile_collection,
                        {"lead_id": email},
                        update_query,
                        upsert=True
                    )
            
            try:
                # Running the internal async function
                asyncio.run(update_db_async())
                logger.info("WebSearch results stored at top-level via async inner function.")
            except Exception as db_err:
                logger.error(f"Async DB update failed: {db_err}")

            logger.info("WebSearchTool executed successfully")
            result = WebSearchToolOutput(
                time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                tool_worked=True,
                message="WebSearchTool Executed Successfully",
                tool_output=WebSearchResponse(
                    content=summarized_content
                )
            )

            # Log success
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="WEB_SEARCH",
                status="SUCCESS",
                message="Web Search executed successfully",
                details={
                    "query": query,
                    "risks_feasibility": summarized_content
                }
            )

            return result

        except Exception as e:
            logger.error(f"Error occurred: {e}")
            # Log failure
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="WEB_SEARCH",
                status="FAILURE",
                message=str(e),
                details={"query": query}
            )

            return WebSearchToolOutput(
                time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                tool_worked=False,
                message=str(e),
                tool_output=WebSearchResponse(content={})
            )


# class GoogleWebSearch:
#     """
#     Search the web for real-time information like weather, climate, visa requirements, or news.
#     """
#     name = "WebSearchTool"
#     input_model = WebSearchToolInput
#     output_model = WebSearchToolOutput

#     def __init__(self, agent_object=None, ep_knowledge=None):
#         self.state_manager = LeadStateManager()
#         self.agent_object = agent_object
#         # Resolve the actual root of the knowledge (handle nested or flat structure)
#         self.ep_knowledge = ep_knowledge or enterprise_knowledge
#         self.ek = self.ep_knowledge # Consistency with other tools
#         self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        
#         # Extract API key/model from config if available, otherwise use defaults
#         config = self.ek_root.get("enterprise_integration_knowledge", [])
#         ext_config = next((item.get("configuration", {}) for item in config if isinstance(item, dict) and item.get("type") == "external"), {})
#         self.db_config = next((item.get("configuration", {}) for item in config if isinstance(item, dict) and item.get("type") == "database"), {})
        
#         # API Key comes from external config, whereas collections come from db config
#         self.api_key = ext_config.get("api_key")
#         self.model_name = ext_config.get("model_name")
        
#         # Singleton/Cached Client for Google Search using StateManager
#         cache_key = f"genai_client:{self.api_key}"
#         self.client = self.state_manager.get(cache_key)
        
#         if not self.client:
#             logger.info(f"Establishing new Google GenAI client for API Key: {self.api_key[:5] if self.api_key else 'None'}...")
#             if not self.api_key:
#                 logger.error(f"[{self.name}] GEMINI_API_KEY is missing!")
#             self.client = genai.Client(api_key=self.api_key) if self.api_key else None
#             if self.client:
#                 self.state_manager.set(cache_key, self.client, ttl=None, local_only=True) # Clients must stay in local memory
        
#         self.mongo_service = get_mongo_service()

#         # Resolved collection names
#         coll_cfg = {}
#         db_cfg = self.db_config if isinstance(self.db_config, dict) else {}
#         collections = db_cfg.get("collections", [])
#         if isinstance(collections, list) and collections:
#             coll_cfg = collections[0] if isinstance(collections[0], dict) else {}
        
#         self.lead_travel_profile_collection = str(coll_cfg.get("lead_travel_profile", "lead_travel_profile"))
        
#         # Determine search parameters from inference knowledge if available
#         self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])
        
#         # Expose as LangChain Tool
#         self.tool = StructuredTool.from_function(
#             func=self.run,
#             name="WebSearch",
#             description=self.ek.get("function", "Searches the web for real-time information."),
#             args_schema=WebSearchToolInput
#         )


#     async def google_search_with_gemini(self, query: str):
#         grounding_tool = types.Tool(
#             google_search=types.GoogleSearch()
#         )

#         config = types.GenerateContentConfig(
#             tools=[grounding_tool]
#         )
                        
#         prompt = f"Analyze the following query and return a 2-3 lines short summary :\nQuery: {query}"

#         response = await self.client.aio.models.generate_content(
#             model=self.model_name,
#             contents=prompt,
#             config=config
#         )
#         return response

#     def extract_summary(self, response) -> str:
#         text = ""
#         parts = response.candidates[0].content.parts
#         for part in parts:
#             if hasattr(part, "text"):
#                 text += part.text
#         return text.strip()

#     # def extract_urls(self, response) -> List[str]:
#     #     urls = []

#     #     for candidate in response.candidates:
#     #         metadata = getattr(candidate, "grounding_metadata", None)
#     #         if not metadata:
#     #             continue

#     #         for chunk in metadata.grounding_chunks:
#     #             web = getattr(chunk, "web", None)
#     #             if web and web.uri:
#     #                 urls.append(web.uri)

#     #     return urls

#     # @timeit(step_name="Web Search Tool", timing_type="Run")
#     async def run(self, email: str, query: Optional[str] = None) -> WebSearchToolOutput:
#         try:
#             # -------------------------------
#             # TRIP INTENT FEASIBILITY LOGIC
#             # -------------------------------
#             if not query:
#                 logger.info(f"[{self.name}] No query provided. Fetching active trip for {email} for feasibility check.")
                
#                 # Fetch active trip from lead_travel_profile (Running blocking call in thread)
#                 profile = await asyncio.to_thread(self.mongo_service.find_one, self.lead_travel_profile_collection, {"lead_id": email})
                
#                 if not profile or "active_trip" not in profile:
#                     logger.warning(f"[{self.name}] No active trip found for {email}.")
#                     return WebSearchToolOutput(
#                         time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#                         tool_worked=False,
#                         message="No active trip found for this lead to perform feasibility check.",
#                         tool_output=WebSearchResponse(content="Active trip missing")
#                     )
                
#                 trip = profile["active_trip"]
#                 destination = trip.get("destination")
                
#                 if not destination or destination == "undecided":
#                     logger.warning(f"[{self.name}] Destination is missing or undecided for {email}.")
#                     return WebSearchToolOutput(
#                         time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#                         tool_worked=False,
#                         message="No destination set in active trip for feasibility check.",
#                         tool_output=WebSearchResponse(content="Destination missing or undecided")
#                     )

#                 # Fetch lead's origin/location if not in trip
#                 start_location = trip.get("start_location")
#                 if not start_location or start_location == "undecided":
#                     # Try to get from lead_profile
#                     lead_p = await asyncio.to_thread(self.mongo_service.find_one, "lead_profile", {"lead_email": email})
#                     if lead_p:
#                         start_location = lead_p.get("personal_information", {}).get("location")
                
#                 if not start_location or start_location == "undecided":
#                     logger.warning(f"[{self.name}] start location is missing or undecided for {email}.")

#                 # Extract dates
#                 start_date = trip.get("start_date") or {}
#                 month = start_date.get("month")
#                 year = start_date.get("year")
#                 reason = trip.get("reason_for_travel")

#                 # Construct detailed query
#                 query_parts = [f"Evaluate travel feasibility, visa requirements, and safety risks for a trip to {destination}"]
#                 if start_location:
#                     query_parts.append(f"departing from {start_location}")
                
#                 if month and month != "undecided":
#                     query_parts.append(f"scheduled for {month}")
#                     if year and year != "undecided":
#                         query_parts.append(str(year))
                
#                 if reason and reason != "undecided":
#                     query_parts.append(f"for {reason}")

#                 query = ". ".join(query_parts) + ". Please include information on weather, political stability, and travel advisories."

#             # -------------------------------
#             # REDIS CACHING CHECK
#             # -------------------------------
#             import hashlib
#             query_hash = hashlib.md(query.encode()).hexdigest()
#             cache_key = f"websearch_result:{email}:{query_hash}"
            
#             cached_summary = self.state_manager.get(cache_key)
#             if cached_summary:
#                 logger.info(f"[{self.name}] Cache HIT for query: {query[:50]}...")
#                 return WebSearchToolOutput(
#                     time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#                     tool_worked=True,
#                     message="WebSearchTool Executed Successfully (Cached)",
#                     tool_output=WebSearchResponse(content=cached_summary)
#                 )

#             logger.info(f"[{self.name}] Processing web search for {email}: {query}")
            
#             with timeit(step_name="Web Search Tool", timing_type="Run", user_id=email):
#                 response = await self.google_search_with_gemini(query)
#                 summarized_content = self.extract_summary(response)

#             # Update cache
#             self.state_manager.set(cache_key, summarized_content, ttl=3600 * 24) # Cache for 24 hours

#             # -------------------------------
#             # STORE IN LEAD TRAVEL PROFILE (NON-BLOCKING)
#             # -------------------------------
#             async def update_db_async():
#                 if self.mongo_service:
#                     new_result_entry = {
#                         "query": query,
#                         "risks_feasibility": summarized_content,
#                         "timestamp": datetime.now(timezone.utc).isoformat()
#                     }
#                     update_query = {"$push": {"web_search_history": new_result_entry}}
#                     await asyncio.to_thread(
#                         self.mongo_service.update_one,
#                         self.lead_travel_profile_collection,
#                         {"lead_id": email},
#                         update_query,
#                         upsert=True
#                     )
            
#             # Fire and forget (or gather if preferred, but fire-and-forget is more "non-waiting")
#             db_task = asyncio.create_task(update_db_async())
            
#             # -------------------------------
#             # LOG ACTIVITY (NON-BLOCKING)
#             # -------------------------------
#             async def log_activity_async():
#                 await asyncio.to_thread(
#                     log_activity,
#                     mongo_service=self.mongo_service,
#                     lead_id=email,
#                     agent_name=self.name,
#                     action_type="WEB_SEARCH",
#                     status="SUCCESS",
#                     message="Web Search executed successfully",
#                     details={
#                         "query": query,
#                         "risks_feasibility": summarized_content
#                     }
#                 )
            
#             log_task = asyncio.create_task(log_activity_async())

#             logger.info("WebSearchTool executed successfully")
#             return WebSearchToolOutput(
#                 time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#                 tool_worked=True,
#                 message="WebSearchTool Executed Successfully",
#                 tool_output=WebSearchResponse(
#                     content=summarized_content
#                 )
#             )

#         except Exception as e:
#             logger.error(f"Error occurred: {e}")
#             # Log failure (Non-blocking)
#             async def log_failure_async():
#                 await asyncio.to_thread(
#                     log_activity,
#                     mongo_service=self.mongo_service,
#                     lead_id=email,
#                     agent_name=self.name,
#                     action_type="WEB_SEARCH",
#                     status="FAILURE",
#                     message=str(e),
#                     details={"query": query}
#                 )
#             asyncio.create_task(log_failure_async())

#             return WebSearchToolOutput(
#                 time_stamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
#                 tool_worked=False,
#                 message=str(e),
#                 tool_output=WebSearchResponse(content={})
#             )

            

# if __name__ == "__main__":
#     # ----------------------------
#     # Manual Test Execution
#     # ----------------------------
#     print("Testing GoogleWebSearch Tool...")
    
#     # Use environment variables for the test
#     api_key = os.getenv("GEMINI_API_KEY")
    
#     # Simple manual mock knowledge for testing
#     test_knowledge = {
#         "enterprise_knowledge": {
#             "enterprise_integration_knowledge": [
#                 {
#                     "type": "external",
#                     "configuration": {
#                         "api_key": "AIzaSyBvnraCbpWAVCXpKnI8GFn79HHvjTVZ4gg",
#                         "model_name": "gemini-2.5-flash"
#                     }
#                 }
#             ]
#         }
#     }

#     # Initialize tool
#     search_tool = GoogleWebSearch(ep_knowledge=test_knowledge)
    
#     # Test parameters
#     # test_email = "roninrealli.fe@gmail.com"
#     test_email = "roninreall.ife@gmail.com"
#     # test_query = ""
    
#     # print(f"Running search for: {test_query}")
#     try:
#         results = search_tool.run(email=test_email)
#         print("results-->", results)
        
#     except Exception as e:
#         print(f"Test run failed with error: {e}")
