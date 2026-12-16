import logging
import asyncio
from datetime import datetime, timezone
from fastapi import HTTPException
from data_connectors.mongo_service import AsyncMongoDBService
from utils.lead_state import LeadStateManager

logger = logging.getLogger(__name__)

cache_manager = LeadStateManager()
LEAD_FULL_DETAILS_TTL = 180

def format_relative_time(last_updated_str):
    if not last_updated_str:
        return "-"
    try:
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

class LeadDetailsService:
    @staticmethod
    async def get_full_details(lead_id: str, trip_id: str = None, mongo_service: AsyncMongoDBService = None):
        try:
            email = lead_id.strip().lower()
            
            cache_key = (
                f"lead_details:v1:{email}:{trip_id}"
                if trip_id
                else f"lead_details:v1:{email}"
            )

            # -------------------------------------------------
            # CACHE HIT
            # -------------------------------------------------

            cached_response = cache_manager.get(cache_key)

            if cached_response:
                logger.info(f"[LeadDetails Cache] CACHE HIT for {email}")
                return cached_response

            logger.info(f"[LeadDetails Cache] CACHE MISS for {email}")

            # Fetch travel profile first if trip_id is missing to try and resolve it
            travel_profile = None
            if not trip_id:
                travel_profile = await mongo_service.find_one("lead_travel_profile", {"lead_id": email}) or {}
                trip_id = travel_profile.get("trip_id") or travel_profile.get("active_trip", {}).get("trip_id")

                cache_key = (
                    f"lead_details:v1:{email}:{trip_id}"
                    if trip_id
                    else f"lead_details:v1:{email}"
                )
                # Double-check cache after resolved trip_id
                cached_response = cache_manager.get(cache_key)

                if cached_response:
                    logger.info(f"[LeadDetails Cache] CACHE HIT AFTER TRIP RESOLVE for {email}")
                    return cached_response
            # Prepare queries
            async def wrap_val(val): return val
            
            tasks = [
                mongo_service.find_one("lead_profile", {"lead_email": email}),
                mongo_service.find_one("lead_travel_profile", {"lead_id": email}) if travel_profile is None else wrap_val(travel_profile),
                mongo_service.find_one("lead_recommended_plans", {"lead_id": email, "trip_id": trip_id}) if trip_id else wrap_val({}),
                mongo_service.find_one("lead_trip_intent", {"lead_id": email, "trip_id": trip_id}) if trip_id else wrap_val({}),
                mongo_service.find_one("lead_behavioural_info", {"lead_id": email}),
                mongo_service.find("lead_interactions", {"lead_id": email}, limit=10, sort=[("user_message_timestamp", -1)])
            ]
            
            results = await asyncio.gather(*tasks)
            
            profile = results[0] or {}
            travel_profile = results[1] or {}
            rec_plans = results[2] or {}
            trip_intent = results[3] or {}
            behavior_info = results[4] or {}
            interactions = results[5] or []
            
            # Sub-objects
            personal_info = profile.get("personal_information", {})
            lead_meta = profile.get("lead_meta", {})
            engagement = profile.get("engagement_analysis", {})
            active_trip = travel_profile.get("active_trip", {})
            trip_history = travel_profile.get("trip_history", [])
            behavior_trip = behavior_info.get("behavior_info_for_trip", {})
            travel_prefs = behavior_trip.get("travel_preferences", {})
            
            # Derive dynamic fields
            # Derive dynamic fields
            preferences = profile.get("behavioral_profile", {}).get("preferences", {})
            travel_style_list = preferences.get("travel_style", [])
            persona_type = travel_style_list[0].get("value", "") if travel_style_list else ""
            
            intent_val = str(active_trip.get("intent_score") or lead_meta.get("intent_score", "")).lower()

            # --- 1. Identity ---
            fn = personal_info.get("first_name", "")
            ln = personal_info.get("last_name", "")
            name = f"{fn} {ln}".strip() or email
            
            tags = []
            history_count = len(trip_history) if isinstance(trip_history, list) else 0
            if history_count >= 5:
                tags.append(f"VIP – {history_count} trips")
            elif history_count > 0:
                tags.append(f"{history_count} Past trips")
            
            identity = {
                "name": name,
                "email": email,
                "location": personal_info.get("location", ""),
                "local_time": "", # Empty as requested if no parameter
                "tags": tags
            }
            
            # --- 2. Route Header ---
            dest_obj = active_trip.get("destination", {})
            if isinstance(dest_obj, dict):
                dest_full = dest_obj.get("city") or dest_obj.get("value") or ""
            else:
                dest_full = str(dest_obj) if dest_obj else ""
                
            origin_full = active_trip.get("start_location", "")
            
            route_header = {
                "origin": origin_full[:3].upper() if origin_full else "",
                "origin_full": origin_full,
                "destination": dest_full[:3].upper() if dest_full else "",
                "destination_full": dest_full
            }
            
            # --- 3. AI Mission Brief ---
            prob_level = ""
            if intent_val == "high": prob_level = "high"
            elif intent_val == "medium": prob_level = "medium"
            
            ai_mission_brief = {
                "summary": engagement.get("reason", ""),
                "goal": engagement.get("recommended_action", ""),
                "probability_level": prob_level
            }
            
            # --- 4. Deal Intelligence ---
            budget = active_trip.get("budget", "")
            travel_dates = ""
            if active_trip.get("start_date") and active_trip.get("end_date"):
                s = active_trip["start_date"]
                e = active_trip["end_date"]
                if isinstance(s, dict) and isinstance(e, dict):
                    travel_dates = f"{s.get('day')}/{s.get('month')} – {e.get('day')}/{e.get('month')}"
            
            deal_intelligence = {
                "est_budget": f"₹{budget}" if budget else "",
                "travel_dates": travel_dates,
                "travellers": f"{active_trip.get('group_size', '')} Adults" if active_trip.get('group_size') else "",
                "emails_opened": f"{lead_meta.get('email_open_rate', 0) * 5:.0f} / 5" if 'email_open_rate' in lead_meta else "",
                "last_activity": format_relative_time(lead_meta.get("last_active") or travel_profile.get("last_updated")),
                "intent_score": intent_val.upper() if intent_val else ""
            }
            
            # --- 5. Behavior Tracking ---
            behavior_tracking = {
                "travels_with": active_trip.get("reason_for_trip", ""),
                "hotel_preference": travel_prefs.get("accommodation", ""),
                "trip_pace": "", # Removed default 'Moderate'
                "dietary": travel_prefs.get("meals", ""),
                "must_do": " · ".join(active_trip.get("activities", [])) if isinstance(active_trip.get("activities"), list) else "",
                "flight_class": travel_prefs.get("flight_class", "")
            }
            
            # --- 6. Persona Profile ---
            persona_profile = {
                "primary": {
                    "title": persona_type,
                    "description": lead_meta.get("profile_summary", "")
                },
                "signals": [active_trip.get("theme", "")] if active_trip.get("theme") else []
            }
            
            # --- 7. Recent Activity ---
            recent_activity = [] # Keeping empty as requested (don't show chat for now)
                
            # --- 8. Client History ---
            last_trip_dest = ""
            if trip_history:
                last_trip = trip_history[-1]
                if isinstance(last_trip, dict):
                    dest = last_trip.get("destination", {})
                    if isinstance(dest, dict):
                        last_trip_dest = dest.get("city") or dest.get("value") or ""
                    else:
                        last_trip_dest = str(dest)
            
            client_history = {
                "total_trips": len(trip_history),
                "last_trip": last_trip_dest,
                "avg_spend": "",
                "preferred_dest": ""
            }
            
            # --- 9. Actions ---
            hitl_action = profile.get("hitl_action", "")
            actions = {
                "primary": { "label": hitl_action, "key": hitl_action.upper().replace(" ", "_") } if hitl_action else None
            }
            
            response = {
                "lead_id": lead_id,
                "identity": identity,
                "route_header": route_header,
                "ai_mission_brief": ai_mission_brief,
                "deal_intelligence": deal_intelligence,
                "behavior_tracking": behavior_tracking,
                "persona_profile": persona_profile,
                "recent_activity": recent_activity,
                "client_history": client_history,
                "actions": actions
            }

            cache_manager.set(
                cache_key,
                response,
                ttl=LEAD_FULL_DETAILS_TTL
            )

            logger.info(f"[LeadDetails Cache] CACHE STORED for {email}")

            return response
            
        except Exception as e:
            logger.error(f"Error fetching full details for {lead_id}: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")
        
    @staticmethod
    def invalidate_lead_details_cache(
        lead_id: str
    ):

        email = lead_id.strip().lower()

        logger.info(
            f"[LeadDetails Cache] Invalidating cache for {email}"
        )

        cache_manager.delete_pattern(
            f"lead_details:v1:{email}*"
        )

