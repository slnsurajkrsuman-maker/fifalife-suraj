"""Analyzes @fifalife-suraj live video performance by publish hour & updates upload timings.

Uses existing YouTube Data API v3 credentials (youtube.readonly) to inspect channel totals
and recent upload performance across UTC/IST/GMT/EST windows, updates audience_metrics.json,
writes progress_reports/audience_timing_latest.md, and optionally updates GitHub Actions cron
schedules when sufficient audience signal (>=5 videos with >=25 total views) favors a shift.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CHANNEL_ID = "UCtA_SV-25hvz4p0P-YD2wPA"
CHANNEL_HANDLE = "@fifalife-suraj"
METRICS_PATH = os.path.join(ROOT, "audience_metrics.json")
REPORT_PATH = os.path.join(ROOT, "progress_reports", "audience_timing_latest.md")
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

TIMING_PROFILES: dict[str, dict] = {
    "global_football": {
        "label": "Global Football & FIFA Prime (India Evening + Europe + US Morning/Midday)",
        "shorts_crons": ("30 13 * * *", "30 17 * * *", "30 23 * * *"),
        "shorts_desc": ("13:30 UTC (7:00 PM IST / 1:30 PM GMT / 8:30 AM EST)", "17:30 UTC (11:00 PM IST / 5:30 PM GMT / 12:30 PM EST)", "23:30 UTC (5:00 AM IST / 6:30 PM EST)"),
        "long_cron": "0 16 * * 2,4,6",
        "long_desc": "16:00 UTC (9:30 PM IST / 4:00 PM GMT / 11:00 AM EST) Tue, Thu, Sat",
        "cleanup_crons": ("45 20 * * *", "0 3 * * *"),
    },
    "india_asia_peak": {
        "label": "India & South Asia Peak (Evening & Prime Night IST)",
        "shorts_crons": ("30 11 * * *", "30 14 * * *", "30 16 * * *"),
        "shorts_desc": ("11:30 UTC (5:00 PM IST)", "14:30 UTC (8:00 PM IST)", "16:30 UTC (10:00 PM IST)"),
        "long_cron": "0 14 * * 2,4,6",
        "long_desc": "14:00 UTC (7:30 PM IST) Tue, Thu, Sat",
        "cleanup_crons": ("45 17 * * *", "0 20 * * *"),
    },
    "us_americas_peak": {
        "label": "US & Americas Prime (EST/PST)",
        "shorts_crons": ("15 15 * * *", "15 0 * * *", "15 3 * * *"),
        "shorts_desc": ("15:15 UTC (10:15 AM EST)", "00:15 UTC (7:15 PM EST)", "03:15 UTC (10:15 PM EST)"),
        "long_cron": "45 22 * * 2,4,6",
        "long_desc": "22:45 UTC (5:45 PM EST) Tue, Thu, Sat",
        "cleanup_crons": ("5 19 * * *", "55 6 * * *"),
    },
}


def _parse_iso_duration_sec(iso_dur: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso_dur or "")
    if not m:
        return 0
    h, mins, s = (int(g or 0) for g in m.groups())
    return h * 3600 + mins * 60 + s


def classify_hour_bucket(utc_hour: int) -> str:
    """Map an upload UTC hour into india_asia_peak, global_football, or us_americas_peak."""
    if 8 <= utc_hour <= 12:
        return "india_asia_peak"
    if 13 <= utc_hour <= 18:
        return "global_football"
    return "us_americas_peak"


def choose_best_profile(video_rows: list[dict], current_profile: str = "global_football") -> tuple[str, str]:
    """Select the strongest audience timing profile once sufficient live views exist."""
    total_views = sum(v["views"] for v in video_rows)
    if len(video_rows) < 5 or total_views < 25:
        return (
            current_profile if current_profile in TIMING_PROFILES else "global_football",
            f"Keeping '{current_profile}' until >=5 videos and >=25 combined views are observed (have {len(video_rows)} videos, {total_views} views).",
        )

    bucket_scores: dict[str, list[float]] = {k: [] for k in TIMING_PROFILES}
    for v in video_rows:
        bucket = classify_hour_bucket(v["utc_hour"])
        score = float(v["views"]) * (1.0 + v["engagement_pct"] / 100.0)
        bucket_scores[bucket].append(score)

    best_bucket = current_profile
    best_avg = -1.0
    for bucket, scores in bucket_scores.items():
        if not scores:
            continue
        avg = sum(scores) / len(scores)
        if avg > best_avg:
            best_avg = avg
            best_bucket = bucket

    return best_bucket, f"Selected '{best_bucket}' based on highest average weighted performance score ({best_avg:.2f})."


def fetch_youtube_performance(token_file: str = "yt_token.json") -> tuple[dict, list[dict], str | None]:
    """Fetch channel totals and recent upload stats via YouTube Data API v3."""
    try:
        from googleapiclient.discovery import build
        import upload_youtube as uy

        creds = uy.get_credentials(token_file=os.path.join(ROOT, token_file))
        yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

        ch_res = yt.channels().list(part="statistics,contentDetails", id=CHANNEL_ID).execute()
        items = ch_res.get("items", [])
        if not items:
            return {}, [], f"Channel {CHANNEL_ID} not returned by YouTube API."

        ch = items[0]
        stats = ch.get("statistics", {})
        channel_summary = {
            "subscribers": int(stats.get("subscriberCount", 0)),
            "lifetime_views": int(stats.get("viewCount", 0)),
            "video_count": int(stats.get("videoCount", 0)),
        }

        uploads_pl = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
        if not uploads_pl:
            return channel_summary, [], None

        pl_res = yt.playlistItems().list(part="contentDetails", playlistId=uploads_pl, maxResults=25).execute()
        vid_ids = [it["contentDetails"]["videoId"] for it in pl_res.get("items", []) if "contentDetails" in it]
        if not vid_ids:
            return channel_summary, [], None

        v_res = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(vid_ids)).execute()
        rows: list[dict] = []
        for v in v_res.get("items", []):
            snip = v.get("snippet", {})
            st = v.get("statistics", {})
            pub_str = (snip.get("publishedAt") or "").replace("Z", "+00:00")
            pub_dt = datetime.datetime.fromisoformat(pub_str)
            dur_s = _parse_iso_duration_sec(v.get("contentDetails", {}).get("duration", ""))
            views = int(st.get("viewCount", 0))
            likes = int(st.get("likeCount", 0))
            comments = int(st.get("commentCount", 0))
            eng = ((likes + comments) / views * 100.0) if views > 0 else 0.0
            rows.append({
                "video_id": v["id"],
                "title": snip.get("title", ""),
                "published_utc": pub_dt.isoformat(),
                "utc_hour": pub_dt.hour,
                "ist_time": pub_dt.astimezone(IST).strftime("%Y-%m-%d %H:%M IST"),
                "format": "short" if dur_s <= 90 else "long",
                "duration_sec": dur_s,
                "views": views,
                "likes": likes,
                "comments": comments,
                "engagement_pct": round(eng, 2),
            })
        return channel_summary, rows, None
    except Exception as exc:
        return {}, [], f"YouTube performance fetch skipped/unavailable: {type(exc).__name__}: {exc}"


def update_workflow_crons(profile_name: str) -> list[str]:
    """Update Shorts, Long, and Cleanup GitHub workflow cron lines to match profile_name."""
    profile = TIMING_PROFILES[profile_name]
    changed: list[str] = []

    shorts_path = os.path.join(ROOT, ".github", "workflows", "daily_shorts.yml")
    long_path = os.path.join(ROOT, ".github", "workflows", "alternate_long.yml")
    clean_path = os.path.join(ROOT, ".github", "workflows", "cleanup_published_storage.yml")

    if os.path.exists(shorts_path):
        txt = open(shorts_path, encoding="utf-8").read()
        c1, c2, c3 = profile["shorts_crons"]
        d1, d2, d3 = profile["shorts_desc"]
        new_block = (
            f"  schedule:\n"
            f"    # Profile: {profile['label']}\n"
            f"    # Slot 1: {d1}\n"
            f"    - cron: '{c1}'\n"
            f"    # Slot 2: {d2}\n"
            f"    - cron: '{c2}'\n"
            f"    # Slot 3 (Adaptive Gate >=70% retention): {d3}\n"
            f"    - cron: '{c3}'\n"
        )
        updated = re.sub(
            r"  schedule:\n(?:    #.*\n|    - cron: .*\n)+",
            new_block,
            txt,
            count=1,
        )
        if updated != txt:
            with open(shorts_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(updated)
            changed.append(".github/workflows/daily_shorts.yml")

    if os.path.exists(long_path):
        txt = open(long_path, encoding="utf-8").read()
        new_block = (
            f"  schedule:\n"
            f"    # {profile['long_desc']}\n"
            f"    - cron: '{profile['long_cron']}'\n"
        )
        updated = re.sub(
            r"  schedule:\n(?:    #.*\n|    - cron: .*\n)+",
            new_block,
            txt,
            count=1,
        )
        if updated != txt:
            with open(long_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(updated)
            changed.append(".github/workflows/alternate_long.yml")

    if os.path.exists(clean_path):
        txt = open(clean_path, encoding="utf-8").read()
        cl1, cl2 = profile["cleanup_crons"]
        new_block = (
            f"  schedule:\n"
            f"    - cron: '{cl1}'\n"
            f"    - cron: '{cl2}'\n"
        )
        updated = re.sub(
            r"  schedule:\n(?:    #.*\n|    - cron: .*\n)+",
            new_block,
            txt,
            count=1,
        )
        if updated != txt:
            with open(clean_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(updated)
            changed.append(".github/workflows/cleanup_published_storage.yml")

    return changed


def write_timing_report(
    now_ist: datetime.datetime,
    channel_summary: dict,
    rows: list[dict],
    chosen_profile: str,
    reason: str,
    changed_files: list[str],
    api_note: str | None,
) -> str:
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    prof = TIMING_PROFILES[chosen_profile]
    lines = [
        f"# `{CHANNEL_HANDLE}` Audience Timing Optimization Report",
        f"- **Checked:** {now_ist.strftime('%Y-%m-%d %H:%M IST')}",
        f"- **Active Timing Profile:** `{chosen_profile}` — {prof['label']}",
        f"- **Shorts Schedule:** `{prof['shorts_desc'][0]}`, `{prof['shorts_desc'][1]}` (adaptive 3rd: `{prof['shorts_desc'][2]}`)",
        f"- **Long Schedule:** `{prof['long_desc']}`",
        f"- **Decision:** {reason}",
        f"- **Workflows Updated:** `{', '.join(changed_files) if changed_files else 'none (already optimal)'}`",
    ]
    if channel_summary:
        lines.append(
            f"- **Channel Stats:** `{channel_summary['subscribers']}` subscribers | "
            f"`{channel_summary['lifetime_views']}` views | `{channel_summary['video_count']}` videos"
        )
    if api_note:
        lines.append(f"- **API Note:** {api_note}")

    lines.extend(["", "## Recent Upload Performance by Hour"])
    if not rows:
        lines.append("- No video metrics fetched yet.")
    else:
        for r in rows[:10]:
            lines.append(
                f"- `{r['video_id']}` ({r['format']}, {r['ist_time']}) — "
                f"`{r['views']}` views, `{r['likes']}` likes, `{r['comments']}` comments "
                f"(`{r['engagement_pct']:.2f}%` eng) — {r['title']}"
            )

    md = "\n".join(lines) + "\n"
    with open(REPORT_PATH, "w", encoding="utf-8", newline="\n") as f:
        f.write(md)
    return md


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply-workflows", action="store_true", help="Update workflow cron files when optimal profile changes.")
    ap.add_argument("--force-profile", choices=tuple(TIMING_PROFILES.keys()), default=None)
    ap.add_argument("--push", action="store_true", help="Commit and push updated timing files if changed.")
    args = ap.parse_args()

    with open(METRICS_PATH, encoding="utf-8") as f:
        metrics = json.load(f)

    current_profile = metrics.get("timing_profile", "global_football")
    summary, rows, api_note = fetch_youtube_performance()
    if args.force_profile:
        chosen_profile = args.force_profile
        reason = f"Forced timing profile '{chosen_profile}'."
    else:
        chosen_profile, reason = choose_best_profile(rows, current_profile=current_profile)

    now_ist = datetime.datetime.now(IST)
    metrics["last_checked"] = now_ist.strftime("%Y-%m-%d")
    metrics["timing_profile"] = chosen_profile
    metrics["decision_note"] = f"{TIMING_PROFILES[chosen_profile]['label']} — {reason}"

    if summary:
        obs = metrics.setdefault("observed_metrics", {})
        obs["subscribers"] = summary["subscribers"]
        obs["lifetime_views"] = summary["lifetime_views"]
        if rows:
            total_v = sum(r["views"] for r in rows)
            total_eng = sum(r["likes"] + r["comments"] for r in rows)
            obs["engagement_rate_pct"] = round((total_eng / total_v * 100.0) if total_v > 0 else 0.0, 2)

    with open(METRICS_PATH, "w", encoding="utf-8", newline="\n") as f:
        json.dump(metrics, f, indent=2)
        f.write("\n")

    changed_files: list[str] = []
    if args.apply_workflows or args.force_profile:
        changed_files = update_workflow_crons(chosen_profile)

    report_md = write_timing_report(now_ist, summary, rows, chosen_profile, reason, changed_files, api_note)
    print(report_md)

    if args.push and changed_files:
        subprocess.run(["git", "add", "audience_metrics.json", *changed_files], cwd=ROOT, check=True)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if diff.returncode != 0:
            subprocess.run(
                ["git", "commit", "-m", f"chore: optimize @fifalife-suraj upload schedule ({chosen_profile})"],
                cwd=ROOT,
                check=True,
            )
            subprocess.run(["git", "push", "origin", "main"], cwd=ROOT, check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
