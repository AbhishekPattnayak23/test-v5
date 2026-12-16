import os
import sys
import logging
import asyncio
from rapidfuzz import fuzz
import re
import time
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple
from pydantic import BaseModel
from langchain_core.tools import StructuredTool

# -----------------------------------------------------------------
# LOCAL PATH CONFIG (Enables running from inside deeper subfolders)
# -----------------------------------------------------------------
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, "../../.."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

import logging
import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool


from data_connectors.mongo_service import MongoDBService
from data_connectors.postgresql_service import AsyncPostgresService
from utils.timer import timeit
from utils.agent_logs import log_activity

# caching
from utils.lead_state import LeadStateManager

# web search
from ai_core.optimized_lead_nurturing_tools.websearch_tool import GoogleWebSearch

# logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class ProductMatcherInput(BaseModel):
    email: str = Field(..., description="Lead email address.")

class RecommendedItem(BaseModel):
    item_id: str
    match_score: float
    item_data: Dict[str, Any]
    feasibility: Optional[str] = None
    risk_level: Optional[str] = "safe"

class RecommendationResponse(BaseModel):
    tool_worked: bool
    message: str
    tool_output: Optional[List[RecommendedItem]]
    time_stamp: datetime
    tool_fail_reason: Optional[str] = None

class RegionMatchResponse(BaseModel):
    matches: bool

enterprise_knowledge = {
    "tool": "ProductMatcher",
    "name": "ProductMatcher",
    "function": "Recommends travel plans by matching user vectors to available plans.",
    "enterprise_knowledge": {
        "enterprise_integration_knowledge": [
            {
                "type": "database",
                "configuration": {
                    "db_type": "mongo",
                    "uri": os.getenv("MONGO_URI", ""),
                    "db_name": os.getenv("MONGO_DB_NAME", ""),
                    "collections": [
                        {
                            "travel_plans": "updated_travel_plans",
                            "lead_trip_intents": "lead_trip_intents",
                            "lead_behavior_signals": "lead_behavior_signals",
                            "lead_recommended_plans": "lead_recommended_plans"
                        }
                    ]
                } 
            },
            {

                "type": "external",
                "configuration": {
                    "service": "google",
                    "api_key": os.getenv("GEMINI_API_KEY", ""),
                    "model_name": "models/gemini-2.5-flash"
                }
            }
        ]
    }
}

# -----------------------------------------------------------------
# HELPERS
# -----------------------------------------------------------------

def parse_destination(dest_str: str) -> List[Tuple[str, str]]:
    if not dest_str:
        return []
    matches = re.findall(r'\(([^,)]+),\s*([^)]+)\)', dest_str)
    return [(m[0].strip(), m[1].strip()) for m in matches]

def normalize(val):
    if isinstance(val, list):
        return " ".join(map(str, val)).strip().lower()
    return str(val or "").strip().lower()

def is_valid_val(val):
    if val is None:
        return False
    if isinstance(val, (int, float)):
        return True
    if isinstance(val, str):
        v = val.strip().lower()
        if v in {"", "unknown", "open", "any", "none", "null", "n/a", "missing"}:
            return False
        return True
    if isinstance(val, list):
        return any(is_valid_val(v) for v in val)
    if isinstance(val, dict):
        return any(is_valid_val(v) for v in val.values())
    return True


def fuzzy_match(a, b, threshold=85):

    if not a or not b: 
        return False 

    return (
        fuzz.partial_ratio(normalize(a), normalize(b))
        >= threshold
    )

def keyword_match(search, text):

    if not search or not text:
        return False

    pattern = rf"\b{re.escape(search)}\b"

    return bool(
        re.search(
            pattern,
            text,
            re.IGNORECASE
        )
    )

def parse_number(value, default=0.0):
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return default
    cleaned = re.sub(r"[^\d.]", "", value)
    try:
        return float(cleaned) if cleaned else default
    except ValueError:
        return default

def mongo_regex(value):
    return {"$regex": re.escape(str(value).strip()), "$options": "i"}

def normalize_user_input(user):

    return {
        "destination": user.get("destination") or [],
        "budget": {
            "budget": float(user.get("budget", {}).get("budget") or 0),
            "group_size": int(user.get("budget", {}).get("group_size") or 1)
        },
        "duration": int(user.get("duration") or 0),
        "reason": user.get("reason") or "",
        "behavior": user.get("behavior") or {}
    }

