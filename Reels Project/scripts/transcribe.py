"""Word-level speech transcription using faster-whisper (Hindi / Hinglish / English)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


def extract_audio_wav(video_path: Path, wav_path: Path, ffmpeg_bin: str) -> None:
    """Extract 16 kHz mono WAV audio for fast, reliable transcription."""
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def transcribe_video(
    video_path: Path,
    transcript_json_path: Path,
    wav_path: Path,
    ffmpeg_bin: str,
    captions_cfg: dict[str, Any],
) -> dict[str, Any]:
    """Transcribe speech with word timestamps and persist JSON output."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed in the active Python environment. "
            "Install it with: pip install faster-whisper"
        ) from exc

    extract_audio_wav(video_path, wav_path, ffmpeg_bin)

    model_size = str(captions_cfg.get("model", "small"))
    device = str(captions_cfg.get("device", "auto"))
    compute_type = str(captions_cfg.get("compute_type", "auto"))
    language = captions_cfg.get("language", "auto")
    lang_arg = None if not language or language == "auto" else str(language)

    if device == "auto":
        device = "cpu"
    if compute_type == "auto":
        compute_type = "int8" if device == "cpu" else "float16"

    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    segments_iter, info = model.transcribe(
        str(wav_path),
        language=lang_arg,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
    )

    words: list[dict[str, Any]] = []
    segments_out: list[dict[str, Any]] = []

    for seg in segments_iter:
        seg_words: list[dict[str, Any]] = []
        if seg.words:
            for w in seg.words:
                token = w.word.strip()
                if not token:
                    continue
                word_entry = {
                    "word": token,
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                }
                words.append(word_entry)
                seg_words.append(word_entry)

        segments_out.append(
            {
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": seg.text.strip(),
                "words": seg_words,
            }
        )

    payload = {
        "language": getattr(info, "language", lang_arg or "unknown"),
        "language_probability": round(float(getattr(info, "language_probability", 0.0)), 4),
        "words": words,
        "segments": segments_out,
    }
    transcript_json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return payload
