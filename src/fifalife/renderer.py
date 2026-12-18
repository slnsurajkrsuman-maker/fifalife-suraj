"""FFmpeg video rendering and stream validation for Shorts and long-form episodes."""

from __future__ import annotations

from pathlib import Path
import json
import subprocess
import textwrap

from fifalife.audio import synthesize_scene_audio
from fifalife.config import (
    CHANNEL_TAGLINE,
    FORMAT_SPECS,
    SCENE_STYLES,
    VideoFormatSpec,
    find_font_path,
)
from fifalife.content import Episode, Scene


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg filter arguments on Windows and POSIX."""
    normalized = path.resolve().as_posix()
    return normalized.replace(":", r"\:").replace("'", r"\'")


def wrap_text(text: str, width: int) -> str:
    """Wrap text cleanly at word boundaries preserving explicit newlines."""
    paragraphs = text.splitlines() or [""]
    wrapped_lines = [
        textwrap.fill(p.strip(), width=width, break_on_hyphens=False) if p.strip() else ""
        for p in paragraphs
    ]
    return "\n".join(wrapped_lines)


def _write_lf_text(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings so FFmpeg drawtext never inserts blank CR lines."""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def build_scene_filter_graph(
    spec: VideoFormatSpec,
    scene: Scene,
    duration: float,
    font_path: Path,
    brand_file: Path,
    badge_file: Path,
    headline_file: Path,
    body_file: Path,
    footer_file: Path,
) -> str:
    """Construct the FFmpeg video filter chain for one visual card scene."""
    style = SCENE_STYLES[scene.role]
    w = spec.width
    h = spec.height
    font_esc = escape_ffmpeg_filter_path(font_path)

    margin_x = int(w * 0.07)
    card_w = w - (2 * margin_x)
    card_y = int(h * 0.16)
    card_h = int(h * 0.68)
    accent_bar_h = 14
    badge_w = int(w * 0.44) if spec.name == "short" else int(w * 0.24)
    badge_h = 72
    badge_x = (w - badge_w) // 2
    badge_y = card_y + (70 if spec.name == "short" else 48)

    headline_y = badge_y + badge_h + (90 if spec.name == "short" else 56)
    divider_y = headline_y + (290 if spec.name == "short" else 170)
    divider_w = int(card_w * 0.36)
    divider_x = (w - divider_w) // 2
    body_y = divider_y + (64 if spec.name == "short" else 48)
    footer_y = int(h * 0.89)
    progress_y = h - 18

    filters = [
        # Top brand pill background
        f"drawbox=x={margin_x}:y={int(h * 0.06)}:w={card_w}:h=64:color=0x0F172A@0.92:t=fill",
        f"drawbox=x={margin_x}:y={int(h * 0.06)}:w={card_w}:h=64:color={style.accent_color}@0.65:t=2",
        # Main card with accent top strip and border
        f"drawbox=x={margin_x}:y={card_y}:w={card_w}:h={card_h}:color={style.card_color}@0.96:t=fill",
        f"drawbox=x={margin_x}:y={card_y}:w={card_w}:h={accent_bar_h}:color={style.accent_color}:t=fill",
        f"drawbox=x={margin_x}:y={card_y}:w={card_w}:h={card_h}:color={style.accent_color}@0.45:t=3",
        # Role badge pill
        f"drawbox=x={badge_x}:y={badge_y}:w={badge_w}:h={badge_h}:color={style.accent_color}:t=fill",
        # Subtle divider between headline and body
        f"drawbox=x={divider_x}:y={divider_y}:w={divider_w}:h=4:color={style.accent_color}@0.55:t=fill",
        # Brand header text
        (
            f"drawtext=fontfile='{font_esc}':textfile='{escape_ffmpeg_filter_path(brand_file)}':"
            f"fontsize={spec.brand_font_size}:fontcolor=0xE2E8F0:"
            f"x=(w-text_w)/2:y={int(h * 0.06)}+(64-text_h)/2"
        ),
        # Role badge text
        (
            f"drawtext=fontfile='{font_esc}':textfile='{escape_ffmpeg_filter_path(badge_file)}':"
            f"fontsize={spec.badge_font_size}:fontcolor={style.badge_text_color}:"
            f"x=(w-text_w)/2:y={badge_y}+({badge_h}-text_h)/2"
        ),
        # Main headline (centered multi-line)
        (
            f"drawtext=fontfile='{font_esc}':textfile='{escape_ffmpeg_filter_path(headline_file)}':"
            f"fontsize={spec.headline_font_size}:fontcolor=0xFFFFFF:line_spacing=18:text_align=C:"
            f"x=(w-text_w)/2:y={headline_y}"
        ),
        # Supporting body copy (centered multi-line)
        (
            f"drawtext=fontfile='{font_esc}':textfile='{escape_ffmpeg_filter_path(body_file)}':"
            f"fontsize={spec.body_font_size}:fontcolor=0xCBD5E1:line_spacing=18:text_align=C:"
            f"x=(w-text_w)/2:y={body_y}"
        ),
        # Footer prompt / watermark
        (
            f"drawtext=fontfile='{font_esc}':textfile='{escape_ffmpeg_filter_path(footer_file)}':"
            f"fontsize={spec.footer_font_size}:fontcolor=0x94A3B8:"
            f"x=(w-text_w)/2:y={footer_y}"
        ),
        # Animated bottom progress bar
        f"drawbox=x=0:y={progress_y}:w={w}:h=18:color=0x1E293B:t=fill",
        f"drawbox=x=0:y={progress_y}:w='iw*(t/{duration:.3f})':h=18:color={style.accent_color}:t=fill",
    ]
    return ",".join(filters)


