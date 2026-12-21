"""One-time: turn the OAuth client into the token file GoogleCalendar reads.

    uv run --with google-auth-oauthlib python scripts/google_auth.py
Then set GOOGLE_CREDENTIALS_FILE=secrets/google-token.json in .env.
"""

from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SECRETS = Path(__file__).resolve().parents[1] / "secrets"
flow = InstalledAppFlow.from_client_secrets_file(
    SECRETS / "google-client.json", ["https://www.googleapis.com/auth/calendar.events",
                                    "https://www.googleapis.com/auth/calendar.freebusy"])
creds = flow.run_local_server(port=0)
(SECRETS / "google-token.json").write_text(creds.to_json())
print("ok: secrets/google-token.json")
