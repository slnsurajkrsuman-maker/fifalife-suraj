"""Configuration, format presets, and platform font discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os

CHANNEL_DISPLAY_NAME = "fifalife"
CHANNEL_HANDLE = "@fifalife-suraj"
CHANNEL_TAGLINE = "FIFA LIFE • FOOTBALL QUIZ & RECORDS"
YOUTUBE_CATEGORY_SPORTS = "17"
DEFAULT_TTS_VOICE = "en-GB-RyanNeural"
ALLOWED_PRIVACY_STATUSES = ("private", "unlisted", "public")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
STATE_DIR = PROJECT_ROOT / "state"
OUTPUT_DIR = PROJECT_ROOT / "output"

EPISODES_FILE = DATA_DIR / "episodes.json"
PUBLISHED_STATE_FILE = STATE_DIR / "published.json"


@dataclass(frozen=True)
class VideoFormatSpec:
    """Layout dimensions and typography settings for an output format."""

    name: str
    width: int
    height: int
    fps: int
    max_headline_chars: int
    max_body_chars: int
    brand_font_size: int
    badge_font_size: int
    headline_font_size: int
    body_font_size: int
    footer_font_size: int


FORMAT_SPECS: dict[str, VideoFormatSpec] = {
    "short": VideoFormatSpec(
        name="short",
        width=1080,
        height=1920,
        fps=30,
        max_headline_chars=22,
        max_body_chars=30,
        brand_font_size=34,
        badge_font_size=38,
        headline_font_size=64,
        body_font_size=46,
        footer_font_size=32,
    ),
    "long": VideoFormatSpec(
        name="long",
        width=1920,
        height=1080,
        fps=30,
        max_headline_chars=38,
        max_body_chars=54,
        brand_font_size=32,
        badge_font_size=36,
        headline_font_size=66,
        body_font_size=44,
        footer_font_size=28,
    ),
}


@dataclass(frozen=True)
class SceneStyle:
    """Visual styling tokens per scene role."""

    bg_color: str
    card_color: str
    accent_color: str
    badge_text_color: str


SCENE_STYLES: dict[str, SceneStyle] = {
    "hook": SceneStyle(
        bg_color="0x0B1320",
        card_color="0x132238",
        accent_color="0xF5B700",
        badge_text_color="0x0B1320",
    ),
    "clue": SceneStyle(
        bg_color="0x0A1612",
        card_color="0x122620",
        accent_color="0x10B981",
        badge_text_color="0x081410",
    ),
    "fact": SceneStyle(
        bg_color="0x0C1524",
        card_color="0x15233D",
        accent_color="0x38BDF8",
        badge_text_color="0x081420",
    ),
    "countdown": SceneStyle(
        bg_color="0x19120B",
        card_color="0x2B1E12",
        accent_color="0xFB923C",
        badge_text_color="0x19120B",
    ),
    "reveal": SceneStyle(
        bg_color="0x081B12",
        card_color="0x103322",
        accent_color="0x22C55E",
        badge_text_color="0x07140D",
    ),
    "outro": SceneStyle(
        bg_color="0x0F172A",
        card_color="0x1E293B",
        accent_color="0x60A5FA",
        badge_text_color="0x0B1120",
    ),
}

_FONT_CANDIDATES = (
    os.environ.get("FIFALIFE_FONT_PATH", ""),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


def find_font_path() -> Path:
    """Return the first readable TrueType bold font path on the host OS."""
    for candidate in _FONT_CANDIDATES:
        if not candidate:
            continue
        path = Path(candidate)
        if path.is_file():
            return path
    raise FileNotFoundError(
        "No compatible TrueType font found. Set FIFALIFE_FONT_PATH or install DejaVu Sans."
    )
