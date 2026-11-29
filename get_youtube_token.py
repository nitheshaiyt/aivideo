#!/usr/bin/env python3
"""ONE-TIME helper: run on your own PC to authorize your YouTube channel and print a refresh token.

1. Download your OAuth client JSON (Desktop app) from Google Cloud Console and save it next to this file
   as client_secret.json  (it is git-ignored).
2. pip install google-auth-oauthlib
3. python get_youtube_token.py
4. A browser opens -> pick the Google account that owns your channel (NidhiVerse Simplified) -> Allow.
5. Copy the three printed values into GitHub > Settings > Secrets and variables > Actions.
"""
import json
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

# upload: videos.insert / thumbnails.set; force-ssl: comments, videos.update (A/B titles, visibility fix),
# videos.list; yt-analytics.readonly: per-hour view stats for "best posting time" learning.
# IMPORTANT: set the OAuth consent screen to "In production" first - in "Testing" refresh tokens die after 7 days.
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "client_secret.json")
    if not path.exists():
        sys.exit(f"Missing {path}. Download the OAuth client (Desktop app) JSON from Google Cloud Console.")
    flow = InstalledAppFlow.from_client_secrets_file(str(path), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline",
                                  authorization_prompt_message="Opening browser for Google sign-in...")
    if not creds.refresh_token:
        sys.exit("No refresh token returned. Remove the app at https://myaccount.google.com/permissions and retry.")
    info = json.loads(path.read_text())
    client = info.get("installed") or info.get("web") or {}
    print("\n=== Add these as GitHub Actions secrets ===")
    print(f"YOUTUBE_CLIENT_ID={client.get('client_id')}")
    print(f"YOUTUBE_CLIENT_SECRET={client.get('client_secret')}")
    print(f"YOUTUBE_REFRESH_TOKEN={creds.refresh_token}")
    print("\nKeep these private. If the OAuth app is in 'Testing' mode the token expires after 7 days -"
          " publish the app (Audience > Publish app) for a long-lived token.")


if __name__ == "__main__":
    main()
