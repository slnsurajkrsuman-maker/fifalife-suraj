"""Channel progress reporter and failure alarm monitor for @fifalife-suraj.

Supports two execution modes:
1. --mode cloud-report: Runs inside GitHub Actions (using GITHUB_TOKEN) to inspect
   recent workflow runs, open failure issues, YouTube public RSS, and topic queues;
   writes progress_reports/YYYY-MM-DD.md + latest_status.md, and opens a GitHub
   [FAILURE ALERT] Issue if any workflow failed or a queue needs attention.
2. --mode local-alarm: Runs on Windows to summarize today's progress, verify workflow
   health, and emit a console alert when any failure is detected.
"""
import argparse
import datetime
import json
import os
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPO = os.environ.get("GITHUB_REPOSITORY", "slnsurajkrsuman-maker/fifalife-suraj")
CHANNEL_ID = "UCtA_SV-25hvz4p0P-YD2wPA"
CHANNEL_HANDLE = "@fifalife-suraj"
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def ist_now() -> datetime.datetime:
    return datetime.datetime.now(IST)


def _http_json(url: str, token: str | None = None, method: str = "GET", payload: dict | None = None):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "fifalife-monitor/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def fetch_github_status(repo: str, token: str | None) -> tuple[list[dict], list[dict], str | None]:
    if token:
        try:
            runs_res = _http_json(f"https://api.github.com/repos/{repo}/actions/runs?per_page=15", token)
            issues_res = _http_json(f"https://api.github.com/repos/{repo}/issues?state=open&per_page=15", token)
            runs = runs_res.get("workflow_runs", [])
            issues = [i for i in issues_res if "pull_request" not in i]
            return runs, issues, None
        except Exception as exc:
            return [], [], f"GitHub REST API check failed: {exc}"

    try:
        runs_raw = subprocess.check_output(
            [
                "gh", "run", "list", "--repo", repo, "--limit", "15",
                "--json", "databaseId,workflowName,status,conclusion,createdAt,url,event",
            ],
            text=True,
            timeout=15,
        )
        issues_raw = subprocess.check_output(
            [
                "gh", "issue", "list", "--repo", repo, "--state", "open",
                "--limit", "15", "--json", "number,title,url,createdAt",
            ],
            text=True,
            timeout=15,
        )
        runs = [
            {
                "id": r.get("databaseId"),
                "name": r.get("workflowName"),
                "status": r.get("status"),
                "conclusion": r.get("conclusion"),
                "created_at": r.get("createdAt"),
                "html_url": r.get("url"),
                "event": r.get("event"),
            }
            for r in json.loads(runs_raw)
        ]
        issues = [
            {
                "number": i.get("number"),
                "title": i.get("title"),
                "html_url": i.get("url"),
                "created_at": i.get("createdAt"),
            }
            for i in json.loads(issues_raw)
        ]
        return runs, issues, None
    except Exception as exc:
        return [], [], f"Local gh CLI check unavailable: {exc}"


def fetch_youtube_rss(channel_id: str) -> tuple[list[dict], str | None]:
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
        entries = []
        for entry in root.findall("a:entry", ns)[:8]:
            vid_el = entry.find("yt:videoId", ns)
            title_el = entry.find("a:title", ns)
            pub_el = entry.find("a:published", ns)
            entries.append({
                "video_id": vid_el.text if vid_el is not None else "",
                "title": title_el.text if title_el is not None else "",
                "published": pub_el.text if pub_el is not None else "",
            })
        return entries, None
    except Exception as exc:
        return [], f"YouTube RSS fetch error: {exc}"


