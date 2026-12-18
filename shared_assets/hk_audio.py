"""Audio: voiceover analysis + line alignment, procedural horror score & SFX, final mix.

Everything is numpy at 48 kHz mono. No network, no ML models needed.
"""
import os, re, subprocess, math
import numpy as np

SR = 48000

# ------------------------------------------------------------------ io
def load_audio(path, sr=SR):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32).copy()

def save_wav(path, x, sr=SR):
    x = np.clip(x, -1, 1)
    p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", path],
                       input=x.astype(np.float32).tobytes(), check=True)

# ------------------------------------------------------------------ filters
def fft_filter(x, lo=None, hi=None, sr=SR):
    n = len(x)
    if n == 0:
        return x
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / sr)
    m = np.ones_like(f)
    if lo:
        m *= 1 / (1 + (lo / np.maximum(f, 1e-3)) ** 4)
    if hi:
        m *= 1 / (1 + (f / hi) ** 4)
    return np.fft.irfft(X * m, n).astype(np.float32)

def env(n, a, d, sr=SR, curve=3.0):
    """attack seconds a, then exponential-ish decay over d seconds."""
    t = np.arange(n) / sr
    e = np.where(t < a, t / max(a, 1e-4), np.exp(-curve * (t - a) / max(d, 1e-4)))
    return e.astype(np.float32)

def noise(n, seed=0):
    return np.random.default_rng(seed).standard_normal(n).astype(np.float32)

def norm(x, peak=0.9):
    m = np.max(np.abs(x)) if len(x) else 0
    return x * (peak / m) if m > 0 else x

# ------------------------------------------------------------------ SFX (procedural)
def sfx_hit(sr=SR):
    n = int(2.2 * sr); t = np.arange(n) / sr
    f = 32 + 90 * np.exp(-t * 6)
    boom = np.sin(2 * np.pi * np.cumsum(f) / sr) * env(n, 0.005, 1.6)
    crack = fft_filter(noise(n, 1), 200, 4000) * env(n, 0.002, 0.12, curve=6)
    return norm(boom * 1.0 + crack * 0.35)

def sfx_stinger(sr=SR):
    n = int(2.6 * sr); t = np.arange(n) / sr
    x = np.zeros(n, np.float32)
    for i, fr in enumerate([880, 932, 988, 1046, 1108, 1174]):   # dissonant cluster
        trem = 1 + 0.4 * np.sin(2 * np.pi * (11 + i) * t)
        saw = 2 * ((t * fr) % 1) - 1
        x += (saw * trem).astype(np.float32)
    x = fft_filter(x, 300, 5000) * env(n, 0.01, 1.8)
    h = np.zeros(n, np.float32); hh = sfx_hit()[:n]; h[:len(hh)] = hh
    return norm(norm(x) * 0.7 + h * 0.6)

def sfx_whoosh(sr=SR, dur=0.9):
    n = int(dur * sr); t = np.arange(n) / sr
    e = np.sin(np.pi * np.clip(t / dur, 0, 1)) ** 2
    lo = fft_filter(noise(n, 3), 300, 1500); hi = fft_filter(noise(n, 4), 1500, 6000)
    k = t / dur
    return norm((lo * (1 - k) + hi * k) * e)

def sfx_riser(sr=SR, dur=2.0):
    n = int(dur * sr); t = np.arange(n) / sr
    f = 120 + 900 * (t / dur) ** 2
    tone = np.sin(2 * np.pi * np.cumsum(f) / sr)
    nz = fft_filter(noise(n, 5), 800, 8000)
    e = (t / dur) ** 2.5
    return norm((tone * 0.5 + nz * 0.5) * e)

def _thump(n, f0, sr=SR, seed=0):
    t = np.arange(n) / sr
    return (np.sin(2 * np.pi * f0 * t * (1 + 0.3 * np.exp(-t * 30))) * env(n, 0.002, 0.18, curve=5) +
            fft_filter(noise(n, seed), 100, 2500) * env(n, 0.001, 0.03, curve=8) * 0.6)

