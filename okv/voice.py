"""Zero-dependency Offline Voice AI stack (whisper.cpp STT + Piper TTS).

Discovers and invokes bundled offline speech binaries & neural voice models from `<vault>/runtime/`
and `<vault>/ai/` across Windows, macOS, and Linux — enabling hands-free voice chat, offline audio
transcription (LibriVox, NASA Apollo, lectures, notes), and spoken read-aloud for OKV agents.
"""
from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import human_bytes


def _os_key() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _find_binary(vault_dir: Path | None, names: tuple[str, ...]) -> str | None:
    os_dir = _os_key()
    if vault_dir and Path(vault_dir).exists():
        rt = Path(vault_dir) / "runtime" / os_dir
        if rt.exists():
            for nm in names:
                for cand in sorted(rt.rglob(nm)):
                    if cand.is_file():
                        return str(cand)
    for nm in names:
        hit = shutil.which(nm)
        if hit:
            return hit
    return None


def discover_voice_stack(vault_dir: Path | None) -> dict[str, Any]:
    """Inspect bundled offline Whisper STT & Piper TTS binaries and models on `vault_dir`."""
    vp = Path(vault_dir).expanduser().resolve() if (vault_dir and Path(vault_dir).exists()) else None
    is_win = sys.platform == "win32"
    whisper_exe = _find_binary(vp, ("whisper-cli.exe", "main.exe") if is_win else ("whisper-cli", "whisper"))
    piper_exe = _find_binary(vp, ("piper.exe",) if is_win else ("piper",))

    whisper_models: list[dict[str, Any]] = []
    piper_voices: list[dict[str, Any]] = []
    if vp:
        for base in (vp / "ai", vp / "models"):
            if not base.exists():
                continue
            for p in sorted(base.rglob("ggml-*.bin")):
                if p.is_file():
                    whisper_models.append({
                        "name": p.stem,
                        "filename": p.name,
                        "path": str(p),
                        "size_bytes": p.stat().st_size,
                        "size_human": human_bytes(p.stat().st_size),
                    })
            for p in sorted(base.rglob("*.onnx")):
                pl = str(p).lower()
                if p.is_file() and not any(k in pl for k in ("siglip", "image-search", "vision_model", "text_model")):
                    piper_voices.append({
                        "name": p.stem,
                        "filename": p.name,
                        "path": str(p),
                        "config_present": p.with_suffix(".onnx.json").is_file(),
                        "size_bytes": p.stat().st_size,
                        "size_human": human_bytes(p.stat().st_size),
                    })
    # Prefer voices with matching .onnx.json and known-good high-quality voices (lessac/ryan) first
    piper_voices.sort(key=lambda v: (
        0 if v["config_present"] else 1,
        0 if any(k in v["name"].lower() for k in ("lessac", "ryan")) else 1,
        v["name"],
    ))

    return {
        "ok": True,
        "stt": {
            "engine": "whisper.cpp",
            "binary": whisper_exe,
            "ready": bool(whisper_exe and whisper_models),
            "models": whisper_models,
        },
        "tts": {
            "engine": "piper",
            "binary": piper_exe,
            "ready": bool(piper_exe and piper_voices),
            "voices": piper_voices,
        },
    }


def transcribe_offline_audio(
    audio_path: str | Path,
    vault_dir: Path | None,
    *,
    model_hint: str = "",
    language: str = "auto",
) -> dict[str, Any]:
    """Transcribe a local audio file 100% offline using bundled `whisper-cli`."""
    ap = Path(audio_path).expanduser()
    if not ap.is_file():
        return {"ok": False, "error": f"Audio file not found: {ap}"}
    st = discover_voice_stack(vault_dir)
    exe = st["stt"]["binary"]
    models = st["stt"]["models"]
    if not exe or not models:
        return {
            "ok": False,
            "error": "Offline Whisper STT not ready yet. Download whisper-cpp + stt-whisper-base-en-gguf / stt-whisper-large-v3-turbo-gguf.",
            "voice_stack": st,
        }
    chosen = next((m for m in models if model_hint and model_hint.lower() in m["filename"].lower()), models[0])
    cmd = [exe, "-m", chosen["path"], "-f", str(ap), "--no-timestamps"]
    if language and language != "auto":
        cmd.extend(["-l", language])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(Path(exe).parent), timeout=180)
        if proc.returncode != 0:
            return {"ok": False, "error": (proc.stderr or proc.stdout or f"exit {proc.returncode}")[:400]}
        transcript = re.sub(r"\s+", " ", proc.stdout or "").strip()
        return {
            "ok": True,
            "audio_path": str(ap),
            "model": chosen["filename"],
            "transcript": transcript,
        }
    except Exception as ex:
        return {"ok": False, "error": f"{type(ex).__name__}: {ex}"}


def speak_offline_text(
    text: str,
    vault_dir: Path | None,
    *,
    voice_hint: str = "",
    out_wav: Path | None = None,
) -> dict[str, Any]:
    """Synthesize spoken WAV audio 100% offline using bundled Piper TTS + ONNX voice."""
    msg = (text or "").strip()
    if not msg:
        return {"ok": False, "error": "Text is required for TTS synthesis."}
    st = discover_voice_stack(vault_dir)
    exe = st["tts"]["binary"]
    voices = st["tts"]["voices"]
    if not exe or not voices:
        return {
            "ok": False,
            "error": "Offline Piper TTS not ready yet. Download piper-tts + tts-piper-en-amy-medium / tts-piper-en-ryan-high.",
            "voice_stack": st,
        }
    vp = Path(vault_dir).expanduser() if vault_dir else Path.cwd()
    if out_wav is None:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
        out_dir = vp / "ai" / "voice_out"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_wav = out_dir / f"okv-tts-{stamp}.wav"
    else:
        out_wav.parent.mkdir(parents=True, exist_ok=True)

    espeak_dir = Path(exe).parent / "espeak-ng-data"
    candidates = [v for v in voices if voice_hint and voice_hint.lower() in v["filename"].lower()] + [
        v for v in voices if not (voice_hint and voice_hint.lower() in v["filename"].lower())
    ]
    last_err = ""
    for chosen in candidates:
        cmd = [exe, "--model", chosen["path"], "--output_file", str(out_wav)]
        if espeak_dir.is_dir():
            cmd.extend(["--espeak_data", str(espeak_dir)])
        try:
            proc = subprocess.run(cmd, input=msg, capture_output=True, text=True, cwd=str(Path(exe).parent), timeout=60)
            if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 44:
                return {
                    "ok": True,
                    "voice": chosen["filename"],
                    "wav_path": str(out_wav),
                    "size_bytes": out_wav.stat().st_size,
                    "size_human": human_bytes(out_wav.stat().st_size),
                }
            last_err = (proc.stderr or proc.stdout or f"exit {proc.returncode}")[:400]
        except Exception as ex:
            last_err = f"{type(ex).__name__}: {ex}"
    return {"ok": False, "error": last_err or "Piper TTS failed"}
