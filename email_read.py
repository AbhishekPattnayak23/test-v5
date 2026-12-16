import pickle
import base64
import os
from googleapiclient.discovery import build
from google.auth.transport.requests import Request
from email.utils import parseaddr
from datetime import datetime, timezone


class GmailMailboxReader:
    def __init__(self, token_path: str):
        self.token_path = token_path
        self.service = self._init_service()

    def _init_service(self):
        creds = None
        if os.path.exists(self.token_path):
            with open(self.token_path, "rb") as token:
                creds = pickle.load(token)
        
        # If there are no (valid) credentials available, let the user know
        # In a real app, you might want to trigger a re-auth flow here
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    # Save the refreshed credentials back to the file
                    with open(self.token_path, "wb") as token:
                        pickle.dump(creds, token)
                except Exception as e:
                    print(f"Error refreshing token: {e}")
                    raise Exception("Credentials expired and could not be refreshed. Please run gmail_auth.py again.")
            else:
                raise Exception("Valid credentials not found. Please run gmail_auth.py to authenticate.")

        return build("gmail", "v1", credentials=creds)
    
    def _parse_from_header(self, from_header: str):
        """
        Parse 'From' header into name + email
        """
        name, email = parseaddr(from_header or "")
        return {
            "name": name,
            "email": email
        }
    
    def _parse_timestamp(self, timestamp_ms: str):
        """
        Convert Gmail internalDate (ms since epoch) to ISO-8601 UTC
        """
        try:
            ts_seconds = int(timestamp_ms) / 1000
            return datetime.fromtimestamp(ts_seconds, tz=timezone.utc).isoformat()
        except (TypeError, ValueError):
            return None
        

    def _extract_headers(self, payload):
        return {
            h["name"]: h["value"]
            for h in payload.get("headers", [])
        }

    def _extract_body(self, payload):
        """
        Extract plain text email body
        """
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part["body"].get("data")
                    if data:
                        return base64.urlsafe_b64decode(data).decode("utf-8")
                # Handle nested parts
                elif "parts" in part:
                     for subpart in part["parts"]:
                        if subpart.get("mimeType") == "text/plain":
                            data = subpart["body"].get("data")
                            if data:
                                return base64.urlsafe_b64decode(data).decode("utf-8")
        else:
            data = payload.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode("utf-8")

        return ""

    def get_thread_history(self, thread_id: str):
        """
        Fetch all messages in a thread to build conversation history.
        """
        try:
            thread = self.service.users().threads().get(
                userId="me",
                id=thread_id
            ).execute()
            
            messages = []
            for msg in thread.get("messages", []):
                payload = msg.get("payload", {})
                headers = self._extract_headers(payload)
                body = self._extract_body(payload).strip()
                
                messages.append({
                    "message_id": msg["id"],
                    "timestamp": self._parse_timestamp(msg.get("internalDate")),
                    "sender": self._parse_from_header(headers.get("From")).get("email"),
                    "subject": headers.get("Subject"),
                    "body": body
                })
            return messages
        except Exception as e:
            print(f"Error fetching thread {thread_id}: {e}")
            return []

    def mark_as_read(self, message_id: str):
        """
        Mark a message as read by removing the 'UNREAD' label.
        """
        try:
            self.service.users().messages().batchModify(
                userId="me",
                body={
                    "ids": [message_id],
                    "removeLabelIds": ["UNREAD"]
                }
            ).execute()
            return True
        except Exception as e:
            print(f"Error marking message {message_id} as read: {e}")
            return False

    def _strip_quotes(self, body: str) -> str:
        """Strips common email reply patterns using robust regex."""
        if not body or not isinstance(body, str):
            return body
            
        patterns = [
            r"(?m)^On\s.*\swrote:",
            r"(?m)^From:.*",
            r"(?m)^Sent:.*",
            r"(?m)^-+\s*Original\sMessage\s*-+",
            r"(?m)^>.*",
            r"(?m)^---+\s*Forwarded\smessage\s*---+"
        ]
        
        import re
        for pattern in patterns:
            parts = re.split(pattern, body, flags=re.IGNORECASE | re.MULTILINE)
            if parts:
                body = parts[0]
                
        return body.strip()

    def fetch_messages(self, max_results: int = 5, query: str = None):
        """
        Fetch latest inbox messages with reply mapping and thread history.
        """
        kwargs = {
            "userId": "me",
            "labelIds": ["INBOX"],
            "maxResults": max_results
        }
        if query:
            kwargs["q"] = query

        results = self.service.users().messages().list(**kwargs).execute()

        messages = results.get("messages", [])
        mailbox_data = []

        for msg_meta in messages:
            try:
                msg = self.service.users().messages().get(
                    userId="me",
                    id=msg_meta["id"],
                    format="full"
                ).execute()

                payload = msg["payload"]
                headers = self._extract_headers(payload)

                subject = headers.get("Subject")
                raw_body = self._extract_body(payload).strip()
                # Clean the body at the source
                body = self._strip_quotes(raw_body)
                
                in_reply_to = headers.get("In-Reply-To")
                
                message_info = {
                    "message_id": msg["id"],
                    "thread_id": msg["threadId"],
                    "timestamp": self._parse_timestamp(msg.get("internalDate")),
                    "is_reply": bool(in_reply_to),
                    "message": {
                        "subject": subject,
                        "body": body,
                        "from": self._parse_from_header(headers.get("From")).get("email"),
                        "to": headers.get("To")
                    },
                    # We can keep this for internal logic if needed, but 
                    # we will remove it before sending to the agent logic
                    "conversation_history": [] 
                }

                # If it's a reply or part of a conversation, fetch the thread context
                if in_reply_to or msg["threadId"]:
                    history = self.get_thread_history(msg["threadId"])
                    # Clean the history bodies too
                    for h in history:
                        if "body" in h:
                            h["body"] = self._strip_quotes(h.get("body", ""))
                    message_info["conversation_history"] = history

                mailbox_data.append(message_info)
            except Exception as e:
                print(f"Error processing message {msg_meta['id']}: {e}")
                continue

        return mailbox_data
    


if __name__ == "__main__":
    reader = GmailMailboxReader("token.pickle")
    emails = reader.fetch_messages(max_results=3)
    import json
    for email in emails:
        print(json.dumps(email,indent=4))