def sfx_knock(sr=SR, times=3):
    n = int((0.35 * times + 0.4) * sr); x = np.zeros(n, np.float32)
    for i in range(times):
        k = _thump(int(0.4 * sr), 140 + i * 6, seed=10 + i)
        s = int(i * 0.35 * sr); x[s:s + len(k)] += k
    return norm(x)

def sfx_heartbeat(sr=SR, beats=3):
    n = int((beats * 0.9 + 0.5) * sr); x = np.zeros(n, np.float32)
    for i in range(beats):
        for j, off in enumerate((0, 0.22)):
            k = _thump(int(0.4 * sr), 55, seed=20 + i) * (1 if j == 0 else 0.7)
            s = int((i * 0.9 + off) * sr); x[s:s + len(k)] += k
    return norm(fft_filter(x, None, 400))

def sfx_thunder(sr=SR):
    n = int(4 * sr)
    x = fft_filter(noise(n, 7), 30, 700) * env(n, 0.05, 3.2, curve=2.5)
    crack = fft_filter(noise(n, 8), 800, 6000) * env(n, 0.002, 0.25, curve=5)
    return norm(x + crack * 0.5)

def sfx_bell(sr=SR):
    n = int(3.5 * sr); t = np.arange(n) / sr
    x = sum(np.sin(2 * np.pi * f * t) * np.exp(-t * d) * a for f, d, a in
            [(520, 1.1, 1), (1250, 1.8, 0.5), (1890, 2.5, 0.35), (2730, 3.2, 0.2)])
    return norm(x.astype(np.float32))

def sfx_drone_hit(sr=SR):
    """long low swell used under part cards"""
    n = int(3.0 * sr); t = np.arange(n) / sr
    x = np.sin(2 * np.pi * 41 * t) + 0.5 * np.sin(2 * np.pi * 61.7 * t)
    return norm((x * env(n, 0.4, 2.4, curve=2)).astype(np.float32))

def sfx_glass(sr=SR):
    n = int(1.2 * sr)
    x = fft_filter(noise(n, 9), 2500, 9000) * env(n, 0.001, 0.5, curve=5)
    t = np.arange(n) / sr
    x += sum(np.sin(2 * np.pi * f * t) * np.exp(-t * 6) * 0.3 for f in (2900, 3710, 4480))
    return norm(x.astype(np.float32))

def sfx_wind(sr=SR, dur=4.0):
    n = int(dur * sr); t = np.arange(n) / sr
    x = fft_filter(noise(n, 12), 200, 1200) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.35 * t))
    e = np.minimum(1, np.minimum(t / 0.8, (dur - t) / 0.8))
    return norm(x * e)

def sfx_sub_drop(sr=SR):
    n = int(1.8 * sr); t = np.arange(n) / sr
    f = 95 * np.exp(-t * 2.8) + 28
    sub = np.sin(2 * np.pi * np.cumsum(f) / sr) * env(n, 0.01, 1.5, curve=2.2)
    return norm(sub)


def sfx_scan_pulse(sr=SR):
    n = int(0.85 * sr); t = np.arange(n) / sr
    tone = (np.sin(2 * np.pi * 660 * t) * 0.6 + np.sin(2 * np.pi * 1320 * t) * 0.25)
    e = np.exp(-t * 6.5) * (1 - np.exp(-t * 140))
    return norm((tone * e).astype(np.float32))


SFX = {"hit": sfx_hit, "stinger": sfx_stinger, "whoosh": sfx_whoosh, "riser": sfx_riser, "knock": sfx_knock,
       "heartbeat": sfx_heartbeat, "thunder": sfx_thunder, "bell": sfx_bell, "boom": sfx_drone_hit,
       "glass": sfx_glass, "wind": sfx_wind, "sub_drop": sfx_sub_drop, "scan_pulse": sfx_scan_pulse}
SFX_GAIN = {"hit": 0.55, "stinger": 0.45, "whoosh": 0.3, "riser": 0.35, "knock": 0.6, "heartbeat": 0.6,
            "thunder": 0.5, "bell": 0.3, "boom": 0.45, "glass": 0.35, "wind": 0.25, "sub_drop": 0.42, "scan_pulse": 0.22}