class ProductMatcher:

    def __init__(self, agent_object=None, ep_knowledge=None):

        self.agent_object = agent_object
        self.llm_client = (
            agent_object.llm_client
            if agent_object else None
        )

        self.ek = ep_knowledge or enterprise_knowledge
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)

        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        
        self.db_config = next(
            (
                item.get("configuration", {})
                for item in self.ek_integration
                if item.get("type") == "database"
                and item.get("configuration", {}).get("db_type") == "mongo"
            ),
            None
        )
        ext_config = next((item.get("configuration", {}) for item in self.ek_integration if isinstance(item, dict) and item.get("type") == "external"), {})
        self.api_key = ext_config.get("api_key")
        self.model_name = ext_config.get("model_name")

        self.name = "ProductMatcher"
        self.mongo_service = None
        
        # Resolved collection names
        coll_cfg = {}
        db_cfg = self.db_config if isinstance(self.db_config, dict) else {}
        collections = db_cfg.get("collections", [])
        if isinstance(collections, list) and collections:
            coll_cfg = collections[0] if isinstance(collections[0], dict) else {}

        self.leads_profile = str(coll_cfg.get("lead_profile", "lead_profile"))
        self.travel_plans_collection = str(coll_cfg.get("travel_plans", "updated_travel_plans"))
        self.lead_trip_intents_collection = str(coll_cfg.get("lead_trip_intents", "lead_trip_intents"))
        self.lead_behavior_signals_collection = str(coll_cfg.get("lead_behavior_signals", "lead_behavior_signals"))
        self.lead_recommended_plans_collection = str(coll_cfg.get("lead_recommended_plans", "lead_recommended_plans"))

        # Initialize DB
        uri = str(db_cfg.get("uri", "") or os.getenv("MONGO_URI", ""))
        db_name = str(db_cfg.get("db_name", "") or os.getenv("MONGO_DB_NAME", "lead_nurturing"))
        if uri and db_name:
            try:
                self.mongo_service = MongoDBService(uri, db_name)
            except Exception as e:
                logger.warning(f"Failed to initialize DB in ProductMatcher: {e}")
        
        # Initialize WebSearch
        
        self.web_search = GoogleWebSearch(self.agent_object, self.ek)

        # Initialize Caching
        self.lead_state = LeadStateManager()

        # Configurable Tool
        self.tool = StructuredTool.from_function(
            func=self.run,
            name="RecommendPlans",
            description=self.ek.get("function", "Recommends travel plans by matching user vectors to available plans."),
            args_schema=ProductMatcherInput
        )

        # =====================================================
        # MAIN MATCH CONFIG
        # Add new fields only here
        # =====================================================

        self.match_config = {

            "destination": {
                "weight": 0.35,
                "handler": self.destination_match
            },

            "budget": {
                "weight": 0.20,
                "handler": self.budget_match
            },

            "duration": {
                "weight": 0.15,
                "handler": self.duration_match
            },

            "reason": {
                "weight": 0.15,
                "handler": self.reason_match
            },
            
            "behavior": {
                "weight": 0.15,
                "handler": self.behavior_match
            }
        }

        # =====================================================
        # BEHAVIOR MATCH CONFIG
        # Add new behavior fields only here
        # =====================================================

        self.behavior_config = {
            "preferred_stars": {
                "handler": self.match_stars
            },
            "flight_class": {
                "handler": self.match_flight_class
            },
            "accommodation": {
                "handler": self.match_accommodation
            },
            "meals": {
                "handler": self.match_meals
            }
        }

    async def _save_to_postgres(self, email: str, trip_id: str, storage_data: list):
        try:
            from urllib.parse import quote_plus
            pg_host = os.getenv("PG_HOST")
            pg_user = os.getenv("PG_USER")
            pg_password = quote_plus(os.getenv("PG_PASSWORD", ""))
            pg_database = os.getenv("PG_DATABASE")
            pg_port = os.getenv("PG_PORT", "5432")
            
            url = os.getenv("POSTGRES_URL")
            if not url and pg_host:
                url = f"postgresql://{pg_user}:{pg_password}@{pg_host}:{pg_port}/{pg_database}?sslmode=require"

            if not url:
                logger.warning("Postgres URL not configured, skipping PG save in ProductMatcher.")
                return

            pg_service = AsyncPostgresService(url)
            await pg_service.connect()
            
            try:
                await pg_service.execute("""
                    CREATE TABLE IF NOT EXISTS lead_recommended_plans (
                        id SERIAL PRIMARY KEY,
                        lead_id TEXT,
                        trip_id TEXT,
                        product_id TEXT,
                        score FLOAT,
                        feasibility TEXT,
                        risk_level TEXT,
                        last_updated TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(lead_id, trip_id, product_id)
                    )
                """)
                
                safe_trip_id = trip_id or ""
                
                for plan in storage_data:
                    await pg_service.execute("""
                        INSERT INTO lead_recommended_plans (
                            lead_id, trip_id, product_id, score, feasibility, risk_level, last_updated
                        )
                        VALUES ($1, $2, $3, $4, $5, $6, CURRENT_TIMESTAMP)
                        ON CONFLICT (lead_id, trip_id, product_id)
                        DO UPDATE SET 
                            score = EXCLUDED.score,
                            feasibility = EXCLUDED.feasibility,
                            risk_level = EXCLUDED.risk_level,
                            last_updated = EXCLUDED.last_updated
                    """, 
                        email, 
                        safe_trip_id, 
                        str(plan.get("product_id")), 
                        float(plan.get("score", 0.0)), 
                        plan.get("feasibility"), 
                        plan.get("risk_level")
                    )
                
                logger.info(f"Stored {len(storage_data)} recommendations in PostgreSQL for {email}")
            finally:
                await pg_service.close()
        except Exception as e:
            logger.error(f"PostgreSQL Store failed: {e}")

    # =====================================================
    # GENERIC QUERY BUILDER
    # ===================================================== 
    def build_query(self, user):

        filters = []

        # =====================================================
        # 1. DESTINATION (HARD REQUIREMENT → AND GROUP)
        # =====================================================
        destination_group = []

        if is_valid_val(user.get("destination")):
            dests = [d for d in user["destination"] if is_valid_val(d)]

            for dest in dests:
                destination_group.append({
                    "$or": [
                        {"travel_plan.static_core.country": mongo_regex(dest)},
                        {"travel_plan.static_core.cities_covered": mongo_regex(dest)},
                        {"travel_plan.static_core.base_route": mongo_regex(dest)},
                        {"travel_plan.product_title": mongo_regex(dest)},
                    ]
                })

        if destination_group:
            # AND across destinations (if multiple exist)
            filters.append({"$and": destination_group})

        # =====================================================
        # 2. SOFT SIGNALS (OR GROUP)
        # =====================================================
        soft_conditions = []

        # ---------------------
        # Duration (soft only)
        # ---------------------
        if is_valid_val(user.get("duration")):
            try:
                d = int(float(str(user["duration"])))
                soft_conditions.append({
                    "travel_plan.static_core.duration.days": {
                        "$gte": max(d - 5, 1),
                        "$lte": d + 7
                    }
                })
            except (ValueError, TypeError):
                pass

        # ---------------------
        # Optional: Reason for travel
        # ---------------------
        if is_valid_val(user.get("reason")):
            soft_conditions.append({
                "reasons": mongo_regex(user["reason"])
            })

        # ---------------------
        # Optional: Country/region fuzz expansion (optional enrichment)
        # ---------------------
        if is_valid_val(user.get("destination")):
            soft_conditions.append({
                "travel_plan.product_title": {
                    "$exists": True
                }
            })

        # IMPORTANT: OR group for all soft signals
        if soft_conditions:
            filters.append({"$or": soft_conditions})

        # =====================================================
        # FINAL QUERY
        # =====================================================
        if not filters:
            return None

        return {"$and": filters}

    # =====================================================
    # GENERIC SCORE CALCULATOR
    # =====================================================

    def calculate_score(self, user_data, product):

        total_score = 0.0
        score_breakdown = {}

        for field, config in self.match_config.items():
            value = user_data.get(field)
            if value is None:
                continue

            try:
                raw_score = config["handler"](value, product)
                weight = config["weight"]
                weighted_score = raw_score * weight
                total_score += weighted_score
                score_breakdown[field] = {
                    "raw_score": round(raw_score * 100, 2),
                    "weight": weight,
                    "weighted_score": round(weighted_score * 100, 2)
                }
            except Exception as e:
                logger.exception(f"{field} scoring failed: {e}")

        return {
            "final_score": round(total_score * 100, 2),
            "breakdown": score_breakdown
        }

    # =====================================================
    # DESTINATION MATCH
    # =====================================================

    def destination_match(self, destination, product):
        if not is_valid_val(destination): return 0.0

        static_core = product.get("static_core", {})

        country = normalize(static_core.get("country"))
        cities = normalize(static_core.get("cities_covered"))
        route = normalize(static_core.get("base_route"))
        title = normalize(product.get("product_title"))

        if isinstance(destination, str):
            destination = [destination]

        for place in destination:
            if not is_valid_val(place): continue

            place = normalize(place)

            if (
                fuzzy_match(place, country)
                or fuzzy_match(place, cities)
                or fuzzy_match(place, route)
                or fuzzy_match(place, title)
            ):
                return 1.0

        return 0.0

    # =====================================================
    # BUDGET MATCH
    # =====================================================

    def budget_match(self, budget_data, product):
        if not budget_data: return 0.0
        if not is_valid_val(budget_data.get("budget")) or not is_valid_val(budget_data.get("group_size")):
            return 0.0

        try:
            user_budget = parse_number(budget_data.get("budget", 0))
            group_size = int(parse_number(budget_data.get("group_size", 1), 1))
        except:
            return 0.0

        if user_budget <= 0 or group_size <= 0:
            return 0.0

        price_per_person = parse_number(
            product.get("negotiation", {}).get("package_price", {}).get("discounted_price_per_person")
            or product.get("negotiation", {}).get("package_price", {}).get("price_per_person")
            or product.get("static_core", {}).get("package_price", {}).get("discounted_price_per_person")
            or product.get("static_core", {}).get("package_price", {}).get("price_per_person")
        )

        if price_per_person <= 0:
            return 0.0

        total_cost = (
            price_per_person
            * group_size
        )

        diff_percent = abs(
            total_cost - user_budget
        ) / user_budget

        diff_percent = min(
            diff_percent,
            1.0
        )

        score = 1 - diff_percent

        return round(score, 2)


    # =====================================================
    # DURATION MATCH
    # =====================================================

    def duration_match(self, duration, product):
        if not is_valid_val(duration): return 0.0

        try:
            user_days = int(float(str(duration)))
        except:
            return 0.0

        product_days = int(product.get("static_core",{}).get("duration",{}).get("days", 0))

        if product_days <= 0:
            return 0.0

        diff = abs(
            product_days - user_days
        )

        diff = min(diff, 7)

        score = 1 - (diff / 7)

        return round(score, 2)

    # =====================================================
    # REASON MATCH
    # =====================================================

    def reason_match(self, reasons, product):
        if not is_valid_val(reasons): return 0.0

        if isinstance(reasons, str):
            reasons = [reasons]

        product_reasons = [
            normalize(r)
            for r in product.get("reasons", [])
        ]

        for reason in reasons:
            if not is_valid_val(reason): continue

            reason = normalize(reason)

            for product_reason in product_reasons:

                if keyword_match(reason, product_reason):
                    return 1.0

        return 0.0

    # =====================================================
    # GENERIC BEHAVIOR MATCH
    # =====================================================

    def behavior_match(self, behavior, product):

        scores = []

        for field, config in self.behavior_config.items():

            value = behavior.get(field)
            if not value:
                continue

            try:
                score = config["handler"](value, product)
                scores.append(score)
            except Exception as e:
                logger.exception(
                    f"{field} behavior scoring failed: {e}"
                )
                continue

        if not scores:
            return 0.0

        return round(sum(scores) / len(scores), 2)

    # =====================================================
    # STARS MATCH
    # =====================================================

    def match_stars(self, value, product):
        if not is_valid_val(value): return 0.0

        try:
            user_star = int(re.findall(r"\d+", str(value))[0])
            product_star = float(product.get("product_ratings", 0))
        except:
            return 0.0

        diff = abs(user_star - product_star)

        score = max(0.0, 1 - (diff / 5))  # smoother scale

        return round(score, 2)

    # =====================================================
    # FLIGHT CLASS MATCH
    # =====================================================

    def match_flight_class(self, value, product):
        if not is_valid_val(value): return 0.0

        preferred = normalize(value)

        product_flight = normalize(
            product.get("static_core", {})
                .get("transport_included", {})
                .get("flight_class")
        )

        upgrades = normalize(
            product.get("customization", {})
                .get("flight_upgrade", [])
        )

        if preferred == product_flight:
            return 1.0

        if preferred in upgrades:
            return 0.7

        return 0.0

    # =====================================================
    # ACCOMMODATION MATCH
    # =====================================================

    def match_accommodation(self, value, product):
        if not is_valid_val(value): return 0.0

        accommodation = normalize(value)

        hotel = normalize(product.get("static_core", {}).get("hotel_plan"))
        upgrades = normalize(product.get("customization", {}).get("hotel_upgrade", []))

        if accommodation in hotel:
            return 1.0

        if accommodation in upgrades:
            return 0.7

        return 0.0

    # =====================================================
    # MEALS MATCH
    # =====================================================

    def match_meals(self, value, product):
        if not is_valid_val(value): return 0.0

        meals = set(re.findall(r"\w+", normalize(value)))

        product_meals = set(re.findall(
            r"\w+",
            normalize(product.get("static_core", {}).get("meals"))
        ))

        preferred = set(re.findall(
            r"\w+",
            normalize(product.get("customization", {}).get("meal_preference", []))
        ))

        if not meals:
            return 0.0

        match_primary = len(meals & product_meals) / len(meals)
        match_secondary = len(meals & preferred) / len(meals)

        return round(max(match_primary, match_secondary), 2)
    
    async def run_feasibility_check(self, email, item, start_location, travel_month, travel_year):

        p = item["product"]
        pid = str(p.get("_id"))
        static_core = p.get("static_core",{})

        feasibility_text = (
            "Feasibility check skipped"
        )

        risk_level = "safe"

        # -------------------------------------------------
        # CACHE KEY
        # -------------------------------------------------
        reason = item.get("reason", "any")
        duration = item.get("duration", "any")
        destination = item.get("destination", "any")

        feas_cache_key = (
            f"feasibility:"
            f"{pid}:"
            f"{start_location}:"
            f"{destination}:"
            f"{travel_month}:"
            f"{travel_year}"
            f"{reason}:"
            f"{duration}:"
        )


        cached_feas = self.lead_state.get(
            feas_cache_key
        )

        # -------------------------------------------------
        # CACHE HIT
        # -------------------------------------------------

        if cached_feas:

            logger.info(
                f"[ProductMatcher] "
                f"Cache HIT feasibility: {pid}"
            )

            feasibility_text = cached_feas.get(
                "text"
            )

            risk_level = cached_feas.get(
                "risk_level"
            )

        # -------------------------------------------------
        # CACHE MISS
        # -------------------------------------------------

        else:

            logger.info(
                f"[ProductMatcher] "
                f"Cache MISS feasibility: {pid}"
            )

            itinerary = static_core.get(
                "itinerary",
                []
            )

            itinerary_summary = "; ".join([
                f"Day {d.get('day')}: "
                f"{d.get('title')}"
                for d in itinerary
                if isinstance(d, dict)
            ])

            destination_name = (
                static_core.get("country")
                or "the destination"
            )

            if isinstance(destination_name, list):

                destination_name = ", ".join(
                    destination_name
                )

            query = (
                f"Travel feasibility check "
                f"from {start_location} "
                f"to {destination_name} "
                f"in {travel_month} {travel_year}. "
                f"Itinerary: {itinerary_summary}. "
                f"Check Visa, Safety, Weather, Logistics. "
                f"Label 'Risk Level: Safe', "
                f"'Moderate Risk', "
                f"or 'High Risk'."
            )

            # ---------------------------------------------
            # MULTI THREADED WEB SEARCH
            # ---------------------------------------------

            web_result = await asyncio.to_thread(
                self.web_search.run,
                email=email,
                query=query
            )

            feasibility_text = (
                web_result.tool_output.content
                if web_result.tool_worked
                else "Check failed"
            )

            risk_level = "safe"

            if "High Risk" in feasibility_text:

                risk_level = "high"

            elif "Moderate Risk" in feasibility_text:

                risk_level = "moderate"

            # ---------------------------------------------
            # CACHE STORE
            # ---------------------------------------------

            self.lead_state.set(
                feas_cache_key,
                {
                    "text": feasibility_text,
                    "risk_level": risk_level
                },
                ttl=86400
            )

        return {
            "item": item,
            "feasibility": feasibility_text,
            "risk_level": risk_level
        }

    # =====================================================
    # MAIN RUN
    # =====================================================

    @timeit(step_name="ProductMatcher", timing_type="Run")
    async def run(self, email: str, trip_id: Optional[str] = None, latest_state: Optional[Dict[str, Any]] = None):

        try:

            # -------------------------------------------------
            # CACHE KEYS
            # -------------------------------------------------

            profile_cache_key = (
                f"lead_trip_intents:{email}:{trip_id}" if trip_id else f"lead_trip_intents:{email}"
            )

            behavioral_cache_key = (
                f"lead_behavior_signals:{email}"
            )

            profile_query = {"lead_id": email, "trip_id": trip_id} if trip_id else {"lead_id": email}
            profile_sort = None if trip_id else [("last_updated", -1)]

            # -------------------------------------------------
            # PRIORITIZE LATEST STATE (VARIABLES)
            # -------------------------------------------------
            profile = None
            behavioral = None
            if latest_state:
                logger.info(f"[ProductMatcher] Using provided latest_state for {email}")
                profile = latest_state.get("trip_intent", {}).get("active_trip")
                behavioral = latest_state.get("behavior", {}).get("active_state")

            # -------------------------------------------------
            # CACHE FETCH (FALLBACK)
            # -------------------------------------------------
            if not profile:
                profile = self.lead_state.get(profile_cache_key)
            
            if not behavioral:
                behavioral = self.lead_state.get(behavioral_cache_key)

            # -------------------------------------------------
            # PARALLEL DB FETCH (FINAL FALLBACK)
            # -------------------------------------------------

            if not profile and not behavioral:

                logger.info(
                    f"[ProductMatcher] "
                    f"Cache MISS profile + behavioral"
                )

                profile_task = asyncio.to_thread(
                    self.mongo_service.find_one,
                    self.lead_trip_intents_collection,
                    profile_query,
                    sort=profile_sort
                )

                behavioral_task = asyncio.to_thread(
                    self.mongo_service.find_one,
                    self.lead_behavior_signals_collection,
                    {"lead_email": email}
                )

                profile, behavioral = await asyncio.gather(
                    profile_task,
                    behavioral_task
                )

                if profile:
                    # Convert ObjectId to str for Redis serialization
                    if "_id" in profile:
                        profile["_id"] = str(profile["_id"])

                    self.lead_state.set(
                        profile_cache_key,
                        profile,
                        ttl=1800
                    )

                if behavioral:
                    if "_id" in behavioral:
                        behavioral["_id"] = str(behavioral["_id"])

                    self.lead_state.set(
                        behavioral_cache_key,
                        behavioral,
                        ttl=1800
                    )

            # -------------------------------------------------
            # PROFILE ONLY MISS
            # -------------------------------------------------

            elif not profile:

                logger.info(
                    f"[ProductMatcher] "
                    f"Cache MISS profile"
                )

                profile = await asyncio.to_thread(
                    self.mongo_service.find_one,
                    self.lead_trip_intents_collection,
                    profile_query,
                    sort=profile_sort
                )

                if profile:
                    if "_id" in profile:
                        profile["_id"] = str(profile["_id"])

                    self.lead_state.set(
                        profile_cache_key,
                        profile,
                        ttl=1800
                    )

            # -------------------------------------------------
            # BEHAVIORAL ONLY MISS
            # -------------------------------------------------

            elif not behavioral:

                logger.info(
                    f"[ProductMatcher] "
                    f"Cache MISS behavioral"
                )

                behavioral = await asyncio.to_thread(
                    self.mongo_service.find_one,
                    self.lead_behavior_signals_collection,
                    {"lead_email": email}
                )

                if behavioral:
                    if "_id" in behavioral:
                        behavioral["_id"] = str(behavioral["_id"])

                    self.lead_state.set(
                        behavioral_cache_key,
                        behavioral,
                        ttl=1800
                    )

            else:
                source = "latest_state" if latest_state and profile and behavioral else "Cache"
                logger.info(f"[ProductMatcher] {source} HIT profile + behavioral")
                print(f"[ProductMatcher] {source} HIT for lead profile and behavioral signals.")

            # -------------------------------------------------
            # VALIDATION
            # -------------------------------------------------

            if not profile or not behavioral:

                return RecommendationResponse(
                    tool_worked=False,
                    message="Profile or behavioral signals not found",
                    tool_output=None,
                    time_stamp=datetime.now(
                        timezone.utc
                    )
                )

            trip_id = trip_id or profile.get("trip_id")

            # -------------------------------------------------
            # USER DATA FOR CONFIGURABLE SCORER
            # -------------------------------------------------

            # Extract values from Lead Trip Intents (Nested structure with 'value' keys)
            dest_raw = profile.get("destination", {}).get("value")
            parsed_dests = parse_destination(dest_raw)
            dest_names = [d[0] for d in parsed_dests] if parsed_dests else ([dest_raw] if dest_raw else [])

            budget_val = profile.get("budget", {}).get("value", 0)
            group_size_val = profile.get("group_size", {}).get("value", 1)
            duration_val = profile.get("duration", {}).get("value", 0)
            reason_val = profile.get("reason_for_travel", {}).get("value", "")
            start_location_val = profile.get("start_location", {}).get("value", "")

            # start_date parsing (Input: YYYY-MM-DD or dict)
            start_date_raw = profile.get("start_date", {}).get("value", "")
            travel_month = "Any"
            travel_year = str(datetime.now().year)
            
            if start_date_raw:
                if isinstance(start_date_raw, dict):
                    m = start_date_raw.get("month")
                    y = start_date_raw.get("year")
                    if m:
                        try:
                            if isinstance(m, int) and 1 <= m <= 12:
                                travel_month = datetime(2000, m, 1).strftime("%B")
                            else:
                                travel_month = str(m)
                        except Exception:
                            pass
                    if y:
                        travel_year = str(y)
                elif isinstance(start_date_raw, str):
                    try:
                        dt = datetime.strptime(start_date_raw, "%Y-%m-%d")
                        travel_month = dt.strftime("%B")
                        travel_year = str(dt.year)
                    except Exception:
                        logger.warning(f"Failed to parse start_date string: {start_date_raw}")
                else:
                    logger.warning(f"Failed to parse start_date (unknown format): {start_date_raw}")

            # Extract values from Lead Behavior Signals
            travel_preferences = behavioral.get("travel_preferences", {})

            user_data = {
                "destination": dest_names,
                "budget": {
                    "budget": budget_val,
                    "group_size": group_size_val
                },
                "duration": duration_val,
                "reason": reason_val,
                "behavior": {
                    "preferred_stars": travel_preferences.get("preferred_stars"),
                    "flight_class": travel_preferences.get("flight_class"),
                    "accommodation": travel_preferences.get("accommodation"),
                    "meals": travel_preferences.get("meals")
                }
            }

            # -------------------------------------------------
            # BUILD QUERY & LOAD PRODUCTS
            # -------------------------------------------------

            mongo_query = self.build_query(user_data)

            if mongo_query is None:
                logger.info(f"[ProductMatcher] No intent filters generated. Skipping DB fetch.")
                return RecommendationResponse(
                    tool_worked=True,
                    message="No specific travel intent identified yet. Please provide more details.",
                    tool_output=[],
                    time_stamp=datetime.now(timezone.utc)
                )

            logger.info(f"[ProductMatcher] Fetching products with query: {mongo_query}")
            products = await asyncio.to_thread(
                self.mongo_service.find,
                self.travel_plans_collection,
                mongo_query
            )
            
            if products:
                # Convert ObjectIds for all products
                for p in products:
                    if "_id" in p:
                        p["_id"] = str(p["_id"])
                    if "travel_plan" in p and "_id" not in p["travel_plan"]:
                         p["travel_plan"]["_id"] = p["_id"]
            else:
                logger.info(f"[ProductMatcher] No products found in database matching query: {mongo_query}")
                return RecommendationResponse(
                    tool_worked=True,
                    message="No matching travel plans found in the database.",
                    tool_output=[],
                    time_stamp=datetime.now(timezone.utc)
                )

            logger.info(f"[ProductMatcher] Scored {len(products)} products.")
            scored_products = []

            # -------------------------------------------------
            # SCORE PRODUCTS USING match_config
            # -------------------------------------------------

            for p in products:

                product_content = p.get("travel_plan", p)
                
                # Ensure _id is present in product_content for feasibility keys
                if "_id" in p and "_id" not in product_content:
                    product_content["_id"] = p["_id"]

                score_data = self.calculate_score(
                    user_data,
                    product_content
                )

                final_score = score_data["final_score"]



                scored_products.append({
                    "product": product_content,
                    "score": final_score,
                    "breakdown": score_data["breakdown"],                     
                    # trip intent fields
                    "reason": reason_val,
                    "duration": duration_val,
                    "destination": dest_names
                })

            # Sort and pick top 3
            scored_products.sort(
                key=lambda x: x["score"],
                reverse=True
            )

            top_products = scored_products[:3]

            if not top_products:
                logger.info(f"[ProductMatcher] No recommendations generated after scoring for {email}")
                return RecommendationResponse(
                    tool_worked=True,
                    message="No suitable travel plans could be recommended.",
                    tool_output=[],
                    time_stamp=datetime.now(timezone.utc)
                )

            logger.info(f"[ProductMatcher] Top {len(top_products)} products selected for feasibility check.")

            # -------------------------------------------------
            # FEASIBILITY CHECK (WITH CACHE)
            # -------------------------------------------------

            results = []
            storage_data = []

            start_location = start_location_val
            
            run_feasibility = len(top_products) <= 10

            # ------------------------------------------------- 
            # MULTI THREADED FEASIBILITY CHECK
            # -------------------------------------------------

            feasibility_results = []

            if run_feasibility:

                feasibility_tasks = [

                    self.run_feasibility_check(
                        email=email,
                        item=item,
                        start_location=start_location,
                        travel_month=travel_month,
                        travel_year=travel_year
                    )

                    for item in top_products
                ]

                feas_start = time.time()
                print(f"[ProductMatcher] Starting feasibility check for {len(top_products)} products...")
                
                feasibility_results = await asyncio.gather(
                    *feasibility_tasks
                )
                
                feas_end = time.time()
                print(f"[ProductMatcher] Feasibility check completed in {round(feas_end - feas_start, 2)} seconds")

            else:

                feasibility_results = [

                    {
                        "item": item,
                        "feasibility": "Feasibility check skipped",
                        "risk_level": "safe"
                    }

                    for item in top_products
                ]

            # -------------------------------------------------
            # BUILD FINAL RESPONSE
            # -------------------------------------------------

            for feas_data in feasibility_results:

                item = feas_data["item"]
                p = item["product"]
                pid = str(p.get("_id"))
                feasibility_text = feas_data["feasibility"]
                risk_level = feas_data["risk_level"]

                if risk_level == "high":
                    logger.warning(
                        f"Product {pid} "
                        f"High Risk. Skipping."
                    )

                    continue

                results.append(

                    RecommendedItem(
                        item_id=pid,
                        match_score=item["score"],
                        item_data={
                            **p,
                            "score_breakdown":
                                item["breakdown"]
                        },
                        feasibility=feasibility_text,
                        risk_level=risk_level
                    )
                )

                storage_data.append({
                    "product_id": pid,
                    "score": item["score"],
                    "feasibility": feasibility_text,
                    "risk_level": risk_level,
                    "timestamp": datetime.now(timezone.utc)
                }) 

            # -------------------------------------------------
            # ASYNC STORE IN DB
            # -------------------------------------------------

            if results:
                try:
                    mongo_task = asyncio.to_thread(
                        self.mongo_service.update_one,
                        self.lead_recommended_plans_collection,
                        {"lead_id": email, "trip_id": trip_id},
                        {
                            "$set": {
                                "lead_id": email,
                                "trip_id": trip_id,
                                "plans": storage_data,
                                "last_updated": datetime.now(timezone.utc).isoformat()
                            }
                        },
                        upsert=True
                    )
                    pg_task = self._save_to_postgres(email, trip_id, storage_data)
                    
                    await asyncio.gather(mongo_task, pg_task)
                    logger.info(f"Stored recommendations for {email} in both Mongo and Postgres")
                except Exception as db_err:
                    logger.error(f"DB Store failed: {db_err}")

            return RecommendationResponse(
                tool_worked=True,
                message=f"{len(results)} plans recommended",
                tool_output=results,
                time_stamp=datetime.now(timezone.utc)
            )

        except Exception as e:
            logger.exception(f"Matcher failed: {e}")

            return RecommendationResponse(
                tool_worked=False,
                message="Recommendation failed",
                tool_output=None,
                time_stamp=datetime.now(timezone.utc),
                tool_fail_reason=str(e)
            )


