"""Shared audio synthesis, word-boundary alignment, .ass subtitles, and FFmpeg plate baking
for @fifalife-suraj Shorts and Long-form football videos.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
SHARED_DIR = os.path.join(ROOT, "shared_assets")
FOOTBALL_SCENES = os.path.join(SHARED_DIR, "football_scenes")
SHARED_FONTS = os.path.join(SHARED_DIR, "fonts")

if SHARED_DIR not in sys.path:
    sys.path.insert(0, SHARED_DIR)

import hk_audio as A  # noqa: E402
import gemini_tts as GTTS  # noqa: E402

FPS = 30
SR = A.SR
DEFAULT_VOICE = "en-US-AndrewMultilingualNeural"


def ff_dur(path: str) -> float:
    return float(
        subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path,
            ],
            text=True,
        ).strip()
    )


def place(buf: np.ndarray, sfx: np.ndarray, t_sec: float, gain: float = 1.0) -> None:
    idx = int(t_sec * SR)
    end = min(len(buf), idx + len(sfx))
    if end > idx:
        buf[idx:end] += sfx[: end - idx] * gain


def esc_dt(text: str) -> str:
    """Escape text safely for FFmpeg drawtext filter strings (used with expansion=none)."""
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019")


def esc_ass(text: str) -> str:
    return text.replace("{", "(").replace("}", ")").replace("\n", " ")


def ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"


def _try_windows_sapi(text: str, out_wav: str, work_dir: str) -> bool:
    if platform.system() != "Windows":
        return False
    os.makedirs(work_dir, exist_ok=True)
    txt_file = os.path.join(work_dir, f"{os.path.basename(out_wav)}.txt")
    ps_file = os.path.join(work_dir, f"{os.path.basename(out_wav)}.ps1")
    with open(txt_file, "w", encoding="utf-8") as f:
        f.write(text)
    with open(ps_file, "w", encoding="utf-8") as f:
        f.write(
            "Add-Type -AssemblyName System.Speech\n"
            "$text = Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0]\n"
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            "$synth.Rate = 1\n"
            "$synth.SetOutputToWaveFile($args[1])\n"
            "$synth.Speak($text)\n"
            "$synth.Dispose()\n"
        )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_file, txt_file, out_wav],
        capture_output=True,
        text=True,
    )
    return res.returncode == 0 and os.path.exists(out_wav) and os.path.getsize(out_wav) > 1000


def _synth_offline_vo(text: str, wav_path: str, work_dir: str, prefix: str) -> tuple[list[dict], float]:
    """Deterministic offline narration fallback (Windows SAPI or clean tone pulse) with proportional word timings."""
    sapi_raw = os.path.join(work_dir, f"{prefix}_sapi_raw.wav")
    tokens = text.split()
    if _try_windows_sapi(text, sapi_raw, work_dir):
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", sapi_raw, "-ac", "1", "-ar", str(SR), wav_path],
            check=True,
        )
        dur = max(0.8, ff_dur(wav_path))
    else:
        dur = max(1.4, len(tokens) * 0.34)
        n = int(dur * SR)
        t = np.arange(n) / SR
        pulse = (0.04 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
        A.save_wav(wav_path, pulse, SR)

    starts = A.word_times(text, 0.0, dur)
    words = []
    for i, tok in enumerate(tokens):
        ws = starts[i] if i < len(starts) else 0.0
        we = starts[i + 1] if i + 1 < len(starts) else dur
        words.append({"text": tok, "start": round(ws, 3), "end": round(max(ws + 0.08, we), 3)})
    return words, dur


async def synth_segment_tts(
    proj: str,
    idx: int,
    seg_cfg: dict,
    voice: str,
    offline: bool = False,
) -> tuple[str, list[dict], int, float]:
    """Synthesize one beat/segment with studio EQ, exact 30fps quantization, and cache reuse."""
    vo_parts = os.path.join(proj, "assets", "vo_parts")
    cache_dir = os.path.join(proj, "assets", "vo_cache")
    os.makedirs(vo_parts, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)

    wav_path = os.path.join(vo_parts, f"seg_{idx:02d}.wav")
    padded_wav = os.path.join(vo_parts, f"seg_{idx:02d}_pad.wav")
    text = seg_cfg["text"]
    gain = float(seg_cfg.get("gain", 1.0))
    rate = seg_cfg.get("rate", "+0%")
    pitch = seg_cfg.get("pitch", "+0Hz")
    pause_after = float(seg_cfg.get("pause_after", 0.20))

    mode_key = "offline" if offline else "edge"
    sig = hashlib.sha1(f"{mode_key}|{voice}|{rate}|{pitch}|{gain}|{pause_after}|{text}".encode("utf-8")).hexdigest()[:16]
    cache_wav = os.path.join(cache_dir, f"{sig}.wav")
    cache_meta = os.path.join(cache_dir, f"{sig}.json")
    if os.path.exists(cache_wav) and os.path.exists(cache_meta):
        with open(cache_meta, encoding="utf-8") as f:
            meta = json.load(f)
        shutil.copy2(cache_wav, padded_wav)
        return padded_wav, meta["words"], meta["n_frames"], meta["exact_dur"]

    words: list[dict]
    raw_dur: float
    if offline:
        words, raw_dur = _synth_offline_vo(text, wav_path, vo_parts, f"seg_{idx:02d}")
    else:
        try:
            words, raw_dur = await A.synth_natural_vo(
                text,
                voice,
                wav_path,
                vo_parts,
                f"seg_{idx:02d}",
                rate=rate,
                pitch=pitch,
                gain=gain,
            )
        except Exception as exc:
            print(f"[WARN] edge-tts unavailable ({type(exc).__name__}: {exc}); falling back to offline VO.")
            words, raw_dur = _synth_offline_vo(text, wav_path, vo_parts, f"seg_{idx:02d}")

    n_frames = max(45, int(math.ceil((raw_dur + pause_after) * FPS)))
    exact_dur = n_frames / float(FPS)
    exact_gap = max(0.02, exact_dur - raw_dur)

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", wav_path,
            "-af", f"apad=pad_dur={exact_gap:.6f}", "-t", f"{exact_dur:.6f}",
            "-ac", "1", "-ar", str(SR), padded_wav,
        ],
        check=True,
    )
    shutil.copy2(padded_wav, cache_wav)
    with open(cache_meta, "w", encoding="utf-8") as f:
        json.dump({"words": words, "n_frames": n_frames, "exact_dur": exact_dur}, f)
    return padded_wav, words, n_frames, exact_dur


async def build_audio_and_timeline(
    proj: str,
    segments: list[dict],
    voice: str,
    seed: int = 1,
    offline: bool = False,
) -> tuple[float, list[dict], str]:
    """Build synchronized multi-segment voiceover + procedural stadium bed + -14 LUFS mix."""
    vo_parts = os.path.join(proj, "assets", "vo_parts")
    os.makedirs(vo_parts, exist_ok=True)

    concat_files: list[str] = []
    timeline: list[dict] = []
    cursor = 0.0

    # Try consistent Gemini TTS in batches of 6 segments (1 API call per Short)
    gemini_map: dict[int, tuple[str, list[dict], int, float]] = {}
    if not offline and GTTS._get_api_keys():
        vo_cache_dir = os.path.join(proj, "assets", "vo_cache")
        os.makedirs(vo_cache_dir, exist_ok=True)
        chunk_size = 6
        for c_start in range(0, len(segments), chunk_size):
            chunk = segments[c_start : c_start + chunk_size]
            c_texts = [seg["text"] for seg in chunk]
            c_raw = [os.path.join(vo_parts, f"gem_{c_start + j:02d}.wav") for j in range(len(chunk))]
            g_res = GTTS.synth_batch_gemini(
                c_texts, c_raw, vo_parts,
                voice_name=os.environ.get("GEMINI_TTS_VOICE", GTTS.DEFAULT_GEMINI_VOICE),
                gain=1.0,
                batch_tag=f"s{seed}_c{c_start}",
            )
            if not g_res:
                break
            for j, (seg_cfg, raw_wav, (words, raw_dur)) in enumerate(zip(chunk, c_raw, g_res)):
                gi = c_start + j
                pause_after = float(seg_cfg.get("pause_after", 0.20))
                n_frames = max(45, int(math.ceil((raw_dur + pause_after) * FPS)))
                exact_dur = n_frames / float(FPS)
                exact_gap = max(0.02, exact_dur - raw_dur)
                pad_wav = os.path.join(vo_parts, f"seg_{gi:02d}_pad.wav")
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-i", raw_wav, "-af", f"apad=pad_dur={exact_gap:.6f}", "-t", f"{exact_dur:.6f}", "-ac", "1", "-ar", str(SR), pad_wav],
                    check=True,
                )
                gemini_map[gi] = (pad_wav, words, n_frames, exact_dur)

    for idx, b in enumerate(segments):
        if idx in gemini_map:
            pad_wav, words, n_frames, exact_dur = gemini_map[idx]
        else:
            pad_wav, words, n_frames, exact_dur = await synth_segment_tts(proj, idx, b, voice, offline=offline)
        concat_files.append(pad_wav)
        timeline.append({"idx": idx, "cfg": b, "start": round(cursor, 4), "end": round(cursor + exact_dur, 4), "dur": exact_dur, "n_frames": n_frames, "words": words})
        cursor += exact_dur

    list_txt = os.path.join(vo_parts, "concat_vo.txt")
    with open(list_txt, "w", encoding="utf-8", newline="\n") as f:
        for p in concat_files:
            f.write(f"file '{os.path.abspath(p)}'\n")

    vo_wav = os.path.join(proj, "assets", "vo_master.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", list_txt, "-c", "copy", vo_wav],
        check=True,
    )

    vo = A.load_audio(vo_wav, SR)
    total = round(len(vo) / float(SR), 4)
    n = len(vo)

    bed = A.science_bed(total + 0.5, seed=seed, sr=SR)[:n] * 0.14
    sfx = np.zeros(n, np.float32)

    for seg in timeline:
        b = seg["cfg"]
        st = seg["start"]
        idx = seg["idx"]
        sfx_name = b.get("sfx", "")
        if idx == 0 or sfx_name == "sub_boom":
            place(sfx, A.sfx_sub_drop(SR), st, 0.34)
            place(sfx, A.sfx_riser(SR, 1.4), st + 0.10, 0.12)
        elif b.get("chapter_open") or sfx_name == "whoosh":
            place(sfx, A.sfx_whoosh(SR, 0.65), max(0.0, st - 0.10), 0.16)
            place(sfx, A.sfx_scan_pulse(SR), st + 0.08, 0.15)
        elif sfx_name == "riser":
            place(sfx, A.sfx_riser(SR, 1.6), st, 0.16)
        elif sfx_name == "hit":
            place(sfx, A.sfx_hit(SR), st, 0.24)
        else:
            place(sfx, A.sfx_scan_pulse(SR), st + 0.05, 0.09)

    hop = int(0.02 * SR)
    n_hops = n // hop
    if n_hops > 0:
        vo_env = np.abs(vo[: n_hops * hop].reshape(-1, hop)).max(axis=1)
        vo_env = np.repeat(vo_env, hop)
        if len(vo_env) < n:
            vo_env = np.pad(vo_env, (0, n - len(vo_env)))
    else:
        vo_env = np.zeros(n, np.float32)
    duck = 1.0 - 0.42 * np.clip(vo_env * 2.5, 0.0, 1.0)

    mix = np.clip(vo + (bed + sfx) * duck, -0.98, 0.98)
    raw_mix = os.path.join(proj, "assets", "master_raw.wav")
    master_wav = os.path.join(proj, "assets", "master_audio.wav")
    A.save_wav(raw_mix, mix, SR)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", raw_mix,
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=9",
            "-ar", "48000", "-ac", "2", master_wav,
        ],
        check=True,
    )
    os.remove(raw_mix)

    with open(os.path.join(proj, "assets", "timeline.json"), "w", encoding="utf-8") as f:
        json.dump(timeline, f, indent=2)
    return total, timeline, master_wav


def write_segment_ass(
    ass_path: str,
    words: list[dict],
    dur: float,
    play_res_x: int,
    play_res_y: int,
    font_size: int,
    margin_lr: int,
    margin_v: int,
    max_words: int,
    max_chars: int,
    danger: set[str],
    clue: set[str],
    cta: set[str],
) -> None:
    """Write word-by-word color-highlighted ASS captions for Shorts or Long videos."""
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        char_len = sum(len(x["text"]) + 1 for x in cur)
        if nxt is None or (nxt["start"] - w["end"]) > 0.28 or len(cur) >= max_words or char_len >= max_chars:
            groups.append(cur)
            cur = []

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,FreeSans,{font_size},&H00FFFFFF,&H0000D7FF,&H00080C14,&H50060A12,1,0,0,0,100,100,0.4,0,4,14,0,2,{margin_lr},{margin_lr},{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    for gi, grp in enumerate(groups):
        g_start = max(0.0, grp[0]["start"] - 0.05)
        g_end = min(dur - 0.02, grp[-1]["end"] + 0.16)
        if gi + 1 < len(groups):
            next_s = max(0.0, groups[gi + 1][0]["start"] - 0.05)
            g_end = min(g_end, max(g_start + 0.15, next_s - 0.02))

        for wi, active_w in enumerate(grp):
            w_start = max(g_start, active_w["start"])
            w_end = grp[wi + 1]["start"] if wi + 1 < len(grp) else g_end
            w_end = min(g_end, max(w_start + 0.06, w_end))
            parts = []
            for kj, w in enumerate(grp):
                tok = esc_ass(w["text"])
                norm_tok = re.sub(r"[^\w%]", "", w["text"].lower())
                if kj == wi:
                    if norm_tok in danger:
                        col = "&H4444EF&"  # Red #EF4444
                    elif norm_tok in cta:
                        col = "&H81B910&"  # Emerald #10B981
                    elif norm_tok in clue:
                        col = "&H00B7F5&"  # Gold #F5B700
                    else:
                        col = "&HEED322&"  # Cyan #22D3EE
                    parts.append(f"{{\\c{col}\\b1}}{tok}{{\\c&H00D4DCE8&}}")
                elif kj < wi:
                    parts.append(f"{{\\c&H00F8FAFC&}}{tok}")
                else:
                    parts.append(f"{{\\c&H0094A3B8&}}{tok}")
            lines.append(f"Dialogue: 0,{ass_time(w_start)},{ass_time(w_end)},Default,,0,0,0,,{' '.join(parts)}")

    with open(ass_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def bake_plate(proj: str, img: str, grade: str, plate_w: int, plate_h: int) -> str:
    """Pre-scale, color-grade, and vignette a plate once per (img, grade, size)."""
    os.makedirs(os.path.join(proj, "assets", "plates"), exist_ok=True)
    plate_rel = f"assets/plates/{plate_w}x{plate_h}_{grade}_{img}"
    plate_abs = os.path.join(proj, plate_rel)
    if os.path.exists(plate_abs) and os.path.getsize(plate_abs) > 15_000:
        return plate_rel

    if grade == "amber":
        grade_f = "eq=contrast=1.08:saturation=1.14:brightness=-0.03,colorbalance=rm=0.06:bm=-0.04"
    elif grade == "crimson":
        grade_f = "eq=contrast=1.10:saturation=1.12:brightness=-0.04,colorbalance=rs=0.07:gs=-0.03:bs=-0.03"
    elif grade == "gold":
        grade_f = "eq=contrast=1.08:saturation=1.16:brightness=-0.02,colorbalance=rs=0.04:gs=0.03:bs=-0.04"
    else:
        grade_f = "eq=contrast=1.07:saturation=1.12:brightness=-0.03,colorbalance=gm=0.04:bm=0.03"

    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", f"assets/scenes/{img}",
            "-vf", (
                f"scale={plate_w}:{plate_h}:force_original_aspect_ratio=increase,"
                f"crop={plate_w}:{plate_h},setsar=1,{grade_f},vignette=PI/4.5"
            ),
            "-frames:v", "1", "-q:v", "2", plate_rel,
        ],
        cwd=proj,
        check=True,
    )
    return plate_rel


def copy_shared_assets(proj: str, scenes_dir_name: str = "football_scenes") -> None:
    os.makedirs(os.path.join(proj, "assets", "scenes"), exist_ok=True)
    os.makedirs(os.path.join(proj, "assets", "fonts"), exist_ok=True)
    custom_scenes = os.path.join(SHARED_DIR, scenes_dir_name)
    if os.path.isdir(custom_scenes):
        for fn in os.listdir(custom_scenes):
            shutil.copy2(os.path.join(custom_scenes, fn), os.path.join(proj, "assets", "scenes", fn))
    if os.path.isdir(SHARED_FONTS):
        for fn in os.listdir(SHARED_FONTS):
            shutil.copy2(os.path.join(SHARED_FONTS, fn), os.path.join(proj, "assets", "fonts", fn))
