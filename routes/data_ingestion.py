import os
import logging
from fastapi import APIRouter, Depends, UploadFile, File, BackgroundTasks, HTTPException
from data_connectors.mongo_service import MongoDBService
from data_connectors.postgresql_service import AsyncPostgresService
from models.data_ingestion import TravelPlan, BulkInsertRequest
from api_services.data_ingestion import DataIngestionService, background_ingestion_task
from utils.mongo_to_postgres_etl import run_sync
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

router = APIRouter()

def get_mongo_service():
    uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    return MongoDBService(uri, db_name)

def get_postgres_service():
    from urllib.parse import quote_plus
    pg_host = os.getenv("PG_HOST")
    pg_user = os.getenv("PG_USER")
    pg_password = quote_plus(os.getenv("PG_PASSWORD", ""))
    pg_database = os.getenv("PG_DATABASE")
    pg_port = os.getenv("PG_PORT", "5432")
    
    url = os.getenv("POSTGRES_URL")
    if not url and pg_host:
        url = f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_database}?sslmode=require"
    return AsyncPostgresService(url)

@router.post("/travel_plans")
async def travel_info(payload: TravelPlan, mongo_service: MongoDBService = Depends(get_mongo_service)):
    """ Creates a travel plan for a lead """
    return await DataIngestionService.travel_info(payload.model_dump(), mongo_service)

@router.post("/upload_excel_travel_plans")
async def upload_excel_travel_plans(
    file: UploadFile = File(...),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Upload an Excel file to convert into travel plans and store in MongoDB. """
    if not (file.filename.endswith(".xlsx") or file.filename.endswith(".xls")):
        raise HTTPException(status_code=400, detail="Invalid file format.")
    content = await file.read()
    return await DataIngestionService.upload_excel_travel_plans(content, file.filename, mongo_service)

@router.post("/insert_many")
async def insert_many_documents(
    payload: BulkInsertRequest,
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Bulk inserting documents into collection """
    return await DataIngestionService.insert_many_documents(payload.collection_name, payload.data, mongo_service)

@router.post("/clear_collection/{collection_name}")
async def clear_collection(
    collection_name: str,
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Clearing collection """
    return await DataIngestionService.clear_collection(collection_name, mongo_service)

@router.get("/get_dashboard_leads")
async def get_dashboard_leads(
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Fetching all leads for dashboard """
    return await DataIngestionService.get_dashboard_leads(mongo_service)

@router.get("/get_lead_profile_details/{lead_id}")
async def get_lead_profile_details(
    lead_id: str,
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Fetching full profile for lead """
    return await DataIngestionService.get_lead_profile_details(lead_id, mongo_service)

@router.get("/get_dropout_leads")
async def get_dropout_leads(
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Fetching all dropout leads data """
    return await DataIngestionService.get_dropout_leads(mongo_service)

@router.get("/get_leads_data")
async def get_leads_data(
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Fetching all leads data """
    return await DataIngestionService.get_leads_data(mongo_service)

@router.post("/ingest_leads_from_excel")
async def ingest_leads_from_excel(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Ingest leads from an Excel file in the background. """
    if not (file.filename.endswith(".xlsx") or file.filename.endswith(".xls")):
        raise HTTPException(status_code=400, detail="Invalid format.")
    
    content = await file.read()
    background_tasks.add_task(background_ingestion_task, content, file.filename, mongo_service)
    
    return {
        "status": "success",
        "message": f"File '{file.filename}' received. Processing has started in the background."
    }

@router.post("/upload_json_travel_plans")
async def upload_json_travel_plans(
    file: UploadFile = File(...),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Upload a JSON file to store in updated_travel_plans collection. """
    if not file.filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload a JSON file.")
    content = await file.read()
    return await DataIngestionService.upload_json_travel_plans(content, mongo_service)

@router.post("/ingest_travel_products")
async def ingest_travel_products(
    file: UploadFile = File(...),
    mongo_service: MongoDBService = Depends(get_mongo_service)
):
    """ Upload a JSON file, classify plans with rule-based reasons, and store in DB. """
    if not file.filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="Invalid file format. Please upload a JSON file.")
    content = await file.read()
    return await DataIngestionService.ingest_products(content, mongo_service)

@router.post("/sync_mongo_to_postgres")
async def sync_mongo_to_postgres():
    """ Trigger the ETL process to sync MongoDB travel plans to PostgreSQL. """
    try:
        await run_sync()
        return {"status": "success", "message": "Sync process completed."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
