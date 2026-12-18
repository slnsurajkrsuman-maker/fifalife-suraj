"""One-time local OAuth 2.0 helper to generate YT_REFRESH_TOKEN for @fifalife-suraj."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from fifalife.config import CHANNEL_HANDLE  # noqa: E402
from fifalife.youtube_uploader import (  # noqa: E402
    YOUTUBE_READONLY_SCOPE,
    YOUTUBE_UPLOAD_SCOPE,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Authorize your YouTube channel and print GitHub Secrets values."
    )
    parser.add_argument(
        "--client-secret",
        type=Path,
        required=True,
        help="Path to the OAuth client_secret_*.json downloaded from Google Cloud Console.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.client_secret.is_file():
        print(f"Error: client secret file not found at {args.client_secret}", file=sys.stderr)
        return 1

    flow = InstalledAppFlow.from_client_secrets_file(
        str(args.client_secret),
        scopes=[YOUTUBE_UPLOAD_SCOPE, YOUTUBE_READONLY_SCOPE],
    )
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
    )

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    channels = youtube.channels().list(part="snippet,statistics", mine=True).execute()
    items = channels.get("items", [])

    print("\n=== Authorized Channel Info ===")
    if not items:
        print("Warning: No YouTube channel was returned for this Google account.")
    else:
        for ch in items:
            snippet = ch.get("snippet", {})
            handle = snippet.get("customUrl", "(no handle)")
            title = snippet.get("title", "(untitled)")
            print(f"Channel Title : {title}")
            print(f"Channel Handle: {handle}")
            print(f"Channel ID    : {ch.get('id')}")
            if handle.lower() != CHANNEL_HANDLE.lower():
                print(
                    f"Note: Expected {CHANNEL_HANDLE} — if you picked the wrong Brand Account, "
                    "re-run this script and choose fifalife (@fifalife-suraj) on the consent screen."
                )

    raw_json = json.loads(args.client_secret.read_text(encoding="utf-8"))
    client_block = raw_json.get("installed") or raw_json.get("web") or {}
    client_id = client_block.get("client_id", creds.client_id)
    client_secret = client_block.get("client_secret", creds.client_secret)

    print("\n=== Copy These 3 Values Into GitHub -> Settings -> Secrets -> Actions ===")
    print(f"YT_CLIENT_ID     = {client_id}")
    print(f"YT_CLIENT_SECRET = {client_secret}")
    print(f"YT_REFRESH_TOKEN = {creds.refresh_token}")
    print("\nDo NOT commit client_secret.json or these tokens into git.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