def get_sfx(name, sfx_dir=None):
    """User-supplied file (sfx_dir/<name>.mp3|wav) wins over the synthesized one."""
    if sfx_dir:
        for ext in (".mp3", ".wav", ".m4a", ".ogg"):
            p = os.path.join(sfx_dir, name + ext)
            if os.path.exists(p):
                return norm(load_audio(p))
    if name not in SFX:
        raise ValueError("unknown sfx %s (use one of %s)" % (name, ", ".join(SFX)))
    return SFX[name]()

# ------------------------------------------------------------------ score
def horror_bed(seconds, seed=1, sr=SR):
    """Seamless dark drone loop tiled to length: low beating fifths + breathy noise + far eerie tone."""
    L = 32.0; n = int(L * sr); t = np.arange(n) / sr
    rng = np.random.default_rng(seed)
    base = rng.choice([36.7, 41.2, 43.65, 49.0])
    x = (np.sin(2 * np.pi * base * t) * 0.55 + np.sin(2 * np.pi * base * 1.5 * t + 0.3) * 0.3 +
         np.sin(2 * np.pi * (base * 2 + 0.25) * t) * 0.18)
    x *= 0.75 + 0.25 * np.sin(2 * np.pi * t / L * 2)          # slow swell (integer cycles -> seamless)
    air = fft_filter(noise(n, seed + 3), 150, 900) * (0.5 + 0.5 * np.sin(2 * np.pi * t / L * 3 + 1)) * 0.35
    eerie_f = base * 16 * rng.choice([1.0, 1.059, 1.122])
    eerie = np.sin(2 * np.pi * eerie_f * t + 3 * np.sin(2 * np.pi * 0.25 * t)) * 0.06 * (0.5 + 0.5 * np.sin(2 * np.pi * t / L))
    loop = norm((x + air + eerie).astype(np.float32), 0.8)
    # seamless: crossfade end into start
    cf = int(1.0 * sr)
    loop[:cf] = loop[:cf] * np.linspace(0, 1, cf) + loop[-cf:] * np.linspace(1, 0, cf)
    loop = loop[:-cf]
    reps = int(math.ceil(seconds * sr / len(loop))) + 1
    return np.tile(loop, reps)[:int(seconds * sr)]


def science_bed(seconds, seed=1, sr=SR):
    """Seamless atmospheric dark-science pulse bed: warm suspended pad + clockwork shimmer."""
    L = 32.0; n = int(L * sr); t = np.arange(n) / sr
    rng = np.random.default_rng(seed)
    base = rng.choice([55.0, 61.74, 65.41, 73.42])  # A1, B1, C2, D2
    pad = (
        np.sin(2 * np.pi * base * t) * 0.48
        + np.sin(2 * np.pi * base * 1.5 * t + 0.4) * 0.26
        + np.sin(2 * np.pi * base * 2.25 * t) * 0.14
        + np.sin(2 * np.pi * base * 3.0 * t) * 0.08
    )
    pad *= 0.72 + 0.28 * np.sin(2 * np.pi * t / L * 2)
    pulse_env = 0.5 + 0.5 * np.sin(2 * np.pi * 1.5 * t)
    shimmer = np.sin(2 * np.pi * (base * 8) * t) * (pulse_env ** 4) * 0.055
    air = fft_filter(noise(n, seed + 17), 180, 1100) * (0.45 + 0.35 * np.sin(2 * np.pi * t / L * 3)) * 0.22
    loop = norm((pad + shimmer + air).astype(np.float32), 0.75)
    cf = int(1.0 * sr)
    loop[:cf] = loop[:cf] * np.linspace(0, 1, cf) + loop[-cf:] * np.linspace(1, 0, cf)
    loop = loop[:-cf]
    reps = int(math.ceil(seconds * sr / len(loop))) + 1
    return np.tile(loop, reps)[:int(seconds * sr)]

def music_track(path, seconds, sr=SR):
    x = norm(load_audio(path), 0.8)
    reps = int(math.ceil(seconds * sr / max(1, len(x)))) + 1
    return np.tile(x, reps)[:int(seconds * sr)]

