"""One-time Google Drive sign-in. Run:  uv run google_login.py

Needs the OAuth client file you download from Google Cloud (type "Desktop app"), saved as
google_client_secret.json in this folder (see README / .env.example). It opens your browser;
sign in with your own Google account and approve. The result is saved in .google_token.json
(git-ignored, treat it like a password).
"""

import os
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow

from drive_backends import save_private
from drive_google import GOOGLE_SCOPES, project_path

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")

access = os.getenv("GOOGLE_ACCESS", "app").strip().lower()
if access not in GOOGLE_SCOPES:
    raise SystemExit("GOOGLE_ACCESS must be 'app' or 'full'.")

secret_file = project_path(os.getenv("GOOGLE_CLIENT_SECRET_FILE", "google_client_secret.json"), HERE)
token_file = project_path(os.getenv("GOOGLE_TOKEN_FILE", ".google_token.json"), HERE)
if not secret_file.exists():
    raise SystemExit(
        f"Client file not found: {secret_file}\n"
        "Create an OAuth client of type 'Desktop app' in Google Cloud, download its JSON file, "
        "and save it under that name."
    )

flow = InstalledAppFlow.from_client_secrets_file(str(secret_file), GOOGLE_SCOPES[access])
# Opens the browser. If it cannot (e.g. a server without a screen), it prints a link to open instead.
# 127.0.0.1 (not "localhost") so the browser cannot try the IPv6 address and fail to connect.
# The script accepts ONE request on that port, so do not probe the port while it waits.
try:
    creds = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent", timeout_seconds=300)
except Exception as e:
    raise SystemExit(
        f"Sign-in did not finish ({type(e).__name__}). Run it again and complete the browser steps "
        "within 5 minutes, using a browser on THIS computer."
    ) from None
save_private(token_file, creds.to_json())
print(f"Signed in (access: {access}). Token saved to {token_file.name}.")
print('You can now set DRIVE_BACKEND="google" in .env.')
