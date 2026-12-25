"""Consistent Gemini TTS documentary narration synthesizer with multi-model & multi-key
rotation, single-call batching (saves API quota), silence-valley beat splitting, studio EQ,
and automatic edge-tts fallback.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
import wave

import numpy as np

SR = 48000
DEFAULT_GEMINI_VOICE = "Charon"
DEFAULT_MODELS = [
    "gemini-2.5-flash-preview-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
]


def _get_api_keys() -> list[str]:
    keys: list[str] = []
    for env_name in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GOOGLE_API_KEY"):
        val = (os.environ.get(env_name) or "").strip()
        if val and val not in keys:
            keys.append(val)
    extra = (os.environ.get("GEMINI_API_KEYS") or "").strip()
    if extra:
        for k in re.split(r"[,;\s]+", extra):
            k = k.strip()
            if k and k not in keys:
                keys.append(k)
    return keys


def _load_audio(path: str, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(raw, np.float32).copy()


def _save_wav(path: str, x: np.ndarray, sr: int = SR) -> None:
    x = np.clip(x, -0.98, 0.98).astype(np.float32)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", path],
        input=x.tobytes(),
        check=True,
    )


def _decode_inline_audio(part: dict, out_wav: str) -> None:
    mime = (part.get("mimeType") or "").lower()
    raw = base64.b64decode(part["data"])
    if "wav" in mime or raw[:4] == b"RIFF":
        with open(out_wav, "wb") as f:
            f.write(raw)
        return
    m = re.search(r"rate=(\d+)", mime)
    rate = int(m.group(1)) if m else 24000
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(raw)


def _call_gemini_tts_once(prompt_text: str, voice_name: str, out_raw_wav: str) -> str | None:
    keys = _get_api_keys()
    if not keys:
        return None
    env_models = (os.environ.get("GEMINI_TTS_MODELS") or "").strip()
    models = [m.strip() for m in env_models.split(",") if m.strip()] if env_models else list(DEFAULT_MODELS)
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            },
        },
    }).encode("utf-8")

    for model in models:
        for ki, key in enumerate(keys):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                cands = data.get("candidates") or []
                for c in cands:
                    for p in (c.get("content") or {}).get("parts") or []:
                        if p.get("inlineData") and p["inlineData"].get("data"):
                            _decode_inline_audio(p["inlineData"], out_raw_wav)
                            if os.path.exists(out_raw_wav) and os.path.getsize(out_raw_wav) > 2000:
                                print(f"[INFO] TTS_BACKEND=gemini model={model} key_slot={ki + 1} voice={voice_name}")
                                return model
            except urllib.error.HTTPError as exc:
                err_txt = exc.read().decode("utf-8", errors="replace")[:180].replace("\n", " ")
                print(f"[WARN] Gemini TTS failed model={model} key_slot={ki + 1} HTTP {exc.code}: {err_txt}")
                # On 429 quota for a project-shared key, move immediately to next model
                if exc.code == 429:
                    break
            except Exception as exc:
                print(f"[WARN] Gemini TTS error model={model} key_slot={ki + 1}: {type(exc).__name__}: {exc}")
    return None


def _trim_silence(samples: np.ndarray, sr: int = SR, thresh: float = 0.008) -> np.ndarray:
    win = max(1, int(0.02 * sr))
    n_win = len(samples) // win
    if n_win < 4:
        return samples
    rms = np.sqrt(np.mean(samples[: n_win * win].reshape(n_win, win) ** 2, axis=1))
    loud = np.where(rms > thresh)[0]
    if len(loud) == 0:
        return samples
    s_idx = max(0, (int(loud[0]) - 3) * win)
    e_idx = min(len(samples), (int(loud[-1]) + 4) * win)
    return samples[s_idx:e_idx]


def _split_by_silence_valleys(samples: np.ndarray, texts: list[str], sr: int = SR) -> list[np.ndarray]:
    k = len(texts)
    if k <= 1:
        return [samples]
    win = max(1, int(0.02 * sr))
    n_win = len(samples) // win
    if n_win < k * 25:
        weights = np.array([max(1, len(t)) for t in texts], dtype=np.float64)
        cuts = np.cumsum(weights)[:-1] / np.sum(weights)
        idxs = [int(round(c * len(samples))) for c in cuts]
        bounds = [0] + idxs + [len(samples)]
        return [samples[bounds[i]:bounds[i + 1]] for i in range(k)]

    rms = np.sqrt(np.mean(samples[: n_win * win].reshape(n_win, win) ** 2, axis=1))
    # Smooth over 260 ms so brief consonant closures aren't mistaken for paragraph pauses
    kern = np.ones(13, dtype=np.float32) / 13.0
    smooth = np.convolve(rms, kern, mode="same")

    # Estimate relative duration weights using chars + punctuation pauses
    def _weight(t: str) -> float:
        return max(12.0, len(t) + 8.0 * t.count(".") + 5.0 * t.count("?") + 5.0 * t.count("!") + 3.0 * t.count(","))

    weights = np.array([_weight(t) for t in texts], dtype=np.float64)
    cum_frac = np.cumsum(weights)[:-1] / np.sum(weights)

    split_samples: list[int] = []
    prev_win = int(0.6 * sr / win)
    min_seg_win = int(0.7 * sr / win)
    for bi, frac in enumerate(cum_frac):
        remaining_segs = (k - 1) - bi
        target_w = int(round(frac * n_win))
        lo = max(prev_win + min_seg_win, target_w - int(n_win * 0.14))
        hi = min(n_win - remaining_segs * min_seg_win, target_w + int(n_win * 0.14))
        if hi <= lo:
            best_w = max(prev_win + 5, min(n_win - 5, target_w))
        else:
            # Prefer deep silence valley, with light quadratic bias toward expected position
            seg = smooth[lo:hi]
            max_e = float(np.max(seg)) + 1e-6
            pos_pen = ((np.arange(lo, hi) - target_w) / max(1.0, (hi - lo) * 0.8)) ** 2 * 0.25
            score = (seg / max_e) + pos_pen
            best_w = lo + int(np.argmin(score))
        split_samples.append(best_w * win)
        prev_win = best_w

    bounds = [0] + split_samples + [len(samples)]
    return [_trim_silence(samples[bounds[i]:bounds[i + 1]], sr=sr) for i in range(k)]


def _proportional_words(text: str, dur: float) -> list[dict]:
    tokens = text.split()
    if not tokens:
        return []
    weights = []
    for tok in tokens:
        w = max(2.0, float(len(re.sub(r"[^\w]", "", tok)) or 1))
        if tok.endswith((",", ";", ":", "—", "-")):
            w += 2.2
        elif tok.endswith((".", "?", "!")):
            w += 3.5
        weights.append(w)
    total_w = sum(weights)
    words = []
    t = 0.0
    for tok, w in zip(tokens, weights):
        wd = max(0.08, dur * (w / total_w))
        words.append({"text": tok, "start": round(t, 3), "end": round(min(dur, t + wd), 3)})
        t += wd
    if words:
        words[-1]["end"] = round(dur, 3)
    return words


def synth_batch_gemini(
    texts: list[str],
    out_wavs: list[str],
    work_dir: str,
    voice_name: str | None = None,
    gain: float = 1.0,
    style_hint: str = "warm, friendly, conversational tone, like explaining to a friend; natural pauses; stress key words; steady pacing; not an advertisement",
    batch_tag: str = "batch",
) -> list[tuple[list[dict], float]] | None:
    """Synthesize multiple narration beats in ONE Gemini TTS call and split cleanly per beat.

    Returns list of (words, dur_sec) matching texts, or None if Gemini TTS is unavailable/exhausted.
    """
    if not texts or len(texts) != len(out_wavs):
        return None
    if not _get_api_keys():
        return None
    os.makedirs(work_dir, exist_ok=True)
    voice = (voice_name or os.environ.get("GEMINI_TTS_VOICE") or DEFAULT_GEMINI_VOICE).strip()
    raw_wav = os.path.join(work_dir, f"{batch_tag}_gemini_raw.wav")
    eq_wav = os.path.join(work_dir, f"{batch_tag}_gemini_eq.wav")

    joined = "\n\n... \n\n".join(t.strip() for t in texts)
    prompt = (
        f"Read the following script aloud verbatim from start to finish in a {style_hint}. "
        f"Pause briefly and clearly between each paragraph, keeping the exact same voice, tone, and speed throughout. "
        f"Do not speak any labels, instructions, or extra words:\n\n{joined}"
    )

    used_model = _call_gemini_tts_once(prompt, voice, raw_wav)
    if not used_model:
        return None

    af = (
        f"highpass=f=75,"
        f"equalizer=f=145:t=q:w=1.2:g=2.4,"
        f"equalizer=f=3200:t=q:w=1.3:g=1.4,"
        f"acompressor=threshold=-18dB:ratio=2.2:attack=15:release=115,"
        f"volume={gain}"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", raw_wav, "-af", af, "-ac", "1", "-ar", str(SR), eq_wav],
        check=True,
    )
    full = _trim_silence(_load_audio(eq_wav, SR), sr=SR)
    # Sanity check: reject clearly truncated/glitched audio
    total_words = sum(len(t.split()) for t in texts)
    if len(full) / float(SR) < max(1.5, total_words * 0.16):
        print(f"[WARN] Gemini TTS audio unusually short ({len(full)/SR:.2f}s for {total_words} words); falling back.")
        return None

    chunks = _split_by_silence_valleys(full, texts, sr=SR)
    rng = np.random.default_rng(abs(hash(batch_tag)) % 100000)
    results: list[tuple[list[dict], float]] = []
    for chunk, txt, dst in zip(chunks, texts, out_wavs):
        # Add ultra-subtle room air (-54 dBFS)
        air = rng.standard_normal(len(chunk)).astype(np.float32) * 0.0018
        _save_wav(dst, np.clip(chunk + air, -0.98, 0.98), SR)
        dur = len(chunk) / float(SR)
        results.append((_proportional_words(txt, dur), dur))
    return results
