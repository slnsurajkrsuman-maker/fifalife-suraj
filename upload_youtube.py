"""YouTube Data API v3 uploader and one-time OAuth setup for @fifalife-suraj.

Usage:
  1) Local one-time auth helper (verifies @fifalife-suraj & prints/syncs GitHub Secrets):
       python upload_youtube.py --auth-only --client-secrets client_secret.json
       python upload_youtube.py --auth-only --reauth --client-secrets client_secret.json --sync-gh-repo <owner>/<repo>
  2) Upload a video (category 17 = Sports, English, optional thumbnail + synthetic disclosure):
       python upload_youtube.py --video ready-to-upload/.../short.mp4 --title "..." --description "..."
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
TOKEN_META_PATH = os.path.join(ROOT, "token_meta.json")
TARGET_HANDLE = "@fifalife-suraj"
TARGET_CHANNEL_ID = "UCtA_SV-25hvz4p0P-YD2wPA"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def record_token_meta(
    mode: str = "production",
    meta_path: str = TOKEN_META_PATH,
    secret_prefix: str = "",
    token_file: str = "yt_token.json",
    repo: str = "slnsurajkrsuman-maker/fifalife-suraj",
):
    payload = {
        "channel_handle": TARGET_HANDLE,
        "channel_id": TARGET_CHANNEL_ID,
        "oauth_last_refreshed_utc": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(),
        "mode": mode,
        "renew_command": f"python upload_youtube.py --auth-only --reauth --client-secrets client_secret.json --sync-gh-repo {repo}",
    }
    if mode.startswith("testing"):
        payload["warn_after_days"] = 5.0
        payload["expires_after_days"] = 7.0
    else:
        payload["note"] = "Google OAuth app in production (no 7-day Testing token expiry)."
    os.makedirs(os.path.dirname(os.path.abspath(meta_path)), exist_ok=True)
    with open(meta_path, "w", encoding="utf-8") as mf:
        json.dump(payload, mf, indent=2)


def _save_token_cache(token_path: str, creds):
    payload = {
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri or "https://oauth2.googleapis.com/token",
        "scopes": list(creds.scopes or SCOPES),
    }
    with open(token_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)


def sync_github_secrets(repo: str, creds, secret_prefix: str = ""):
    prefix = (secret_prefix or "").strip()
    names = (f"{prefix}YT_CLIENT_ID", f"{prefix}YT_CLIENT_SECRET", f"{prefix}YT_REFRESH_TOKEN")
    for name, val in [
        (names[0], creds.client_id),
        (names[1], creds.client_secret),
        (names[2], creds.refresh_token),
    ]:
        if not val:
            raise RuntimeError(f"Missing {name} from OAuth credentials")
        subprocess.run(
            ["gh", "secret", "set", name, "-R", repo],
            input=val,
            text=True,
            check=True,
        )
    print(f"Synced 3 YouTube API secrets ({names[0]}, {names[1]}, {names[2]}) to GitHub repo {repo}.")


def get_credentials(client_secrets: str | None = None, token_file: str = "yt_token.json", force_reauth: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    cid = os.environ.get("YT_CLIENT_ID")
    csec = os.environ.get("YT_CLIENT_SECRET")
    rtok = os.environ.get("YT_REFRESH_TOKEN")

    if not force_reauth and cid and csec and rtok:
        creds = Credentials(
            token=None,
            refresh_token=rtok,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=csec,
            scopes=SCOPES,
        )
        creds.refresh(Request())
        return creds

    if not force_reauth and os.path.exists(token_file):
        with open(token_file, encoding="utf-8") as f:
            tok = json.load(f)
        if tok.get("refresh_token") and tok.get("client_id") and tok.get("client_secret"):
            creds = Credentials(
                token=None,
                refresh_token=tok["refresh_token"],
                token_uri=tok.get("token_uri", "https://oauth2.googleapis.com/token"),
                client_id=tok["client_id"],
                client_secret=tok["client_secret"],
                scopes=tok.get("scopes", SCOPES),
            )
            creds.refresh(Request())
            return creds

    if not client_secrets or not os.path.exists(client_secrets):
        sys.exit(
            "Missing YouTube credentials. Set YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN "
            "or pass --client-secrets client_secret.json"
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(client_secrets, SCOPES)
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
        authorization_prompt_message="Please authorize here if browser did not open: {url}",
    )
    _save_token_cache(token_file, creds)
    record_token_meta(mode="production")
    print(f"OAuth login succeeded. Credentials cached securely to {token_file} (gitignored).")
    return creds


def verify_authorized_channel(creds) -> None:
    from googleapiclient.discovery import build

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    res = yt.channels().list(part="snippet", mine=True).execute()
    items = res.get("items", [])
    if not items:
        print("Warning: No YouTube channel returned for this OAuth grant.")
        return
    for ch in items:
        cid = ch.get("id", "")
        snip = ch.get("snippet", {})
        handle = snip.get("customUrl", "")
        title = snip.get("title", "")
        print(f"Authorized Channel: {title} ({handle}) [{cid}]")
        if cid != TARGET_CHANNEL_ID:
            print(
                f"WARNING: Expected {TARGET_HANDLE} [{TARGET_CHANNEL_ID}], got [{cid}]. "
                "Re-run with --reauth and select fifalife (@fifalife-suraj)."
            )


def upload_video(
    video_path: str,
    title: str,
    description: str,
    privacy: str,
    creds,
    tags: list[str] | None = None,
    category_id: str = "17",
    language: str = "en",
    thumbnail_path: str | None = None,
    contains_synthetic_media: bool = True,
    youtube_service=None,
):
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    yt = youtube_service or build("youtube", "v3", credentials=creds, cache_discovery=False)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags or ["football", "fifa", "world cup", "football quiz", "fifalife"],
            "categoryId": category_id,
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": contains_synthetic_media,
        },
    }

    def _run_insert(insert_body: dict):
        media = MediaFileUpload(video_path, mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
        try:
            req = yt.videos().insert(part="snippet,status", body=insert_body, media_body=media)
            resp = None
            while resp is None:
                status, resp = req.next_chunk()
                if status:
                    print(f"Upload progress: {int(status.progress() * 100)}%")
            return resp
        finally:
            stream = getattr(media, "stream", lambda: None)()
            if stream is not None and not stream.closed:
                stream.close()

    try:
        resp = _run_insert(body)
    except HttpError as err:
        if "containsSyntheticMedia" in str(err):
            body["status"].pop("containsSyntheticMedia", None)
            resp = _run_insert(body)
        else:
            raise

    vid = resp["id"]
    status_obj = resp.get("status", {})
    upload_status = status_obj.get("uploadStatus", "uploaded")
    privacy_status = status_obj.get("privacyStatus", privacy)
    if thumbnail_path and os.path.exists(thumbnail_path):
        thumb_media = MediaFileUpload(thumbnail_path, mimetype="image/jpeg")
        try:
            yt.thumbnails().set(videoId=vid, media_body=thumb_media).execute()
            print("Custom thumbnail uploaded.")
        except Exception as exc:
            print(f"Thumbnail upload skipped: {exc}")
        finally:
            t_stream = getattr(thumb_media, "stream", lambda: None)()
            if t_stream is not None and not t_stream.closed:
                t_stream.close()

    print(f"UPLOADED_VIDEO_ID={vid}")
    print(f"UPLOADED_VIDEO_URL=https://www.youtube.com/watch?v={vid}")
    print(f"UPLOAD_VERIFIED_STATUS={upload_status}:{privacy_status}")
    return {
        "video_id": vid,
        "url": f"https://www.youtube.com/watch?v={vid}",
        "upload_status": upload_status,
        "privacy_status": privacy_status,
        "synthetic_media": "containsSyntheticMedia" in body.get("status", {}),
        "verified_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auth-only", action="store_true")
    ap.add_argument("--reauth", action="store_true")
    ap.add_argument("--token-mode", default="production", choices=["production", "testing_7day"])
    ap.add_argument("--token-meta-path", default=TOKEN_META_PATH)
    ap.add_argument("--secret-prefix", default="")
    ap.add_argument("--check-token-only", action="store_true")
    ap.add_argument("--client-secrets", default="client_secret.json")
    ap.add_argument("--token-file", default="yt_token.json")
    ap.add_argument("--sync-gh-repo", default=None)
    ap.add_argument("--video")
    ap.add_argument("--title", default="fifalife Football Video")
    ap.add_argument("--description", default="#football #fifa #fifalife")
    ap.add_argument("--tags", default="football,fifa,world cup,football quiz,fifalife")
    ap.add_argument("--category-id", default="17")
    ap.add_argument("--language", default="en")
    ap.add_argument("--thumbnail", default=None)
    ap.add_argument("--privacy", default="private", choices=["private", "unlisted", "public"])
    ap.add_argument("--no-synthetic", action="store_true")
    ap.add_argument("--result-json", default=None)
    args = ap.parse_args()

    creds = get_credentials(args.client_secrets, token_file=args.token_file, force_reauth=args.reauth)
    if args.check_token_only:
        print(f"OAUTH_TOKEN_VALID={bool(creds and creds.token)}")
        return
    if args.auth_only:
        verify_authorized_channel(creds)
    if args.sync_gh_repo:
        sync_github_secrets(args.sync_gh_repo, creds, secret_prefix=args.secret_prefix)
        record_token_meta(
            mode=args.token_mode,
            meta_path=args.token_meta_path,
            secret_prefix=args.secret_prefix,
            token_file=args.token_file,
            repo=args.sync_gh_repo,
        )
    if args.auth_only:
        return
    if not args.video:
        sys.exit("--video is required unless --auth-only is used")
    tag_list = [t.strip() for t in args.tags.split(",") if t.strip()]
    res = upload_video(
        args.video,
        args.title,
        args.description,
        args.privacy,
        creds,
        tags=tag_list,
        category_id=args.category_id,
        language=args.language,
        thumbnail_path=args.thumbnail,
        contains_synthetic_media=not args.no_synthetic,
    )
    if args.result_json:
        with open(args.result_json, "w", encoding="utf-8") as rf:
            json.dump(res, rf, indent=2)


if __name__ == "__main__":
    main()
