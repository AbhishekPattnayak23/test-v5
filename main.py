import os
import pickle
import logging
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import RedirectResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from urllib.parse import unquote
from datetime import datetime
from fastapi import BackgroundTasks

from router import api_router

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

load_dotenv()

# ✅ CHANGE 1: ONLY ONE FastAPI INSTANCE
app = FastAPI()

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(api_router)

import asyncio
from routes.email_integration import get_mongo_service, get_gmail_reader
from api_services.email_integration import EmailIntegrationService
from automation_service.scheduler import daily_engagement_status_update

# Email sync scheduler control state
email_scheduler_state = {
    "paused": False,
    "last_run": None,
    "runs_completed": 0
}

async def schedule_email_sync():
    """
    Background task to sync email replies every 2 minutes.
    """
    logger.info("Email sync scheduler started. Interval: 2 minutes")
    # Initialize services once for the background task
    mongo_service = get_mongo_service()
    gmail_reader = get_gmail_reader()
    
    while True:
        if email_scheduler_state["paused"]:
            logger.info("Email sync scheduler is PAUSED. Skipping this cycle.")
        else:
            try:
                logger.info("Starting scheduled email sync...")
                new_msgs = await EmailIntegrationService.perform_email_sync(mongo_service, gmail_reader)
                email_scheduler_state["last_run"] = datetime.utcnow().isoformat()
                email_scheduler_state["runs_completed"] += 1
                if new_msgs > 0:
                    logger.info(f"Scheduled sync complete. Processed {new_msgs} new replies.")
                else:
                    logger.info("Scheduled sync complete. No new replies found.")
            except Exception as e:
                logger.error(f"Scheduled email sync failed: {e}")
        
        # Wait for 2 minutes (120 seconds)
        await asyncio.sleep(120)

# def refresh_gmail_token():
#     """
#     Proactively refreshes the Gmail token using the refresh token and updates token.pickle.
#     """
#     SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
#     creds = None
    
#     # Load existing credentials if they exist
#     if os.path.exists("token.pickle"):
#         with open("token.pickle", "rb") as token:
#             creds = pickle.load(token)
    
#     # Always attempt to refresh if we have a refresh token
#     if creds and creds.refresh_token:
#         try:
#             logger.info("Refreshing Gmail access token...")
#             creds.refresh(Request())
#             # Save the updated credentials immediately
#             with open("token.pickle", "wb") as token:
#                 pickle.dump(creds, token)
#             logger.info("token.pickle updated with new token.")
#             return
#         except Exception as e:
#             logger.error(f"Proactive refresh failed: {e}. Checking if manual flow is needed.")

#     # Fallback to manual flow if no creds, no refresh token, or refresh failed
#     if not creds or not creds.valid:
#         logger.info("Starting manual OAuth flow to generate new token.pickle.")
#         try:
#             flow = InstalledAppFlow.from_client_secrets_file(
#                 "gmail_auth_credentials.json",
#                 SCOPES
#             )
#             # Port 8080 is used for the redirect
#             creds = flow.run_local_server(port=8080, open_browser=True)
#             with open("token.pickle", "wb") as token:
#                 pickle.dump(creds, token)
#             logger.info("New token.pickle created successfully.")
#         except Exception as e:
#             logger.error(f"Manual OAuth flow failed: {e}")

# async def schedule_token_refresh():
#     """
#     Background task to refresh and update Gmail token every hour.
#     """
#     logger.info("Token refresh scheduler started (Interval: 1 hour).")
#     while True:
#         # Every 1 hour (3600s)
#         await asyncio.sleep(20) 
#         try:
#             logger.info("Scheduled token update triggered...")
#             # We call the refresh logic which updates the file directly
#             await asyncio.to_thread(refresh_gmail_token)
#         except Exception as e:
#             logger.error(f"Error in schedule_token_refresh loop: {e}")

@app.on_event("startup")
async def startup_event():
    # Run the schedulers in the background
    asyncio.create_task(schedule_email_sync())
    asyncio.create_task(schedule_daily_update())
    # asyncio.create_task(schedule_engagement_checks())
    # asyncio.create_task(schedule_token_refresh())

async def schedule_daily_update():
    """
    Background task to run daily engagement update every 24 hours.
    """
    logger.info("Daily Engagement Update Scheduler started. Interval: 24 hours")
    while True:
        try:
            await daily_engagement_status_update()
        except Exception as e:
            logger.error(f"Error in daily update loop: {e}")
        
        # Wait for 24 hours
        await asyncio.sleep(86400)

# from automation_service.scheduler import check_and_process_pending_actions

# # Dropout scheduler control state
# dropout_scheduler_state = {
#     "paused": True,
#     "last_run": None,
#     "runs_completed": 0
# }

# async def schedule_engagement_checks():
#     """
#     Background task to check for pending engagement actions (silence after price quote/re-engage).
#     Runs periodically (e.g., every 10 minutes) to trigger follow-ups.
#     """
#     logger.info("Engagement Scheduler started. Interval: 10 minutes")
    
#     while True:
#         if dropout_scheduler_state["paused"]:
#             logger.info("Dropout Scheduler is PAUSED. Skipping this cycle.")
#         else:
#             try:
#                 logger.info("Starting scheduled engagement check...")
#                 # We pass '1' day as the standard threshold as per business logic
#                 await check_and_process_pending_actions(days_threshold=1)
#                 dropout_scheduler_state["last_run"] = datetime.utcnow().isoformat()
#                 dropout_scheduler_state["runs_completed"] += 1
#                 logger.info("Scheduled engagement check complete.")
#             except Exception as e:
#                 logger.error(f"Scheduled engagement check failed: {e}")
        
