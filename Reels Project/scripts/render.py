"""Final 9:16 Reels render: framing, color grading, overlays, captions, and audio mix."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from utils import escape_ffmpeg_filter_path, filter_complex_file_flag, resolve_optional_asset


def build_video_filter_chain(
    width: int,
    height: int,
    fps: int,
    fit_mode: str,
    duration: float,
    video_cfg: dict[str, Any],
    style_cfg: dict[str, Any],
    lut_path: Path | None,
    ass_path: Path | None,
    fonts_dir: Path | None,
    overlay_path: Path | None,
    overlay_input_index: int | None,
) -> tuple[list[str], str]:
    """Construct the FFmpeg video filtergraph and return (lines, output_pad)."""
    lines: list[str] = []
    scale_flags = "flags=lanczos+accurate_rnd+full_chroma_int"

    src_pad = "[0:v]"
    denoise_spec = str(style_cfg.get("denoise", "")).strip()
    if denoise_spec:
        lines.append(f"[0:v]hqdn3d={denoise_spec}[v_clean]")
        src_pad = "[v_clean]"

    if fit_mode == "blur_pad":
        lines.append(
            f"{src_pad}split=2[bg_src][fg_src];"
            f"[bg_src]scale={width}:{height}:force_original_aspect_ratio=increase:{scale_flags},"
            f"crop={width}:{height},boxblur=24:6[bg];"
            f"[fg_src]scale={width}:{height}:force_original_aspect_ratio=decrease:{scale_flags}[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps={fps},setsar=1[v_framed]"
        )
    elif fit_mode == "pad":
        lines.append(
            f"{src_pad}scale={width}:{height}:force_original_aspect_ratio=decrease:{scale_flags},"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"fps={fps},setsar=1[v_framed]"
        )
    else:
        # Default "crop" mode: clean center-crop to fill 9:16 frame
        lines.append(
            f"{src_pad}scale={width}:{height}:force_original_aspect_ratio=increase:{scale_flags},"
            f"crop={width}:{height},fps={fps},setsar=1[v_framed]"
        )

    current_pad = "[v_framed]"
    post_filters: list[str] = []

    sharpen_spec = str(style_cfg.get("sharpen", "")).strip()
    if sharpen_spec:
        post_filters.append(f"unsharp={sharpen_spec}")

    brightness = float(style_cfg.get("eq_brightness", 0.0))
    contrast = float(style_cfg.get("eq_contrast", 1.0))
    saturation = float(style_cfg.get("eq_saturation", 1.0))
    gamma = float(style_cfg.get("eq_gamma", 1.0))
    if brightness != 0.0 or contrast != 1.0 or saturation != 1.0 or gamma != 1.0:
        post_filters.append(
            f"eq=brightness={brightness:.3f}:contrast={contrast:.3f}:saturation={saturation:.3f}:gamma={gamma:.3f}"
        )

    if style_cfg.get("vignette", False):
        post_filters.append("vignette=PI/5")

    if lut_path and lut_path.exists():
        post_filters.append(f"lut3d=file='{escape_ffmpeg_filter_path(lut_path)}'")

    if ass_path and ass_path.exists():
        ass_arg = f"ass='{escape_ffmpeg_filter_path(ass_path)}'"
        if fonts_dir and fonts_dir.exists() and any(fonts_dir.iterdir()):
            ass_arg += f":fontsdir='{escape_ffmpeg_filter_path(fonts_dir)}'"
        post_filters.append(ass_arg)

    fade_in = float(video_cfg.get("fade_in", 0.0) or 0.0)
    fade_out = float(video_cfg.get("fade_out", 0.0) or 0.0)
    if fade_in > 0:
        post_filters.append(f"fade=t=in:st=0:d={fade_in:.2f}")
    if fade_out > 0 and duration > fade_out + 0.2:
        fade_out_st = max(0.0, duration - fade_out)
        post_filters.append(f"fade=t=out:st={fade_out_st:.2f}:d={fade_out:.2f}")

    if post_filters:
        lines.append(f"{current_pad}{','.join(post_filters)}[v_styled]")
        current_pad = "[v_styled]"

    if overlay_path and overlay_input_index is not None:
        lines.append(
            f"[{overlay_input_index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease[ovr];"
            f"{current_pad}[ovr]overlay=(W-w)/2:(H-h)/2[v_out]"
        )
        current_pad = "[v_out]"

    return lines, current_pad


def render_final_reel(
    input_video: Path,
    output_video: Path,
    ffmpeg_bin: str,
    duration: float,
    has_audio: bool,
    config: dict[str, Any],
    style_dir: Path,
    ass_path: Path | None,
    segments: list[tuple[float, float]],
) -> None:
    """Assemble video + style + captions + BGM + SFX into the final 9:16 MP4."""
    video_cfg = config.get("video", {})
    audio_cfg = config.get("audio", {})
    style_cfg = config.get("style", {})
    captions_cfg = config.get("captions", {})

    width = int(video_cfg.get("width", 1080))
    height = int(video_cfg.get("height", 1920))
    fps = int(video_cfg.get("fps", 30))
    fit_mode = str(video_cfg.get("fit_mode", "crop"))

    lut_path = resolve_optional_asset(
        str(style_cfg.get("lut_file", "")),
        style_dir / "luts",
        (".cube", ".3dl"),
    )
    overlay_path = resolve_optional_asset(
        str(style_cfg.get("overlay_file", "")),
        style_dir / "overlays",
        (".png", ".webp"),
    )
    music_path = None
    if audio_cfg.get("music_enabled", True):
        music_path = resolve_optional_asset(
            str(audio_cfg.get("music_file", "")),
            style_dir / "music",
            (".mp3", ".wav", ".m4a", ".aac", ".ogg"),
        )
    sfx_path = None
    if audio_cfg.get("sfx_on_cuts", False):
        sfx_path = resolve_optional_asset(
            str(audio_cfg.get("sfx_file", "")),
            style_dir / "sfx",
            (".wav", ".mp3", ".m4a", ".aac"),
        )

    burn_ass = ass_path if captions_cfg.get("burn_in", True) else None
    fonts_dir = style_dir / "fonts"

    cmd: list[str] = [ffmpeg_bin, "-y", "-i", str(input_video)]
    next_input_idx = 1

    overlay_idx = None
    if overlay_path:
        cmd.extend(["-i", str(overlay_path)])
        overlay_idx = next_input_idx
        next_input_idx += 1

    music_idx = None
    if music_path:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_path)])
        music_idx = next_input_idx
        next_input_idx += 1

    sfx_idx = None
    if sfx_path and len(segments) > 1:
        cmd.extend(["-i", str(sfx_path)])
        sfx_idx = next_input_idx
        next_input_idx += 1

    filter_lines, video_pad = build_video_filter_chain(
        width=width,
        height=height,
        fps=fps,
        fit_mode=fit_mode,
        duration=duration,
        video_cfg=video_cfg,
        style_cfg=style_cfg,
        lut_path=lut_path,
        ass_path=burn_ass,
        fonts_dir=fonts_dir,
        overlay_path=overlay_path,
        overlay_input_index=overlay_idx,
    )

    audio_pad: str | None = None
    audio_mix_inputs: list[str] = []

    if has_audio:
        speech_filters = ["aformat=sample_rates=48000:channel_layouts=stereo"]
        highpass_hz = float(audio_cfg.get("highpass_hz", 0) or 0)
        if highpass_hz > 0:
            speech_filters.append(f"highpass=f={highpass_hz:.0f}")
        if audio_cfg.get("compressor", False):
            speech_filters.append(
                "acompressor=threshold=-18dB:ratio=2.5:attack=10:release=120:makeup=1"
            )
        if audio_cfg.get("normalize_speech", True):
            target_lufs = float(audio_cfg.get("speech_target_lufs", -14))
            speech_filters.append(f"loudnorm=I={target_lufs}:TP=-1.0:LRA=9")
        audio_fade_out = float(audio_cfg.get("fade_out", 0.0) or 0.0)
        if audio_fade_out > 0 and duration > audio_fade_out + 0.2:
            afade_st = max(0.0, duration - audio_fade_out)
            speech_filters.append(f"afade=t=out:st={afade_st:.2f}:d={audio_fade_out:.2f}")
        filter_lines.append(f"[0:a]{','.join(speech_filters)}[a_speech]")

        if music_idx is not None:
            music_vol = float(audio_cfg.get("music_volume", 0.14))
            fade_out_start = max(0.0, duration - 1.2)
            music_prep = (
                f"[{music_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"atrim=duration={duration:.3f},asetpts=PTS-STARTPTS,"
                f"volume={music_vol:.3f},afade=t=out:st={fade_out_start:.3f}:d=1.2[a_bgm_raw]"
            )
            filter_lines.append(music_prep)

            if audio_cfg.get("music_ducking", True):
                filter_lines.append(
                    "[a_speech]asplit=2[a_speech_mix][a_speech_sc];"
                    "[a_bgm_raw][a_speech_sc]sidechaincompress=threshold=0.03:ratio=5:attack=15:release=250[a_bgm]"
                )
                audio_mix_inputs.extend(["[a_speech_mix]", "[a_bgm]"])
            else:
                audio_mix_inputs.extend(["[a_speech]", "[a_bgm_raw]"])
        else:
            audio_mix_inputs.append("[a_speech]")
    elif music_idx is not None:
        music_vol = float(audio_cfg.get("music_volume", 0.18))
        fade_out_start = max(0.0, duration - 1.2)
        filter_lines.append(
            f"[{music_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=duration={duration:.3f},asetpts=PTS-STARTPTS,"
            f"volume={music_vol:.3f},afade=t=out:st={fade_out_start:.3f}:d=1.2[a_bgm]"
        )
        audio_mix_inputs.append("[a_bgm]")

    # Optional SFX at jump-cut boundaries
    if sfx_idx is not None and len(segments) > 1:
        sfx_vol = float(audio_cfg.get("sfx_volume", 0.35))
        cut_times_ms: list[int] = []
        elapsed = 0.0
        for seg_start, seg_end in segments[:-1]:
            elapsed += max(0.0, seg_end - seg_start)
            cut_times_ms.append(int(round(elapsed * 1000)))

        # Cap SFX instances to avoid huge filtergraphs on long videos
        cut_times_ms = cut_times_ms[:20]
        if cut_times_ms:
            split_labels = "".join(f"[sfx{i}]" for i in range(len(cut_times_ms)))
            filter_lines.append(
                f"[{sfx_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume={sfx_vol:.3f},asplit={len(cut_times_ms)}{split_labels}"
            )
            for i, delay_ms in enumerate(cut_times_ms):
                filter_lines.append(
                    f"[sfx{i}]adelay={delay_ms}|{delay_ms}[sfxd{i}]"
                )
                audio_mix_inputs.append(f"[sfxd{i}]")

    if len(audio_mix_inputs) > 1:
        filter_lines.append(
            f"{''.join(audio_mix_inputs)}amix=inputs={len(audio_mix_inputs)}:duration=first:normalize=0[a_out]"
        )
        audio_pad = "[a_out]"
    elif len(audio_mix_inputs) == 1:
        audio_pad = audio_mix_inputs[0]

    filter_script_path = input_video.parent / f"{output_video.stem}.render.filter.txt"
    filter_script_path.write_text(";\n".join(filter_lines), encoding="utf-8")

    cmd.extend([filter_complex_file_flag(ffmpeg_bin), str(filter_script_path), "-map", video_pad])
    if audio_pad:
        cmd.extend(["-map", audio_pad])

    profile = str(video_cfg.get("profile", "")).strip()
    video_encode_args = [
        "-c:v",
        str(video_cfg.get("video_codec", "libx264")),
        "-crf",
        str(video_cfg.get("crf", 18)),
        "-preset",
        str(video_cfg.get("preset", "medium")),
    ]
    if profile:
        video_encode_args.extend(["-profile:v", profile, "-level", "4.1"])
    video_encode_args.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart"])
    cmd.extend(video_encode_args)
    if audio_pad:
        cmd.extend(
            [
                "-c:a",
                str(video_cfg.get("audio_codec", "aac")),
                "-b:a",
                str(video_cfg.get("audio_bitrate", "192k")),
                "-ar",
                "48000",
            ]
        )

    cmd.append(str(output_video))
    subprocess.run(cmd, check=True, capture_output=True, text=True)
