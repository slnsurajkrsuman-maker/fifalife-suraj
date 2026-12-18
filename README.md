# `@fifalife-suraj` (`fifalife`) Cloud Automation

Football & FIFA Shorts + Long-Form Documentary/Quiz automation matching the 4-workflow architecture of `@unsolvedscience_suraj` and `@TheWealthLab-Suraj`.

## Architecture (Parity with Your Other 2 Channels)
* **Daily Shorts (`daily_shorts.yml`):** 2 US/Global Prime-Time Shorts/day (`15:15 UTC`, `00:15 UTC`), plus an adaptive 3rd slot (`03:15 UTC`) unlocked automatically by `performance_gate.py` once Shorts retention reaches `>= 70%` and engagement `>= 4%`.
* **Alternate-Day Longs (`alternate_long.yml`):** Tue/Thu/Sat (`22:45 UTC`) 1080p Football History/Records documentaries (`generate_long.py`) with word-highlighted `.ass` captions, `-14 LUFS` mastered audio (`hk_audio.py`), chapters, and `1280x720` `thumbnail.jpg`.
* **Daily Progress & Failure Monitor (`daily_progress_report.yml`):** `check_channel_alarm.py` inspects GitHub Actions health, YouTube RSS (`UCtA_SV-25hvz4p0P-YD2wPA`), and queue depths, writing `progress_reports/YYYY-MM-DD.md` + `latest_status.md` and opening GitHub `[FAILURE ALERT]` issues on failures.
* **Auto-Clean Storage (`cleanup_published_storage.yml`):** `cleanup_published_storage.py` deletes CI artifacts and aged local folders `>= 3h` after verified upload while preserving `published_registry.json`.

## Local Render Test
```powershell
python cloud_run_next.py --mode short --dry-run --offline-audio
python cloud_run_next.py --mode long --dry-run --offline-audio
python -m unittest discover -s tests -v
```

## Connecting `@fifalife-suraj` & GitHub
1. Put `client_secret.json` (from Google Cloud Console with **YouTube Data API v3** enabled) inside this folder (gitignored).
2. Run OAuth setup and sync secrets to your GitHub repo:
   ```powershell
   python upload_youtube.py --auth-only --reauth --client-secrets client_secret.json --sync-gh-repo <owner>/<repo>
   ```
   Choose **`fifalife` (`@fifalife-suraj`)** on the Google consent screen so `UCtA_SV-25hvz4p0P-YD2wPA` is verified.
3. Optional: Once your Google Cloud OAuth app is audited/in production, set GitHub Repository Variable `YT_PRIVACY=public` (defaults safely to `private` until audited).
