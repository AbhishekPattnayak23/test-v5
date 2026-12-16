#test file - sends proactive messages for testing the communication framework

import os
import logging
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

# Setup basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Import the channel manager
from communication_framework import channel_manager

def send_test_email(to_email: str):
    logger.info(f"--- Testing Email Channel to {to_email} ---")
    success = channel_manager.send(
        channel_type="email",
        message="<h1>Hello from Tripnour!</h1><p>This is a real test email from your new Communication Framework.</p>",
        recipient_id=to_email,
        context={"subject": "Framework Test Email"}
    )
    if success:
        logger.info("Email sent successfully!")
    else:
        logger.error("Failed to send email.")

def send_test_whatsapp(to_phone: str):
    logger.info(f"--- Testing WhatsApp Channel to {to_phone} ---")
    success = channel_manager.send(
        channel_type="whatsapp",
        message="Hello! This is a test message from your unified Communication Framework.",
        recipient_id=to_phone
    )
    if success:
        logger.info("WhatsApp dispatch triggered successfully!")
    else:
        logger.error("Failed to dispatch WhatsApp message.")

def send_test_chat(to_email: str):
    logger.info(f"--- Testing Chat Channel for {to_email} ---")
    success = channel_manager.send(
        channel_type="chat",
        message="This is a chat response test.",
        recipient_id=to_email,
        context={"session_id": "test-session-123"}
    )
    if success:
        logger.info("Chat response logged successfully!")
    else:
        logger.error("Failed to log chat response.")

if __name__ == "__main__":
    # --- CHANGE THESE VALUES TO TEST ---
    TEST_EMAIL = "userkuoni@gmail.com"  # Replace with a real email to test actual delivery
    TEST_PHONE = "9177759333"             # Replace with a real phone number
    # ----------------------------------

    print("\nStarting Communication Framework Live Tests...")
    print("==============================================")
    
    # 1. Test Email
    # send_test_email(TEST_EMAIL)
    
    # 2. Test WhatsApp
    send_test_whatsapp(TEST_PHONE)
    
    # 3. Test Chat
    send_test_chat(TEST_EMAIL)
    
    print("==============================================\n")
