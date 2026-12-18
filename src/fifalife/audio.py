"""Zero-cost speech narration and synthesized stadium audio generation."""

from __future__ import annotations

import asyncio
import math
import os
from pathlib import Path
import platform
import subprocess
import wave

import numpy as np

from fifalife.config import DEFAULT_TTS_VOICE

SAMPLE_RATE = 44100


def probe_duration(media_path: Path) -> float:
    """Measure exact media duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def _generate_chime_wav(
    output_wav: Path,
    duration: float,
    role: str,
) -> None:
    """Synthesize a clean, royalty-free stadium pulse/chime WAV bed."""
    total_samples = max(int(SAMPLE_RATE * duration), SAMPLE_RATE)
    t = np.linspace(0.0, duration, total_samples, endpoint=False)

    # Role-based chord frequencies in Hz for subtle original ambiance
    role_chords = {
        "hook": (220.0, 329.63, 440.0),
        "clue": (196.0, 293.66, 392.0),
        "fact": (246.94, 369.99, 493.88),
        "countdown": (261.63, 392.0, 523.25),
        "reveal": (293.66, 440.0, 587.33),
        "outro": (220.0, 277.18, 329.63),
    }
    freqs = role_chords.get(role, (220.0, 329.63, 440.0))

    signal = np.zeros_like(t)
    for idx, freq in enumerate(freqs):
        signal += (0.18 / (idx + 1)) * np.sin(2.0 * math.pi * freq * t)

    # Subtle rhythmic pulse every 0.5s (slightly crisper on countdown scenes)
    beat_hz = 2.0 if role == "countdown" else 1.0
    pulse_env = 0.55 + 0.45 * np.maximum(0.0, np.sin(2.0 * math.pi * beat_hz * t)) ** 4
    signal *= pulse_env

    # Smooth fade-in and fade-out to avoid clicks
    fade_samples = min(int(0.08 * SAMPLE_RATE), total_samples // 4)
    if fade_samples > 0:
        fade_in = np.linspace(0.0, 1.0, fade_samples)
        fade_out = np.linspace(1.0, 0.0, fade_samples)
        signal[:fade_samples] *= fade_in
        signal[-fade_samples:] *= fade_out

    pcm = np.clip(signal * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())


async def _run_edge_tts(text: str, output_mp3: Path, voice: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate="+6%")
    await communicate.save(str(output_mp3))


def _try_windows_sapi(text: str, output_wav: Path, work_dir: Path) -> bool:
    """Offline fallback using built-in Windows SpeechSynthesizer when available."""
    if platform.system() != "Windows":
        return False

    text_file = work_dir / f"{output_wav.stem}_tts.txt"
    ps_file = work_dir / f"{output_wav.stem}_tts.ps1"
    text_file.write_text(text, encoding="utf-8")
    ps_script = (
        "Add-Type -AssemblyName System.Speech\n"
        "$text = Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0]\n"
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$synth.Rate = 1\n"
        "$synth.SetOutputToWaveFile($args[1])\n"
        "$synth.Speak($text)\n"
        "$synth.Dispose()\n"
    )
    ps_file.write_text(ps_script, encoding="utf-8")
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps_file),
            str(text_file),
            str(output_wav),
        ],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and output_wav.is_file() and output_wav.stat().st_size > 1000


def synthesize_scene_audio(
    text: str,
    role: str,
    min_duration: float,
    output_wav: Path,
    work_dir: Path,
    mode: str = "auto",
    voice: str = DEFAULT_TTS_VOICE,
) -> tuple[float, str]:
    """Generate scene audio (speech + subtle original bed) and return (duration, engine)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_speech: Path | None = None
    engine_used = "tone"

    if mode == "auto":
        edge_mp3 = work_dir / f"{output_wav.stem}_edge.mp3"
        try:
            asyncio.run(_run_edge_tts(text, edge_mp3, voice))
            if edge_mp3.is_file() and edge_mp3.stat().st_size > 500:
                raw_speech = edge_mp3
                engine_used = "edge-tts"
        except Exception:
            raw_speech = None

    if raw_speech is None and mode in ("auto", "offline"):
        sapi_wav = work_dir / f"{output_wav.stem}_sapi.wav"
        if _try_windows_sapi(text, sapi_wav, work_dir):
            raw_speech = sapi_wav
            engine_used = "windows-sapi"

    if raw_speech is not None:
        speech_duration = probe_duration(raw_speech)
        # Add brief breathing room after narration
        final_duration = max(min_duration, speech_duration + 0.45)
        bed_wav = work_dir / f"{output_wav.stem}_bed.wav"
        _generate_chime_wav(bed_wav, final_duration, role)
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_speech),
            "-i",
            str(bed_wav),
            "-filter_complex",
            (
                f"[0:a]apad=whole_dur={final_duration:.3f},aresample={SAMPLE_RATE},volume=1.0[v];"
                f"[1:a]aresample={SAMPLE_RATE},volume=0.14[b];"
                "[v][b]amix=inputs=2:duration=longest:normalize=0"
            ),
            "-t",
            f"{final_duration:.3f}",
            "-ac",
            "2",
            "-ar",
            str(SAMPLE_RATE),
            str(output_wav),
        ]
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        return final_duration, engine_used

    # Pure synthesized fallback (deterministic for offline Linux or --tone mode)
    final_duration = max(min_duration, 2.5)
    mono_bed = work_dir / f"{output_wav.stem}_mono_bed.wav"
    _generate_chime_wav(mono_bed, final_duration, role)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(mono_bed),
            "-ac",
            "2",
            "-ar",
            str(SAMPLE_RATE),
            str(output_wav),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return final_duration, engine_used
