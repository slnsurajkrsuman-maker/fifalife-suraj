"""CLI entrypoint to render and optionally upload the next @fifalife-suraj episode."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from fifalife.config import (  # noqa: E402
    ALLOWED_PRIVACY_STATUSES,
    EPISODES_FILE,
    OUTPUT_DIR,
    PUBLISHED_STATE_FILE,
)
from fifalife.content import (  # noqa: E402
    build_youtube_metadata,
    get_published_ids,
    load_episodes,
    load_published_state,
    mark_published,
    pick_next_episode,
)
from fifalife.renderer import render_episode  # noqa: E402
from fifalife.youtube_uploader import (  # noqa: E402
    YouTubeOAuthConfig,
    build_youtube_service,
    upload_video,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render and optionally upload the next @fifalife-suraj video."
    )
    parser.add_argument(
        "--format",
        choices=("auto", "short", "long"),
        default="auto",
        help="Pick next unpublished episode matching format (default: auto).",
    )
    parser.add_argument(
        "--episode-id",
        default=None,
        help="Render a specific episode ID from data/episodes.json.",
    )
    parser.add_argument(
        "--episodes-file",
        type=Path,
        default=EPISODES_FILE,
        help="Path to episodes JSON queue.",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=PUBLISHED_STATE_FILE,
        help="Path to published state JSON file.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=OUTPUT_DIR,
        help="Directory for rendered video and metadata artifacts.",
    )
    parser.add_argument(
        "--audio-mode",
        choices=("auto", "offline", "tone"),
        default="auto",
        help="Speech synthesis mode: auto (edge-tts -> offline), offline, or tone.",
    )
    parser.add_argument(
        "--privacy",
        choices=ALLOWED_PRIVACY_STATUSES,
        default=os.environ.get("YT_PRIVACY_STATUS", "private"),
        help="YouTube upload privacyStatus (default: private for unverified Google Cloud apps).",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Render video and write metadata JSON locally without uploading.",
    )
    mode_group.add_argument(
        "--upload",
        action="store_true",
        help="Render video, upload to YouTube via OAuth env secrets, and update state file.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    episodes = load_episodes(args.episodes_file)
    state = load_published_state(args.state_file)
    published_ids = get_published_ids(state)

    episode = pick_next_episode(
        episodes=episodes,
        published_ids=published_ids,
        preferred_format=args.format,
        episode_id=args.episode_id,
    )
    metadata = build_youtube_metadata(episode)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    output_mp4 = args.output_dir / f"{episode.id}.mp4"
    meta_json = args.output_dir / f"{episode.id}.metadata.json"
    work_dir = args.output_dir / f"_work_{episode.id}"

    if work_dir.exists():
        shutil.rmtree(work_dir)

    print(f"Selected episode : {episode.id} ({episode.format})")
    print(f"Title            : {metadata['title']}")

    render_info = render_episode(
        episode=episode,
        output_mp4=output_mp4,
        work_dir=work_dir,
        audio_mode=args.audio_mode,
    )
    meta_json.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    shutil.rmtree(work_dir, ignore_errors=True)

    print(f"Rendered MP4     : {output_mp4}")
    print(
        f"Stream check     : {render_info['width']}x{render_info['height']} "
        f"{render_info['video_codec']}/{render_info['audio_codec']} "
        f"({render_info['duration']:.2f}s, audio={render_info['audio_engines']})"
    )

    if not args.upload:
        print("Dry-run complete. Skipped YouTube upload and state update.")
        return 0

    oauth_config = YouTubeOAuthConfig.from_env()
    youtube_service = build_youtube_service(oauth_config)
    response = upload_video(
        youtube_service=youtube_service,
        video_path=output_mp4,
        metadata=metadata,
        privacy_status=args.privacy,
    )
    video_id = response["id"]
    mark_published(
        path=args.state_file,
        episode=episode,
        video_id=video_id,
        privacy_status=args.privacy,
    )
    print(f"Uploaded video ID: {video_id} (privacy={args.privacy})")
    print(f"Watch URL        : https://www.youtube.com/watch?v={video_id}")
    if args.privacy == "private":
        print("Note: Open YouTube Studio to review and publish when ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
