"""Direct YouTube growth optimizer: outlier niche research, zero-view title auto-changer, and comment Q&A."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import re

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import upload_youtube as YT

ROOT = os.path.dirname(os.path.abspath(__file__))
OUTLIER_PATH = os.path.join(ROOT, "outlier_research.json")
TITLE_EXP_PATH = os.path.join(ROOT, "title_experiments.json")
COMMENT_STATE_PATH = os.path.join(ROOT, "comment_engagement_state.json")

CHANNEL_PROFILE = {
    "handle": "@fifalife-suraj",
    "channel_name": "FIFA Life Suraj",
    "lang": "en",
    "niche_queries": [
        "football tactical secrets shorts",
        "world cup football untold story",
    ],
    "default_question": "Which football moment or player tactic surprised you most? Drop your answer below — I reply to every comment!",
    "reply_suffix": "Thanks for watching FIFA Life Suraj! Subscribe for daily football breakdowns and tomorrow's episode!",
}


def _load_json(path: str, default: dict) -> dict:
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return dict(default)


def _save_json(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def research_outliers(yt, profile: dict | None = None, max_results: int = 8) -> dict:
    """Search recent high-view outlier videos in the channel's niche and save outlier_research.json."""
    prof = dict(CHANNEL_PROFILE)
    if profile:
        prof.update(profile)
    after = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%dT%H:%M:%SZ")
    video_ids: list[str] = []
    for q in prof.get("niche_queries", []):
        try:
            resp = yt.search().list(
                part="snippet",
                q=q,
                type="video",
                order="viewCount",
                publishedAfter=after,
                maxResults=max_results,
            ).execute()
            for item in resp.get("items", []):
                vid = item.get("id", {}).get("videoId")
                if vid and vid not in video_ids:
                    video_ids.append(vid)
        except HttpError as exc:
            print(f"OUTLIER_SEARCH_WARN={exc}")

    outliers: list[dict] = []
    if video_ids:
        try:
            vresp = yt.videos().list(part="snippet,statistics", id=",".join(video_ids[:20])).execute()
            for v in vresp.get("items", []):
                st = v.get("statistics", {})
                sn = v.get("snippet", {})
                views = int(st.get("viewCount", 0) or 0)
                likes = int(st.get("likeCount", 0) or 0)
                outliers.append({
                    "video_id": v["id"],
                    "title": sn.get("title", ""),
                    "channel": sn.get("channelTitle", ""),
                    "views": views,
                    "likes": likes,
                    "published_at": sn.get("publishedAt", ""),
                })
            outliers.sort(key=lambda x: x["views"], reverse=True)
        except HttpError as exc:
            print(f"OUTLIER_STATS_WARN={exc}")

    out = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "handle": prof["handle"],
        "queries": prof.get("niche_queries", []),
        "outliers": outliers[:10],
    }
    _save_json(OUTLIER_PATH, out)
    print(f"OUTLIER_RESEARCH_SAVED={len(out['outliers'])}")
    return out


def generate_curiosity_title(current_title: str, tried_titles: list[str], lang: str = "en", is_short: bool = True) -> str:
    """Build a higher-CTR alternative title without repeating any previously tried title."""
    core = re.sub(r"#\w+", "", current_title).strip(" -:|?!")
    core = re.sub(r"\s+", " ", core).strip()
    if len(core) > 58:
        core = core[:55].rsplit(" ", 1)[0]

    if lang == "hi":
        candidates = [
            f"99% Log Ye Galti Karte Hain: {core} #shorts",
            f"Sach Sunke Chowk Jaoge: {core} #shorts",
            f"Aakhir Aisa Kyun Hota Hai? {core} #shorts",
            f"Ye Trick Aapki Soch Badal Degi: {core}",
        ]
    else:
        suffix = " #shorts" if is_short else ""
        candidates = [
            f"Why 99% Miss This: {core}{suffix}",
            f"The Real Reason Behind {core}{suffix}",
            f"Scientists Shocked: {core}{suffix}",
            f"Nobody Talks About This: {core}{suffix}",
        ]

    tried_low = {t.lower().strip() for t in tried_titles}
    for cand in candidates:
        cand_clean = cand[:95].strip()
        if cand_clean.lower() not in tried_low:
            return cand_clean
    return f"{core[:75]} (Explained)"[:95]


