"""Selects the next unposted topic from a topic bank JSON, renders either a Short or Long video,
uploads to @fifalife-suraj via YouTube Data API v3 when secrets exist, and updates permanent
duplicate-prevention records (state JSON + published_registry.json) without ever looping duplicates.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(ROOT, "published_registry.json")


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (title or "").lower())).strip()


def _load_registry(registry_path: str = REGISTRY_PATH) -> dict:
    if os.path.exists(registry_path):
        try:
            with open(registry_path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("records"), list):
                return data
        except Exception:
            pass
    return {
        "version": 1,
        "note": "Permanent duplicate-prevention and publish-verification ledger. NEVER delete or reset this file.",
        "records": [],
    }


def select_next_topic(bank: list[dict], done_ids: list[str], registry: dict) -> dict | None:
    published_ids = {r.get("topic_id") for r in registry.get("records", []) if r.get("topic_id")}
    published_titles = {_norm_title(r.get("yt_title", "")) for r in registry.get("records", []) if r.get("yt_title")}
    blocked_ids = set(done_ids) | published_ids
    pending = [
        t for t in bank
        if t["id"] not in blocked_ids and _norm_title(t.get("yt_title", "")) not in published_titles
    ]
    return pending[0] if pending else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="short", choices=["short", "long"])
    ap.add_argument("--bank", default=None)
    ap.add_argument("--state", default=None)
    ap.add_argument("--registry", default=REGISTRY_PATH)
    ap.add_argument("--channel-tag", default="")
    ap.add_argument("--offline-audio", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    bank_path = args.bank or os.path.join(
        ROOT, "long_topics_bank.json" if args.mode == "long" else "cloud_topics_bank.json"
    )
    state_path = args.state or os.path.join(
        ROOT, "long_topics_state.json" if args.mode == "long" else "cloud_topics_state.json"
    )

    with open(bank_path, encoding="utf-8") as f:
        bank = json.load(f)

    done_ids: list[str] = []
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            done_ids = json.load(f).get("done_ids", [])

    registry = _load_registry(args.registry)
    topic = select_next_topic(bank, done_ids, registry)
    if topic is None:
        print(
            f"ALL_TOPICS_PUBLISHED_REFUSING_DUPLICATE=true (mode={args.mode}). "
            f"Add fresh topics to {os.path.basename(bank_path)}."
        )
        sys.exit(2)

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d_%H%M")
    folder = "ready-to-upload-long" if args.mode == "long" else "ready-to-upload"
    prefix = f"{args.channel_tag}_" if args.channel_tag else ""
    out_dir = os.path.join(ROOT, folder, f"{prefix}{stamp}_{topic['id']}")
    os.makedirs(out_dir, exist_ok=True)

    cfg_path = os.path.join(out_dir, "config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(topic, f, ensure_ascii=False, indent=2)

    generator = "generate_long.py" if args.mode == "long" else "generate_short.py"
    out_name = "long_video.mp4" if args.mode == "long" else "short.mp4"
    gen_cmd = [sys.executable, os.path.join(ROOT, generator), "--config", cfg_path, "--out-dir", out_dir]
    if args.offline_audio:
        gen_cmd.append("--offline-audio")
    subprocess.run(gen_cmd, check=True)

    video_mp4 = os.path.join(out_dir, out_name)
    resolved_path = os.path.join(out_dir, "resolved_metadata.json")
    with open(resolved_path, encoding="utf-8") as f:
        meta = json.load(f)

    if (
        not args.dry_run
        and os.environ.get("YT_REFRESH_TOKEN")
        and os.environ.get("YT_CLIENT_ID")
        and os.environ.get("YT_CLIENT_SECRET")
    ):
        tags = ",".join(meta.get("tags", ["football", "fifa", "fifalife"]))
        upload_res_path = os.path.join(out_dir, ".uploaded.json")
        cmd = [
            sys.executable, os.path.join(ROOT, "upload_youtube.py"),
            "--video", video_mp4,
            "--title", meta["title"],
            "--description", meta["description"],
            "--tags", tags,
            "--category-id", str(meta.get("category_id", "17")),
            "--language", meta.get("lang", "en"),
            "--privacy", (os.environ.get("YT_PRIVACY") or "private").strip() or "private",
            "--result-json", upload_res_path,
        ]
        if meta.get("thumbnail_path") and os.path.exists(meta["thumbnail_path"]):
            cmd.extend(["--thumbnail", meta["thumbnail_path"]])
        subprocess.run(cmd, check=True)

        with open(upload_res_path, encoding="utf-8") as uf:
            up_res = json.load(uf)
        up_res["topic_id"] = topic["id"]
        up_res["mode"] = args.mode
        up_res["title"] = meta["title"]
        up_res["publish_verified"] = bool(up_res.get("video_id"))
        with open(upload_res_path, "w", encoding="utf-8") as uf:
            json.dump(up_res, uf, indent=2)

        if up_res.get("video_id"):
            registry["records"].append({
                "topic_id": topic["id"],
                "mode": args.mode,
                "yt_title": meta["title"],
                "youtube_video_id": up_res["video_id"],
                "youtube_url": up_res["url"],
                "privacy": up_res.get("privacy_status", "private"),
                "publish_verified": True,
                "verified_via": "youtube_videos_insert_api",
                "published_at_utc": up_res["verified_at_utc"],
            })
            with open(args.registry, "w", encoding="utf-8") as rf:
                json.dump(registry, rf, indent=2)
            done_ids.append(topic["id"])
            with open(state_path, "w", encoding="utf-8") as sf:
                json.dump({"done_ids": done_ids}, sf, indent=2)
    else:
        print(f"DRY_RUN_OR_NO_OAUTH_SECRETS: Rendered locally at {video_mp4} (state unchanged).")


if __name__ == "__main__":
    main()
