# @fifalife-suraj Automation Pipeline

Zero-cost, original football & FIFA quiz/record video pipeline designed for **`fifalife` (`@fifalife-suraj`)**, running on **1 GitHub account** via **GitHub Actions** + **FFmpeg** + **YouTube Data API v3**.

## Why This Pipeline Is Built This Way
* **100% Original Graphics & Audio:** Renders animated 9:16 Shorts (`1080x1920`) and 16:9 Long-form quizzes (`1920x1080`) using FFmpeg + original synthesized stadium audio beds + neural TTS (`edge-tts`), avoiding copyrighted broadcast clips and copyrighted background tracks.
* **Clean Metadata:** Uses concise titles, spaced hashtags, and educational descriptions (fixing unspaced transcript titles and empty descriptions).
* **Safe Default Privacy (`private`):** Newly created, unverified Google Cloud projects automatically restrict `videos.insert` API uploads to `private` mode until Google approves an official API compliance audit. Videos land safely in YouTube Studio as private drafts for one-click review/publish.

## Project Structure
* `data/episodes.json` — Curated football & FIFA quiz/record queue (Shorts + Long-form).
* `state/published.json` — Tracks uploaded episode IDs so nothing duplicates.
* `src/fifalife/` — Modular config, episode validation, audio synthesizer, FFmpeg renderer, and YouTube uploader.
* `scripts/auth_setup.py` — One-time local OAuth login helper to connect `@fifalife-suraj`.
* `scripts/run_pipeline.py` — Local & CI CLI entrypoint (`--dry-run` or `--upload`).
* `.github/workflows/automate-channel.yml` — Scheduled Mon/Wed/Fri + manual GitHub Actions workflow.

---

## Step-by-Step Setup to Connect `@fifalife-suraj`

### 1. Create 1 GitHub Repository (Zero Cost)
Push this folder to **one** repository under your single GitHub account (private repos include 2,000 free Linux Actions minutes/month; public repos are unmetered—never put `client_secret.json` or tokens into git).

### 2. Enable YouTube Data API v3 in Google Cloud Console
1. Sign in to [Google Cloud Console](https://console.cloud.google.com/) with the Google Account that owns **`@fifalife-suraj`**.
2. Create a new project (e.g. `fifalife-suraj-automation`).
3. Go to **APIs & Services → Library**, search **YouTube Data API v3**, and click **Enable**.
4. Go to **APIs & Services → OAuth consent screen**:
   * Choose **External** (or Testing mode), fill in app name/email, and add your own Google email under **Test users**.
5. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   * Application type: **Desktop app**.
   * Download the `client_secret_*.json` file locally (keep it outside the repo or ignored by `.gitignore`).

### 3. Generate Your Refresh Token Locally
Run once on your PC:
```bash
python scripts/auth_setup.py --client-secret C:\path\to\client_secret.json
```
When the browser opens:
* Sign in and **select the `fifalife` (`@fifalife-suraj`) channel** on the brand/channel picker.
* Confirm the terminal prints `Channel Handle: @fifalife-suraj`.
* Copy the three printed values (`YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`).

### 4. Add GitHub Repository Secrets
In your GitHub repo go to **Settings → Secrets and variables → Actions → New repository secret** and add:
* `YT_CLIENT_ID`
* `YT_CLIENT_SECRET`
* `YT_REFRESH_TOKEN`

### 5. Test and Run
* **Test locally (no upload):**
  ```bash
  python scripts/run_pipeline.py --format short --dry-run
  ```
* **Run in GitHub Actions:** Go to **Actions → Automate fifalife-suraj YouTube Channel → Run workflow** (try `dry_run: true` first to download and preview the MP4 artifact, then run with `dry_run: false`).

## Running Tests
```bash
python -m unittest discover -s tests -v
```
