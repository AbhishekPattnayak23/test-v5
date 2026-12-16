import io
import pandas as pd
from typing import Dict, Any, List
from bson import ObjectId
import logging
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def load_dataframe(file_content: bytes, file_name: str) -> pd.DataFrame:
    """
    Load CSV or Excel file into a Pandas DataFrame.
    """
    if file_name.lower().endswith(".csv"):
        logger.info("File type detected: CSV")
        return pd.read_csv(io.BytesIO(file_content))

    logger.info("File type detected: Excel")
    try:
        return pd.read_excel(io.BytesIO(file_content), engine="openpyxl")

    except ValueError as e:
        if "Worksheet index 0 is invalid" in str(e):
             logger.warning(f"Warning: Excel file appears to be empty or has no visible sheets. Error: {e}")
             return pd.DataFrame()
        raise e


def safe_int(value, default: int = 1) -> int:
    """
    Safely convert value to int with fallback.
    """
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def clean_string(value) -> str:
    if pd.isna(value):
        return ""
    return str(value).replace(".0", "").strip()


def translate_excel_to_leads(file_content: bytes, file_name: str, mongo_service: Any = None) -> Dict[str, Any]:
    df = load_dataframe(file_content, file_name)

    all_leads: List[Dict[str, Any]] = []

    # Clean current headers: strip whitespace and lowercase for matching
    df.columns = [str(c).strip().lower() for c in df.columns]

    # Map headers to internal keys for the agent to process
    header_mapping = {
        "email id": "email",
        "customer name": "name",
        "mobile number": "phone",
        "mobile": "phone",
        "contact": "phone",
        "destination": "destination",
        "travel date": "travel_date",
        "duration": "duration",
        "adults": "adults",
        "children": "children",
        "reason": "reason",
        "life event": "life_event",
        "notes": "notes"
    }

    for index, row in df.iterrows():
        # 1. Identify the email column (filter)
        email_key = next((k for k in df.columns if "email" in str(k).lower()), None)
        
        if not email_key:
            logger.debug(f"Row {index}: Skipping due to missing email column.")
            continue
            
        email = clean_string(row.get(email_key))
        if not email:
            logger.debug(f"Row {index}: Skipping due to empty email cell.")
            continue

        # 2. Package the entire row data directly
        lead_info: Dict[str, Any] = {"email": email}
        for col in df.columns:
            val = row.get(col)
            if not pd.isna(val):
                # Use cleaned column name (snake_case) but keep original meaning
                clean_col = str(col).strip().lower().replace(" ", "_")
                lead_info[clean_col] = clean_string(val)
        
        # 3. Check for existence and tag as new
        is_new = True
        if mongo_service:
            existing_lead = mongo_service.find_one("lead_profile", {"lead_email": email})
            if not existing_lead:
                # Insert minimal shell for automation trigger
                mongo_service.insert_one("lead_profile", {
                    "lead_email": email, 
                    "ingested_at": datetime.now(timezone.utc).isoformat()
                })
                is_new = True
            else:
                 logger.debug(f"Lead {email} already exists.")
                 is_new = False
        
        lead_info["is_new"] = is_new
        all_leads.append(lead_info)

    return {"data": all_leads}


if __name__ == "__main__":
    logger.info("Testing translate_excel_to_leads function...")