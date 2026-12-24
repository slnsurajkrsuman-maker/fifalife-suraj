"""1080p Football Documentary & Quiz Long-Form Generator for @fifalife-suraj.

Renders multi-chapter 1920x1080 30fps segments with Ken Burns motion over pre-baked
football visual plates, channel logo HUD, chapter open cards, word-highlighted .ass
captions, -14 LUFS master audio, 1280x720 thumbnail.jpg, and timestamped chapters.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import football_engine as E
import script_enhancer as SE
import sys as _sys
if E.SHARED_DIR not in _sys.path:
    _sys.path.insert(0, E.SHARED_DIR)
import unique_visuals as UV


def _render_segment(
    proj: str,
    seg: dict,
    total_segs: int,
    danger: set[str],
    clue: set[str],
    cta: set[str],
) -> str:
    idx = seg["idx"]
    b = seg["cfg"]
    dur = seg["dur"]
    n_frames = seg["n_frames"]
    out_seg_rel = f"assets/segs/seg_{idx:02d}.mp4"
    out_seg = os.path.join(proj, out_seg_rel)

    ass_rel = f"assets/seg_{idx:02d}.ass"
    E.write_segment_ass(
        os.path.join(proj, ass_rel),
        seg["words"],
        dur,
        play_res_x=1920,
        play_res_y=1080,
        font_size=46,
        margin_lr=120,
        margin_v=54,
        max_words=7,
        max_chars=42,
        danger=danger,
        clue=clue,
        cta=cta,
    )

    plate_rel = f"assets/plates/2240x1260_{b.get('grade', 'emerald')}_{b['img']}"
    D = f"{dur:.6f}"
    m_mode = idx % 4
    if m_mode == 0:
        crop = f"crop=1920:1080:'(iw-1920)*(0.12+0.76*(t/{D}))':'(ih-1080)*(0.45+0.12*sin(t*0.42))'"
    elif m_mode == 1:
        crop = f"crop=1920:1080:'(iw-1920)*(0.88-0.76*(t/{D}))':'(ih-1080)*(0.55-0.12*sin(t*0.38))'"
    elif m_mode == 2:
        crop = f"crop=1920:1080:'(iw-1920)*(0.20+0.60*(t/{D}))':'(ih-1080)*(0.82-0.64*(t/{D}))'"
    else:
        crop = f"crop=1920:1080:'(iw-1920)*(0.50+0.38*sin(t*0.35))':'(ih-1080)*(0.22+0.56*(t/{D}))'"

    top_left = E.esc_dt(b.get("chapter_tag", "FIFALIFE | FOOTBALL RECORDS"))
    top_right = E.esc_dt(b.get("stat_pill", "MATCH BRIEF"))
    bar_w = max(24, int(1920 * (idx + 1) / float(total_segs)))

    filters = [
        "format=yuv420p",
        crop,
        *(["fade=t=in:st=0:d=0.40"] if b.get("chapter_open") else []),
        *(["fade=t=out:st={:.3f}:d=0.60".format(max(0.2, dur - 0.6))] if idx == total_segs - 1 else []),
        "drawbox=x=104:y=32:w=700:h=52:color=0x060b14@0.86:t=fill",
        "drawbox=x=104:y=32:w=6:h=52:color=0x10b981@0.95:t=fill",
        f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{top_left}':x=122:y=46:fontsize=24:fontcolor=0xF1F5F9",
        "drawbox=x=1226:y=32:w=650:h=52:color=0x060b14@0.84:t=fill",
        "drawbox=x=1869:y=32:w=7:h=52:color=0xf5b700@0.95:t=fill",
        f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{top_right}':x=1852-text_w:y=46:fontsize=22:fontcolor=0xFDE68A",
        "drawbox=x=44:y=100:w=10:h=10:color=0x10b981@0.9:t=fill:enable='lt(mod(t,1.4),0.7)'",
        "drawbox=x=0:y=1072:w=1920:h=8:color=0x0f172a@0.85:t=fill",
        f"drawbox=x=0:y=1072:w={bar_w}:h=8:color=0x10b981@0.92:t=fill",
    ]

    if b.get("chapter_open"):
        kicker = E.esc_dt(b.get("chapter_kicker", b.get("chapter_tag", "CHAPTER")))
        headline = E.esc_dt(b.get("chapter_headline", ""))
        filters.extend([
            "drawbox=x=260:y=130:w=1400:h=136:color=0x050811@0.88:t=fill:enable='between(t,0.12,3.4)'",
            "drawbox=x=260:y=130:w=1400:h=4:color=0xf5b700@0.95:t=fill:enable='between(t,0.12,3.4)'",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{kicker}':x=(w-text_w)/2:y=152:fontsize=24:fontcolor=0xF5B700:enable='between(t,0.12,3.4)'",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{headline}':x=(w-text_w)/2:y=194:fontsize=44:fontcolor=0xFFFFFF:enable='between(t,0.12,3.4)'",
        ])

    filters.append(f"ass={ass_rel}:fontsdir=assets/fonts")
    vf_body = ",".join(filters)
    host_badge = "assets/host_badge.jpg"
    has_badge = os.path.exists(os.path.join(proj, host_badge))

    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(E.FPS), "-t", f"{dur:.6f}", "-i", plate_rel]
    if has_badge:
        cmd.extend(["-i", host_badge, "-filter_complex", f"[0:v]{vf_body}[base];[base][1:v]overlay=x=40:y=30[outv]", "-map", "[outv]"])
    else:
        cmd.extend(["-vf", vf_body])

    cmd.extend([
        "-frames:v", str(n_frames),
        "-threads", "2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", str(E.FPS),
        out_seg_rel,
    ])
    subprocess.run(cmd, cwd=proj, check=True)
    return out_seg


def make_thumbnail(proj: str, cfg: dict, out_path: str) -> None:
    tpl = int(cfg.get("template_id", 0)) % 4
    thumb_img = cfg.get("thumbnail_img", cfg["segments"][0]["img"])
    kicker = E.esc_dt(cfg.get("thumb_kicker", "FIFALIFE • FOOTBALL RECORDS"))
    line1 = E.esc_dt(cfg.get("thumb_line1", "WORLD CUP"))
    line2 = E.esc_dt(cfg.get("thumb_line2", "RECORDS REWRITTEN"))
    accent = {0: "0x10b981", 1: "0x38bdf8", 2: "0xf59e0b", 3: "0xef4444"}[tpl]

    if tpl == 1:
        vf_list = [
            "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1",
            "eq=contrast=1.15:saturation=1.20:brightness=-0.04",
            "drawbox=x=0:y=0:w=560:h=720:color=0x040812@0.84:t=fill",
            f"drawbox=x=556:y=0:w=8:h=720:color={accent}@0.95:t=fill",
            f"drawbox=x=40:y=56:w=460:h=52:color={accent}@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{kicker}':x=60:y=70:fontsize=24:fontcolor=0x040812",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line1}':x=40:y=220:fontsize=54:fontcolor=0xF5B700:shadowcolor=0x000000:shadowx=3:shadowy=3",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line2}':x=40:y=310:fontsize=46:fontcolor=0xFFFFFF:shadowcolor=0x000000:shadowx=3:shadowy=3",
        ]
    elif tpl == 2:
        vf_list = [
            "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1",
            "eq=contrast=1.14:saturation=1.18:brightness=-0.05",
            "vignette=PI/3",
            "drawbox=x=40:y=460:w=1200:h=220:color=0x070b14@0.88:t=fill",
            f"drawbox=x=40:y=460:w=1200:h=6:color={accent}@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{kicker}':x=72:y=486:fontsize=26:fontcolor=0xFDE68A",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line1}':x=72:y=530:fontsize=66:fontcolor=0xFFFFFF:shadowcolor=0x000000:shadowx=3:shadowy=3",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line2}':x=72:y=612:fontsize=50:fontcolor=0xF5B700:shadowcolor=0x000000:shadowx=3:shadowy=3",
        ]
    elif tpl == 3:
        vf_list = [
            "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1",
            "eq=contrast=1.16:saturation=1.18:brightness=-0.06",
            "drawbox=x=0:y=0:w=1280:h=130:color=0x04070f@0.82:t=fill",
            "drawbox=x=0:y=515:w=1280:h=205:color=0x04070f@0.86:t=fill",
            f"drawbox=x=0:y=126:w=1280:h=6:color={accent}@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{kicker}':x=52:y=48:fontsize=28:fontcolor=0xFDE68A",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line1}':x=52:y=535:fontsize=70:fontcolor=0xF5B700:shadowcolor=0x000000:shadowx=3:shadowy=3",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line2}':x=52:y=620:fontsize=54:fontcolor=0xFFFFFF:shadowcolor=0x000000:shadowx=3:shadowy=3",
        ]
    else:
        vf_list = [
            "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1",
            "eq=contrast=1.12:saturation=1.16:brightness=-0.04",
            "vignette=PI/4",
            "drawbox=x=0:y=505:w=1280:h=215:color=0x04070f@0.84:t=fill",
            f"drawbox=x=0:y=505:w=1280:h=4:color={accent}@0.92:t=fill",
            "drawbox=x=52:y=48:w=460:h=48:color=0xdc2626@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{kicker}':x=74:y=60:fontsize=24:fontcolor=0xFFFFFF",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line1}':x=52:y=520:fontsize=74:fontcolor=0xF5B700:shadowcolor=0x000000:shadowx=3:shadowy=3",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line2}':x=52:y=612:fontsize=60:fontcolor=0xFFFFFF:shadowcolor=0x000000:shadowx=3:shadowy=3",
        ]
    vf = ",".join(vf_list)
    logo_rel = f"assets/scenes/{cfg.get('logo_img', 'channel_logo.jpg')}"
    has_logo = os.path.exists(os.path.join(proj, logo_rel))
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", f"assets/scenes/{thumb_img}"]
    if has_logo:
        cmd.extend([
            "-i", logo_rel,
            "-filter_complex",
            f"[0:v]{vf}[base];[1:v]scale=132:132:force_original_aspect_ratio=increase,crop=132:132,pad=140:140:4:4:color={accent}[logo];[base][logo]overlay=x=1096:y=36[outv]",
            "-map", "[outv]",
        ])
    else:
        cmd.extend(["-vf", vf])
    cmd.extend(["-frames:v", "1", "-q:v", "2", out_path])
    subprocess.run(cmd, cwd=proj, check=True)


async def run_pipeline(cfg_path: str, out_dir: str, offline: bool = False) -> tuple[str, str, str]:
    with open(cfg_path, encoding="utf-8") as f:
        cfg = SE.enhance_long_config(json.load(f))

    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    proj = os.path.join(out_dir, "doc_build")
    os.makedirs(os.path.join(proj, "assets", "segs"), exist_ok=True)

    E.copy_shared_assets(proj, cfg.get("scenes_dir", "football_scenes"))
    if not offline:
        try:
            _uv_map = UV.fetch_unique_images(
                cfg,
                [s.get("text", "") for s in cfg.get("segments", [])],
                os.path.join(proj, "assets", "scenes"),
                os.path.join(E.ROOT, "used_visuals.json"),
                orient="landscape",
                niche="football",
            )
            for _si, _fname in _uv_map.items():
                if 0 <= _si < len(cfg["segments"]):
                    cfg["segments"][_si]["img"] = _fname
        except Exception as _exc:
            print(f"[WARN] unique_visuals (long) skipped: {type(_exc).__name__}: {_exc}")
    total, timeline, master_wav = await E.build_audio_and_timeline(
        proj,
        cfg["segments"],
        voice=cfg.get("voice", E.DEFAULT_VOICE),
        seed=int(cfg.get("seed", 1)),
        offline=offline,
    )

    danger = {w.lower() for w in cfg.get("danger_words", [])}
    clue = {w.lower() for w in cfg.get("clue_words", [])}
    cta = {"comment", "subscribe", "watch", "below", "fifalife"}
    cta.update(w.lower() for w in cfg.get("cta_words", []))

    logo_src = os.path.join(proj, "assets", "scenes", cfg.get("logo_img", "channel_logo.jpg"))
    host_badge_abs = os.path.join(proj, "assets", "host_badge.jpg")
    if os.path.exists(logo_src):
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", logo_src,
                "-vf", "scale=56:56:force_original_aspect_ratio=increase,crop=56:56,drawbox=x=0:y=0:w=56:h=56:color=0x10b981@0.92:t=2",
                "-frames:v", "1", "-q:v", "2", host_badge_abs,
            ],
            check=True,
        )

    unique_plates = {(seg["cfg"]["img"], seg["cfg"].get("grade", "emerald")) for seg in timeline}
    for img, grade in sorted(unique_plates):
        E.bake_plate(proj, img, grade, 2240, 1260)

    workers = min(3, max(1, os.cpu_count() or 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_render_segment, proj, seg, len(timeline), danger, clue, cta) for seg in timeline]
        seg_paths = [fut.result() for fut in futs]

    vid_list = os.path.join(proj, "assets", "segs", "concat_vid.txt")
    with open(vid_list, "w", encoding="utf-8", newline="\n") as f:
        for p in seg_paths:
            f.write(f"file '{os.path.abspath(p)}'\n")

    merged_vid = os.path.join(proj, "assets", "merged_video.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", vid_list, "-c", "copy", merged_vid],
        check=True,
    )

    out_mp4 = os.path.abspath(os.path.join(out_dir, "long_video.mp4"))
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", merged_vid, "-i", master_wav,
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart", "-shortest", out_mp4,
        ],
        check=True,
    )

    thumb_path = os.path.abspath(os.path.join(out_dir, "thumbnail.jpg"))
    make_thumbnail(proj, cfg, thumb_path)

    chapters = ["00:00 Intro — Football History & Records"]
    seen_ch = set()
    for seg in timeline:
        b = seg["cfg"]
        if b.get("chapter_open") and b.get("chapter_headline"):
            t_sec = int(round(seg["start"]))
            mm, ss = divmod(t_sec, 60)
            label = f"{mm:02d}:{ss:02d} {b['chapter_headline']}"
            if label not in seen_ch:
                seen_ch.add(label)
                chapters.append(label)

    final_dur = E.ff_dur(out_mp4)
    chapters_str = "\n".join(chapters)
    resolved_desc = cfg["yt_description"].replace("{CHAPTERS}", chapters_str)
    if "{CHAPTERS}" not in cfg["yt_description"]:
        resolved_desc = cfg["yt_description"].rstrip() + "\n\nTIMESTAMPS / CHAPTERS:\n" + chapters_str

    meta_json = os.path.abspath(os.path.join(out_dir, "resolved_metadata.json"))
    with open(meta_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "title": cfg["yt_title"],
                "description": resolved_desc,
                "tags": cfg.get("yt_tags", []),
                "category_id": str(cfg.get("category_id", "17")),
                "lang": cfg.get("lang", "en"),
                "duration_sec": round(final_dur, 2),
                "chapters": chapters,
                "thumbnail_path": thumb_path,
                "video_path": out_mp4,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    meta_md = os.path.abspath(os.path.join(out_dir, "youtube_upload_pack.md"))
    with open(meta_md, "w", encoding="utf-8") as f:
        f.write(
            f"# YouTube Long-Form Upload Pack (@fifalife-suraj)\n\n"
            f"- **Video File:** `{out_mp4}` ({final_dur:.1f}s / {final_dur/60.0:.2f} min, 1920x1080, 30 fps)\n"
            f"- **Thumbnail File:** `{thumb_path}` (1280x720)\n"
            f"- **Category:** Sports (`{cfg.get('category_id', '17')}`)\n"
            f"- **Language:** `{cfg.get('lang', 'en')}`\n"
            f"- **Title:** {cfg['yt_title']}\n"
            f"- **Tags:** {', '.join(cfg.get('yt_tags', []))}\n\n"
            f"## Chapters\n{chapters_str}\n\n"
            f"## Description\n{resolved_desc}\n"
        )
    print(f"RENDER_LONG_DONE={out_mp4}")
    print(f"THUMBNAIL_DONE={thumb_path}")
    return out_mp4, thumb_path, meta_json


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--offline-audio", action="store_true")
    args = ap.parse_args()
    asyncio.run(run_pipeline(args.config, args.out_dir, offline=args.offline_audio))
