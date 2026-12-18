"""Evaluates whether today's Shorts slot should run based on audience retention & response.

Reads audience_metrics.json (populated from live YouTube Analytics + live public XML feed checks).
Slots adapt to the active timing_profile in audience_metrics.json (default: global_football):
  - Slot 1 & Slot 2: always enabled (baseline 2 Shorts/day).
  - Slot 3: enabled ONLY when daily_shorts_mode == "3" OR
    ("auto" AND shorts_feed_avg_view_pct >= min_shorts_avg_view_pct AND engagement_rate_pct >= min_engagement_rate_pct).

Exits 0 and prints SHOULD_RUN=true|false (or returns boolean via evaluate_slot()).
"""
import argparse
import datetime
import json
import os
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
METRICS_PATH = os.path.join(ROOT, "audience_metrics.json")


def fetch_recent_public_count(channel_id: str) -> int | None:
    if not channel_id:
        return None
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        entries = root.findall("{http://www.w3.org/2005/Atom}entry")
        return len(entries)
    except Exception:
        return None


def detect_slot(utc_hour: int | None = None, profile: str = "global_football") -> int:
    if utc_hour is None:
        utc_hour = datetime.datetime.now(datetime.timezone.utc).hour
    if profile == "us_americas_peak":
        if 12 <= utc_hour < 20:
            return 1
        if utc_hour >= 21 or utc_hour < 2:
            return 2
        return 3
    if profile == "india_asia_peak":
        if 8 <= utc_hour < 13:
            return 1
        if 13 <= utc_hour < 16:
            return 2
        return 3
    # global_football default: 13:30 UTC (slot 1), 17:30 UTC (slot 2), 23:30 UTC (slot 3)
    if 10 <= utc_hour < 16:
        return 1
    if 16 <= utc_hour < 21:
        return 2
    return 3


def evaluate_slot(slot: int | None = None, force: bool = False) -> tuple[bool, str]:
    if force:
        return True, "Manual dispatch / forced run."
    if not os.path.exists(METRICS_PATH):
        return True, "No audience_metrics.json found — allowing run."

    with open(METRICS_PATH, encoding="utf-8") as f:
        data = json.load(f)

    mode = str(data.get("daily_shorts_mode", "auto")).lower()
    profile = str(data.get("timing_profile", "global_football"))
    if slot is None:
        slot = detect_slot(profile=profile)

    if slot in (1, 2):
        return True, f"Baseline slot {slot}/2 enabled (min 2 Shorts/day)."

    if mode == "2":
        return False, "daily_shorts_mode is locked to 2 Shorts/day; skipping 3rd slot."
    if mode == "3":
        return True, "daily_shorts_mode is set to 3 Shorts/day; running 3rd slot."

    rules = data.get("boost_rules", {})
    obs = data.get("observed_metrics", {})
    ret = float(obs.get("shorts_feed_avg_view_pct", 0.0))
    eng = float(obs.get("engagement_rate_pct", 0.0))
    min_ret = float(rules.get("min_shorts_avg_view_pct", 70.0))
    min_eng = float(rules.get("min_engagement_rate_pct", 4.0))

    pub_count = fetch_recent_public_count(data.get("channel_id", ""))
    pub_info = f" (public RSS entries: {pub_count})" if pub_count is not None else ""

    if ret >= min_ret and eng >= min_eng:
        return True, (
            f"Boost slot 3 UNLOCKED: Shorts retention {ret:.2f}% >= {min_ret:.1f}% "
            f"and engagement {eng:.2f}% >= {min_eng:.1f}%{pub_info}."
        )
    return False, (
        f"Adaptive hold at 2 Shorts/day: Shorts retention {ret:.2f}% vs {min_ret:.1f}% gate, "
        f"engagement {eng:.2f}% vs {min_eng:.1f}%{pub_info}. Skipping slot 3 to protect retention."
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", type=int, default=None, choices=[1, 2, 3])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    ok, reason = evaluate_slot(slot=args.slot, force=args.force)
    print(f"SHOULD_RUN={'true' if ok else 'false'}")
    print(f"REASON={reason}")
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"should_run={'true' if ok else 'false'}\n")


if __name__ == "__main__":
    main()
