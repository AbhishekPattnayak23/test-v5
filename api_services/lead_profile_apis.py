import logging
import math
import os
import io
import pandas as pd
from datetime import datetime, timezone
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
import asyncio
from data_connectors.mongo_service import MongoDBService, AsyncMongoDBService
from ai_core.optimized_lead_nurturing_tools.engagement_agent.engagement_analyser_tool import EngagementAnalyserTool
from utils.lead_state import LeadStateManager

logger = logging.getLogger(__name__)
state_manager = LeadStateManager()

def format_relative_time(last_updated_str):
    if not last_updated_str:
        return "-"
    try:
        if last_updated_str.endswith('Z'):
            last_updated_str = last_updated_str.replace('Z', '+00:00')
            
        last_updated = datetime.fromisoformat(last_updated_str)
        now = datetime.now(timezone.utc)
        
        diff = now - last_updated
        seconds = diff.total_seconds()
        
        if seconds < 60:
            return "Just now"
        elif seconds < 3600:
            minutes = int(seconds // 60)
            return f"{minutes} {'minute' if minutes == 1 else 'minutes'} ago"
        elif seconds < 86400:
            hours = int(seconds // 3600)
            return f"{hours} {'hour' if hours == 1 else 'hours'} ago"
        else:
            days = int(seconds // 86400)
            return f"{days} {'day' if days == 1 else 'days'} ago"
    except Exception as e:
        logger.error(f"Error formatting relative time: {e}")
        return "-"

class LeadProfileService:
    @staticmethod
    async def get_summary(mongo_service: MongoDBService):
        try:
            # 1. Check Global Cache
            cache_key = "api_cache:lead_summary"
            cached_data = state_manager.get(cache_key)
            if cached_data:
                return cached_data

            collection = mongo_service.db["lead_travel_profile"]
            total_leads = collection.count_documents({})
            
            high_intent = collection.count_documents({
                "active_trip.intent_score": "high"
            })
            
            medium_intent = collection.count_documents({
                "active_trip.intent_score": "medium"
            })
            negotiation = collection.count_documents({
                "active_trip.stage": "negotiation"
            })
            
            result = {
                "total_leads": total_leads,
                "high_intent": high_intent,
                "medium_intent": medium_intent,
                "at_risk": "-",
                "negotiation": negotiation
            }
            state_manager.set(cache_key, result, ttl=300)
            return result
        except Exception as e:
            logger.error(f"Error fetching lead summary: {e}")
            return {
                "total_leads": 0,
                "high_intent": 0,
                "medium_intent": 0,
                "at_risk": "-",
                "negotiation": "-"
            }

    @staticmethod
    async def get_lead_details(page: int, limit: int, mongo_service: MongoDBService):
        try:
            collection = mongo_service.db["lead_profile"]
            total_leads = collection.count_documents({})
            skip = (page - 1) * limit
            
            cursor = collection.find({}).skip(skip).limit(limit)
            leads_raw = list(cursor)
            
            leads_details = []
            travel_col = mongo_service.db["lead_travel_profile"]
            for lead in leads_raw:
                lead_email = lead.get("lead_email", "-")
                personal_info = lead.get("personal_information", {})
                
                travel_profile = travel_col.find_one({"lead_id": lead_email.strip().lower()}) or {}
                active_trip = travel_profile.get("active_trip", {})
                
                first_name = personal_info.get("first_name", "")
                last_name = personal_info.get("last_name", "")
                lead_name = f"{first_name} {last_name}".strip() or "Unknown"
                
                last_updated_str = active_trip.get("last_updated")
                last_activity = format_relative_time(last_updated_str)
                
                leads_details.append({
                    "lead_name": lead_name,
                    "lead_email": lead.get("lead_email", "-"), 
                    "intent_score": active_trip.get("intent_score", "-"),
                    "journey_state": active_trip.get("stage", "-"),
                    "risk_level": "-",
                    "last_activity": last_activity,
                    "actions": ["email"]
                })
                
            return {
                "leads": leads_details,
                "pagination": {
                    "total": total_leads,
                    "page": page,
                    "limit": limit,
                    "total_pages": math.ceil(total_leads / limit) if total_leads > 0 else 0
                }
            }
        except Exception as e:
            logger.error(f"Error fetching lead details: {e}")
            return {
                "leads": [],
                "pagination": {
                    "total": 0,
                    "page": page,
                    "limit": limit,
                    "total_pages": 0
                }
            }

    @staticmethod
    async def get_lead_info(lead_email: str, mongo_service: MongoDBService):
        try:
            email = lead_email.strip().lower()
            # 1. Check Cache
            cache_key = f"api_cache:lead_info:{email}"
            cached_data = state_manager.get(cache_key)
            if cached_data:
                return cached_data

            lead = mongo_service.find_one(
                "lead_profile",
                {"lead_email": email},
                {"_id": 0}
            )

            if not lead:
                raise HTTPException(status_code=404, detail=f"Lead '{lead_email}' not found.")

            personal_info = lead.get("personal_information", {})
            lead_meta = lead.get("lead_meta", {})
            journey_stage = lead.get("journey_stage", {})
            travel_profile = lead.get("travel_profile", {})

            return {
                "lead_email": lead.get("lead_email", "-"),
                "personal_information": {
                    "first_name": personal_info.get("first_name", "-"),
                    "last_name": personal_info.get("last_name", "-"),
                    "phone": personal_info.get("phone", "-"),
                    "location": personal_info.get("location", "-"),
                    "company": personal_info.get("company", "-"),
                    "role": personal_info.get("role", "-"),
                    "last_updated": personal_info.get("last_updated", "-")
                },
                "lead_meta": {
                    "status": lead_meta.get("status", "-"),
                    "risk_level": lead_meta.get("risk_level", "-"),
                    "intent_score": lead_meta.get("intent_score", "-"),
                    "intent_score_max": lead_meta.get("intent_score_max", 100),
                    "intent_score_previous": lead_meta.get("intent_score_previous", "-"),
                    "intent_score_change": lead_meta.get("intent_score_change", "-"),
                    "intent_score_category": lead_meta.get("intent_score_category", "-"),
                    "total_interactions": lead_meta.get("total_interactions", 0),
                    "conversion_probability": lead_meta.get("conversion_probability", 0),
                    "avg_response_time_hours": lead_meta.get("avg_response_time_hours", "-"),
                    "email_open_rate": lead_meta.get("email_open_rate", 0),
                    "profile_summary": lead_meta.get("profile_summary", "-"),
                    "created_at": lead_meta.get("created_at", None),
                    "last_active": lead_meta.get("last_active", None)
                },
                "journey_stage": {
                    "current_stage": journey_stage.get("current_stage", "-"),
                    "stages": journey_stage.get("stages", [])
                },
                "travel_profile": {
                    "active_trip": travel_profile.get("active_trip", {}),
                    "trip_history": travel_profile.get("trip_history", [])
                }
            }
            
            # 2. Store in Cache
            state_manager.set(cache_key, result, ttl=1800)
            return result
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching lead info for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def export_leads(mongo_service: MongoDBService):
        try:
            collection = mongo_service.db["lead_profile"]
            leads_raw = list(collection.find({}))
            
            leads_data = []
            for lead in leads_raw:
                personal_info = lead.get("personal_information", {})
                travel_profile = lead.get("travel_profile", {})
                active_trip = travel_profile.get("active_trip", {})
                
                first_name = personal_info.get("first_name", "")
                last_name = personal_info.get("last_name", "")
                lead_name = f"{first_name} {last_name}".strip() or "Unknown"
                
                last_updated_str = active_trip.get("last_updated")
                last_activity = format_relative_time(last_updated_str)
                
                leads_data.append({
                    "Lead Name": lead_name,
                    "Email": lead.get("lead_email", "-"),
                    "Intent Score": active_trip.get("confidence", "-"),
                    "Journey State": active_trip.get("stage", "-"),
                    "Risk Level": "-",
                    "Last Activity": last_activity
                })
                
            df = pd.DataFrame(leads_data)
            
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                df.to_excel(writer, index=False, sheet_name='Leads')
                
            output.seek(0)
            
            headers = {
                'Content-Disposition': 'attachment; filename="leads_export.xlsx"'
            }
            
            return StreamingResponse(
                output, 
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers=headers
            )
        except Exception as e:
            logger.error(f"Error exporting leads: {e}")
            raise HTTPException(status_code=500, detail="Failed to export leads")

    @staticmethod
    async def get_overview(lead_email: str, mongo_service: MongoDBService):
        try:
            email = lead_email.strip().lower()
            # 1. Check Cache
            cache_key = f"api_cache:lead_overview:{email}"
            cached_data = state_manager.get(cache_key)
            if cached_data:
                return cached_data

            lead = mongo_service.find_one(
                "lead_profile",
                {"lead_email": email},
                {"_id": 0}
            )

            if not lead:
                raise HTTPException(status_code=404, detail=f"Lead '{email}' not found.")

            personal_information = lead.get("personal_information", {})
            behavioral_profile = lead.get("behavioral_profile", lead.get("behavirol_profile", {}))
            preferences = behavioral_profile.get("preferences", {})
            flattened_overview = {**personal_information, **preferences}

            travel_profile = mongo_service.find_one("lead_travel_profile", {"lead_id": email}, {"_id": 0}) or {}
            active_trip = travel_profile.get("active_trip", {})
            stage = active_trip.get("stage", "-")

            history_list = travel_profile.get("web_search_history", [])
            risks_feasibility = history_list[-5:][::-1] if isinstance(history_list, list) else []

            inter_cursor = mongo_service.db["lead_interactions"].find(
                {"lead_id": email, "user_message": {"$exists": True, "$ne": ""}},
                {"_id": 0, "user_message": 1, "channel": 1, "user_message_timestamp": 1}
            ).sort("user_message_timestamp", -1).limit(5)
            
            recent_interactions = []
            for doc in inter_cursor:
                 recent_interactions.append({
                     "interaction": doc.get("user_message"),
                     "channel": doc.get("channel", "chat"),
                     "timestamp": doc.get("user_message_timestamp", "-")
                 })

            result = {
                "lead_email": email,
                "overview": flattened_overview,
                "stage": stage,
                "risks_feasibility": risks_feasibility,
                "recent_interactions": recent_interactions
            }
            state_manager.set(cache_key, result, ttl=1800)
            return result
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching overview for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_intent_analysis(lead_email: str, mongo_service: MongoDBService):
        try:
            email = lead_email.strip().lower()
            lead = mongo_service.find_one(
                "lead_travel_profile",
                {"lead_id": email},
                {"_id": 0}
            )

            if not lead:
                raise HTTPException(status_code=404, detail=f"Travel profile for '{lead_email}' not found.")
            
            steps = lead.get("steps", [])
            sorted_steps = steps[::-1]
            return {
                "lead_email": email,
                "active_trip": lead.get("active_trip", {}),
                "trip_history": lead.get("trip_history", []),
                "steps": sorted_steps,
                "last_updated": lead.get("last_updated", "-")
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching intent analysis for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_recommendations(lead_email: str, mongo_service: MongoDBService):
        try:
            email = lead_email.strip().lower()
            lead = mongo_service.find_one(
                "lead_recommended_plans",
                {"lead_id": email},
                {"_id": 0}
            )

            if not lead:
                return {
                    "lead_email": email,
                    "recommended_plans": [],
                    "message": "no recommendations for this user"
                }

            plans = lead.get("plans", [])

            return {
                "lead_email": email,
                "recommended_plans": plans,
                "last_updated": lead.get("last_updated", "-")
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching recommendations for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_email_actions(lead_email: str, page: int, limit: int, mongo_service: MongoDBService):
        try:
            email = lead_email.strip().lower()
            collection = mongo_service.db["lead_interactions"]
            
            filters = {"lead_id": email, "channel": "email"}
            total_emails = collection.count_documents(filters)
            
            skip = (page - 1) * limit
            cursor = collection.find(filters).sort("system_message_timestamp", -1).skip(skip).limit(limit)
            interactions = list(cursor)
            
            agent_emails = [
                {
                    "role": "agent",
                    "content": i.get("system_message", ""),
                    "timestamp": i.get("system_message_timestamp", "-")
                }
                for i in interactions if i.get("system_message")
            ]

            return {
                "lead_email": lead_email,
                "emails": agent_emails,
                "pagination": {
                    "total": total_emails,
                    "page": page,
                    "limit": limit,
                    "total_pages": math.ceil(total_emails / limit) if total_emails > 0 else 0
                }
            }
        except Exception as e:
            logger.error(f"Error fetching email actions for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_lead_interactions(lead_email: str, mongo_service: MongoDBService):
        try:
            email = lead_email.strip().lower()
            # 1. Check Cache
            cache_key = f"api_cache:lead_interactions:{email}"
            cached_data = state_manager.get(cache_key)
            if cached_data:
                return cached_data

            collection = mongo_service.db["lead_interactions"]
            
            cursor = collection.find({"lead_id": email}).sort("system_message_timestamp", -1)
            all_docs = list(cursor)
            
            email_history = []
            chat_history = []
            total_agent_emails = 0
            total_user_email_replies = 0

            for doc in all_docs:
                channel = str(doc.get("channel", "chat")).lower()

                if channel == "email":
                    if doc.get("system_message"):
                        total_agent_emails += 1
                    if doc.get("user_message"):
                        total_user_email_replies += 1
                
                user_msg = doc.get("user_message")
                if not user_msg:
                    continue
                    
                formatted_entry = {
                    "interaction": user_msg,
                    "timestamp": doc.get("user_message_timestamp", "-"),
                    "session_id": doc.get("session_id")
                }
                
                if channel == "email":
                    email_history.append(formatted_entry)
                else:
                    chat_history.append(formatted_entry)

            reply_rate = 0.0
            if total_agent_emails > 0:
                reply_rate = (total_user_email_replies / total_agent_emails) * 100
                    
            result = {
                "lead_email": email,
                "summary": {
                    "total_email_interactions": len(email_history),
                    "total_chat_interactions": len(chat_history),
                    "total_interactions": len(email_history) + len(chat_history)
                },
                "metrics": {
                    "email_reply_rate_percentage": round(reply_rate, 2)
                }
            }
            state_manager.set(cache_key, result, ttl=1800)
            return result
        except Exception as e:
            logger.error(f"Error fetching lead interactions for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_engagement_analysis(lead_email: str):
        try:
            analyser = EngagementAnalyserTool()
            result = analyser.run(email=lead_email.strip().lower())
            return {
                "status": "success",
                "data": result
            }
        except Exception as e:
            logger.error(f"Error analyzing engagement for '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail=str(e))

    @staticmethod
    async def get_hot_leads(mongo_service: AsyncMongoDBService):
        try:
            # 1. Fetch primary leads
            leads_raw = await mongo_service.find(
                "lead_travel_profile",
                {"active_trip.intent_score": "high"},
                {"_id": 0, "lead_id": 1, "active_trip": 1}
            )
            
            if not leads_raw:
                return {"active_hot_leads": 0, "leads": []}
                
            lead_ids = [doc["lead_id"] for doc in leads_raw if "lead_id" in doc]
            
            # 2. Bulk fetch enrichment data
            profiles_task = mongo_service.find(
                "lead_profile",
                {"lead_email": {"$in": lead_ids}},
                {"_id": 0, "lead_email": 1, "personal_information.first_name": 1, "personal_information.location": 1}
            )
            recs_task = mongo_service.find(
                "lead_recommended_plans",
                {"lead_id": {"$in": lead_ids}},
                {"_id": 0, "lead_id": 1, "recommended_plans": 1, "plans": 1}
            )
            
            profiles, recs = await asyncio.gather(profiles_task, recs_task)
            
            # 3. Create mapping dictionaries
            profile_map = {p["lead_email"]: p for p in profiles}
            rec_map = {r["lead_id"]: r for r in recs}
            
            # 4. Merge results
            results = []
            for doc in leads_raw:
                email = doc["lead_id"]
                profile = profile_map.get(email, {})
                personal_info = profile.get("personal_information", {})
                rec_doc = rec_map.get(email, {})
                plans = rec_doc.get("recommended_plans", rec_doc.get("plans", []))
                
                results.append({
                    "email": email,
                    "name": personal_info.get("first_name") or email,
                    "location": personal_info.get("location", "-"),
                    "active_trip": doc.get("active_trip", {}),
                    "recommended_plans": plans
                })
                
            return {
                "active_hot_leads": len(results),
                "leads": results
            }
        except Exception as e:
            logger.error(f"Error fetching hot leads: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_high_prospects(mongo_service: AsyncMongoDBService):
        try:
            # 1. Fetch primary leads (high value plans)
            query = {
                "$or": [
                    {"recommended_plans.item_data.price": {"$gt": 200000}},
                    {"plans.item_data.price": {"$gt": 200000}}
                ]
            }
            recs_raw = await mongo_service.find(
                "lead_recommended_plans",
                query,
                {"_id": 0, "lead_id": 1, "recommended_plans": 1, "plans": 1}
            )
            
            if not recs_raw:
                return {"active_high_prospects": 0, "leads": []}
                
            lead_ids = [doc["lead_id"] for doc in recs_raw if "lead_id" in doc]
            
            # 2. Bulk fetch enrichment data
            profiles_task = mongo_service.find(
                "lead_profile",
                {"lead_email": {"$in": lead_ids}},
                {"_id": 0, "lead_email": 1, "personal_information.first_name": 1, "personal_information.location": 1}
            )
            travel_task = mongo_service.find(
                "lead_travel_profile",
                {"lead_id": {"$in": lead_ids}},
                {"_id": 0, "lead_id": 1, "active_trip": 1}
            )
            
            profiles, travel_docs = await asyncio.gather(profiles_task, travel_task)
            
            # 3. Create mapping dictionaries
            profile_map = {p["lead_email"]: p for p in profiles}
            travel_map = {t["lead_id"]: t for t in travel_docs}
            
            # 4. Merge results
            results = []
            for doc in recs_raw:
                email = doc["lead_id"]
                plans_raw = doc.get("recommended_plans", doc.get("plans", []))
                
                # Filter high value plans and find highest
                high_value_plans = [
                    p for p in plans_raw 
                    if (p.get("item_data") or {}).get("price", 0) > 200000
                ]
                
                if not high_value_plans:
                    continue
                    
                highest_plan = max(high_value_plans, key=lambda x: (x.get("item_data") or {}).get("price", 0))
                
                profile = profile_map.get(email, {})
                personal_info = profile.get("personal_information", {})
                travel = travel_map.get(email, {})
                
                results.append({
                    "email": email,
                    "name": personal_info.get("first_name") or email,
                    "location": personal_info.get("location", "-"),
                    "active_trip": travel.get("active_trip") or {},
                    "highest_value_plan": highest_plan
                })
                
            return {
                "active_high_prospects": len(results),
                "leads": results
            }

        except Exception as e:
            logger.error(f"Error fetching high prospects: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_dropouts(mongo_service: AsyncMongoDBService):
        try:
            # 1. Fetch primary leads (dropped status)
            leads_raw = await mongo_service.find(
                "lead_profile",
                {"engagement_analysis.engagement_status": "DROPPED"},
                {"_id": 0, "lead_email": 1, "personal_information": 1, "engagement_analysis": 1}
            )
            
            if not leads_raw:
                return {"active_dropouts": 0, "leads": []}
                
            lead_emails = [doc["lead_email"] for doc in leads_raw if "lead_email" in doc]
            
            # 2. Bulk fetch enrichment data
            travel_docs = await mongo_service.find(
                "lead_travel_profile",
                {"lead_id": {"$in": lead_emails}},
                {"_id": 0, "lead_id": 1, "active_trip": 1}
            )
            
            # 3. Create mapping dictionaries
            travel_map = {t["lead_id"]: t for t in travel_docs}
            
            # 4. Merge results
            leads_results = []
            for doc in leads_raw:
                email = doc["lead_email"]
                personal_info = doc.get("personal_information", {})
                engagement = doc.get("engagement_analysis", {})
                travel = travel_map.get(email, {})
                active_trip = travel.get("active_trip", {})
                
                fn = personal_info.get("first_name", "")
                ln = personal_info.get("last_name", "")
                name = f"{fn} {ln}".strip() or email
                
                leads_results.append({
                    "email": email,
                    "name": name,
                    "location": personal_info.get("location", "-"),
                    "dropped_trip": {
                        "destination": active_trip.get("destination", "-"),
                        "plan_name": active_trip.get("plan_name", "-"),
                        "stage_when_dropped": active_trip.get("stage", "-"),
                        "intent_score": active_trip.get("intent_score", "-"),
                        "confidence": active_trip.get("confidence", "-"),
                        "drop_reason": engagement.get("dropout_reason", "-"),
                        "drop_category": engagement.get("dropout_category", "-"),
                        "recovery": engagement.get("recovery", "-")
                    }
                })
                
            return {
                "total_dropouts": len(leads_results),
                "leads": leads_results
            }
        except Exception as e:
            logger.error(f"Error fetching dropouts: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def get_ongoing_leads(mongo_service: AsyncMongoDBService):
        try:
            # 1. Fetch ALL travel profiles (source of truth for current trips)
            travel_docs = await mongo_service.find(
                "lead_travel_profile",
                {},
                {"_id": 0, "lead_id": 1, "active_trip": 1, "last_updated": 1}
            )
            
            if not travel_docs:
                return {"active_ongoing_leads": 0, "leads": []}
                
            lead_ids = [doc["lead_id"] for doc in travel_docs if "lead_id" in doc]
            
            # 2. Bulk fetch enrichment data
            profiles_task = mongo_service.find(
                "lead_profile",
                {"lead_email": {"$in": lead_ids}},
                {"_id": 0, "lead_email": 1, "personal_information.first_name": 1, "personal_information.last_name": 1, "personal_information.location": 1, "engagement_analysis.engagement_status": 1}
            )
            recs_task = mongo_service.find(
                "lead_recommended_plans",
                {"lead_id": {"$in": lead_ids}},
                {"_id": 0, "lead_id": 1, "recommended_plans.item_data.price": 1, "plans.item_data.price": 1}
            )
            
            profiles, recs = await asyncio.gather(profiles_task, recs_task)
            
            # 3. Create mapping dictionaries
            profile_map = {p["lead_email"]: p for p in profiles}
            rec_map = {r["lead_id"]: r for r in recs}
            
            # 4. Filter and Merge in Python
            results = []
            for travel in travel_docs:
                email = travel["lead_id"]
                active_trip = travel.get("active_trip", {})
                
                # Exclusion Logic:
                # 1. Hot Leads (high intent)
                if active_trip.get("intent_score") == "high":
                    continue
                
                profile = profile_map.get(email, {})
                engagement = profile.get("engagement_analysis", {})
                
                # 2. Dropouts
                if engagement.get("engagement_status") == "DROPPED":
                    continue
                
                rec_doc = rec_map.get(email, {})
                plans = rec_doc.get("recommended_plans", []) or rec_doc.get("plans", [])
                
                # 3. High Prospects (price > 200k)
                is_high_prospect = any(
                    (p.get("item_data") or {}).get("price", 0) > 200000 
                    for p in plans
                )
                if is_high_prospect:
                    continue
                    
                # If we passed all exclusions, it's an Ongoing lead
                personal_info = profile.get("personal_information", {})
                fn = personal_info.get("first_name", "")
                ln = personal_info.get("last_name", "")
                name = f"{fn} {ln}".strip() or email
                
                results.append({
                    "email": email,
                    "name": name,
                    "location": personal_info.get("location", "-"),
                    "active_trip": active_trip,
                    "last_updated": travel.get("last_updated")
                })
                
            return {
                "active_ongoing_leads": len(results),
                "leads": results
            }
        except Exception as e:
            logger.error(f"Error fetching ongoing leads: {e}")
            raise HTTPException(status_code=500, detail="Internal server error.")

    @staticmethod
    async def delete_lead(lead_email: str, mongo_service: AsyncMongoDBService):
        try:
            email = lead_email.strip().lower()
            
            # Run deletes in parallel
            tasks = [
                mongo_service.delete_many("lead_profile", {"lead_email": email}),
                mongo_service.delete_many("lead_travel_profile", {"lead_id": email}),
                mongo_service.delete_many("lead_recommended_plans", {"lead_id": email}),
                mongo_service.delete_many("lead_interactions", {"lead_id": email})
            ]
            
            results = await asyncio.gather(*tasks)
            
            return {
                "status": "success",
                "message": f"Successfully deleted data for '{email}'.",
                "deleted_counts": {
                    "lead_profile": results[0].deleted_count,
                    "lead_travel_profile": results[1].deleted_count,
                    "lead_recommended_plans": results[2].deleted_count,
                    "lead_interactions": results[3].deleted_count
                }
            }
        except Exception as e:
            logger.error(f"Error deleting lead '{lead_email}': {e}")
            raise HTTPException(status_code=500, detail="Internal server error while deleting lead.")