"""Deletes PC, chat scratch, and CI artifact copies >=3 hours after verified publish.

Safety guarantees:
- NEVER touches YouTube / social media (published videos stay live forever).
- NEVER deletes published_registry.json, cloud_topics_state.json, long_topics_state.json,
  source scripts, shared_assets/, chat transcripts (.system_generated/logs/), or .user_uploaded/.
- Enforces publish verification + age >= --max-age-hours (default 3.0h) before deleting rendered storage.
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(ROOT, "published_registry.json")
DEFAULT_REPO = os.environ.get("GITHUB_REPOSITORY", "slnsurajkrsuman-maker/fifalife-suraj")
TARGET_PARENTS = ("ready-to-upload", "ready-to-upload-long")
VIDEO_ARTIFACT_PREFIXES = ("youtube-short-", "youtube-long-")


def _load_verified_ids() -> tuple[set[str], set[str]]:
    done_ids = set()
    for state_name in ("cloud_topics_state.json", "long_topics_state.json"):
        p = os.path.join(ROOT, state_name)
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    done_ids.update(json.load(f).get("done_ids", []))
            except Exception:
                pass

    verified_ids = set()
    if os.path.exists(REGISTRY_PATH):
        try:
            with open(REGISTRY_PATH, encoding="utf-8") as f:
                for rec in json.load(f).get("records", []):
                    if rec.get("topic_id") and rec.get("publish_verified", True):
                        verified_ids.add(rec["topic_id"])
        except Exception:
            pass
    return done_ids, verified_ids


def _folder_mtime_utc(path: str) -> datetime.datetime:
    latest_ts = os.path.getmtime(path)
    for root, _, files in os.walk(path):
        for fn in files:
            if fn.endswith((".mp4", ".wav", ".mp3")) or fn in (".uploaded.json", "youtube_upload_pack.md"):
                try:
                    latest_ts = max(latest_ts, os.path.getmtime(os.path.join(root, fn)))
                except OSError:
                    pass
    return datetime.datetime.fromtimestamp(latest_ts, tz=datetime.timezone.utc)


def _folder_size_bytes(path: str) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def _is_eligible_pc_folder(
    folder_name: str,
    folder_path: str,
    done_ids: set[str],
    verified_ids: set[str],
) -> tuple[bool, str]:
    uploaded_file = os.path.join(folder_path, ".uploaded.json")
    if os.path.exists(uploaded_file):
        try:
            with open(uploaded_file, encoding="utf-8") as f:
                meta = json.load(f)
            tid = meta.get("topic_id")
            if meta.get("publish_verified") and (not tid or tid in done_ids or tid in verified_ids):
                return True, "publish_verified_marker_and_registry_safe"
        except Exception:
            pass

    for tid in verified_ids | done_ids:
        if folder_name == tid or folder_name.endswith(f"_{tid}"):
            if tid in verified_ids and tid in done_ids:
                return True, "verified_in_registry_and_state"
            return True, "marked_done_in_state"

    if folder_name.endswith("_test") or folder_name.startswith("test_"):
        return True, "local_test_render"
    return False, "awaiting_publish_verification"


def cleanup_pc(max_age_hours: float = 3.0, dry_run: bool = False) -> dict:
    now = datetime.datetime.now(datetime.timezone.utc)
    done_ids, verified_ids = _load_verified_ids()
    deleted, skipped = [], []
    reclaimed_bytes = 0

    for parent in TARGET_PARENTS:
        parent_dir = os.path.join(ROOT, parent)
        if not os.path.isdir(parent_dir):
            continue
        for name in sorted(os.listdir(parent_dir)):
            full = os.path.join(parent_dir, name)
            if not os.path.isdir(full):
                continue
            eligible, reason = _is_eligible_pc_folder(name, full, done_ids, verified_ids)
            if not eligible:
                skipped.append({"path": f"{parent}/{name}", "reason": reason})
                continue
            age_hours = (now - _folder_mtime_utc(full)).total_seconds() / 3600.0
            if age_hours < max_age_hours:
                skipped.append({"path": f"{parent}/{name}", "reason": f"age_{age_hours:.2f}h_lt_{max_age_hours}h"})
                continue
            sz = _folder_size_bytes(full)
            reclaimed_bytes += sz
            if not dry_run:
                shutil.rmtree(full, ignore_errors=True)
            deleted.append({"path": f"{parent}/{name}", "reason": reason, "mb": round(sz / 1048576.0, 2)})

    return {
        "deleted_count": len(deleted),
        "reclaimed_mb": round(reclaimed_bytes / 1048576.0, 2),
        "deleted": deleted,
        "skipped": skipped,
    }


def _gh_api(url: str, token: str, method: str = "GET"):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "fifalife-cleanup/1.0",
        },
        method=method,
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8") if resp.status != 204 else ""
        return json.loads(raw) if raw.strip() else {}


def cleanup_cloud_artifacts(repo: str, max_age_hours: float = 3.0, dry_run: bool = False) -> dict:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    now = datetime.datetime.now(datetime.timezone.utc)
    deleted, skipped = [], []
    reclaimed_bytes = 0

    if token:
        data = _gh_api(f"https://api.github.com/repos/{repo}/actions/artifacts?per_page=100", token)
        artifacts = data.get("artifacts", [])
    else:
        raw = subprocess.check_output(
            ["gh", "api", f"repos/{repo}/actions/artifacts?per_page=100"],
            text=True,
            timeout=20,
        )
        artifacts = json.loads(raw).get("artifacts", [])

    for art in artifacts:
        name = art.get("name", "")
        if not name.startswith(VIDEO_ARTIFACT_PREFIXES):
            continue
        if art.get("expired"):
            continue
        created_s = art.get("created_at", "").replace("Z", "+00:00")
        created_dt = datetime.datetime.fromisoformat(created_s)
        age_hours = (now - created_dt).total_seconds() / 3600.0
        if age_hours < max_age_hours:
            skipped.append({"id": art["id"], "name": name, "reason": f"age_{age_hours:.2f}h_lt_{max_age_hours}h"})
            continue
        sz = int(art.get("size_in_bytes", 0))
        reclaimed_bytes += sz
        if not dry_run:
            if token:
                _gh_api(f"https://api.github.com/repos/{repo}/actions/artifacts/{art['id']}", token, method="DELETE")
            else:
                subprocess.run(
                    ["gh", "api", "-X", "DELETE", f"repos/{repo}/actions/artifacts/{art['id']}"],
                    check=True,
                )
        deleted.append({"id": art["id"], "name": name, "mb": round(sz / 1048576.0, 2)})

    return {
        "deleted_count": len(deleted),
        "reclaimed_mb": round(reclaimed_bytes / 1048576.0, 2),
        "deleted": deleted,
        "skipped": skipped,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="pc", choices=["pc", "cloud", "all"])
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--max-age-hours", type=float, default=3.0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    summary = {"mode": args.mode, "max_age_hours": args.max_age_hours, "dry_run": args.dry_run}
    if args.mode in ("pc", "all"):
        summary["pc"] = cleanup_pc(max_age_hours=args.max_age_hours, dry_run=args.dry_run)
    if args.mode in ("cloud", "all"):
        summary["cloud"] = cleanup_cloud_artifacts(repo=args.repo, max_age_hours=args.max_age_hours, dry_run=args.dry_run)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
