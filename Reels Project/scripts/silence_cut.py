"""Detect silent gaps and produce a tight, jump-cut intermediate clip."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from utils import filter_complex_file_flag


SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


def detect_silences(
    video_path: Path,
    ffmpeg_bin: str,
    noise_threshold_db: float,
    min_silence_duration: float,
    total_duration: float,
) -> list[tuple[float, float]]:
    """Run FFmpeg silencedetect and return a list of (start, end) silent ranges."""
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        str(video_path),
        "-af",
        f"silencedetect=noise={noise_threshold_db}dB:d={min_silence_duration}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    stderr = proc.stderr or ""

    silences: list[tuple[float, float]] = []
    current_start: float | None = None

    for line in stderr.splitlines():
        start_match = SILENCE_START_RE.search(line)
        if start_match:
            current_start = float(start_match.group(1))
            continue

        end_match = SILENCE_END_RE.search(line)
        if end_match and current_start is not None:
            end_val = float(end_match.group(1))
            if end_val > current_start:
                silences.append((current_start, end_val))
            current_start = None

    if current_start is not None and total_duration > current_start:
        silences.append((current_start, total_duration))

    return silences


def compute_keep_segments(
    total_duration: float,
    silences: list[tuple[float, float]],
    padding_seconds: float,
    min_segment_duration: float,
) -> list[tuple[float, float]]:
    """Invert silent intervals into merged non-silent speech intervals."""
    if total_duration <= 0:
        return []
    if not silences:
        return [(0.0, total_duration)]

    raw_keeps: list[tuple[float, float]] = []
    cursor = 0.0

    for s_start, s_end in sorted(silences):
        if s_start > cursor:
            raw_keeps.append((cursor, s_start))
        cursor = max(cursor, s_end)

    if cursor < total_duration:
        raw_keeps.append((cursor, total_duration))

    padded: list[tuple[float, float]] = []
    for start, end in raw_keeps:
        if end - start < min_segment_duration:
            continue
        p_start = max(0.0, start - padding_seconds)
        p_end = min(total_duration, end + padding_seconds)
        if padded and p_start <= padded[-1][1] + 0.02:
            padded[-1] = (padded[-1][0], max(padded[-1][1], p_end))
        else:
            padded.append((p_start, p_end))

    return padded or [(0.0, total_duration)]


def cut_silences(
    video_path: Path,
    output_path: Path,
    segments_json_path: Path,
    ffmpeg_bin: str,
    media_info: dict[str, Any],
    silence_cfg: dict[str, Any],
) -> list[tuple[float, float]]:
    """Trim silent sections from video_path and write a clean concatenated clip."""
    total_duration = float(media_info["duration"])
    has_audio = bool(media_info["has_audio"])

    if not has_audio or not silence_cfg.get("enabled", True):
        segments = [(0.0, total_duration)]
        segments_json_path.write_text(json.dumps(segments, indent=2), encoding="utf-8")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(video_path),
            "-c",
            "copy",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return segments

    silences = detect_silences(
        video_path=video_path,
        ffmpeg_bin=ffmpeg_bin,
        noise_threshold_db=float(silence_cfg.get("noise_threshold_db", -32)),
        min_silence_duration=float(silence_cfg.get("min_silence_duration", 0.45)),
        total_duration=total_duration,
    )

    segments = compute_keep_segments(
        total_duration=total_duration,
        silences=silences,
        padding_seconds=float(silence_cfg.get("padding_seconds", 0.10)),
        min_segment_duration=float(silence_cfg.get("min_segment_duration", 0.25)),
    )

    segments_json_path.write_text(json.dumps(segments, indent=2), encoding="utf-8")

    # Skip re-encoding if no meaningful cuts were made
    if len(segments) == 1 and segments[0][0] <= 0.05 and segments[0][1] >= total_duration - 0.05:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i",
            str(video_path),
            "-c",
            "copy",
            str(output_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return segments

    filter_lines: list[str] = []
    concat_inputs: list[str] = []

    for idx, (start, end) in enumerate(segments):
        filter_lines.append(
            f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{idx}];"
        )
        filter_lines.append(
            f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{idx}];"
        )
        concat_inputs.append(f"[v{idx}][a{idx}]")

    filter_lines.append(
        f"{''.join(concat_inputs)}concat=n={len(segments)}:v=1:a=1[outv][outa]"
    )

    filter_script_path = output_path.with_suffix(".filter.txt")
    filter_script_path.write_text("\n".join(filter_lines), encoding="utf-8")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        filter_complex_file_flag(ffmpeg_bin),
        str(filter_script_path),
        "-map",
        "[outv]",
        "-map",
        "[outa]",
        "-c:v",
        "libx264",
        "-crf",
        "14",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(output_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return segments
