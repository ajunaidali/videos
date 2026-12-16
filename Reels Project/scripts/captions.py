"""Generate Reels-ready .srt and active-word highlighted .ass subtitle files."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours = ms_total // 3_600_000
    minutes = (ms_total % 3_600_000) // 60_000
    secs = (ms_total % 60_000) // 1000
    ms = ms_total % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hours = cs_total // 360_000
    minutes = (cs_total % 360_000) // 6_000
    secs = (cs_total % 6_000) // 100
    cs = cs_total % 100
    return f"{hours:d}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def group_words_into_lines(
    words: list[dict[str, Any]],
    words_per_line: int,
    max_chars_per_line: int,
) -> list[list[dict[str, Any]]]:
    """Chunk word tokens into compact Reels caption groups."""
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0

    for idx, word in enumerate(words):
        text = str(word["word"]).strip()
        if not text:
            continue

        gap = 0.0
        if current:
            gap = float(word["start"]) - float(current[-1]["end"])

        projected_chars = current_chars + (1 if current else 0) + len(text)
        should_break = bool(current) and (
            len(current) >= words_per_line
            or projected_chars > max_chars_per_line
            or gap > 0.75
        )
        if should_break:
            groups.append(current)
            current = []
            current_chars = 0

        current.append(word)
        current_chars += (1 if len(current) > 1 else 0) + len(text)

        # Break naturally after sentence-ending punctuation
        if idx < len(words) - 1 and text[-1] in ".!?।":
            groups.append(current)
            current = []
            current_chars = 0

    if current:
        groups.append(current)

    return groups


def write_srt(groups: list[list[dict[str, Any]]], srt_path: Path, uppercase: bool) -> None:
    """Write standard SRT subtitles from grouped words."""
    lines: list[str] = []
    for idx, group in enumerate(groups, start=1):
        start = float(group[0]["start"])
        end = float(group[-1]["end"])
        if end <= start:
            end = start + 0.15
        text = " ".join(str(w["word"]).strip() for w in group)
        if uppercase:
            text = text.upper()
        lines.append(f"{idx}\n{_format_srt_time(start)} --> {_format_srt_time(end)}\n{text}\n")

    srt_path.write_text("\n".join(lines), encoding="utf-8")


def write_ass(
    groups: list[list[dict[str, Any]]],
    ass_path: Path,
    video_width: int,
    video_height: int,
    captions_cfg: dict[str, Any],
) -> None:
    """Write a styled ASS file with optional per-word active highlight."""
    font_name = str(captions_cfg.get("font_name", "Arial Black"))
    font_size = int(captions_cfg.get("font_size", 72))
    primary_color = str(captions_cfg.get("primary_color", "&H00FFFFFF"))
    highlight_color = str(captions_cfg.get("highlight_color", "&H0000E5FF"))
    outline_color = str(captions_cfg.get("outline_color", "&H00000000"))
    back_color = str(captions_cfg.get("back_color", "&H80000000"))
    bold_flag = -1 if captions_cfg.get("bold", True) else 0
    outline = int(captions_cfg.get("outline", 5))
    shadow = int(captions_cfg.get("shadow", 2))
    alignment = int(captions_cfg.get("alignment", 2))
    margin_v = int(captions_cfg.get("margin_v", 320))
    uppercase = bool(captions_cfg.get("uppercase", False))
    highlight_active = bool(captions_cfg.get("highlight_active_word", True))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_width}
PlayResY: {video_height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{primary_color},{highlight_color},{outline_color},{back_color},{bold_flag},0,0,0,100,100,0,0,1,{outline},{shadow},{alignment},60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: list[str] = []

    for group in groups:
        if not highlight_active:
            start = float(group[0]["start"])
            end = max(start + 0.15, float(group[-1]["end"]))
            text = " ".join(str(w["word"]).strip() for w in group)
            if uppercase:
                text = text.upper()
            events.append(
                f"Dialogue: 0,{_format_ass_time(start)},{_format_ass_time(end)},Default,,0,0,0,,{_escape_ass_text(text)}"
            )
            continue

        for active_idx, active_word in enumerate(group):
            w_start = float(active_word["start"])
            if active_idx + 1 < len(group):
                w_end = max(w_start + 0.06, float(group[active_idx + 1]["start"]))
            else:
                w_end = max(w_start + 0.12, float(active_word["end"]))

            rendered_tokens: list[str] = []
            for idx, token_obj in enumerate(group):
                token = str(token_obj["word"]).strip()
                if uppercase:
                    token = token.upper()
                escaped = _escape_ass_text(token)
                if idx == active_idx:
                    rendered_tokens.append(f"{{\\c{highlight_color}}}{escaped}{{\\c{primary_color}}}")
                else:
                    rendered_tokens.append(escaped)

            events.append(
                f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Default,,0,0,0,,{' '.join(rendered_tokens)}"
            )

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def generate_captions(
    transcript: dict[str, Any],
    srt_path: Path,
    ass_path: Path,
    video_width: int,
    video_height: int,
    captions_cfg: dict[str, Any],
) -> tuple[bool, bool]:
    """Generate .srt and .ass caption files; returns (has_srt, has_ass)."""
    words = transcript.get("words") or []
    if not words:
        return False, False

    words_per_line = int(captions_cfg.get("words_per_line", 3))
    max_chars_per_line = int(captions_cfg.get("max_chars_per_line", 22))
    uppercase = bool(captions_cfg.get("uppercase", False))

    groups = group_words_into_lines(words, words_per_line, max_chars_per_line)
    if not groups:
        return False, False

    has_srt = False
    has_ass = False

    if captions_cfg.get("export_srt", True):
        write_srt(groups, srt_path, uppercase)
        has_srt = True

    if captions_cfg.get("export_ass", True) or captions_cfg.get("burn_in", True):
        write_ass(groups, ass_path, video_width, video_height, captions_cfg)
        has_ass = True

    return has_srt, has_ass
