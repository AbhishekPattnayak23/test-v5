import pickle
import base64
import re
from collections import defaultdict
from googleapiclient.discovery import build


class GmailMailboxReader:
    def __init__(self, token_path: str, my_email: str):
        self.token_path = token_path
        self.my_email = my_email.lower()
        self.service = self._init_service()

    def _init_service(self):
        with open(self.token_path, "rb") as token:
            creds = pickle.load(token)
        return build("gmail", "v1", credentials=creds)

    def _extract_headers(self, payload):
        return {
            h["name"]: h["value"]
            for h in payload.get("headers", [])
        }

    def _extract_body(self, payload):
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part["body"].get("data")
                    if data:
                        return base64.urlsafe_b64decode(data).decode(
                            "utf-8", errors="ignore"
                        )
        else:
            data = payload.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode(
                    "utf-8", errors="ignore"
                )
        return ""

    # ---------- HELPERS ----------

    def _normalize_email(self, addr: str) -> str:
        if not addr:
            return ""
        match = re.search(r"<(.+?)>", addr)
        return (match.group(1) if match else addr).lower()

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
        
        for pattern in patterns:
            parts = re.split(pattern, body, flags=re.IGNORECASE | re.MULTILINE)
            if parts:
                body = parts[0]
                
        return body.strip()

    def _conversation_id(self, a: str, b: str) -> str:
        return "|".join(sorted([a, b]))

    def _role_for(self, sender: str) -> str:
        return "assistant" if sender == self.my_email else "user"

    # ---------- PUBLIC API ----------

    def get_latest_thread_context(self, email_address: str) -> dict:
        """
        Fetches the Message-ID and References of the latest email exchanged with the given address.
        """
        if not email_address:
            return None

        # Search for emails to/from this address
        query = f"from:{email_address} OR to:{email_address}"
        try:
            results = self.service.users().messages().list(
                userId="me",
                q=query,
                maxResults=1
            ).execute()
        except Exception as e:
            print(f"Error fetching threads: {e}")
            return None
        
        messages = results.get("messages", [])
        if not messages:
            return None
            
        latest_msg_id = messages[0]["id"]
        
        try:
            msg = self.service.users().messages().get(
                userId="me",
                id=latest_msg_id,
                format="metadata",
                metadataHeaders=["Message-ID", "References", "Subject"] 
            ).execute()
        except Exception as e:
            print(f"Error fetching message details: {e}")
            return None
        
        payload = msg.get("payload", {})
        headers = payload.get("headers", [])
        
        header_dict = {h["name"]: h["value"] for h in headers}
        
        return {
            "Message-ID": header_dict.get("Message-ID"),
            "References": header_dict.get("References", ""),
            "Subject": header_dict.get("Subject")
        }

    def fetch_llm_conversations(self, max_results: int = 50):
        results = self.service.users().messages().list(
            userId="me",
            labelIds=["INBOX"],
            maxResults=max_results
        ).execute()

        conversations = defaultdict(list)

        # Message-Id → message metadata (for reply resolution)
        message_lookup = {}

        full_messages = []

        # ---------- FIRST PASS ----------
        for msg_meta in results.get("messages", []):
            msg = self.service.users().messages().get(
                userId="me",
                id=msg_meta["id"],
                format="full"
            ).execute()

            payload = msg["payload"]
            headers = self._extract_headers(payload)

            sender = self._normalize_email(headers.get("From"))
            message_id_header = headers.get("Message-Id")

            body = self._strip_quotes(self._extract_body(payload))

            if message_id_header and sender and body:
                message_lookup[message_id_header.strip()] = {
                    "message_id": msg["id"],
                    "sender": sender,
                    "content": body
                }

            full_messages.append((msg, headers, body))

        # ---------- SECOND PASS ----------
        for msg, headers, body in full_messages:
            sender = self._normalize_email(headers.get("From"))
            receiver = self._normalize_email(headers.get("To"))

            if not sender or not receiver or not body:
                continue

            cid = self._conversation_id(sender, receiver)

            in_reply_to = headers.get("In-Reply-To")
            replied_message = (
                message_lookup.get(in_reply_to.strip())
                if in_reply_to else None
            )

            conversations[cid].append({
                "id": msg["id"],
                "role": self._role_for(sender),
                "content": body,
                "reply_to": replied_message,
                "timestamp": int(msg["internalDate"])
            })

        # ---------- FINAL OUTPUT ----------
        llm_conversations = []

        for cid, messages in conversations.items():
            messages.sort(key=lambda x: x["timestamp"])

            llm_conversations.append({
                "conversation_id": cid,
                "messages": [
                    {
                        "id": m["id"],
                        "role": m["role"],
                        "content": m["content"],
                        "reply_to": m["reply_to"]
                    }
                    for m in messages
                ]
            })

        return llm_conversations


if __name__ == "__main__":
    import os
    from dotenv import load_dotenv
    load_dotenv()
    
    # Use relative path or environment variable for token
    DEFAULT_TOKEN_PATH = os.path.join(os.path.dirname(__file__), "..", "token.pickle")
    token_p = os.getenv("GMAIL_TOKEN_PATH", DEFAULT_TOKEN_PATH)
    
    reader = GmailMailboxReader(
        token_path=token_p,
        my_email="demokuoni@gmail.com"
    )

    conversations = reader.fetch_llm_conversations()
    # import json
# print(json.dumps(conversations,indent=4))