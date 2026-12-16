from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
import pickle

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.modify"]

flow = InstalledAppFlow.from_client_secrets_file(
    "gmail_auth_credentials.json",
    SCOPES
)

# Added access_type='offline' and prompt='consent' to ensure we get a refresh token
creds = flow.run_local_server(port=8000, access_type='offline', prompt='consent')

with open("token.pickle", "wb") as token:
    pickle.dump(creds, token)

print("Auth complete and token.pickle updated with refresh token.")