# ------------------------------------------------------------------ VO analysis + alignment
def speech_intervals(vo, sr=SR, min_gap=0.14, min_speech=0.08):
    hop = int(0.01 * sr)
    n = len(vo) // hop
    if n == 0:
        return []
    fr = vo[:n * hop].reshape(n, hop)
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-9)
    floor = np.percentile(db, 10); peak = np.percentile(db, 98)
    thr = max(floor + 12, peak - 38)
    on = db > thr
    ivs = []; s = None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        if not v and s is not None:
            ivs.append([s, i]); s = None
    if s is not None:
        ivs.append([s, n])
    merged = []
    for a, b in ivs:
        if merged and (a - merged[-1][1]) * 0.01 < min_gap:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a * 0.01, b * 0.01) for a, b in merged if (b - a) * 0.01 >= min_speech]

def clean_caption(text):
    return re.sub(r"[\*\^]", "", text)

def line_weight(text):
    t = clean_caption(text)
    letters = len(re.sub(r"[^\w]", "", t))
    pauses = t.count("...") * 3 + t.count(",") * 1 + t.count("—") * 2
    return max(4, letters + pauses)

def align_lines(lines, ivs, total):
    """Return [(start,end)] per caption line, using pauses in the voiceover.
    Picks N-1 silence gaps as line boundaries by DP (closest to proportional position, preferring long gaps)."""
    N = len(lines)
    if N == 0:
        return []
    if not ivs:
        ivs = [(0.0, total)]
    w = np.array([line_weight(l) for l in lines], float)
    gaps = [(ivs[i][1], ivs[i + 1][0]) for i in range(len(ivs) - 1)]
    sp = np.array([b - a for a, b in ivs]); cum_sp = np.concatenate([[0], np.cumsum(sp)])
    S = cum_sp[-1]
    expected = S * np.cumsum(w)[:-1] / w.sum()           # speech-time position of each boundary
    G = len(gaps)
    if N == 1:
        return [(ivs[0][0], ivs[-1][1])]
    if G >= N - 1:
        gpos = cum_sp[1:G + 1]                             # speech time before gap g
        glen = np.array([b - a for a, b in gaps])
        unit = S / N
        INF = 1e18
        prev = np.full(G, INF); back = np.zeros((N - 1, G), int)
        for k in range(N - 1):
            cost = np.abs(gpos - expected[k]) / unit - 0.9 * np.minimum(glen, 0.7) / 0.7
            cur = np.full(G, INF)
            if k == 0:
                cur = cost.copy()
            else:
                best = INF; bi = -1
                for g in range(G):
                    if g - 1 >= 0 and prev[g - 1] < best:
                        best = prev[g - 1]; bi = g - 1
                    if bi >= 0:
                        cur[g] = best + cost[g]; back[k, g] = bi
            prev = cur
        g = int(np.argmin(prev)); chosen = [g]
        for k in range(N - 2, 0, -1):
            g = back[k, g]; chosen.append(g)
        chosen = chosen[::-1]
        out = []; start = ivs[0][0]
        for k, g in enumerate(chosen):
            out.append((start, gaps[g][0])); start = gaps[g][1]
        out.append((start, ivs[-1][1]))
        return out
    # not enough pauses: map proportional speech-time back to real time
    def sp2t(x):
        i = int(np.searchsorted(cum_sp, x, side="right") - 1); i = min(max(i, 0), len(ivs) - 1)
        return ivs[i][0] + (x - cum_sp[i])
    b = [ivs[0][0]] + [sp2t(e) for e in expected] + [ivs[-1][1]]
    return [(b[i], b[i + 1]) for i in range(N)]

