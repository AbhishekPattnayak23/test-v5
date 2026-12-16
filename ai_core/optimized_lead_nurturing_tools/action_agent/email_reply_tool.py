import os
import json
import logging
import uuid
import smtplib
import re
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.tools import StructuredTool
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formatdate
from urllib.parse import quote

from data_connectors.mongo_service import MongoDBService
from utils.lead_state import LeadStateManager
from utils.gmail_reader import GmailMailboxReader
from utils.timer import timeit
from utils.agent_logs import log_activity, get_mongo_service

logger = logging.getLogger(__name__)

class EmailReplyInput(BaseModel):
    email: str = Field(..., description="The lead's email address.")
    reply_text: str = Field(..., description="The core message or reply text to send to the lead.")
    subject: Optional[str] = Field(None, description="Optional subject line. If not provided, it will be inferred or a default will be used.")

class EmailReplyResponse(BaseModel):
    tool_worked: bool
    message: str
    sent_content: Dict[str, str]
    timestamp: datetime

class EmailReplyTool:

    def __init__(self, agent_object=None, ep_knowledge=None):
        self.name = "EmailReplyTool"
        self.agent_object = agent_object
        self.llm_client = agent_object.llm_client if agent_object else None
        
        self.ek = ep_knowledge or {}
        self.ek_root = self.ek.get("enterprise_knowledge", self.ek)
        self.ek_integration = self.ek_root.get("enterprise_integration_knowledge", [])
        self.ek_inference = self.ek_root.get("enterprise_inference_knowledge", [])

        self.db_config = next(
            (item.get("configuration", {}) for item in self.ek_integration if item.get("type") == "database"),
            None
        )
        
        self.regards_from = "Kuoni Travel Concierge"
        self.chatbot_link = "https://kuoni.co.uk/chatbot"
        self.heading = "KUONI"
        for item in self.ek_inference:
            if item.get("inference_values"):
                vals = item["inference_values"]
                if "regards_from" in vals:
                    self.regards_from = vals["regards_from"]
                if "chatbot_link" in vals:
                    self.chatbot_link = vals["chatbot_link"]
                if "heading" in vals:
                    self.heading = vals["heading"]
        
        # SMTP Config
        self.sender_email = os.getenv("SENDER_EMAIL", "demokuoni@gmail.com")
        self.sender_password = os.getenv("GMAIL_APP_PASSWORD")
        self.tracking_url = os.getenv("TRACKING_URL", "").rstrip("/")
        self.email_url = os.getenv("EMAIL_URL", "https://tripnour.bourntec.com").rstrip("/")
        # Path for Gmail token (threading)
        self.token_path = os.path.abspath("token.pickle")
        
        self.mongo_service = None
        if self.db_config:
            self.mongo_service = MongoDBService(
                self.db_config.get("uri"),
                self.db_config.get("db_name", "lead_nurturing")
            )
        
        if not self.mongo_service:
            self.mongo_service = get_mongo_service()
        
        # Resolved collection names (Strictly from integrated knowledge)
        coll_cfg = {}
        collections = self.db_config.get("collections", []) if self.db_config else []
        if isinstance(collections, list) and collections:
            coll_cfg = collections[0] if isinstance(collections[0], dict) else {}
            
        self.lead_profile_col = str(coll_cfg.get("lead_profile", "lead_profile"))
        self.lead_recommended_plans_col = str(coll_cfg.get("lead_recommended_plans", "lead_recommended_plans"))

        self.tool = StructuredTool.from_function(
            func=self.run,
            name=self.name,
            description="Generates a luxury-themed email reply and sends it to the lead via Gmail.",
            args_schema=EmailReplyInput
        )

    def _get_luxury_template(self, intro_text: str, plans_html: str, regards_from: str, chatbot_link: str, heading: str) -> str:
        return f"""
<div style="font-family: 'Georgia', serif; background-color:#FAFAFA; padding:40px 20px; color:#1A1A1A;">
  <div style="max-width:640px; margin:0 auto; background-color:#FFFFFF; border: 1px solid #EAEAEA; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.05);">
    
    <!-- HEADER -->
    <div style="background-color:#0A0A0A; padding: 30px; text-align: center;">
        <h1 style="color:#FFFFFF; margin:0; font-family:'Helvetica Neue', Helvetica, Arial, sans-serif; font-weight:300; letter-spacing: 4px; text-transform: uppercase;">{heading}</h1>
    </div>

    <div style="padding: 40px 30px;">
      <!-- INTRODUCTION -->
      <div style="font-size:16px; line-height:1.8; margin-bottom:30px; color:#333333; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;">
        {intro_text}
      </div>

    
      <!-- CALL TO REPLY -->
      <div style="background-color:#F9F9F9; padding:25px; border-radius:6px; margin:40px 0 30px 0; border-left: 4px solid #D4AF37;">
        <p style="font-size:15px; line-height:1.6; margin:0; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; color:#444;">
          <strong>We would love to hear your thoughts.</strong> If you have any specific preferences or changes in mind, simply reply directly to this email and we will personally adjust your itinerary.
        </p>
      </div>

      <!-- PRIMARY CTA -->
      <div style="text-align:center; margin:40px 0 20px 0;">
        <a href="https://www.kuoni.co.uk/home/book-an-appointment/"
           style="background-color:#0A0A0A; color:#FFFFFF; padding:16px 36px; text-decoration:none; font-size:14px; font-weight:600; font-family:'Helvetica Neue', Helvetica, Arial, sans-serif; letter-spacing: 1px; display:inline-block; border-radius: 4px; text-transform: uppercase;">
           Book an Appointment
        </a>
      </div>
      
      <!-- CHATBOT CTA -->
      <div style="text-align:center;">
        <a href="{chatbot_link}"
           style="color:#666666; text-decoration:none; font-size:14px; font-family:'Helvetica Neue', Helvetica, Arial, sans-serif; border-bottom: 1px dashed #999;">
           Or chat with our Virtual Assistant now
        </a>
      </div>

    </div>
    
    <!-- FOOTER -->
    <div style="background-color:#F9F9F9; padding: 30px; text-align: center; border-top: 1px solid #EEEEEE;">
      <p style="font-size:14px; color:#888888; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; margin: 0;">
        Warm regards,


        <span style="color:#0A0A0A; font-size: 16px; font-weight:bold;">{regards_from}</span>
      </p>
    </div>

  </div>
</div>
"""

    def _get_plan_block(self, plan: dict) -> str:
        title = plan.get("destination", "Bespoke Journey")
        description = plan.get("description") or f"Experience a personalized holiday to {title}."
        link = plan.get("itinerary_link") or "https://www.kuoni.co.uk/"
        
        return f"""
<div style="margin:40px 0; padding-bottom: 30px; border-bottom: 1px solid #EEEEEE;">
  <h3 style="font-size:24px; margin:0 0 16px 0; color:#1A1A1A; text-align:center; font-weight: 400; font-family: 'Georgia', serif;">
    {title}
  </h3>
  <div style="font-size:15px; color:#555555; line-height:1.7; margin:0 0 24px 0; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;">
    {description}
  </div>

  <p style="text-align:center; margin: 0;">
    <a href="{link}"
       style="font-size:13px; color:#0A0A0A; font-weight:bold; letter-spacing: 1px; text-decoration:none; text-transform: uppercase; border-bottom: 1px solid #0A0A0A; padding-bottom: 2px; font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif;">
       View Full Itinerary
    </a>
  </p>
</div>
"""

    def _inject_tracking(self, html: str, email: str, content_id: str) -> str:
        if not self.tracking_url:
            return html
            
        # 1. Rewrite hrefs
        def replacer(match):
            original_url = match.group(1)
            tracked = f"{self.tracking_url}/click?id={email}&cid={quote(content_id)}&link={quote(original_url, safe='')}"
            return f'href="{tracked}"'
        
        html = re.sub(r'href="([^"]+)"', replacer, html)
        
        # 2. Inject pixel
        pixel = f'<img src="{self.tracking_url}/open?id={email}" width="1" height="1" style="display:none;" />'
        return html + "\n" + pixel

    @timeit(step_name="Email Reply Tool", timing_type="Run")
    def run(self, email: str, reply_text: str, subject: Optional[str] = None) -> EmailReplyResponse:
        """
        Main execution logic for EmailReplyTool.
        """
        try:
            logger.info(f"[{self.name}] Creating email reply for {email}")
            
            # Fetch plans from lead_recommended_plans collection (new schema)
            plans = []
            if self.mongo_service:
                rec_doc = self.mongo_service.find_one(self.lead_recommended_plans_col, {"lead_id": email}) or {}
                plans = rec_doc.get("plans", [])

            # 2. Construct HTML
            plans_html = ""
            for p in plans[:2]: # Top 2 plans
                plans_html += self._get_plan_block(p)
            
            content_id = str(uuid.uuid4())
            
            chat_link = f"{self.email_url}/lead/{email}/communication"
                
            full_html = self._get_luxury_template(
                reply_text.replace('\n', ''), 
                plans_html, 
                self.regards_from, 
                chat_link,
                self.heading
            )
            
            # 3. Tracking
            full_html = self._inject_tracking(full_html, email, content_id)
            
            # 4. Resolve Subject and Threading
            final_subject = subject or "A Personalized Update from Kuoni Travel"
            thread_id = None
            references = ""
            
            if os.path.exists(self.token_path):
                try:
                    reader = GmailMailboxReader(self.token_path, self.sender_email)
                    context = reader.get_latest_thread_context(email)
                    if context and context.get("Message-ID"):
                         thread_id = context["Message-ID"].strip()
                         references = context.get("References", "")
                         if not references:
                              references = thread_id
                         else:
                              references = f"{references} {thread_id}"
                              
                         t_subject = context.get("Subject", "")
                         if t_subject:
                            if not t_subject.lower().startswith("re:"):
                                final_subject = f"Re: {t_subject}"
                            else:
                                final_subject = t_subject
                except Exception as ex:
                    logger.warning(f"Threading resolution failed: {ex}")

            # 5. Send via SMTP
            if self.sender_password:
                msg = MIMEMultipart("alternative")
                msg["From"] = f"Kuoni Travel <{self.sender_email}>"
                msg["To"] = email
                msg["Subject"] = final_subject
                msg["Reply-To"] = self.sender_email
                msg["Date"] = formatdate(localtime=True)
                
                if thread_id:
                     msg["In-Reply-To"] = thread_id
                     msg["References"] = references
                
                # Unsubscribe headers
                msg["List-Unsubscribe"] = "<mailto:unsubscribe@kuoni.com>"
                msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
                
                msg.attach(MIMEText("Please view this email in an HTML client.", "plain"))
                msg.attach(MIMEText(full_html, "html"))
                
                server = smtplib.SMTP("smtp.gmail.com", 587)
                server.starttls()
                server.login(self.sender_email, self.sender_password)
                server.send_message(msg)
                server.quit()
                
                logger.info(f"[{self.name}] Email sent successfully to {email}")
                status_msg = f"Email successfully sent to {email}"
                tool_worked = True
            else:
                logger.warning(f"[{self.name}] SMTP password missing. Simulated send.")
                status_msg = f"Simulation: Email would have been sent to {email} with subject '{final_subject}'"
                tool_worked = True # Mark as true for agent flow testing

            res = EmailReplyResponse(
                tool_worked=tool_worked,
                message=status_msg,
                sent_content={"subject": final_subject, "body_snippet": full_html[:100] + "..."},
                timestamp=datetime.now(timezone.utc)
            )

            # Log success
            log_activity(
                mongo_service=self.mongo_service,
                lead_id=email,
                agent_name=self.name,
                action_type="EMAIL_REPLY",
                status="SUCCESS",
                message=status_msg,
                details={"subject": final_subject, "body_preview": reply_text[:500]}
            )

            return res

        except Exception as e:
            logger.exception(f"[{self.name}] execution error")
            # Log failure
            if self.mongo_service:
                log_activity(
                    mongo_service=self.mongo_service,
                    lead_id=email,
                    agent_name=self.name,
                    action_type="EMAIL_REPLY",
                    status="FAILURE",
                    message=str(e),
                    details={"reply_text": reply_text[:500]}
                )

            return EmailReplyResponse(
                tool_worked=False,
                message=str(e),
                sent_content={},
                timestamp=datetime.now(timezone.utc)
            )
 