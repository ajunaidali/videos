"""Shared helpers for configuration loading, FFmpeg discovery, and media probing."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override values into a copy of base."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(project_root: Path = PROJECT_ROOT, preset_override: str | None = None) -> dict[str, Any]:
    """Load config.json and merge the active preset from Style/presets/."""
    config_path = project_root / "config.json"
    if not config_path.exists():
        raise FileNotFoundError(f"Missing config.json at {config_path}")

    with config_path.open("r", encoding="utf-8") as f:
        config = json.load(f)

    preset_name = preset_override or config.get("active_preset")
    if preset_name:
        style_dir = project_root / config.get("paths", {}).get("style_dir", "Style")
        preset_path = style_dir / "presets" / f"{preset_name}.json"
        if not preset_path.exists():
            raise FileNotFoundError(f"Preset '{preset_name}' not found at {preset_path}")
        with preset_path.open("r", encoding="utf-8") as f:
            preset_data = json.load(f)
        config = deep_merge(config, preset_data)
        config["active_preset"] = preset_name

    return config


def find_binary(name: str) -> str:
    """Locate ffmpeg or ffprobe on PATH or in WinGet installation folders."""
    direct = shutil.which(name)
    if direct:
        return direct

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        winget_link = Path(local_app_data) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
        if winget_link.exists():
            return str(winget_link)

        winget_packages = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_packages.exists():
            for match in winget_packages.glob(f"Gyan.FFmpeg*/**/{name}.exe"):
                return str(match)

    raise FileNotFoundError(
        f"'{name}' executable not found. Ensure FFmpeg is installed and on PATH."
    )


def filter_complex_file_flag(ffmpeg_bin: str) -> str:
    """Return the FFmpeg flag for reading a filtergraph from file."""
    proc = subprocess.run([ffmpeg_bin, "-version"], capture_output=True, text=True, check=False)
    first_line = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
    match = re.search(r"ffmpeg version (\d+)", first_line)
    if match and int(match.group(1)) >= 7:
        return "-/filter_complex"
    return "-filter_complex_script"


def escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape a filesystem path for use inside an FFmpeg filter argument on Windows."""
    resolved = str(Path(path).resolve()).replace("\\", "/")
    resolved = resolved.replace(":", "\\:")
    resolved = resolved.replace("'", "\\'")
    return resolved


def probe_media(video_path: Path, ffprobe_bin: str | None = None) -> dict[str, Any]:
    """Return parsed ffprobe metadata for streams and format."""
    ffprobe_exe = ffprobe_bin or find_binary("ffprobe")
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(proc.stdout)

    video_stream = next(
        (s for s in data.get("streams", []) if s.get("codec_type") == "video"),
        None,
    )
    audio_stream = next(
        (s for s in data.get("streams", []) if s.get("codec_type") == "audio"),
        None,
    )
    duration = float(data.get("format", {}).get("duration", 0.0) or 0.0)

    return {
        "duration": duration,
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
        "width": int(video_stream.get("width", 0)) if video_stream else 0,
        "height": int(video_stream.get("height", 0)) if video_stream else 0,
        "raw": data,
    }


def resolve_optional_asset(
    configured_path: str,
    fallback_dir: Path,
    extensions: tuple[str, ...],
) -> Path | None:
    """Resolve an explicit asset path or pick the first matching file in fallback_dir."""
    if configured_path:
        candidate = Path(configured_path)
        if not candidate.is_absolute():
            candidate = PROJECT_ROOT / candidate
        return candidate if candidate.exists() else None

    if fallback_dir.exists():
        for item in sorted(fallback_dir.iterdir()):
            if item.is_file() and item.suffix.lower() in extensions:
                return item
    return None
