# Reels Project — Automated Video Editing Pipeline

Automated 9:16 Reels pipeline built with **FFmpeg** and **faster-whisper**.

## Folder Structure

- `Raw/` — Drop raw videos here (`.mp4`, `.mov`, `.mkv`, `.webm`, `.m4v`).
- `Style/`
  - `presets/` — Ready-made presets (`viral-hinglish.json`, `clean-minimal.json`, `cinematic-warm.json`).
  - `music/` — Drop background music tracks (`.mp3`, `.wav`, `.m4a`). First track is auto-selected unless `music_file` is set in `config.json`.
  - `sfx/` — Drop cut sound effects (whoosh/pop) and enable `audio.sfx_on_cuts` in `config.json`.
  - `fonts/` — Drop custom `.ttf` / `.otf` fonts used by your preset.
  - `luts/` — Optional `.cube` LUT files for color grading.
  - `overlays/` — Optional 9:16 PNG watermark/frame overlay.
- `Working/` — Intermediate cut clips, transcripts (`.json`), and FFmpeg filter scripts.
- `Export/` — Final rendered `1080x1920` Reels (`*_reel.mp4`) plus `.srt` and `.ass` caption files.
- `config.json` — Main settings (preset, silence threshold, caption language, BGM volume, framing mode).

## Quick Usage

### 1. Double-click or run batch file
Run `run_reels.bat` inside `Reels Project` to process every new video in `Raw/`.

### 2. CLI Options
```powershell
# Process all raw videos with default preset (viral-hinglish)
.\.venv\Scripts\python.exe scripts\edit_reels.py

# Process a single file with clean-minimal preset and blur background (good for 16:9 videos)
.\.venv\Scripts\python.exe scripts\edit_reels.py --input "Raw\clip.mp4" --preset clean-minimal --fit blur_pad

# Force Hindi or English captions and re-render existing outputs
.\.venv\Scripts\python.exe scripts\edit_reels.py --lang hi --force

# Skip silence cutting or captions
.\.venv\Scripts\python.exe scripts\edit_reels.py --no-silence-cut --no-captions
```

## Presets
Change `"active_preset"` in `config.json` or pass `--preset <name>`:
- `viral-hinglish` — Tight silence cuts, bold active-word yellow/white captions, contrast boost, ducked BGM.
- `clean-minimal` — Gentle cuts, clean bottom-third subtitles, natural color.
- `cinematic-warm` — Warm color boost, subtle vignette, lower minimal captions.
