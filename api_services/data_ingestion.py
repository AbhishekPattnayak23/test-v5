import os
import logging
import asyncio
from datetime import datetime
from typing import Dict, Any, List
from fastapi import HTTPException
from bson import ObjectId
from data_connectors.mongo_service import MongoDBService
from data_connectors.postgresql_service import AsyncPostgresService
from utils.excel_to_db import process_excel_to_travel_plans
from utils.translation_layer import translate_excel_to_leads
from automation_service.automation_service import lead_automation_service
from utils.genai_services import instructor_client
from pydantic import BaseModel
from enterprise_knowledge_schemas.travel_products_ingestion import TRAVEL_PRODUCTS_INGESTION_SCHEMA
from utils.travel_product_classifier import TravelProductClassifier

logger = logging.getLogger(__name__)

def safe_dump(obj):
    if isinstance(obj, ObjectId):
        return str(obj)
    if isinstance(obj, dict):
        return {k: safe_dump(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [safe_dump(i) for i in obj]
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    return obj

def log_activity(mongo_service: MongoDBService, lead_id: str, agent_name: str, action_type: str, status: str, message: str, details=None):
    try:
        log_entry = {
            "lead_id": lead_id,
            "timestamp": datetime.utcnow().isoformat(),
            "agent_name": agent_name,
            "action_type": action_type,
            "status": status,
            "message": message,
            "details": details or {}
        }
        mongo_service.insert_one("agent_logs", log_entry)
    except Exception as e:
        logger.error(f"Failed to log activity: {str(e)}")

def background_ingestion_task(content: bytes, filename: str, mongo_service: MongoDBService):
    try:
        logger.info(f"Starting background ingestion for {filename}")
        result = translate_excel_to_leads(content, filename, mongo_service)
        leads = result.get("data", [])
        
        processed_count = 0
        for lead in leads:
            if lead.get("is_new"):
                asyncio.run(lead_automation_service.process_new_lead(lead))
                processed_count += 1
        
        logger.info(f"Background Ingestion Finished for {filename}: {len(leads)} total, {processed_count} new.")
    except Exception as e:
        logger.exception(f"Error in background ingestion for {filename}: {e}")

class ReasonsList(BaseModel):
    reasons: List[str]

class BestSeasonResponse(BaseModel):
    best_months: List[str]

class ProductEnrichment(BaseModel):
    product_title: str
    product_title_description: str

class DataIngestionService:
    @staticmethod
    async def travel_info(travel_data: dict, mongo_service: MongoDBService):
        logger.info(f"Creating travel plan for lead: {travel_data.get('lead_id')}")
        try:
            inserted_id = mongo_service.insert_one("lead_profile", travel_data)
            return {
                "message": "Travel plan created successfully",
                "id": inserted_id
            }
        except Exception as e:
            logger.error(f"Error creating travel plan: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def upload_excel_travel_plans(content: bytes, filename: str, mongo_service: MongoDBService):
        try:
            inserted_ids = process_excel_to_travel_plans(content, mongo_service)
            return {
                "status": "success",
                "message": f"Successfully processed {len(inserted_ids)} travel plans.",
                "inserted_ids": inserted_ids
            }
        except Exception as e:
            logger.exception(f"Error processing Excel upload for {filename}")
            raise HTTPException(status_code=500, detail=str(e))


    @staticmethod
    async def clear_collection(collection_name: str, mongo_service: MongoDBService):
        try:
            deleted_count = mongo_service.delete_many(collection_name, {})
            return {
                "status": "success",
                "message": f"Successfully deleted {deleted_count} documents from {collection_name}.",
                "deleted_count": deleted_count
            }
        except Exception as e:
            logger.exception(f"Error while clearing collection: {collection_name}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def upload_json_travel_plans(content: bytes, mongo_service: MongoDBService):
        import json
        try:
            data = json.loads(content)
            if not isinstance(data, list):
                data = [data]
            
            inserted_ids = mongo_service.insert_many("updated_travel_plans", data)
            return {
                "status": "success",
                "message": f"Successfully processed {len(inserted_ids)} travel plans.",
                "inserted_ids": inserted_ids
            }
        except Exception as e:
            logger.exception("Error processing JSON upload")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def insert_many_documents(collection_name: str, data: List[Dict[str, Any]], mongo_service: MongoDBService):
        try:
            inserted_ids = mongo_service.insert_many(collection_name, data)
            return {
                "status": "success",
                "message": f"Successfully inserted {len(inserted_ids)} documents into {collection_name}.",
                "inserted_ids": inserted_ids
            }
        except Exception as e:
            logger.exception(f"Error bulk inserting into {collection_name}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_dashboard_leads(mongo_service: MongoDBService):
        try:
            leads = mongo_service.find("lead_profile")
            return safe_dump(leads)
        except Exception as e:
            logger.exception("Error fetching dashboard leads")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_lead_profile_details(lead_id: str, mongo_service: MongoDBService):
        try:
            profile = mongo_service.find_one("lead_profile", {"lead_id": lead_id})
            if not profile:
                raise HTTPException(status_code=404, detail="Lead profile not found")
            return safe_dump(profile)
        except HTTPException:
            raise
        except Exception as e:
            logger.exception(f"Error fetching lead profile: {lead_id}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_dropout_leads(mongo_service: MongoDBService):
        try:
            # Assuming dropout leads are in a specific collection or have a status
            leads = mongo_service.find("lead_profile", {"status": "dropout"})
            return safe_dump(leads)
        except Exception as e:
            logger.exception("Error fetching dropout leads")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_leads_data(mongo_service: MongoDBService):
        try:
            leads = mongo_service.find("lead_profile")
            return safe_dump(leads)
        except Exception as e:
            logger.exception("Error fetching leads data")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def ingest_products(content: bytes, mongo_service: MongoDBService):
        """
        Ingests travel plans from JSON, classifies them using TravelProductClassifier,
        and stores them in 'updated_travel_plans' collection.
        """
        import json
        try:
            data = json.loads(content)
            if not isinstance(data, list):
                data = [data]
            
            # Rule-based tagging using structured enterprise knowledge
            reason_defs = {}
            for tool in TRAVEL_PRODUCTS_INGESTION_SCHEMA.get("tools", []):
                if tool.get("tool") == "TravelProductClassifier":
                    inference = tool.get("enterprise_knowledge", {}).get("enterprise_inference_knowledge", [{}])[0]
                    reason_defs = inference.get("inference_values", {}).get("categorical", {})
                    print("reason_defs:: ", reason_defs)
                    break
            
            classifier = TravelProductClassifier(reason_defs)
            print("classifier:: ", classifier)
            processed_data = []
            
            for item in data:
                # Handle potential wrapping in 'travel_plan' key
                plan_to_classify = item.get("travel_plan", item) if isinstance(item, dict) else item
                
                # Check and generate title/description if missing
                if not plan_to_classify.get("product_title") or not plan_to_classify.get("product_title_description"):
                    try:
                        logger.info(f"Enriching product details for {plan_to_classify.get('product_name', 'Unknown Product')}")
                        enrichment_prompt = f"Analyze the following travel product data and generate a catchy 'product_title' and a detailed 'product_title_description' (1-2 sentences summarizing the value proposition).\n\nProduct Data:\n{json.dumps(plan_to_classify, indent=2)}"
                        
                        enrichment = instructor_client.chat.completions.create(
                            model=os.getenv("OPENAI_MODEL_NAME_52", "gpt-4o"),
                            response_model=ProductEnrichment,
                            messages=[{"role": "user", "content": enrichment_prompt}]
                        )
                        
                        if not plan_to_classify.get("product_title"):
                            plan_to_classify["product_title"] = enrichment.product_title
                        if not plan_to_classify.get("product_title_description"):
                            plan_to_classify["product_title_description"] = enrichment.product_title_description
                            
                        # Update the original item if it was wrapped
                        if "travel_plan" in item:
                            item["travel_plan"] = plan_to_classify
                            
                    except Exception as enrichment_err:
                        logger.error(f"Failed to enrich product: {enrichment_err}")

                # Rule-based classification
                classification = classifier.classify(plan_to_classify)
                
                # Attach results
                item["reasons"] = classification["intents"]
                
                # Extract Best Season using LLM
                try:
                    static_core = plan_to_classify.get("static_core", {})
                    dest = static_core.get("country") or plan_to_classify.get("destination")
                    cities = static_core.get("cities_covered")
                    
                    prompt = f"Identify the best months to visit {dest}. Mentioned cities: {cities}. Provide a concise list of months."
                    
                    season_res = instructor_client.chat.completions.create(
                        model=os.getenv("OPENAI_MODEL_NAME_52", "gpt-4o"),
                        response_model=BestSeasonResponse,
                        messages=[{"role": "user", "content": prompt}]
                    )
                    item["best_season"] = season_res.best_months
                except Exception as e:
                    logger.error(f"Error extracting best season: {e}")
                    item["best_season"] = []

                processed_data.append(item)
            
            inserted_ids = mongo_service.insert_many("updated_travel_plans", processed_data)
            return {
                "status": "success",
                "message": f"Successfully processed {len(inserted_ids)} travel plans with rule-based reasons.",
                "inserted_ids": inserted_ids,
                "data": safe_dump(processed_data)
            }
        except Exception as e:
            logger.exception("Error processing JSON upload with reasons")
            raise HTTPException(status_code=500, detail=str(e))



