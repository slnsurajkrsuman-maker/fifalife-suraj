"""Football & FIFA YouTube Shorts generator (1080x1920, 30fps) for @fifalife-suraj.

Reads a 6-beat JSON config (hook, setup, escalate, panic, twist, cta), generates studio-EQ
voiceover + procedural stadium score & SFX, animates Ken Burns motion over bespoke football
visual plates with channel logo badge, HUD pills, and word-synced .ass captions, and writes
short.mp4 + resolved_metadata.json + youtube_upload_pack.md into --out-dir.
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


def _build_beats(cfg: dict) -> list[dict]:
    p1 = cfg.get("p1_imgs", ["football_stadium_night.jpg", "football_trophy_gold.jpg", "football_striker_action.jpg"])
    p2 = cfg.get("p2_imgs", ["football_locker_tunnel.jpg", "football_trophy_gold.jpg"])
    cta_img = cfg.get("cta_img", "host_suraj.jpg")

    beat_specs = [
        ("hook", p1[0], "emerald", cfg.get("hook_pill", "FOOTBALL QUIZ"), "sub_boom", "+4%"),
        ("setup", p1[1 % len(p1)], "amber", cfg.get("setup_pill", "WORLD CUP RECORD"), "scan_pulse", "+2%"),
        ("escalate", p1[2 % len(p1)], "emerald", cfg.get("escalate_pill", "THE CLUE"), "riser", "+3%"),
        ("panic", p2[0], "crimson", cfg.get("panic_pill", "LOCK YOUR ANSWER"), "whoosh", "+4%"),
        ("twist", p2[1 % len(p2)], "gold", cfg.get("twist_kicker", "THE ANSWER"), "hit", "+2%"),
        ("cta", cta_img, "emerald", cfg.get("cta_kicker", "COMMENT YOUR SCORE"), "scan_pulse", "+0%"),
    ]
    beats: list[dict] = []
    for key, img, grade, pill, sfx, rate in beat_specs:
        b = dict(cfg["beats"][key])
        b.setdefault("img", img)
        b.setdefault("grade", grade)
        b.setdefault("pill", pill)
        b.setdefault("sfx", sfx)
        b.setdefault("rate", rate)
        b["beat_key"] = key
        beats.append(b)
    return beats


def _render_beat(
    proj: str,
    seg: dict,
    total_segs: int,
    cfg: dict,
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
    tpl = int(cfg.get("template_id", 0)) % 4
    margin_v_map = {0: 430, 1: 520, 2: 580, 3: 470}
    font_size_map = {0: 62, 1: 66, 2: 64, 3: 60}

    ass_rel = f"assets/seg_{idx:02d}.ass"
    E.write_segment_ass(
        os.path.join(proj, ass_rel),
        seg["words"],
        dur,
        play_res_x=1080,
        play_res_y=1920,
        font_size=font_size_map[tpl],
        margin_lr=72,
        margin_v=margin_v_map[tpl],
        max_words=4,
        max_chars=24,
        danger=danger,
        clue=clue,
        cta=cta,
    )

    plate_rel = f"assets/plates/1440x2560_{b.get('grade', 'emerald')}_{b['img']}"
    D = f"{dur:.6f}"
    m_mode = (idx + tpl) % 4
    if m_mode == 0:
        crop = f"crop=1080:1920:'(iw-1080)*(0.15+0.70*(t/{D}))':'(ih-1920)*(0.45+0.08*sin(t*0.5))'"
    elif m_mode == 1:
        crop = f"crop=1080:1920:'(iw-1080)*(0.85-0.70*(t/{D}))':'(ih-1920)*(0.52-0.08*sin(t*0.45))'"
    elif m_mode == 2:
        crop = f"crop=1080:1920:'(iw-1080)*(0.30+0.40*(t/{D}))':'(ih-1920)*(0.75-0.50*(t/{D}))'"
    else:
        crop = f"crop=1080:1920:'(iw-1080)*(0.50+0.32*sin(t*0.45))':'(ih-1920)*(0.26+0.48*(t/{D}))'"

    host_badge = E.esc_dt(cfg.get("host_badge", "SURAJ • FIFALIFE"))
    top_pill = E.esc_dt(b.get("pill", "FOOTBALL QUIZ"))
    bar_w = max(24, int(1080 * (idx + 1) / float(total_segs)))
    accent_hex = {0: "0x10b981", 1: "0x38bdf8", 2: "0xf59e0b", 3: "0xa855f7"}[tpl]

    if tpl == 1:
        logo_xy = (64, 118)
        filters = [
            "format=yuv420p", crop,
            "drawbox=x=0:y=0:w=1080:h=310:color=0x040812@0.60:t=fill",
            "drawbox=x=0:y=1420:w=1080:h=500:color=0x040812@0.64:t=fill",
            "drawbox=x=0:y=0:w=1080:h=14:color=0x0f172a@0.90:t=fill",
            f"drawbox=x=0:y=0:w={bar_w}:h=14:color={accent_hex}@0.95:t=fill",
            "drawbox=x=136:y=114:w=880:h=62:color=0x08131d@0.86:t=fill",
            f"drawbox=x=136:y=114:w=8:h=62:color={accent_hex}@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{host_badge}':x=162:y=132:fontsize=24:fontcolor=0xE2E8F0",
            "drawbox=x=136:y=194:w=880:h=76:color=0x0b1726@0.88:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{top_pill}':x=162:y=214:fontsize=34:fontcolor=0x7DD3FC",
        ]
    elif tpl == 2:
        logo_xy = (956, 1780)
        filters = [
            "format=yuv420p", crop,
            "drawbox=x=0:y=0:w=1080:h=340:color=0x090b10@0.66:t=fill",
            "drawbox=x=0:y=1440:w=1080:h=480:color=0x090b10@0.70:t=fill",
            "drawbox=x=60:y=128:w=960:h=86:color=0x140c06@0.90:t=fill",
            f"drawbox=x=60:y=128:w=960:h=6:color={accent_hex}@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{top_pill}':x=(w-text_w)/2:y=152:fontsize=36:fontcolor=0xFDE68A",
            "drawbox=x=180:y=232:w=720:h=56:color=0x060b14@0.86:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{host_badge}':x=(w-text_w)/2:y=248:fontsize=23:fontcolor=0xF8FAFC",
            "drawbox=x=0:y=1906:w=1080:h=14:color=0x0f172a@0.90:t=fill",
            f"drawbox=x=0:y=1906:w={bar_w}:h=14:color={accent_hex}@0.95:t=fill",
        ]
    elif tpl == 3:
        logo_xy = (513, 108)
        filters = [
            "format=yuv420p", crop,
            "drawbox=x=0:y=0:w=1080:h=290:color=0x040812@0.48:t=fill",
            "drawbox=x=0:y=1480:w=1080:h=440:color=0x040812@0.62:t=fill",
            "drawbox=x=140:y=182:w=800:h=72:color=0x0c1020@0.86:t=fill",
            f"drawbox=x=140:y=182:w=800:h=3:color={accent_hex}@0.90:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{top_pill}':x=(w-text_w)/2:y=202:fontsize=32:fontcolor=0xE9D5FF",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{host_badge}':x=(w-text_w)/2:y=268:fontsize=21:fontcolor=0xCBD5E1",
            "drawbox=x=0:y=1906:w=1080:h=14:color=0x0f172a@0.90:t=fill",
            f"drawbox=x=0:y=1906:w={bar_w}:h=14:color={accent_hex}@0.95:t=fill",
        ]
    else:
        logo_xy = (196, 143)
        filters = [
            "format=yuv420p",
            crop,
            "drawbox=x=0:y=0:w=1080:h=360:color=0x040812@0.56:t=fill",
            "drawbox=x=0:y=1360:w=1080:h=560:color=0x040812@0.68:t=fill",
            "drawbox=x=180:y=136:w=720:h=68:color=0x060b14@0.88:t=fill",
            f"drawbox=x=180:y=136:w=720:h=68:color={accent_hex}@0.70:t=2",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{host_badge}':x=276:y=156:fontsize=27:fontcolor=0xE2E8F0",
            "drawbox=x=90:y=236:w=900:h=82:color=0x08131d@0.88:t=fill",
            "drawbox=x=90:y=236:w=10:h=82:color=0xf5b700@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{top_pill}':x=(w-text_w)/2:y=260:fontsize=34:fontcolor=0xFDE68A",
            "drawbox=x=0:y=1906:w=1080:h=14:color=0x0f172a@0.90:t=fill",
            f"drawbox=x=0:y=1906:w={bar_w}:h=14:color={accent_hex}@0.95:t=fill",
        ]

    if b.get("beat_key") == "twist":
        tw_main = E.esc_dt(cfg.get("twist_main", "RECORD BROKEN"))
        filters.extend([
            "drawbox=x=80:y=420:w=920:h=136:color=0x091a12@0.90:t=fill",
            "drawbox=x=80:y=420:w=920:h=6:color=0x22c55e@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{tw_main}':x=(w-text_w)/2:y=468:fontsize=44:fontcolor=0xFFFFFF",
        ])
    elif b.get("beat_key") == "cta":
        cta_main = E.esc_dt(cfg.get("cta_main", "Subscribe to @fifalife-suraj"))
        filters.extend([
            "drawbox=x=80:y=1620:w=920:h=120:color=0x091628@0.92:t=fill",
            "drawbox=x=80:y=1620:w=920:h=5:color=0xf5b700@0.95:t=fill",
            f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{cta_main}':x=(w-text_w)/2:y=1662:fontsize=36:fontcolor=0xFDE68A",
        ])

    filters.append(f"ass={ass_rel}:fontsdir=assets/fonts")
    vf_body = ",".join(filters)

    logo_badge = "assets/host_logo_54.jpg"
    has_logo = os.path.exists(os.path.join(proj, logo_badge))
    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(E.FPS), "-t", f"{dur:.6f}", "-i", plate_rel]
    if has_logo:
        cmd.extend(["-i", logo_badge, "-filter_complex", f"[0:v]{vf_body}[base];[base][1:v]overlay=x={logo_xy[0]}:y={logo_xy[1]}[outv]", "-map", "[outv]"])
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


def make_short_thumbnail(proj: str, cfg: dict, out_path: str) -> None:
    tpl = int(cfg.get("template_id", 0)) % 4
    p1 = cfg.get("p1_imgs", ["football_stadium_night.jpg"])
    bg_img = cfg.get("thumbnail_img", p1[0])
    kicker = E.esc_dt(cfg.get("thumb_kicker", "@FIFALIFE-SURAJ"))
    line1 = E.esc_dt(cfg.get("thumb_line1", cfg.get("hook_pill", "FOOTBALL STORY")))
    line2 = E.esc_dt(cfg.get("thumb_line2", cfg.get("twist_main", "WATCH TILL END")))
    accent = {0: "0x10b981", 1: "0x38bdf8", 2: "0xf59e0b", 3: "0xa855f7"}[tpl]

    vf = ",".join([
        "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1",
        "eq=contrast=1.14:saturation=1.18:brightness=-0.04",
        "vignette=PI/4",
        "drawbox=x=0:y=1240:w=1080:h=680:color=0x04070f@0.84:t=fill",
        f"drawbox=x=0:y=1240:w=1080:h=8:color={accent}@0.95:t=fill",
        f"drawbox=x=64:y=110:w=620:h=60:color={accent}@0.92:t=fill",
        f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{kicker}':x=88:y=126:fontsize=28:fontcolor=0x040812",
        f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line1}':x=64:y=1310:fontsize=64:fontcolor=0xF5B700:shadowcolor=0x000000:shadowx=3:shadowy=3",
        f"drawtext=fontfile=assets/fonts/FreeSansBold.ttf:expansion=none:text='{line2}':x=64:y=1410:fontsize=50:fontcolor=0xFFFFFF:shadowcolor=0x000000:shadowx=3:shadowy=3",
    ])
    logo_rel = f"assets/scenes/{cfg.get('logo_img', 'channel_logo.jpg')}"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", f"assets/scenes/{bg_img}"]
    if os.path.exists(os.path.join(proj, logo_rel)):
        cmd.extend(["-i", logo_rel, "-filter_complex", f"[0:v]{vf}[base];[1:v]scale=136:136:force_original_aspect_ratio=increase,crop=136:136,pad=144:144:4:4:color={accent}[logo];[base][logo]overlay=x=872:y=90[outv]", "-map", "[outv]"])
    else:
        cmd.extend(["-vf", vf])
    cmd.extend(["-frames:v", "1", "-q:v", "2", out_path])
    subprocess.run(cmd, cwd=proj, check=True)


async def run_pipeline(cfg_path: str, out_dir: str, offline: bool = False) -> tuple[str, str]:
    with open(cfg_path, encoding="utf-8") as f:
        cfg = SE.enhance_short_config(json.load(f))

    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    proj = os.path.join(out_dir, "short_build")
    os.makedirs(os.path.join(proj, "assets", "segs"), exist_ok=True)

    E.copy_shared_assets(proj, cfg.get("scenes_dir", "football_scenes"))
    beats = _build_beats(cfg)
    if not offline:
        try:
            _uv_map = UV.fetch_unique_images(
                cfg,
                [b["text"] for b in beats],
                os.path.join(proj, "assets", "scenes"),
                os.path.join(E.ROOT, "used_visuals.json"),
                orient="portrait",
                niche="football",
                skip_indices={5},
            )
            for _bi, _fname in _uv_map.items():
                if 0 <= _bi < len(beats):
                    beats[_bi]["img"] = _fname
        except Exception as _exc:
            print(f"[WARN] unique_visuals skipped: {type(_exc).__name__}: {_exc}")

    total, timeline, master_wav = await E.build_audio_and_timeline(
        proj,
        beats,
        voice=cfg.get("voice", E.DEFAULT_VOICE),
        seed=int(cfg.get("seed", 1)),
        offline=offline,
    )

    logo_src = os.path.join(proj, "assets", "scenes", cfg.get("logo_img", "channel_logo.jpg"))
    logo_badge_abs = os.path.join(proj, "assets", "host_logo_54.jpg")
    if os.path.exists(logo_src):
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", logo_src,
                "-vf", "scale=54:54:force_original_aspect_ratio=increase,crop=54:54",
                "-frames:v", "1", "-q:v", "2", logo_badge_abs,
            ],
            check=True,
        )

    for b in beats:
        E.bake_plate(proj, b["img"], b.get("grade", "emerald"), 1440, 2560)

    danger = {w.lower() for w in cfg.get("danger_words", [])}
    clue = {w.lower() for w in cfg.get("clue_words", [])}
    cta = {"comment", "subscribe", "fifalife", "below"}
    cta.update(w.lower() for w in cfg.get("cta_words", []))

    workers = min(3, max(1, os.cpu_count() or 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_render_beat, proj, seg, len(timeline), cfg, danger, clue, cta) for seg in timeline]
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

    out_mp4 = os.path.abspath(os.path.join(out_dir, "short.mp4"))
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
    make_short_thumbnail(proj, cfg, thumb_path)

    meta_json = os.path.abspath(os.path.join(out_dir, "resolved_metadata.json"))
    with open(meta_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "title": cfg["yt_title"],
                "description": cfg["yt_description"],
                "tags": cfg.get("yt_tags", []),
                "category_id": str(cfg.get("category_id", "17")),
                "lang": cfg.get("lang", "en"),
                "template_id": cfg.get("template_id", 0),
                "viewer_question": cfg.get("viewer_question", ""),
                "thumbnail_path": thumb_path,
                "duration_sec": round(total, 2),
                "video_path": out_mp4,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    meta_md = os.path.abspath(os.path.join(out_dir, "youtube_upload_pack.md"))
    with open(meta_md, "w", encoding="utf-8") as f:
        f.write(
            f"# YouTube Shorts Upload Pack (@fifalife-suraj)\n\n"
            f"- **Video File:** `{out_mp4}` ({total:.1f}s, 1080x1920, 30 fps)\n"
            f"- **Category:** Sports (`{cfg.get('category_id', '17')}`)\n"
            f"- **Language:** `{cfg.get('lang', 'en')}`\n"
            f"- **Title:** {cfg['yt_title']}\n"
            f"- **Tags:** {', '.join(cfg.get('yt_tags', []))}\n\n"
            f"## Description\n{cfg['yt_description']}\n"
        )
    print(f"RENDER_DONE={out_mp4}")
    return out_mp4, meta_json


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--offline-audio", action="store_true")
    args = ap.parse_args()
    asyncio.run(run_pipeline(args.config, args.out_dir, offline=args.offline_audio))