def parse_srt(path):
    txt = open(path, encoding="utf-8").read()
    cues = []
    for m in re.finditer(r"(\d\d):(\d\d):(\d\d)[,.](\d+)\s*-->\s*(\d\d):(\d\d):(\d\d)[,.](\d+)", txt):
        g = [int(v) for v in m.groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 10 ** len(m.group(4))
        b = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 10 ** len(m.group(8))
        cues.append((a, b))
    return cues

def word_times(text, start, end):
    """Reveal time for each word of a caption line (proportional to word length)."""
    words = clean_caption(text).split()
    ws = np.array([len(x) + 1.5 for x in words], float)
    if len(words) == 0:
        return []
    span = max(0.2, end - start)
    c = np.concatenate([[0], np.cumsum(ws)[:-1]]) / ws.sum()
    return list(start + c * span * 0.92)

def loudnorm(in_wav, out_wav, target=-14):
    """Two-pass EBU R128 loudness normalisation (accurate to about 0.5 LU)."""
    import json as _j
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", in_wav, "-af",
                        "loudnorm=I=%d:TP=-1.5:LRA=11:print_format=json" % target, "-f", "null", "-"],
                       capture_output=True, text=True)
    txt = r.stderr
    try:
        m = _j.loads(txt[txt.rindex("{"):txt.rindex("}") + 1])
        af = ("loudnorm=I=%d:TP=-1.5:LRA=11:measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true"
              % (target, m["input_i"], m["input_tp"], m["input_lra"], m["input_thresh"], m["target_offset"]))
    except Exception:
        af = "loudnorm=I=%d:TP=-1.5:LRA=11" % target
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", in_wav, "-af", af, "-ar", str(SR), out_wav], check=True)


# ------------------------------------------------------------------ natural multi-clause TTS
def split_spoken_clauses(text: str, min_words: int = 4) -> list[tuple[str, float]]:
    """Split text into natural breath clauses with pause durations (comma/dash 0.11s, sentence 0.20s)."""
    raw_parts = re.split(r"(?<=[.!?;:—,])\s+|\s+—\s+", text.strip())
    clauses = []
    buf = ""
    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        buf = f"{buf} {part}".strip() if buf else part
        # Keep short lead-ins ("Never,", "Wait,") attached to avoid unnatural staccato chops
        if len(buf.split()) >= min_words or buf.endswith((".", "?", "!")):
            p = 0.20 if buf.endswith((".", "?", "!")) else 0.11
            clauses.append((buf, p))
            buf = ""
    if buf:
        if clauses and len(buf.split()) < 3:
            prev_txt, _ = clauses[-1]
            clauses[-1] = (f"{prev_txt} {buf}".strip(), 0.20 if buf.endswith((".", "?", "!")) else 0.11)
        else:
            clauses.append((buf, 0.0))
    if clauses:
        last_txt, _ = clauses[-1]
        clauses[-1] = (last_txt, 0.0)
    return clauses or [(text.strip(), 0.0)]


_VOICE_FALLBACKS = {
    "en-US-AndrewMultilingualNeural": [
        "en-US-AndrewNeural",
        "en-US-BrianMultilingualNeural",
        "en-US-GuyNeural",
    ],
    "en-US-AndrewNeural": [
        "en-US-AndrewMultilingualNeural",
        "en-US-BrianMultilingualNeural",
        "en-US-GuyNeural",
    ],
}


def _tts_attempt_plan(voice: str, rate: str, pitch: str) -> list[tuple[str, str, str, float]]:
    """Build ordered TTS attempts prioritizing host voice constancy before same-register fallbacks."""
    plan = [
        (voice, rate, pitch, 0.0),
        (voice, rate, pitch, 2.5),
        (voice, rate, pitch, 6.0),
        (voice, "+0%", "+0Hz", 9.0),
    ]
    fallbacks = _VOICE_FALLBACKS.get(voice, ["en-US-AndrewNeural", "en-US-GuyNeural"])
    for fb_idx, fb_voice in enumerate(fallbacks):
        if fb_voice != voice:
            fb_rate = rate if fb_idx == 0 else "+0%"
            fb_pitch = pitch if fb_idx == 0 else "+0Hz"
            plan.append((fb_voice, fb_rate, fb_pitch, 3.5))
    return plan


