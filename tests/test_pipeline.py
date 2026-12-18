"""Unit and FFmpeg rendering integration tests for @fifalife-suraj automation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import audience_timing_optimizer as opt_mod  # noqa: E402
import check_channel_alarm as alarm_mod  # noqa: E402
import cleanup_published_storage as cleanup_mod  # noqa: E402
import cloud_run_next as runner_mod  # noqa: E402
import generate_long as long_gen  # noqa: E402
import generate_short as short_gen  # noqa: E402
import performance_gate as gate_mod  # noqa: E402
import upload_youtube as uploader_mod  # noqa: E402
from fifalife.renderer import probe_video_streams  # noqa: E402


class TestTopicBanksAndDuplicatePrevention(unittest.TestCase):
    def test_cloud_and_long_topic_banks_valid(self) -> None:
        shorts = json.loads((PROJECT_ROOT / "cloud_topics_bank.json").read_text(encoding="utf-8"))
        longs = json.loads((PROJECT_ROOT / "long_topics_bank.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(shorts), 28)
        self.assertGreaterEqual(len(longs), 8)

        scenes_dir = PROJECT_ROOT / "shared_assets" / "football_scenes"
        seen_ids: set[str] = set()
        seen_titles: set[str] = set()

        for item in shorts:
            self.assertNotIn(item["id"], seen_ids)
            self.assertNotIn(item["yt_title"], seen_titles)
            seen_ids.add(item["id"])
            seen_titles.add(item["yt_title"])
            self.assertEqual(item["category_id"], "17")
            self.assertLessEqual(len(item["yt_title"]), 100)
            self.assertEqual(
                set(item["beats"].keys()),
                {"hook", "setup", "escalate", "panic", "twist", "cta"},
            )
            for img in item.get("p1_imgs", []) + item.get("p2_imgs", []):
                self.assertTrue((scenes_dir / img).is_file(), f"Missing scene image {img}")

        for item in longs:
            self.assertNotIn(item["id"], seen_ids)
            self.assertNotIn(item["yt_title"], seen_titles)
            seen_ids.add(item["id"])
            seen_titles.add(item["yt_title"])
            self.assertEqual(item["category_id"], "17")
            self.assertLessEqual(len(item["yt_title"]), 100)
            self.assertGreaterEqual(len(item["segments"]), 5)
            self.assertIn("{CHAPTERS}", item["yt_description"])
            self.assertTrue((scenes_dir / item["thumbnail_img"]).is_file())
            for seg in item["segments"]:
                self.assertTrue((scenes_dir / seg["img"]).is_file(), f"Missing scene image {seg['img']}")

    def test_select_next_topic_skips_done_and_registry(self) -> None:
        bank = [
            {"id": "t1", "yt_title": "First Topic"},
            {"id": "t2", "yt_title": "Second Topic"},
            {"id": "t3", "yt_title": "Third Topic"},
        ]
        registry = {"records": [{"topic_id": "t2", "yt_title": "Second Topic"}]}
        chosen = runner_mod.select_next_topic(bank, ["t1"], registry)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["id"], "t3")


class TestPerformanceGateAndMonitor(unittest.TestCase):
    def test_gate_allows_baseline_and_holds_slot3_below_70(self) -> None:
        ok1, _ = gate_mod.evaluate_slot(slot=1, force=False)
        ok2, _ = gate_mod.evaluate_slot(slot=2, force=False)
        ok3, reason3 = gate_mod.evaluate_slot(slot=3, force=False)
        ok3_forced, _ = gate_mod.evaluate_slot(slot=3, force=True)
        self.assertTrue(ok1)
        self.assertTrue(ok2)
        self.assertFalse(ok3)
        self.assertIn("2 Shorts/day", reason3)
        self.assertTrue(ok3_forced)
        self.assertEqual(gate_mod.detect_slot(13, profile="global_football"), 1)
        self.assertEqual(gate_mod.detect_slot(17, profile="global_football"), 2)
        self.assertEqual(gate_mod.detect_slot(23, profile="global_football"), 3)

    def test_audience_timing_optimizer_selects_top_bucket(self) -> None:
        rows = [
            {"utc_hour": 14, "views": 800, "engagement_pct": 8.0},
            {"utc_hour": 15, "views": 700, "engagement_pct": 6.0},
            {"utc_hour": 17, "views": 900, "engagement_pct": 7.0},
            {"utc_hour": 23, "views": 120, "engagement_pct": 2.0},
            {"utc_hour": 1, "views": 90, "engagement_pct": 1.0},
        ]
        profile, _ = opt_mod.choose_best_profile(rows, current_profile="us_americas_peak")
        self.assertEqual(profile, "global_football")

    def test_alarm_queue_inspection(self) -> None:
        q = alarm_mod.inspect_local_queues()
        self.assertGreaterEqual(q["shorts_remaining"], 10)
        self.assertGreaterEqual(q["longs_remaining"], 2)
        self.assertEqual(q["adaptive_mode"], "2/day HOLD")

    def test_cleanup_eligibility_requires_verification(self) -> None:
        with tempfile.TemporaryDirectory() as empty_dir:
            eligible_unverified, reason = cleanup_mod._is_eligible_pc_folder(
                "2026-12-18_fl_unverified",
                empty_dir,
                done_ids=set(),
                verified_ids=set(),
            )
            self.assertFalse(eligible_unverified)
            self.assertEqual(reason, "awaiting_publish_verification")

            eligible_verified, _ = cleanup_mod._is_eligible_pc_folder(
                "2026-12-18_fl_mbappe_22_wc_goals",
                empty_dir,
                done_ids={"fl_mbappe_22_wc_goals"},
                verified_ids={"fl_mbappe_22_wc_goals"},
            )
            self.assertTrue(eligible_verified)


class TestShortAndLongFFmpegRenders(unittest.TestCase):
    def test_render_short_offline_mp4(self) -> None:
        cfg = {
            "id": "unit_short",
            "lang": "en",
            "scenes_dir": "football_scenes",
            "seed": 11,
            "hook_pill": "WORLD CUP TEST",
            "setup_pill": "2026 RECORD",
            "escalate_pill": "22 GOALS",
            "panic_pill": "LOCK IT IN",
            "twist_kicker": "ANSWER",
            "twist_main": "KYLIAN MBAPPE",
            "cta_kicker": "COMMENT BELOW",
            "cta_main": "Subscribe to @fifalife-suraj",
            "yt_title": "Test Football Short",
            "yt_description": "Test description #football #shorts",
            "yt_tags": ["football", "fifa"],
            "beats": {
                "hook": {"text": "Who leads the World Cup?"},
                "setup": {"text": "Twenty-two goals in 2026."},
                "escalate": {"text": "Three World Cups played."},
                "panic": {"text": "Lock in your answer."},
                "twist": {"text": "Kylian Mbappe."},
                "cta": {"text": "Subscribe to fifalife."},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_path = tmp_dir / "cfg.json"
            out_dir = tmp_dir / "out"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

            import asyncio

            mp4_path, meta_path = asyncio.run(
                short_gen.run_pipeline(str(cfg_path), str(out_dir), offline=True)
            )
            self.assertTrue(os.path.isfile(mp4_path))
            self.assertTrue(os.path.isfile(meta_path))
            info = probe_video_streams(Path(mp4_path))
            self.assertEqual(info["width"], 1080)
            self.assertEqual(info["height"], 1920)
            self.assertEqual(info["video_codec"], "h264")
            self.assertEqual(info["audio_codec"], "aac")

    def test_render_long_offline_mp4_and_thumbnail(self) -> None:
        cfg = {
            "id": "unit_long",
            "lang": "en",
            "scenes_dir": "football_scenes",
            "seed": 22,
            "thumbnail_img": "football_trophy_gold.jpg",
            "thumb_kicker": "FIFALIFE TEST",
            "thumb_line1": "WORLD CUP",
            "thumb_line2": "RECORDS",
            "yt_title": "Test Football Long Documentary",
            "yt_description": "Summary.\n\n{CHAPTERS}",
            "yt_tags": ["football", "worldcup"],
            "segments": [
                {
                    "img": "football_stadium_night.jpg",
                    "grade": "emerald",
                    "chapter_tag": "INTRO",
                    "stat_pill": "2026 DATA",
                    "text": "Welcome to fifalife.",
                    "sfx": "sub_boom",
                },
                {
                    "img": "football_trophy_gold.jpg",
                    "grade": "gold",
                    "chapter_tag": "CHAPTER 1",
                    "stat_pill": "22 GOALS",
                    "text": "Kylian Mbappe scored 22 goals.",
                    "chapter_open": True,
                    "chapter_kicker": "RECORD 01",
                    "chapter_headline": "All-Time World Cup Scorer",
                    "sfx": "riser",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cfg_path = tmp_dir / "cfg.json"
            out_dir = tmp_dir / "out"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

            import asyncio

            mp4_path, thumb_path, meta_path = asyncio.run(
                long_gen.run_pipeline(str(cfg_path), str(out_dir), offline=True)
            )
            self.assertTrue(os.path.isfile(mp4_path))
            self.assertTrue(os.path.isfile(thumb_path))
            self.assertGreater(os.path.getsize(thumb_path), 10_000)
            meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
            self.assertIn("All-Time World Cup Scorer", meta["description"])
            info = probe_video_streams(Path(mp4_path))
            self.assertEqual(info["width"], 1920)
            self.assertEqual(info["height"], 1080)
            self.assertEqual(info["video_codec"], "h264")
            self.assertEqual(info["audio_codec"], "aac")


class TestYouTubeUploader(unittest.TestCase):
    def test_upload_video_with_thumbnail_and_clean_stream_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vid_file = Path(tmp) / "v.mp4"
            thumb_file = Path(tmp) / "t.jpg"
            vid_file.write_bytes(b"mp4-bytes")
            thumb_file.write_bytes(b"jpg-bytes")

            fake_req = MagicMock()
            fake_req.next_chunk.return_value = (None, {"id": "yt_fl_99", "status": {"uploadStatus": "uploaded", "privacyStatus": "private"}})
            fake_yt = MagicMock()
            fake_yt.videos.return_value.insert.return_value = fake_req

            res = uploader_mod.upload_video(
                video_path=str(vid_file),
                title="Mbappe Record",
                description="Desc",
                privacy="private",
                creds=MagicMock(),
                thumbnail_path=str(thumb_file),
                youtube_service=fake_yt,
            )
            self.assertEqual(res["video_id"], "yt_fl_99")
            fake_yt.videos.return_value.insert.assert_called_once()
            fake_yt.thumbnails.return_value.set.assert_called_once()


if __name__ == "__main__":
    unittest.main()
