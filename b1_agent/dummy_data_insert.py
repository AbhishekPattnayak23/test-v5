import os
import json
import logging
import sys
from dotenv import load_dotenv

# Add the LeadNurturingBE root directory to path to allow importing data_connectors
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data_connectors.mongo_service import MongoDBService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def insert_dummy_data():
    load_dotenv()
    
    # Load MongoDB connection details from environment variables
    mongo_uri = os.getenv("MONGO_URI")
    db_name = os.getenv("MONGO_DB_NAME")
    
    logger.info(f"Connecting to MongoDB at {mongo_uri}, db: {db_name}")
    mongo_service = MongoDBService(mongo_uri, db_name)
    
    # Path to the JSON example data file
    file_path = os.path.join(os.path.dirname(__file__), "test_cases.json")
    
    # Load data from the JSON file
    if not os.path.exists(file_path):
        logger.error(f"Data file not found at {file_path}")
        return
        
    with open(file_path, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            logger.error(f"Error parsing JSON data: {e}")
            return
            
    # Format the data for insertion according to the required schema
    records_to_insert = []
    for item in data:
        trip_intent = item.get("trip_intent", item.get("trip_intent_schema", {}))
        record = {
            "userid": item.get("user_id"),
            "Destination": trip_intent.get("Destination"),
            "Duration": trip_intent.get("Duration"),
            "Start Date": trip_intent.get("Start Date"),
            "End Date": trip_intent.get("End Date"),
            "Group Size": trip_intent.get("Group Size"),
            "Budget": trip_intent.get("Budget"),
            "Reason for travel": trip_intent.get("Reason for travel"),
            "Activities": trip_intent.get("Activities"),
            "Start location": trip_intent.get("Start location"),
            "Theme": trip_intent.get("Theme"),
            "Recommended Plan": trip_intent.get("Recommended Plan"),
            "TI history": trip_intent.get("TI History")
        }
            
        records_to_insert.append(record)
        
    if records_to_insert:
        collection_name = "trip_intent_dummy"
        
        # Clear existing data in collection if you want a fresh start
        mongo_service.delete_many(collection_name, {})
        
        # Insert the records using the insert_many method
        inserted_ids = mongo_service.insert_many(collection_name, records_to_insert)
        
        if inserted_ids:
            logger.info(f"Successfully inserted {len(inserted_ids)} dummy records into '{collection_name}' collection.")
        else:
            logger.error(f"Failed to insert dummy records into '{collection_name}' collection.")
    else:
        logger.info("No records found to insert.")

if __name__ == "__main__":
    insert_dummy_data()
