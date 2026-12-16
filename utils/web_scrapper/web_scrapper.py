import os
import requests
import json
import re
import logging
from bs4 import BeautifulSoup
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from dotenv import load_dotenv

import sys
from pathlib import Path

# Add the project root (LeadNurturingBE) to sys.path to allow standalone execution
root_dir = Path(__file__).resolve().parent.parent.parent
if str(root_dir) not in sys.path:
    sys.path.append(str(root_dir))

# Load the .env file from the project root FIRST
env_path = root_dir / ".env"
load_dotenv(dotenv_path=env_path)

# Import our custom services AFTER loading env
from utils.genai_services import client, OPENAI_MODEL_NAME_41_MINI
from data_connectors.mongo_service import MongoDBService

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Pydantic Models for Structured Data ---

class Climate(BaseModel):
    best_months: List[str] = Field(description="List of best months to visit (e.g., ['December', 'January'])")
    avg_temp_celsius: Optional[float] = None
    sea_temp_celsius: Optional[float] = None

class TypicalDay(BaseModel):
    day: int
    description: str

class ItineraryOverview(BaseModel):
    style: str = Field(description="Style of the itinerary, e.g., 'Chauffeur-guided multi-stop'")
    guide_included: bool = True
    typical_days: List[TypicalDay]

class FeaturedPackage(BaseModel):
    package_name: str
    price_from: Optional[float] = None
    price_basis: str = "per person"
    duration_nights: int
    board_basis: str
    sample_departure: str
    hotel: str

class TravelDestination(BaseModel):
    name: str = Field(..., description="Destination name, e.g., 'Sri Lanka'")
    region: str = Field(..., description="Region name, e.g., 'Indian Ocean'")
    country: str
    trip_type: List[str] = Field(default_factory=list)
    traveller_type: List[str] = Field(default_factory=list)
    best_for: str = Field(..., description="A short summary of what this destination is best for")
    featured_packages: List[FeaturedPackage] = Field(default_factory=list)
    highlights: List[str] = Field(default_factory=list)
    climate: Climate
    itinerary_overview: ItineraryOverview
    tags: List[str] = Field(default_factory=list)

