"""YouTube Data API v3 OAuth credential loader and resumable video uploader."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from fifalife.config import ALLOWED_PRIVACY_STATUSES, YOUTUBE_CATEGORY_SPORTS

GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
YOUTUBE_READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"


@dataclass(frozen=True)
class YouTubeOAuthConfig:
    """OAuth 2.0 credentials supplied via environment variables or GitHub Secrets."""

    client_id: str
    client_secret: str
    refresh_token: str

    @classmethod
    def from_env(cls) -> "YouTubeOAuthConfig":
        """Load required YouTube OAuth variables from the environment."""
        missing = [
            name
            for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
            if not os.environ.get(name, "").strip()
        ]
        if missing:
            raise EnvironmentError(
                "Missing required YouTube OAuth environment variables: "
                + ", ".join(missing)
                + ". Run scripts/auth_setup.py locally to generate YT_REFRESH_TOKEN."
            )
        return cls(
            client_id=os.environ["YT_CLIENT_ID"].strip(),
            client_secret=os.environ["YT_CLIENT_SECRET"].strip(),
            refresh_token=os.environ["YT_REFRESH_TOKEN"].strip(),
        )


def build_youtube_service(config: YouTubeOAuthConfig) -> Any:
    """Create and refresh an authenticated YouTube Data API v3 client."""
    creds = Credentials(
        token=None,
        refresh_token=config.refresh_token,
        token_uri=GOOGLE_TOKEN_URI,
        client_id=config.client_id,
        client_secret=config.client_secret,
        scopes=[YOUTUBE_UPLOAD_SCOPE],
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def build_insert_body(
    metadata: dict[str, Any],
    privacy_status: str = "private",
    category_id: str = YOUTUBE_CATEGORY_SPORTS,
) -> dict[str, Any]:
    """Construct the videos.insert request body with safe defaults."""
    normalized_privacy = privacy_status.strip().lower()
    if normalized_privacy not in ALLOWED_PRIVACY_STATUSES:
        raise ValueError(
            f"Unsupported privacy_status '{privacy_status}'. Allowed: {ALLOWED_PRIVACY_STATUSES}"
        )

    return {
        "snippet": {
            "title": metadata["title"],
            "description": metadata["description"],
            "tags": metadata.get("tags", []),
            "categoryId": category_id,
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": normalized_privacy,
            "selfDeclaredMadeForKids": False,
        },
    }


def upload_video(
    youtube_service: Any,
    video_path: Path,
    metadata: dict[str, Any],
    privacy_status: str = "private",
) -> dict[str, Any]:
    """Upload a video file to YouTube via resumable upload and return API response."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Rendered video file not found: {video_path}")

    body = build_insert_body(metadata=metadata, privacy_status=privacy_status)
    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=4 * 1024 * 1024,
        resumable=True,
    )
    try:
        request = youtube_service.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )

        response = None
        while response is None:
            _, response = request.next_chunk()
        return response
    finally:
        stream = getattr(media, "stream", lambda: None)()
        if stream is not None and not stream.closed:
            stream.close()