def render_scene_clip(
    spec: VideoFormatSpec,
    scene: Scene,
    scene_index: int,
    total_scenes: int,
    output_mp4: Path,
    work_dir: Path,
    font_path: Path,
    audio_mode: str = "auto",
) -> tuple[float, str]:
    """Render one scene clip (audio + animated FFmpeg graphics) to MP4."""
    scene_dir = work_dir / f"scene_{scene_index:02d}"
    scene_dir.mkdir(parents=True, exist_ok=True)

    audio_wav = scene_dir / "audio.wav"
    duration, audio_engine = synthesize_scene_audio(
        text=scene.narration,
        role=scene.role,
        min_duration=scene.min_duration,
        output_wav=audio_wav,
        work_dir=scene_dir,
        mode=audio_mode,
    )

    brand_file = scene_dir / "brand.txt"
    badge_file = scene_dir / "badge.txt"
    headline_file = scene_dir / "headline.txt"
    body_file = scene_dir / "body.txt"
    footer_file = scene_dir / "footer.txt"

    _write_lf_text(brand_file, CHANNEL_TAGLINE)
    _write_lf_text(badge_file, scene.badge.upper())
    _write_lf_text(headline_file, wrap_text(scene.headline, spec.max_headline_chars))
    _write_lf_text(body_file, wrap_text(scene.body or " ", spec.max_body_chars))
    _write_lf_text(
        footer_file,
        f"@fifalife-suraj  •  Part {scene_index} of {total_scenes}",
    )

    style = SCENE_STYLES[scene.role]
    vf = build_scene_filter_graph(
        spec=spec,
        scene=scene,
        duration=duration,
        font_path=font_path,
        brand_file=brand_file,
        badge_file=badge_file,
        headline_file=headline_file,
        body_file=body_file,
        footer_file=footer_file,
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={style.bg_color}:s={spec.width}x{spec.height}:r={spec.fps}:d={duration:.3f}",
        "-i",
        str(audio_wav),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        str(output_mp4),
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return duration, audio_engine


def probe_video_streams(video_path: Path) -> dict[str, object]:
    """Inspect final MP4 streams via ffprobe to verify dimensions, codecs, and duration."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    payload = json.loads(result.stdout)
    streams = payload.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "duration": float(payload["format"]["duration"]),
        "video_codec": video_stream["codec_name"] if video_stream else None,
        "width": int(video_stream["width"]) if video_stream else None,
        "height": int(video_stream["height"]) if video_stream else None,
        "audio_codec": audio_stream["codec_name"] if audio_stream else None,
    }


def render_episode(
    episode: Episode,
    output_mp4: Path,
    work_dir: Path,
    audio_mode: str = "auto",
) -> dict[str, object]:
    """Render an entire Episode into a final H.264/AAC MP4 video."""
    spec = FORMAT_SPECS[episode.format]
    font_path = find_font_path()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    scene_clips: list[Path] = []
    engines_used: set[str] = set()
    total_scenes = len(episode.scenes)

    for idx, scene in enumerate(episode.scenes, start=1):
        clip_path = work_dir / f"clip_{idx:02d}.mp4"
        _, engine = render_scene_clip(
            spec=spec,
            scene=scene,
            scene_index=idx,
            total_scenes=total_scenes,
            output_mp4=clip_path,
            work_dir=work_dir,
            font_path=font_path,
            audio_mode=audio_mode,
        )
        scene_clips.append(clip_path)
        engines_used.add(engine)

    concat_list = work_dir / "concat.txt"
    concat_entries = [
        f"file '{clip.resolve().as_posix()}'" for clip in scene_clips
    ]
    concat_list.write_text("\n".join(concat_entries) + "\n", encoding="utf-8")

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    info = probe_video_streams(output_mp4)
    info["audio_engines"] = sorted(engines_used)
    return info