def optimize_zero_view_titles(
    yt,
    profile: dict | None = None,
    min_age_hours: float = 6.0,
    dry_run: bool = False,
) -> dict:
    """Inspect recent public uploads; rewrite titles on YouTube if 0 views after >=6h (or <5 views after >=24h)."""
    prof = dict(CHANNEL_PROFILE)
    if profile:
        prof.update(profile)
    exp = _load_json(TITLE_EXP_PATH, {"videos": {}})
    now = datetime.now(timezone.utc)
    updated: list[dict] = []

    try:
        ch_resp = yt.channels().list(mine=True, part="contentDetails,snippet").execute()
        items = ch_resp.get("items", [])
        if not items:
            return {"updated": [], "status": "no_channel"}
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl_resp = yt.playlistItems().list(playlistId=uploads_pl, part="contentDetails", maxResults=15).execute()
        vids = [it["contentDetails"]["videoId"] for it in pl_resp.get("items", []) if it.get("contentDetails", {}).get("videoId")]
        if not vids:
            return {"updated": [], "status": "no_videos"}
        v_resp = yt.videos().list(part="snippet,statistics,status", id=",".join(vids)).execute()
    except HttpError as exc:
        print(f"TITLE_OPT_READ_WARN={exc}")
        return {"updated": [], "status": "read_error"}

    for v in v_resp.get("items", []):
        vid = v["id"]
        if v.get("status", {}).get("privacyStatus") != "public":
            continue
        sn = v.get("snippet", {})
        st = v.get("statistics", {})
        pub_dt = _parse_iso(sn.get("publishedAt", ""))
        if not pub_dt:
            continue
        age_hours = (now - pub_dt).total_seconds() / 3600.0
        views = int(st.get("viewCount", 0) or 0)
        needs_fix = (age_hours >= min_age_hours and views == 0) or (age_hours >= 24.0 and views < 5)
        if not needs_fix:
            continue

        rec = exp["videos"].get(vid, {"tried_titles": [sn.get("title", "")], "last_updated_utc": ""})
        last_upd = _parse_iso(rec.get("last_updated_utc", ""))
        if last_upd and (now - last_upd).total_seconds() < 12 * 3600:
            continue

        old_title = sn.get("title", "")
        is_short = "#shorts" in old_title.lower() or "#short" in old_title.lower()
        new_title = generate_curiosity_title(old_title, rec.get("tried_titles", [old_title]), lang=prof.get("lang", "en"), is_short=is_short)
        if new_title == old_title:
            continue

        if not dry_run:
            try:
                body = {
                    "id": vid,
                    "snippet": {
                        "title": new_title,
                        "description": sn.get("description", ""),
                        "tags": sn.get("tags", []),
                        "categoryId": sn.get("categoryId", "22"),
                        **({"defaultAudioLanguage": sn["defaultAudioLanguage"]} if sn.get("defaultAudioLanguage") else {}),
                    },
                }
                yt.videos().update(part="snippet", body=body).execute()
            except HttpError as exc:
                msg = str(exc)
                if "insufficientPermissions" in msg or "403" in msg:
                    print("REAUTH_NEEDED_FOR_FORCE_SSL=videos.update requires youtube.force-ssl scope")
                    return {"updated": updated, "status": "reauth_needed"}
                print(f"TITLE_UPDATE_WARN={vid}: {exc}")
                continue

        rec.setdefault("tried_titles", [old_title]).append(new_title)
        rec["last_updated_utc"] = now.isoformat()
        rec["views_at_rewrite"] = views
        exp["videos"][vid] = rec
        updated.append({"video_id": vid, "old_title": old_title, "new_title": new_title, "views": views})
        print(f"TITLE_UPDATED={vid} | {old_title} -> {new_title}")

    _save_json(TITLE_EXP_PATH, exp)
    return {"updated": updated, "status": "ok"}


