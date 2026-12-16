"""Automated Reels editing pipeline CLI."""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

from captions import generate_captions
from render import render_final_reel
from silence_cut import cut_silences
from transcribe import transcribe_video
from utils import PROJECT_ROOT, find_binary, load_config, probe_media


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automated 9:16 Reels pipeline: silence cuts, captions, style & BGM."
    )
    parser.add_argument(
        "--input",
        type=str,
        default=None,
        help="Optional single video file to process (defaults to all files in Raw/).",
    )
    parser.add_argument(
        "--preset",
        type=str,
        default=None,
        help="Override active_preset from Style/presets/<name>.json.",
    )
    parser.add_argument(
        "--fit",
        choices=["crop", "blur_pad", "pad"],
        default=None,
        help="Override 9:16 framing mode.",
    )
    parser.add_argument(
        "--lang",
        type=str,
        default=None,
        help="Override caption language (auto, hi, en).",
    )
    parser.add_argument(
        "--no-silence-cut",
        action="store_true",
        help="Disable automatic silence trimming.",
    )
    parser.add_argument(
        "--no-captions",
        action="store_true",
        help="Disable speech transcription and caption burn-in.",
    )
    parser.add_argument(
        "--music",
        type=str,
        default=None,
        help="Explicit background music file path.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-render even if output already exists in Export/.",
    )
    return parser.parse_args()


def process_single_video(
    video_path: Path,
    config: dict,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    force: bool,
) -> Path | None:
    paths_cfg = config.get("paths", {})
    style_dir = PROJECT_ROOT / paths_cfg.get("style_dir", "Style")
    export_dir = PROJECT_ROOT / paths_cfg.get("export_dir", "Export")
    working_dir = PROJECT_ROOT / paths_cfg.get("working_dir", "Working")

    export_dir.mkdir(parents=True, exist_ok=True)
    working_dir.mkdir(parents=True, exist_ok=True)

    stem = video_path.stem
    preset_tag = config.get("active_preset", "custom")
    final_output = export_dir / f"{stem}_reel.mp4"

    if final_output.exists() and config.get("batch", {}).get("skip_existing", True) and not force:
        print(f"[SKIP] {video_path.name} -> {final_output.name} already exists (use --force to overwrite).")
        return final_output

    t0 = time.time()
    print(f"\n=== Processing: {video_path.name} (preset: {preset_tag}) ===")

    media_info = probe_media(video_path, ffprobe_bin)
    if not media_info["has_video"]:
        print(f"[WARN] Skipping {video_path.name}: no video stream found.")
        return None

    job_work_dir = working_dir / stem
    job_work_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Silence cutting
    cut_video_path = job_work_dir / f"{stem}_cut.mp4"
    segments_json_path = job_work_dir / f"{stem}_segments.json"
    print("  1/3 Trimming silences...")
    segments = cut_silences(
        video_path=video_path,
        output_path=cut_video_path,
        segments_json_path=segments_json_path,
        ffmpeg_bin=ffmpeg_bin,
        media_info=media_info,
        silence_cfg=config.get("silence_cut", {}),
    )
    cut_info = probe_media(cut_video_path, ffprobe_bin)
    print(f"      Kept {len(segments)} segment(s), duration: {media_info['duration']:.2f}s -> {cut_info['duration']:.2f}s")

    # Step 2: Transcription + Captions
    captions_cfg = config.get("captions", {})
    ass_path: Path | None = None
    if captions_cfg.get("enabled", True) and cut_info["has_audio"]:
        print("  2/3 Generating Hindi/Hinglish/English captions...")
        transcript_json = job_work_dir / f"{stem}_transcript.json"
        wav_path = job_work_dir / f"{stem}_audio.wav"
        transcript = transcribe_video(
            video_path=cut_video_path,
            transcript_json_path=transcript_json,
            wav_path=wav_path,
            ffmpeg_bin=ffmpeg_bin,
            captions_cfg=captions_cfg,
        )
        srt_work_path = job_work_dir / f"{stem}.srt"
        ass_work_path = job_work_dir / f"{stem}.ass"
        video_cfg = config.get("video", {})
        has_srt, has_ass = generate_captions(
            transcript=transcript,
            srt_path=srt_work_path,
            ass_path=ass_work_path,
            video_width=int(video_cfg.get("width", 1080)),
            video_height=int(video_cfg.get("height", 1920)),
            captions_cfg=captions_cfg,
        )
        if has_srt and captions_cfg.get("export_srt", True):
            shutil.copy2(srt_work_path, export_dir / f"{stem}_reel.srt")
        if has_ass:
            ass_path = ass_work_path
            if captions_cfg.get("export_ass", True):
                shutil.copy2(ass_work_path, export_dir / f"{stem}_reel.ass")
        print(f"      Detected language: {transcript.get('language')} | Words: {len(transcript.get('words', []))}")
    else:
        print("  2/3 Captions skipped.")

    # Step 3: Final 9:16 Render
    print("  3/3 Rendering 9:16 Reel with style & audio mix...")
    render_final_reel(
        input_video=cut_video_path,
        output_video=final_output,
        ffmpeg_bin=ffmpeg_bin,
        duration=float(cut_info["duration"]),
        has_audio=bool(cut_info["has_audio"]),
        config=config,
        style_dir=style_dir,
        ass_path=ass_path,
        segments=segments,
    )

    elapsed = time.time() - t0
    print(f"[DONE] Saved -> {final_output} ({elapsed:.1f}s)")
    return final_output


def main() -> int:
    args = parse_args()
    config = load_config(PROJECT_ROOT, preset_override=args.preset)

    if args.fit:
        config.setdefault("video", {})["fit_mode"] = args.fit
    if args.lang:
        config.setdefault("captions", {})["language"] = args.lang
    if args.no_silence_cut:
        config.setdefault("silence_cut", {})["enabled"] = False
    if args.no_captions:
        config.setdefault("captions", {})["enabled"] = False
    if args.music:
        config.setdefault("audio", {})["music_enabled"] = True
        config.setdefault("audio", {})["music_file"] = args.music

    ffmpeg_bin = find_binary("ffmpeg")
    ffprobe_bin = find_binary("ffprobe")

    raw_dir = PROJECT_ROOT / config.get("paths", {}).get("raw_dir", "Raw")
    allowed_exts = {ext.lower() for ext in config.get("batch", {}).get("extensions", [".mp4", ".mov", ".mkv", ".webm", ".m4v"])}

    if args.input:
        target = Path(args.input)
        if not target.is_absolute():
            target = PROJECT_ROOT / target
        if not target.exists():
            print(f"[ERROR] Input file not found: {target}", file=sys.stderr)
            return 1
        videos = [target]
    else:
        if not raw_dir.exists():
            print(f"[ERROR] Raw folder not found: {raw_dir}", file=sys.stderr)
            return 1
        videos = sorted(
            p for p in raw_dir.iterdir()
            if p.is_file() and p.suffix.lower() in allowed_exts
        )

    if not videos:
        print(f"No raw videos found in {raw_dir}. Drop .mp4/.mov clips there and re-run.")
        return 0

    for video_path in videos:
        process_single_video(
            video_path=video_path,
            config=config,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            force=args.force,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