def inspect_local_queues() -> dict:
    def _load(name: str, default):
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            return default
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    cb = _load("cloud_topics_bank.json", [])
    cs = _load("cloud_topics_state.json", {"done_ids": []})
    lb = _load("long_topics_bank.json", [])
    ls = _load("long_topics_state.json", {"done_ids": []})
    metrics = _load("audience_metrics.json", {})
    registry = _load("published_registry.json", {"records": []})

    done_s = set(cs.get("done_ids", []))
    done_l = set(ls.get("done_ids", []))
    for rec in registry.get("records", []):
        tid = rec.get("topic_id")
        if not tid:
            continue
        if rec.get("mode") == "long":
            done_l.add(tid)
        else:
            done_s.add(tid)

    rem_s = [t for t in cb if t.get("id") not in done_s]
    rem_l = [t for t in lb if t.get("id") not in done_l]
    obs = metrics.get("observed_metrics", {})
    rules = metrics.get("boost_rules", {})
    ret = float(obs.get("shorts_feed_avg_view_pct", 0.0))
    eng = float(obs.get("engagement_rate_pct", 0.0))
    gate_ret = float(rules.get("min_shorts_avg_view_pct", 70.0))
    mode = "3/day BOOST" if (ret >= gate_ret and eng >= float(rules.get("min_engagement_rate_pct", 4.0))) else "2/day HOLD"

    return {
        "shorts_remaining": len(rem_s),
        "longs_remaining": len(rem_l),
        "next_short_id": rem_s[0]["id"] if rem_s else None,
        "next_long_id": rem_l[0]["id"] if rem_l else None,
        "shorts_retention_pct": ret,
        "gate_retention_pct": gate_ret,
        "engagement_rate_pct": eng,
        "adaptive_mode": mode,
        "registry_count": len(registry.get("records", [])),
    }


def evaluate_health(runs: list[dict], issues: list[dict], queues: dict, gh_err: str | None) -> tuple[str, list[str], list[str]]:
    alarms: list[str] = []
    warnings: list[str] = []

    if gh_err:
        warnings.append(gh_err)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    recent_cutoff = now_utc - datetime.timedelta(hours=26)
    latest_by_wf: dict[str, dict] = {}
    recent_runs = []

    for r in runs:
        ts_str = (r.get("created_at") or "").replace("Z", "+00:00")
        try:
            dt = datetime.datetime.fromisoformat(ts_str)
        except Exception:
            dt = now_utc
        wf = r.get("name", "unknown")
        if wf not in latest_by_wf:
            latest_by_wf[wf] = r
        if dt >= recent_cutoff:
            recent_runs.append(r)

    completed_today_ist = 0
    today_ist = ist_now().date()
    for r in recent_runs:
        ts_str = (r.get("created_at") or "").replace("Z", "+00:00")
        try:
            dt_ist = datetime.datetime.fromisoformat(ts_str).astimezone(IST).date()
        except Exception:
            dt_ist = today_ist
        if dt_ist == today_ist and r.get("status") == "completed" and r.get("conclusion") == "success":
            if "Shorts" in (r.get("name") or "") or "Long" in (r.get("name") or ""):
                completed_today_ist += 1

    for wf, latest in latest_by_wf.items():
        if latest.get("status") == "completed" and latest.get("conclusion") not in ("success", "skipped", None):
            alarms.append(
                f"Latest workflow **{wf}** ended with `{latest.get('conclusion')}` (run {latest.get('id')})."
            )

    for iss in issues:
        title = iss.get("title", "")
        if "FAILURE ALERT" in title or "FAILED" in title.upper():
            alarms.append(f"Open GitHub failure issue #{iss.get('number')}: {title}")

    if queues["shorts_remaining"] <= 3:
        alarms.append(f"Shorts queue critically low: only {queues['shorts_remaining']} topics left!")
    if queues["longs_remaining"] <= 1:
        warnings.append(f"Long video queue low: only {queues['longs_remaining']} topics left.")

    status = "ALARM" if alarms else ("WARN" if warnings else "OK")
    return status, alarms, warnings