#         # Wait for 10 minutes
#         await asyncio.sleep(300)

# # ============================
# # DROPOUT SCHEDULER CONTROL APIS
# # ============================
# @app.post("/scheduler/dropout/pause")
# async def pause_dropout_scheduler():
#     """Pause the dropout recovery scheduler."""
#     dropout_scheduler_state["paused"] = True
#     logger.info("Dropout Scheduler PAUSED by API call")
#     return {"status": "paused", "message": "Dropout scheduler has been paused."}

# @app.post("/scheduler/dropout/resume")
# async def resume_dropout_scheduler():
#     """Resume the dropout recovery scheduler."""
#     dropout_scheduler_state["paused"] = False
#     logger.info("Dropout Scheduler RESUMED by API call")
#     return {"status": "resumed", "message": "Dropout scheduler has been resumed."}


# @app.get("/scheduler/dropout/status")
# async def get_dropout_scheduler_status():
#     """Get current dropout scheduler status."""
#     return {
#         "paused": dropout_scheduler_state["paused"],
#         "last_run": dropout_scheduler_state["last_run"],
#         "runs_completed": dropout_scheduler_state["runs_completed"],
#         "status": "paused" if dropout_scheduler_state["paused"] else "running"
#     }

# # ============================
# # EMAIL SCHEDULER CONTROL APIS
# # ============================
# @app.post("/scheduler/email/pause")
# async def pause_email_scheduler():
#     """Pause the email sync scheduler."""
#     email_scheduler_state["paused"] = True
#     logger.info("Email Scheduler PAUSED by API call")
#     return {"status": "paused", "message": "Email sync scheduler has been paused."}

# @app.post("/scheduler/email/resume")
# async def resume_email_scheduler():
#     """Resume the email sync scheduler."""
#     email_scheduler_state["paused"] = False
#     logger.info("Email Scheduler RESUMED by API call")
#     return {"status": "resumed", "message": "Email sync scheduler has been resumed."}

# @app.get("/scheduler/email/status")
# async def get_email_scheduler_status():
#     """Get current email sync scheduler status."""
#     return {
#         "paused": email_scheduler_state["paused"],
#         "last_run": email_scheduler_state["last_run"],
#         "runs_completed": email_scheduler_state["runs_completed"],
#         "status": "paused" if email_scheduler_state["paused"] else "running"
#     }

# # ============================
# # COMBINED SCHEDULER STATUS
# # ============================
# @app.get("/scheduler/status")
# async def get_all_scheduler_status():
#     """Get status of all schedulers."""
#     return {
#         "dropout_scheduler": {
#             "paused": dropout_scheduler_state["paused"],
#             "last_run": dropout_scheduler_state["last_run"],
#             "runs_completed": dropout_scheduler_state["runs_completed"],
#             "status": "paused" if dropout_scheduler_state["paused"] else "running"
#         },
#         "email_scheduler": {
#             "paused": email_scheduler_state["paused"],
#             "last_run": email_scheduler_state["last_run"],
#             "runs_completed": email_scheduler_state["runs_completed"],
#             "status": "paused" if email_scheduler_state["paused"] else "running"
#         }
#     }


# import httpx,os
# domain_url=os.getenv("TRACKING_URL")
# async def notify_click_service(payload: dict):
#     event_url=domain_url+"/register_event_linear"
#     async with httpx.AsyncClient(timeout=5) as client:
#         await client.post(
#             event_url,
#             json=payload
#         )

# ============================
# CLICK TRACKING (REDIRECT)
# ============================
@app.get("/click")
async def track_click(request: Request, id: str,cid: str,link: str):
    # ✅ CHANGE 2: URL is assumed to be URL-encoded
    real_link = unquote(link)

    # ✅ CHANGE 3: basic validation (prevents broken redirects)
    if not real_link.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid redirect URL")

    # Logging
    print("CLICK EVENT")
    print("User:", id)
    print("Content ID:", cid)
    print("Link:", real_link)
    print("Time:", datetime.utcnow().isoformat())
    print("IP:", request.client.host)
    print("-" * 40)
    # ✅ CHANGE 4: 302 + no-store (most reliable)
    return RedirectResponse(
        url=real_link,
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )
# @app.get("/click")
# async def track_click(
#     request: Request,
#     id: str,
#     cid: str,
#     link: str,
#     background_tasks: BackgroundTasks
# ):
#     real_link = unquote(link)

#     if not real_link.startswith(("http://", "https://")):
#         logger.error(f"Invalid redirect URL provided: {real_link}")
#         raise HTTPException(status_code=400, detail="Invalid redirect URL")

#     event_payload = {
#         "data": {
#             "action": "click",
#             "lead_email": id,  # assuming `id` is lead email
#             "content": {
#                 "content_id": cid
#             },
#             "link": real_link,
#             "timestamp": datetime.utcnow().isoformat(),
#             "ip_address": request.client.host
#         }
#     }

#     # fire-and-forget after redirect
#     background_tasks.add_task(
#         notify_click_service,
#         event_payload
#     )

#     return RedirectResponse(
#         url=real_link,
#         status_code=302,
#         headers={"Cache-Control": "no-store"},
#     )


# ============================
# OPEN TRACKING (PIXEL)
# ============================
@app.get("/open")
async def track_open(id: str):
    logger.info("OPEN EVENT")
    logger.debug(f"User ID: {id}")
    logger.debug(f"Time: {datetime.utcnow().isoformat()}")

    # 1x1 transparent GIF
    pixel = (
        b"\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff"
        b"\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00"
        b"\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b"
    )

    return Response(content=pixel, media_type="image/gif")

@app.get("/")
async def root():
    return {"status": "online", "message": "Lead Nurturing API is running"}

 