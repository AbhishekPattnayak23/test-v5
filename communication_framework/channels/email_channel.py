import logging
from typing import Any, Dict
from .base import BaseChannel
from ..config_service import ConfigService

logger = logging.getLogger(__name__)

class EmailChannel(BaseChannel):
    """
    Implementation of the Email channel.
    """
    def __init__(self):
        super().__init__("email")
        
    def is_enabled(self) -> bool:
        return ConfigService.is_channel_enabled("email")

    def parse_incoming(self, payload: Any) -> Dict[str, Any]:
        return {
            "lead_id": payload.get("from"),
            "message": payload.get("body"),
            "subject": payload.get("subject"),
            "metadata": payload
        }

    def format_outgoing(self, message: str, context: Dict[str, Any] = None) -> Dict[str, Any]:
        recipient = context.get("recipient_id") if context else None
        subject = context.get("subject", "Re: Your Custom Journey")
        
        return {
            "to": recipient,
            "subject": subject,
            "body": message,
            "is_html": True
        }

    def send(self, payload: Dict[str, Any]) -> bool:
        """
        Sends the email via SMTP (configured for Gmail).
        """
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart

        smtp_server = ConfigService.get_parameter("SMTP_SERVER", "smtp.gmail.com")
        smtp_port = int(ConfigService.get_parameter("SMTP_PORT", "587"))
        sender_email = ConfigService.get_parameter("SENDER_EMAIL", "demokuoni@gmail.com")
        sender_password = ConfigService.get_parameter("GMAIL_APP_PASSWORD")

        if not sender_password:
            logger.error("GMAIL_APP_PASSWORD not found in config. Cannot send email.")
            return False

        try:
            msg = MIMEMultipart()
            msg["From"] = sender_email
            msg["To"] = payload["to"]
            msg["Subject"] = payload["subject"]
            
            msg.attach(MIMEText(payload["body"], "html" if payload.get("is_html") else "plain"))

            with smtplib.SMTP(smtp_server, smtp_port) as server:
                server.starttls()  # Secure the connection
                server.login(sender_email, sender_password)
                server.send_message(msg)
                
            logger.info(f"Email successfully sent to {payload['to']}")
            return True
        except Exception as e:
            logger.error(f"Failed to send email to {payload.get('to')}: {e}")
            return False
