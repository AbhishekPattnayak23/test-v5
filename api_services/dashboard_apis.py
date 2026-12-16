import logging
import asyncio
from datetime import datetime, timezone
from fastapi import HTTPException
from data_connectors.mongo_service import AsyncMongoDBService
from utils.lead_state import LeadStateManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------
# CACHE TTL CONFIGS
# ---------------------------------------------------------
cache_manager = LeadStateManager()

HOT_LEADS_TTL = 120
HIGH_PROSPECTS_TTL = 300
DROPOUTS_TTL = 600
INPROGRESS_TTL = 12

def format_relative_time(last_updated_str):
    if not last_updated_str:
        return "-"
    try:
        # Handle string input
        if isinstance(last_updated_str, str):
            if last_updated_str.endswith('Z'):
                last_updated_str = last_updated_str.replace('Z', '+00:00')
            last_updated = datetime.fromisoformat(last_updated_str)
        elif isinstance(last_updated_str, datetime):
            last_updated = last_updated_str
        else:
            return "-"
            
        now = datetime.now(timezone.utc)
        diff = now - last_updated
        seconds = diff.total_seconds()
        
        if seconds < 60:
            return "Just now"
        elif seconds < 3600:
            minutes = int(seconds // 60)
            return f"{minutes}m ago"
        elif seconds < 86400:
            hours = int(seconds // 3600)
            return f"{hours}h ago"
        else:
            days = int(seconds // 86400)
            return f"{days}d ago"
    except Exception:
        return "-"

def map_lead_to_dashboard_structure(profile, travel_profile, rec_doc, behavior_info=None):
    """
    Maps raw collection data to the dashboard's specific response structure.
    """
    personal_info = profile.get("personal_information", {})
    active_trip = travel_profile.get("active_trip", {})
    lead_meta = profile.get("lead_meta", {})
    engagement = profile.get("engagement_analysis", {})
    trip_history = travel_profile.get("trip_history", [])
    
    # Trip ID
    trip_id = travel_profile.get("trip_id") or (rec_doc.get("trip_id") if rec_doc else "") or ""
    
    # Lead Name
    fn = personal_info.get("first_name", "")
    ln = personal_info.get("last_name", "")
    lead_name = f"{fn} {ln}".strip() or profile.get("lead_email", "")
    
    # Route
    start = str(active_trip.get("start_location") or "").strip()
    dest_obj = active_trip.get("destination")
    
    dest_city = ""
    if dest_obj:
        if isinstance(dest_obj, dict):
            dest_city = str(dest_obj.get("city") or dest_obj.get("value") or "").strip()
        else:
            dest_city = str(dest_obj).strip()
            
    if start or dest_city:
        route = f"{start} ➔ {dest_city}"
    else:
        route = ""
    
    # Label
    history_count = len(trip_history) if isinstance(trip_history, list) else 0
    label = ""
    if history_count >= 5:
        label = f"VIP – {history_count} trips"
    elif history_count > 0:
        label = f"{history_count} past trips"
        
    # Persona
    preferences = profile.get("behavioral_profile", {}).get("preferences", {})
    travel_style_list = preferences.get("travel_style", [])
    persona_type = travel_style_list[0].get("value", "") if travel_style_list else ""
    persona_category = active_trip.get("reason_for_trip", "")
    
    # Metrics
    budget = active_trip.get("budget", "")
    package_value = f"₹{budget}" if budget else ""
    
    pipeline_days = ""
    created_at = lead_meta.get("created_at")
    if created_at:
        try:
            if isinstance(created_at, str):
                created_dt = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
            else:
                created_dt = created_at
            days_diff = (datetime.now(timezone.utc) - created_dt).days
            pipeline_days = f"{days_diff} days"
        except:
            pass

    # AI Insights
    summary = engagement.get("reason", "")
        
    # Last Activity
    last_updated = engagement.get("last_updated_at") or travel_profile.get("last_updated") or lead_meta.get("last_active")
    
    return {
        "lead_id": profile.get("lead_email", ""),
        "trip_id": trip_id,
        "lead_name": lead_name,
        "route": route,
        "label": label,
        "persona": {
            "type": persona_type,
            "category": persona_category
        },
        "metrics": {
            "package_value": package_value,
            "stage": active_trip.get("stage", ""),
            "pipeline_days": pipeline_days
        },
        "ai_insights": {
            "summary": summary,
            "risk_level": lead_meta.get("risk_level", ""),
            "intent_score": active_trip.get("intent_score", lead_meta.get("intent_score", ""))
        },
        "last_activity": {
            "description": engagement.get("recommended_action", ""),
            "time_ago": format_relative_time(last_updated)
        },
        "primary_action": profile.get("hitl_action") or None
    }

class DashboardLeadService:
    @staticmethod
    async def get_hot_leads_dashboard(mongo_service: AsyncMongoDBService):

        cache_key = "dashboard:v1:hot-leads"

        try:

            # -------------------------------
            # CACHE HIT
            # -------------------------------

            cached_response = cache_manager.get(cache_key)

            if cached_response:
                logger.info(
                    "[Dashboard Cache] HOT LEADS CACHE HIT"
                )
                return cached_response

            logger.info(
                "[Dashboard Cache] HOT LEADS CACHE MISS"
            )

            leads_raw = await mongo_service.find(
                "lead_travel_profile",
                {"active_trip.intent_score": "high"},
                {"_id": 0, "lead_id": 1, "trip_id": 1, "active_trip": 1, "trip_history": 1, "last_updated": 1}
            )
            
            if not leads_raw:
                response = {
                    "total_count": 0,
                    "leads": []
                }
                cache_manager.set(
                    cache_key,
                    response,
                    ttl=HOT_LEADS_TTL
                )

                return response
                
            lead_ids = [doc["lead_id"] for doc in leads_raw if "lead_id" in doc]
            
            profiles_task = mongo_service.find("lead_profile", {"lead_email": {"$in": lead_ids}}, {"_id": 0})
            recs_task = mongo_service.find("lead_recommended_plans", {"lead_id": {"$in": lead_ids}}, {"_id": 0})
            
            profiles, recs = await asyncio.gather(profiles_task, recs_task)
            
            profile_map = {p["lead_email"]: p for p in profiles}
            rec_map = {r["lead_id"]: r for r in recs}
            
            results = []
            for t_doc in leads_raw:
                email = t_doc["lead_id"]
                profile = profile_map.get(email, {"lead_email": email})
                rec_doc = rec_map.get(email, {})
                
                results.append(map_lead_to_dashboard_structure(profile, t_doc, rec_doc))
                
            response = {
                "total_count": len(results),
                "leads": results
            }
            cache_manager.set(
                cache_key,
                response,
                ttl=HOT_LEADS_TTL
            )
            return response
        except Exception as e:
            logger.error(f"Error fetching hot leads dashboard: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_high_prospects_dashboard(mongo_service: AsyncMongoDBService):

        cache_key = "dashboard:v1:high-prospects"

        try:

            cached_response = cache_manager.get(cache_key)
            if cached_response:
                logger.info("[Dashboard Cache] HIGH PROSPECTS CACHE HIT")
                return cached_response

            logger.info("[Dashboard Cache] HIGH PROSPECTS CACHE MISS")

            query = {
                "$or": [
                    {"recommended_plans.item_data.price": {"$gt": 200000}},
                    {"plans.item_data.price": {"$gt": 200000}}
                ]
            }
            recs_raw = await mongo_service.find("lead_recommended_plans", query, {"_id": 0})
            
            if not recs_raw:
                response = {"total_count": 0, "leads": []}
                cache_manager.set(
                    cache_key,
                    response,
                    ttl=HIGH_PROSPECTS_TTL
                )

                return response

            lead_ids = [doc["lead_id"] for doc in recs_raw if "lead_id" in doc]
            
            profiles_task = mongo_service.find("lead_profile", {"lead_email": {"$in": lead_ids}}, {"_id": 0})
            travel_task = mongo_service.find("lead_travel_profile", {"lead_id": {"$in": lead_ids}}, {"_id": 0})
            
            profiles, travel_docs = await asyncio.gather(profiles_task, travel_task)
            
            profile_map = {p["lead_email"]: p for p in profiles}
            travel_map = {t["lead_id"]: t for t in travel_docs}
            
            results = []
            for r_doc in recs_raw:
                email = r_doc["lead_id"]
                profile = profile_map.get(email, {"lead_email": email})
                travel = travel_map.get(email, {})
                
                results.append(map_lead_to_dashboard_structure(profile, travel, r_doc))
                
            response = {
                "total_count": len(results),
                "leads": results
            }
            cache_manager.set(
                cache_key,
                response,
                ttl=HIGH_PROSPECTS_TTL
            )

            return response
        except Exception as e:
            logger.error(f"Error fetching high prospects dashboard: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_dropouts_dashboard(mongo_service: AsyncMongoDBService):
        
        cache_key = "dashboard:v1:dropouts"

        try:
            cached_response = cache_manager.get(cache_key)

            if cached_response:
                logger.info("[Dashboard Cache] DROPOUTS CACHE HIT")
                return cached_response

            logger.info("[Dashboard Cache] DROPOUTS CACHE MISS")

            leads_raw = await mongo_service.find(
                "lead_profile",
                {"engagement_analysis.engagement_status": "DROPPED"},
                {"_id": 0}
            )
            
            if not leads_raw:
                response = {"total_count": 0, "leads": []}
                cache_manager.set(
                    cache_key,
                    response,
                    ttl=DROPOUTS_TTL
                )

                return response
            
            lead_emails = [doc["lead_email"] for doc in leads_raw if "lead_email" in doc]
            travel_docs = await mongo_service.find("lead_travel_profile", {"lead_id": {"$in": lead_emails}}, {"_id": 0})
            travel_map = {t["lead_id"]: t for t in travel_docs}
            
            results = []
            for p_doc in leads_raw:
                email = p_doc["lead_email"]
                travel = travel_map.get(email, {})
                
                results.append(map_lead_to_dashboard_structure(p_doc, travel, None))
                
            response = {
                "total_count": len(results),
                "leads": results
            }
            cache_manager.set(
                cache_key,
                response,
                ttl=DROPOUTS_TTL
            )

            return response
        except Exception as e:
            logger.error(f"Error fetching dropouts dashboard: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_inprogress_leads_dashboard(mongo_service: AsyncMongoDBService):

        cache_key = "dashboard:v1:inprogress"

        try:
            cached_response = cache_manager.get(cache_key)

            if cached_response:
                logger.info("[Dashboard Cache] INPROGRESS CACHE HIT")
                return cached_response

            logger.info("[Dashboard Cache] INPROGRESS CACHE MISS")
            
            travel_docs = await mongo_service.find("lead_travel_profile", {}, {"_id": 0})

            if not travel_docs:
                response = {"total_count": 0, "leads": []}
                cache_manager.set(
                    cache_key,
                    response,
                    ttl=INPROGRESS_TTL
                )

                return response
                
            lead_ids = [doc["lead_id"] for doc in travel_docs if "lead_id" in doc]
            
            profiles_task = mongo_service.find("lead_profile", {"lead_email": {"$in": lead_ids}}, {"_id": 0})
            recs_task = mongo_service.find("lead_recommended_plans", {"lead_id": {"$in": lead_ids}}, {"_id": 0})
            
            profiles, recs = await asyncio.gather(profiles_task, recs_task)
            
            profile_map = {p["lead_email"]: p for p in profiles}
            rec_map = {r["lead_id"]: r for r in recs}
            
            results = []
            for travel in travel_docs:
                email = travel["lead_id"]
                active_trip = travel.get("active_trip", {})
                
                # Exclusions
                if active_trip.get("intent_score") == "high":
                    continue
                
                profile = profile_map.get(email, {})
                engagement = profile.get("engagement_analysis", {})
                if engagement.get("engagement_status") == "DROPPED":
                    continue
                
                rec_doc = rec_map.get(email, {})
                plans = rec_doc.get("recommended_plans", []) or rec_doc.get("plans", [])
                is_high_prospect = any((p.get("item_data") or {}).get("price", 0) > 200000 for p in plans)
                if is_high_prospect:
                    continue
                
                results.append(map_lead_to_dashboard_structure(profile, travel, rec_doc))
                
            response = {
                "total_count": len(results),
                "leads": results
            }

            cache_manager.set(
                cache_key,
                response,
                ttl=INPROGRESS_TTL
            )

            return response
        except Exception as e:
            logger.error(f"Error fetching in-progress leads dashboard: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")