async def _synthesize_clause_edge_tts(
    clause_txt: str,
    voice: str,
    rate: str,
    pitch: str,
) -> tuple[bytearray, list[dict]]:
    """Synthesize one spoken clause with bounded timeout, backoff retries, and same-register voice fallback."""
    import asyncio
    import edge_tts

    plan = _tts_attempt_plan(voice, rate, pitch)
    last_err = None
    for idx, (cand_voice, cand_rate, cand_pitch, delay_s) in enumerate(plan):
        if delay_s > 0.0:
            await asyncio.sleep(delay_s)

        async def _stream_once(v: str, r: str, p: str) -> tuple[bytearray, list[dict]]:
            comm = edge_tts.Communicate(
                clause_txt,
                v,
                rate=r,
                pitch=p,
                boundary="WordBoundary",
            )
            bytes_buf = bytearray()
            words_buf = []
            async for ch in comm.stream():
                if ch["type"] == "audio":
                    bytes_buf.extend(ch["data"])
                elif ch["type"] == "WordBoundary":
                    s = ch["offset"] / 10_000_000.0
                    d = ch["duration"] / 10_000_000.0
                    words_buf.append({"text": ch["text"], "start": s, "end": s + max(d, 0.10)})
            if not bytes_buf:
                raise RuntimeError(f"edge_tts returned empty audio for voice={v}")
            return bytes_buf, words_buf

        try:
            audio_bytes, clause_words = await asyncio.wait_for(
                _stream_once(cand_voice, cand_rate, cand_pitch), timeout=15.0
            )
            if idx >= 4 or cand_voice != voice:
                print(
                    f"[WARN] edge_tts recovered on attempt {idx + 1} with voice={cand_voice} rate={cand_rate} pitch={cand_pitch}"
                )
            return audio_bytes, clause_words
        except Exception as exc:
            last_err = exc
            print(
                f"[WARN] edge_tts attempt {idx + 1}/{len(plan)} failed (voice={cand_voice}, rate={cand_rate}, pitch={cand_pitch}): {type(exc).__name__}: {exc}"
            )
    raise last_err


async def synth_natural_vo(
    text: str,
    voice: str,
    out_wav: str,
    work_dir: str,
    prefix: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    gain: float = 1.0,
) -> tuple[list[dict], float]:
    """Synthesize expressive, comma-paused narration with broadcast studio EQ and aligned WordBoundary timings."""
    import asyncio

    os.makedirs(work_dir, exist_ok=True)
    clauses = split_spoken_clauses(text)
    pieces = []
    words = []
    cursor = 0.0

    af = (
        f"highpass=f=80,"
        f"equalizer=f=150:t=q:w=1.2:g=3.2,"
        f"equalizer=f=3000:t=q:w=1.3:g=1.8,"
        f"equalizer=f=6200:t=q:w=2.0:g=-3.8,"
        f"acompressor=threshold=-18dB:ratio=2.4:attack=15:release=115,"
        f"aecho=0.8:0.9:11:0.04,"
        f"volume={gain}"
    )

    for ci, (clause_txt, breath_pause) in enumerate(clauses):
        raw_mp3 = os.path.join(work_dir, f"{prefix}_c{ci:02d}.mp3")
        raw_wav = os.path.join(work_dir, f"{prefix}_c{ci:02d}.wav")
        if ci > 0:
            # Small inter-clause pause avoids rapid burst rate-limiting on shared runners
            await asyncio.sleep(0.25)
        audio_bytes, clause_words = await _synthesize_clause_edge_tts(clause_txt, voice, rate, pitch)

        with open(raw_mp3, "wb") as f:
            f.write(audio_bytes)

        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", raw_mp3, "-af", af, "-ac", "1", "-ar", str(SR), raw_wav],
            check=True,
        )
        samples = load_audio(raw_wav, SR)
        dur = len(samples) / float(SR)
        for w in clause_words:
            ws = min(w["start"], max(0.0, dur - 0.08))
            we = min(max(ws + 0.08, w["end"]), dur)
            words.append({
                "text": w["text"],
                "start": round(cursor + ws, 3),
                "end": round(cursor + we, 3),
            })

        pieces.append(samples)
        cursor += dur
        if breath_pause > 0.0:
            gap_n = int(round(breath_pause * SR))
            pieces.append(np.zeros(gap_n, np.float32))
            cursor += gap_n / float(SR)

    combined = np.concatenate(pieces) if pieces else np.zeros(int(0.5 * SR), np.float32)
    # Add ultra-quiet studio room air (-52 dBFS) so natural pauses never cut to digital dead silence
    room_air = fft_filter(noise(len(combined), seed=abs(hash(prefix)) % 10000), 120, 1400, SR) * 0.0025
    combined = np.clip(combined + room_air, -0.98, 0.98)
    save_wav(out_wav, combined, SR)
    return words, len(combined) / float(SR)