def build_report_markdown(
    now_ist: datetime.datetime,
    status: str,
    alarms: list[str],
    warnings: list[str],
    runs: list[dict],
    rss_entries: list[dict],
    queues: dict,
) -> str:
    today_ist = now_ist.date()
    completed_today = 0
    for r in runs:
        ts_str = (r.get("created_at") or "").replace("Z", "+00:00")
        try:
            dt_ist = datetime.datetime.fromisoformat(ts_str).astimezone(IST).date()
        except Exception:
            continue
        if dt_ist == today_ist and r.get("status") == "completed" and r.get("conclusion") == "success":
            if "Shorts" in (r.get("name") or "") or "Long" in (r.get("name") or ""):
                completed_today += 1

    lines = [
        f"# `{CHANNEL_HANDLE}` Daily Progress & Alarm Report",
        f"- **Checked:** {now_ist.strftime('%Y-%m-%d %H:%M IST')}",
        f"- **Overall Status:** **{status}**",
        (
            f"- **Adaptive Shorts Mode:** `{queues['adaptive_mode']}` "
            f"(Shorts retention `{queues['shorts_retention_pct']:.2f}%` vs `{queues['gate_retention_pct']:.1f}%` gate, "
            f"engagement `{queues['engagement_rate_pct']:.2f}%`)"
        ),
        f"- **Completed Today (IST):** `{completed_today}` upload workflow runs",
        (
            f"- **Queue Depth:** `{queues['shorts_remaining']}` Shorts left (next: `{queues['next_short_id']}`) | "
            f"`{queues['longs_remaining']}` Longs left (next: `{queues['next_long_id']}`) | "
            f"`{queues['registry_count']}` verified uploads in `published_registry.json`"
        ),
        "",
        "## Alarms & Warnings",
    ]
    if not alarms and not warnings:
        lines.append("- No workflow failures or critical alarms detected.")
    for a in alarms:
        lines.append(f"- **ALARM:** {a}")
    for w in warnings:
        lines.append(f"- **Warning:** {w}")

    lines.extend(["", "## Recent Workflow Runs"])
    if not runs:
        lines.append("- No workflow runs available.")
    for r in runs[:8]:
        lines.append(
            f"- `{r.get('name')}` — status=`{r.get('status')}`, conclusion=`{r.get('conclusion')}`, at=`{r.get('created_at')}`"
        )

    lines.extend(["", "## Latest Public YouTube Feed Entries"])
    if not rss_entries:
        lines.append("- No public RSS feed entries fetched.")
    for ent in rss_entries[:5]:
        lines.append(f"- `{ent['video_id']}` — {ent['title']} ({ent['published']})")

    return "\n".join(lines) + "\n"


def maybe_open_github_issue(repo: str, token: str | None, status: str, alarms: list[str], report_md: str):
    if status != "ALARM" or not token:
        return
    today = ist_now().strftime("%Y-%m-%d")
    title = f"[FAILURE ALERT] fifalife-suraj Daily Monitor {today}"
    try:
        existing = _http_json(f"https://api.github.com/repos/{repo}/issues?state=open&per_page=20", token)
        for iss in existing:
            if iss.get("title") == title:
                return
        _http_json(
            f"https://api.github.com/repos/{repo}/issues",
            token,
            method="POST",
            payload={"title": title, "body": report_md},
        )
    except Exception as exc:
        print(f"Warning: could not open GitHub alert issue: {exc}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="cloud-report", choices=["cloud-report", "local-alarm"])
    ap.add_argument("--repo", default=DEFAULT_REPO)
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    runs, issues, gh_err = fetch_github_status(args.repo, token)
    rss_entries, rss_err = fetch_youtube_rss(CHANNEL_ID)
    queues = inspect_local_queues()
    status, alarms, warnings = evaluate_health(runs, issues, queues, gh_err)
    if rss_err:
        warnings.append(rss_err)

    now = ist_now()
    report_md = build_report_markdown(now, status, alarms, warnings, runs, rss_entries, queues)

    reports_dir = os.path.join(ROOT, "progress_reports")
    os.makedirs(reports_dir, exist_ok=True)
    dated_path = os.path.join(reports_dir, f"{now.strftime('%Y-%m-%d')}.md")
    latest_path = os.path.join(reports_dir, "latest_status.md")
    with open(dated_path, "w", encoding="utf-8") as f:
        f.write(report_md)
    with open(latest_path, "w", encoding="utf-8") as f:
        f.write(report_md)

    if args.mode == "cloud-report":
        maybe_open_github_issue(args.repo, token, status, alarms, report_md)

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"alarm_status={status}\n")

    print(report_md)
    if args.mode == "local-alarm" and status == "ALARM":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
