"""Unit and FFmpeg rendering integration tests for fifalife-suraj automation."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from fifalife.config import EPISODES_FILE, FORMAT_SPECS, find_font_path  # noqa: E402
from fifalife.content import (  # noqa: E402
    Episode,
    Scene,
    build_youtube_metadata,
    get_published_ids,
    load_episodes,
    load_published_state,
    mark_published,
    pick_next_episode,
    validate_episode,
)
from fifalife.renderer import render_episode, wrap_text  # noqa: E402
from fifalife.youtube_uploader import build_insert_body, upload_video  # noqa: E402


class TestEpisodeContentAndState(unittest.TestCase):
    def test_starter_episodes_queue_is_valid(self) -> None:
        episodes = load_episodes(EPISODES_FILE)
        self.assertGreaterEqual(len(episodes), 8)
        formats = {ep.format for ep in episodes}
        self.assertIn("short", formats)
        self.assertIn("long", formats)

    def test_rejects_smashed_hashtags_in_title(self) -> None:
        bad_raw = {
            "id": "bad-title",
            "format": "short",
            "kind": "fact",
            "title": "Amazing goal#football#shorts",
            "summary": "Summary",
            "tags": ["football"],
            "scenes": [
                {
                    "role": "hook",
                    "badge": "HOOK",
                    "headline": "Goal",
                    "body": "Body",
                    "narration": "Great goal.",
                }
            ],
        }
        with self.assertRaises(ValueError):
            validate_episode(bad_raw)

    def test_pick_next_and_mark_published(self) -> None:
        episodes = load_episodes(EPISODES_FILE)
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "published.json"
            state = load_published_state(state_path)
            self.assertEqual(get_published_ids(state), set())

            first_short = pick_next_episode(episodes, set(), preferred_format="short")
            self.assertEqual(first_short.format, "short")

            mark_published(state_path, first_short, video_id="vid123", privacy_status="private")
            updated_state = load_published_state(state_path)
            published_ids = get_published_ids(updated_state)
            self.assertIn(first_short.id, published_ids)

            second_short = pick_next_episode(episodes, published_ids, preferred_format="short")
            self.assertNotEqual(second_short.id, first_short.id)

            long_ep = pick_next_episode(episodes, published_ids, preferred_format="long")
            self.assertEqual(long_ep.format, "long")

    def test_youtube_metadata_has_spaced_hashtags_and_disclaimer(self) -> None:
        episodes = load_episodes(EPISODES_FILE)
        meta = build_youtube_metadata(episodes[0])
        self.assertLessEqual(len(meta["title"]), 100)
        self.assertIn("#football", meta["description"])
        self.assertIn("educational and entertainment", meta["description"])


class TestRendererAndFFmpeg(unittest.TestCase):
    def test_font_and_word_wrap(self) -> None:
        font = find_font_path()
        self.assertTrue(font.is_file())
        wrapped = wrap_text("Kylian Mbappe holds the all-time World Cup goal record", 20)
        for line in wrapped.splitlines():
            self.assertLessEqual(len(line), 20)

    def test_real_ffmpeg_render_short_mp4(self) -> None:
        episode = Episode(
            id="test-render-short",
            format="short",
            kind="quiz",
            title="Test Football Quiz Short",
            summary="Test summary.",
            tags=("football", "fifa"),
            scenes=(
                Scene(
                    role="hook",
                    badge="QUIZ",
                    headline="Who Scored 22 World Cup Goals?",
                    body="Broken in the 2026 FIFA World Cup.",
                    narration="Who scored 22 World Cup goals?",
                    min_duration=1.2,
                ),
                Scene(
                    role="reveal",
                    badge="ANSWER",
                    headline="Kylian Mbappe",
                    body="22 goals in 22 matches.",
                    narration="Kylian Mbappe.",
                    min_duration=1.2,
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out_mp4 = tmp_dir / "out.mp4"
            work_dir = tmp_dir / "work"
            info = render_episode(
                episode=episode,
                output_mp4=out_mp4,
                work_dir=work_dir,
                audio_mode="tone",
            )
            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 10_000)
            self.assertEqual(info["width"], FORMAT_SPECS["short"].width)
            self.assertEqual(info["height"], FORMAT_SPECS["short"].height)
            self.assertEqual(info["video_codec"], "h264")
            self.assertEqual(info["audio_codec"], "aac")
            self.assertGreaterEqual(float(info["duration"]), 2.0)


class TestYouTubeUploader(unittest.TestCase):
    def test_insert_body_defaults_to_private_sports(self) -> None:
        body = build_insert_body(
            {"title": "Test Title", "description": "Test Desc", "tags": ["football"]},
            privacy_status="private",
        )
        self.assertEqual(body["snippet"]["categoryId"], "17")
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertFalse(body["status"]["selfDeclaredMadeForKids"])

    def test_upload_video_calls_resumable_insert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            video_file = Path(tmp) / "sample.mp4"
            video_file.write_bytes(b"fake-mp4-bytes")

            fake_request = MagicMock()
            fake_request.next_chunk.return_value = (None, {"id": "yt_abc_123"})
            fake_youtube = MagicMock()
            fake_youtube.videos.return_value.insert.return_value = fake_request

            resp = upload_video(
                youtube_service=fake_youtube,
                video_path=video_file,
                metadata={"title": "Title", "description": "Desc", "tags": ["fifa"]},
                privacy_status="private",
            )
            self.assertEqual(resp["id"], "yt_abc_123")
            fake_youtube.videos.return_value.insert.assert_called_once()


if __name__ == "__main__":
    unittest.main()
