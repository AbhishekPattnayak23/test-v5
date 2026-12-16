import pandas as pd
import io
import logging
from typing import List, Dict, Any
from data_connectors.mongo_service import MongoDBService

logger = logging.getLogger(__name__)


def process_excel_to_travel_plans(file_content: bytes, mongo_service: MongoDBService) -> List[str]:
    """
    Processes an Excel file content, converts rows to dictionaries, and pushes to travel_plans collection.
    
    Args:
        file_content (bytes): The bytes content of the uploaded Excel file.
        mongo_service (MongoDBService): An instance of the MongoDB service.
        
    Returns:
        List[str]: A list of inserted document IDs.
    """
    try:
        # Load Excel content into a pandas DataFrame
        df = pd.read_excel(io.BytesIO(file_content))
        
        # Clean current headers: strip whitespace and lowercase for matching
        df.columns = [str(c).strip().lower() for c in df.columns]
        
        # Define header mapping (keys in lowercase to match current columns)
        # Updated to match the provided screenshot and requirements
        header_mapping = {
            "destination": "destination",
            "package name": "package_name",
            "duration": "duration",
            "theme": "theme",
            "mood": "mood",
            "key features / keywords": "highlights",
            "starting price (guide)": "price",
            "activities (day-wise)": "activities",
            "itinerary snapshot": "itinerary_snapshot",
            "places visited": "places_visited"
        }
        
        # Rename columns based on mapping
        df = df.rename(columns=header_mapping)
        
        # Keep only the columns we mapped
        df = df[list(header_mapping.values())]
        
        # Replace NaN with None (which translates to null in MongoDB)
        df = df.where(pd.notnull(df), None)
        
        # Convert DataFrame to a list of dictionaries
        travel_plans_list = df.to_dict(orient='records')
        
        if not travel_plans_list:
            logger.warning("Excel file is empty or contains no records.")
            return []

        # Simple cleaning and transformations
        GBP_TO_INR = 123  # Current approximate conversion rate
        import re

        for plan in travel_plans_list:
            # 1. Price conversion: "From £2,675 pp" -> INR (numeric)
            price_val = plan.get('price')
            if price_val is not None:
                if isinstance(price_val, str):
                    # Extract numeric part, removing currency symbols, commas, and words
                    nums = re.findall(r'[\d.]+', price_val.replace(',', ''))
                    if nums:
                        try:
                            gbp_num = float(nums[0])
                            plan['price'] = int(gbp_num * GBP_TO_INR)
                        except ValueError:
                            pass 
                elif isinstance(price_val, (int, float)):
                    plan['price'] = int(price_val * GBP_TO_INR)

            # 2. Convert specific fields to lists of strings
            # fields: highlights, activities, itinerary_snapshot, places_visited
            list_fields = {
                'highlights': r'\n|•',
                'activities': r'\n|\s{2,}',
                'itinerary_snapshot': r'\n|\s{2,}',
                'places_visited': r'\n|\d+\.|\s{2,}'
            }
            
            for field, pattern in list_fields.items():
                val = plan.get(field)
                if isinstance(val, str):
                    # Split by pattern and filter out empty strings
                    items = [i.strip() for i in re.split(pattern, val) if i.strip()]
                    
                    # Special handling for activities: remove "Day X:" prefixes
                    if field == 'activities':
                        items = [re.sub(r'^Day\s*[\d\s\-\&]+\s*:\s*', '', i, flags=re.IGNORECASE).strip() for i in items]
                        
                    plan[field] = items
                elif val is None:
                    plan[field] = []
            
            # Final trim for any remaining string fields
            for key, value in plan.items():
                if isinstance(value, str):
                    plan[key] = value.strip()
            
        # Wrap each record in a "data" key as requested
        travel_plans = [{"data": plan} for plan in travel_plans_list]
            
        logger.info(f"Successfully parsed, transformed, and wrapped {len(travel_plans)} travel plans from Excel.")
        
        # Insert into travel_plans collection
        inserted_ids = mongo_service.insert_many("travel_plans", travel_plans)
        
        return inserted_ids
        
    except Exception as e:
        logger.error(f"Error processing Excel to travel plans: {str(e)}")
        raise e
