import pickle
import base64
from googleapiclient.discovery import build


class GmailMailboxReader:
    def __init__(self, token_path: str):
        self.token_path = token_path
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
        """
        Extract plain text email body
        """
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part["body"].get("data")
                    if data:
                        return base64.urlsafe_b64decode(data).decode("utf-8")
        else:
            data = payload.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode("utf-8")

        return ""

    def fetch_messages(self, max_results: int = 5):
        """
        Fetch latest inbox messages with reply mapping
        """
        results = self.service.users().messages().list(
            userId="me",
            labelIds=["INBOX"],
            maxResults=max_results
        ).execute()

        messages = results.get("messages", [])
        mailbox_data = []

        for msg_meta in messages:
            msg = self.service.users().messages().get(
                userId="me",
                id=msg_meta["id"],
                format="full"
            ).execute()

            payload = msg["payload"]
            headers = self._extract_headers(payload)

            subject = headers.get("Subject")
            body = self._extract_body(payload).strip()
            in_reply_to = headers.get("In-Reply-To")

            message_info = {
                "message_id": msg["id"],
                "thread_id": msg["threadId"],
                "timestamp": msg["internalDate"],
                "is_reply": False,
                "message": {
                    "subject": subject,
                    "body": body
                }
            }

            # If reply, find replied-to message
            if in_reply_to:
                thread = self.service.users().threads().get(
                    userId="me",
                    id=msg["threadId"]
                ).execute()

                if len(thread["messages"]) >= 2:
                    prev_msg = thread["messages"][-2]
                    prev_payload = prev_msg["payload"]
                    prev_headers = self._extract_headers(prev_payload)

                    message_info["is_reply"] = True
                    message_info["replied_to"] = {
                        "subject": prev_headers.get("Subject"),
                        "body": self._extract_body(prev_payload).strip()
                    }

            mailbox_data.append(message_info)

        return mailbox_data

reader = GmailMailboxReader("token.pickle")

emails = reader.fetch_messages(max_results=3)
import json

for email in emails:
    print(json.dumps(email,indent=4))





# import pickle
# from googleapiclient.discovery import build

# with open("token.pickle", "rb") as token:
#     creds = pickle.load(token)

# service = build("gmail", "v1", credentials=creds)

# results = service.users().messages().list(
#     userId="me",
#     labelIds=["INBOX"],
#     maxResults=5
# ).execute()

# messages = results.get("messages", [])
# print(messages)

# msg = service.users().messages().get(
#     userId="me",
#     id=messages[0]["id"],
#     format="full"
# ).execute()
# # print(msg)
# headers = {
#     h["name"]: h["value"]
#     for h in msg["payload"]["headers"]
# }

# from_email = headers.get("From")
# subject = headers.get("Subject")
# in_reply_to = headers.get("In-Reply-To")
# thread_id = msg["threadId"]
# timestamp = msg["internalDate"]
# is_reply = in_reply_to is not None

# if is_reply:
#     thread = service.users().threads().get(
#         userId="me",
#         id=thread_id
#     ).execute()

#     previous_messages = thread["messages"][:-1]  # all before current

# print(previous_messages)