def engage_comments(yt, profile: dict | None = None, dry_run: bool = False) -> dict:
    """Post an engaging viewer question comment on new videos and reply to unanswered viewer comments."""
    prof = dict(CHANNEL_PROFILE)
    if profile:
        prof.update(profile)
    state = _load_json(COMMENT_STATE_PATH, {"question_posted": [], "replied_comments": []})
    posted_q = 0
    replied = 0

    try:
        ch_resp = yt.channels().list(mine=True, part="id,contentDetails").execute()
        items = ch_resp.get("items", [])
        if not items:
            return {"posted_questions": 0, "replied": 0, "status": "no_channel"}
        own_cid = items[0]["id"]
        uploads_pl = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        pl_resp = yt.playlistItems().list(playlistId=uploads_pl, part="contentDetails", maxResults=8).execute()
        vids = [it["contentDetails"]["videoId"] for it in pl_resp.get("items", []) if it.get("contentDetails", {}).get("videoId")]
    except HttpError as exc:
        print(f"COMMENT_READ_WARN={exc}")
        return {"posted_questions": 0, "replied": 0, "status": "read_error"}

    for vid in vids:
        if vid not in state["question_posted"]:
            q_text = prof["default_question"]
            if not dry_run:
                try:
                    yt.commentThreads().insert(
                        part="snippet",
                        body={"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": q_text}}}},
                    ).execute()
                    state["question_posted"].append(vid)
                    posted_q += 1
                    print(f"COMMENT_QUESTION_POSTED={vid}")
                except HttpError as exc:
                    if "insufficientPermissions" in str(exc) or "403" in str(exc):
                        print("REAUTH_NEEDED_FOR_FORCE_SSL=commentThreads.insert requires youtube.force-ssl scope")
                        _save_json(COMMENT_STATE_PATH, state)
                        return {"posted_questions": posted_q, "replied": replied, "status": "reauth_needed"}
            else:
                state["question_posted"].append(vid)
                posted_q += 1

        if replied >= 5:
            continue
        try:
            threads = yt.commentThreads().list(part="snippet", videoId=vid, maxResults=10, order="time").execute()
            for th in threads.get("items", []):
                if replied >= 5:
                    break
                top = th["snippet"]["topLevelComment"]
                cid = top["id"]
                author_id = top["snippet"].get("authorChannelId", {}).get("value", "")
                reply_count = int(th["snippet"].get("totalReplyCount", 0) or 0)
                if author_id == own_cid or reply_count > 0 or cid in state["replied_comments"]:
                    continue
                reply_text = prof["reply_suffix"]
                if not dry_run:
                    yt.comments().insert(
                        part="snippet",
                        body={"snippet": {"parentId": cid, "textOriginal": reply_text}},
                    ).execute()
                state["replied_comments"].append(cid)
                replied += 1
                print(f"COMMENT_REPLIED={cid}")
        except HttpError:
            continue

    _save_json(COMMENT_STATE_PATH, state)
    return {"posted_questions": posted_q, "replied": replied, "status": "ok"}


def main() -> None:
    ap = argparse.ArgumentParser(description="YouTube Outlier Research, Zero-View Title Changer, and Comment Q&A")
    ap.add_argument("--mode", choices=["all", "outliers", "titles", "comments"], default="all")
    ap.add_argument("--client-secrets", default=os.environ.get("YT_CLIENT_SECRETS", "client_secret.json"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    try:
        creds = YT.get_credentials(args.client_secrets)
    except Exception as exc:
        print(f"OPTIMIZER_AUTH_SKIP={exc}")
        return

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    if args.mode in ("all", "outliers"):
        research_outliers(yt)
    if args.mode in ("all", "titles"):
        optimize_zero_view_titles(yt, dry_run=args.dry_run)
    if args.mode in ("all", "comments"):
        engage_comments(yt, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