class WebScrapper:
    """
    A generalized web scraper that fetches travel destination data from a URL 
    and parses it into a structured format using LLM, then stores it in MongoDB.
    """
    def __init__(self):
        self.mongo_uri = os.getenv("MONGO_URI")
        self.db_name = os.getenv("MONGO_DB_NAME")
        self.collection_name = "kuoni_plans"
        
        if not self.mongo_uri or not self.db_name:
            logger.error("MongoDB environment variables not found.")
            raise ValueError("MONGO_URI and MONGO_DB_NAME must be set in environment variables.")

        self.mongo_service = MongoDBService(self.mongo_uri, self.db_name)

    def fetch_soup(self, url: str) -> Optional[BeautifulSoup]:
        """
        Fetches the HTML content and returns a BeautifulSoup object.
        """
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            logger.info(f"Fetching content from: {url}")
            response = requests.get(url, headers=headers, timeout=15)
            response.raise_for_status()
            return BeautifulSoup(response.content, 'html.parser')
        except Exception as e:
            logger.error(f"Error fetching URL {url}: {e}")
            return None

    def get_clean_text(self, soup: BeautifulSoup) -> str:
        """
        Converts soup to clean text while removing redundant elements.
        """
        # Create a copy to avoid modifying the original soup
        temp_soup = BeautifulSoup(str(soup), 'html.parser')
        for element in temp_soup(["script", "style", "nav", "footer", "header", "noscript"]):
            element.decompose()
        return temp_soup.get_text(separator=' ', strip=True)

    def extract_json_ld(self, soup: BeautifulSoup) -> Dict[str, Any]:
        """
        Extracts structured data from application/ld+json tags.
        """
        data = {}
        scripts = soup.find_all('script', type='application/ld+json')
        for script in scripts:
            try:
                content = json.loads(script.string)
                if isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict): data.update(item)
                elif isinstance(content, dict):
                    data.update(content)
            except:
                continue
        return data

    def extract_manual_fields(self, soup: BeautifulSoup, url: str) -> Dict[str, Any]:
        """
        Hardcoded extraction using CSS selectors and regex for known patterns.
        """
        data = {}
        
        # 1. Base Metadata
        json_ld = self.extract_json_ld(soup)
        data['name'] = json_ld.get('name') or soup.find('h1').get_text(strip=True) if soup.find('h1') else None
        if data['name']:
            data['name'] = data['name'].replace(' Holidays', '').strip()

        # 2. Price Extraction
        price_selectors = ['.availability-bar__price', '.price-value', '[class*="price"]']
        for selector in price_selectors:
            price_elem = soup.select_one(selector)
            if price_elem:
                price_text = price_elem.get_text(strip=True)
                match = re.search(r'£([\d,]+)', price_text)
                if match:
                    data['price_from'] = float(match.group(1).replace(',', ''))
                    break

        # 3. Highlights & Tags
        highlights = []
        highlight_selectors = ['.perfect-for__item', 'ul.perfect-for__list li', '.highlights__item']
        for selector in highlight_selectors:
            items = soup.select(selector)
            if items:
                highlights.extend([i.get_text(strip=True) for i in items])
                break
        data['highlights'] = list(set(highlights))

        # 4. Country/Region (heuristic from breadcrumbs or URL)
        path_parts = url.split('/')
        if 'destinations' in path_parts:
            idx = path_parts.index('destinations')
            if len(path_parts) > idx + 2:
                data['region'] = path_parts[idx+1].replace('-', ' ').title()
                data['country'] = path_parts[idx+2].replace('-', ' ').title()

        return data

    def parse_travel_data(self, text: str, manual_data: Dict[str, Any] = None) -> Optional[TravelDestination]:
        """
        Uses an LLM (via instructor) to refine and complete the travel destination 
        information, using manually extracted data as a baseline.
        """
        if not text or len(text) < 100:
            logger.warning("Insufficient text content to parse.")
            return None
        
        # Limit text size
        cleaned_text = text[:15000]
        baseline = json.dumps(manual_data or {}, indent=2)

        try:
            logger.info("Refining travel data using LLM...")
            destination_data = client.chat.completions.create(
                model=OPENAI_MODEL_NAME_41_MINI,
                response_model=TravelDestination,
                messages=[
                    {
                        "role": "system", 
                        "content": "You are a specialized travel analyst. I will provide you with manually extracted data and raw website text. "
                                   "Your job is to VALIDATE the manual data, FILL in missing fields (especially ITINERARY and CLIMATE), "
                                   "and ensure the entire structure is complete and accurate. "
                                   "If trip_type or traveller_type are missing, infer them from the highlights and description."
                    },
                    {
                        "role": "user", 
                        "content": f"MANUAL DATA (Baseline):\n{baseline}\n\n"
                                   f"WEBSITE CONTENT:\n{cleaned_text}\n\n"
                                   f"Extract/Refine all fields into the structured format."
                    }
                ]
            )
            return destination_data
        except Exception as e:
            logger.error(f"Error parsing data with LLM: {e}")
            return None

    def save_to_mongodb(self, data: TravelDestination) -> Optional[str]:
        """
        Saves the structured TravelDestination object into the MongoDB collection.
        """
        try:
            document = data.model_dump()
            logger.info(f"Saving data for {data.name} to collection '{self.collection_name}'...")
            inserted_id = self.mongo_service.insert_one(self.collection_name, document)
            return inserted_id
        except Exception as e:
            logger.error(f"Error saving to MongoDB: {e}")
            return None

    def scrape_and_push(self, url: str) -> Dict[str, Any]:
        """
        The main generalized method to scrape a URL, parse its content, 
        and push it to MongoDB.
        """
        result = {
            "success": False,
            "url": url,
            "message": "",
            "document_id": None
        }

        # Step 1: Fetch soup and clean text
        soup = self.fetch_soup(url)
        if not soup:
            result["message"] = "Failed to fetch content from the URL."
            return result
        
        # Step 2: Manual Extraction (Best Practice)
        manual_data = self.extract_manual_fields(soup, url)
        clean_text = self.get_clean_text(soup)

        # Step 3: Refine with LLM (Only for complex/missing parts)
        structured_data = self.parse_travel_data(clean_text, manual_data)
        if not structured_data:
            result["message"] = "Failed to parse structured data with LLM."
            return result

        # Step 4: Store
        doc_id = self.save_to_mongodb(structured_data)
        if not doc_id:
            result["message"] = "Failed to store data in MongoDB."
            return result

        result["success"] = True
        result["message"] = f"Successfully scraped and stored travel data for '{structured_data.name}'."
        result["document_id"] = doc_id
        result["data"] = structured_data.model_dump()
        
        return result

if __name__ == "__main__":
    # Quick test example (uncomment to run)
    scrapper = WebScrapper()
    # test_url = "https://www.kuoni.co.uk"
    test_url = "https://www.kuoni.co.uk/destinations/asia/japan/"
    res = scrapper.scrape_and_push(test_url)
    print(res)
    pass
