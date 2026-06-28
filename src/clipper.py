"""
AnimeReelBot — Video clipping engine.

Uses FFmpeg to cut episodes into clips with watermark overlay in a single pass.
"""

import json
import logging
import random
import subprocess
from pathlib import Path
from typing import List, Tuple

from src.config import (
    CLIPS_DIR, FFMPEG_BIN, FFPROBE_BIN, WATERMARK_FONT,
    FFMPEG_VIDEO_CODEC, FFMPEG_AUDIO_CODEC,
    FFMPEG_VIDEO_BITRATE, FFMPEG_AUDIO_BITRATE,
    FFMPEG_THREADS, FFMPEG_PRESET,
    WATERMARK_FONTSIZE_RATIO, WATERMARK_OPACITY, WATERMARK_MARGIN_RATIO,
    SUBPROCESS_FLAGS,
)

logger = logging.getLogger("animereelbot.clipper")


# ═══════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════

def get_video_duration(filepath: Path) -> float:
    """
    Get video duration in seconds using ffprobe.

    Raises:
        ClipperError: If ffprobe fails.
    """
    cmd = [
        FFPROBE_BIN,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        str(filepath),
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                                creationflags=SUBPROCESS_FLAGS)
        if result.returncode != 0:
            raise ClipperError(f"ffprobe failed: {result.stderr[:300]}")

        data = json.loads(result.stdout)
        duration = float(data["format"]["duration"])
        logger.info(f"Video duration: {duration:.1f}s ({duration/60:.1f} min)")
        return duration

    except (KeyError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
        raise ClipperError(f"Failed to get video duration: {e}") from e


def generate_clips(
    video_path: Path,
    account_id: str,
    episode_id: int,
    watermark_text: str,
    skip_min: int = 20,
    skip_max: int = 30,
    clip_min: int = 60,
    clip_max: int = 120,
) -> List[ClipInfo]:
    """
    Cut a video into clips with watermark overlay.

    Args:
        video_path: Path to the episode video file.
        account_id: Account ID (for output directory).
        episode_id: Episode DB id.
        watermark_text: Text to overlay (e.g. '@naruto_clips').
        skip_min/skip_max: Range for randomized intro skip (seconds).
        clip_min/clip_max: Range for randomized clip duration (seconds).

    Returns:
        List of ClipInfo with filepath, sequence, and duration.
    """
    duration = get_video_duration(video_path)

    # Calculate clip boundaries
    skip = random.randint(skip_min, skip_max)
    boundaries = _calculate_clip_boundaries(duration, skip, clip_min, clip_max)

    if not boundaries:
        raise ClipperError(
            f"Video too short to generate clips. Duration: {duration:.0f}s, "
            f"skip: {skip}s, min clip: {clip_min}s"
        )

    logger.info(f"Generating {len(boundaries)} clips (skip={skip}s, duration={duration:.0f}s)")

    # Output directory
    output_dir = CLIPS_DIR / account_id / str(episode_id)
    output_dir.mkdir(parents=True, exist_ok=True)

    clips = []
    for i, (start, clip_duration) in enumerate(boundaries, 1):
        output_path = output_dir / f"clip_{i:03d}.mp4"

        logger.info(f"  Clip {i}/{len(boundaries)}: {start:.1f}s -> {start + clip_duration:.1f}s ({clip_duration:.0f}s)")

        _encode_clip(
            input_path=video_path,
            output_path=output_path,
            start=start,
            duration=clip_duration,
            watermark_text=watermark_text,
        )

        clips.append(ClipInfo(
            filepath=output_path,
            sequence=i,
            duration=clip_duration,
        ))

    logger.info(f"Clipping complete: {len(clips)} clips generated")
    return clips


def generate_thumbnail(clip_path: Path) -> Path:
    """
    Extract a frame from the middle of the clip and pad it onto a 9:16
    portrait canvas (1080x1920) with black bars, preserving the original
    aspect ratio of the frame.

    Why 9:16 and not 1:1? instagrapi's clip_upload runs crop_thumbnail() on
    whatever cover we pass: it keeps the full height and center-crops the
    WIDTH down to height/1.78 (i.e. forces a 9:16 portrait cover). If we hand
    it a square, it throws away the left/right edges and shrinks our letterbox,
    so Instagram ends up showing a zoomed-in grid cover. By delivering the
    cover already at 9:16, that crop becomes a no-op and the grid keeps the
    black bars (the letterboxed look used by accounts like doraemon_community).

    The video itself is untouched — only the cover image aspect changes.

    Returns path to the thumbnail JPEG.
    """
    thumbnail_path = clip_path.with_suffix(".jpg")

    # FFmpeg filter to scale the frame to fit within a 1080x1920 (9:16) box
    # while preserving aspect ratio, then pad to exactly 1080x1920 with black
    # bars. For landscape source frames this puts the bars top and bottom.
    pad_filter = (
        "scale=1080:1920:force_original_aspect_ratio=decrease,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black"
    )

    try:
        duration = get_video_duration(clip_path)

        # Sample frame from middle of the clip (40%-60% mark)
        timestamp = duration * random.uniform(0.4, 0.6)

        cmd = [
            FFMPEG_BIN,
            "-y",
            "-ss", str(timestamp),
            "-i", str(clip_path),
            "-vframes", "1",
            "-vf", pad_filter,
            "-q:v", "2",
            str(thumbnail_path),
        ]

        subprocess.run(cmd, capture_output=True, timeout=30,
                       creationflags=SUBPROCESS_FLAGS)

        if thumbnail_path.exists():
            return thumbnail_path

    except Exception as e:
        logger.warning(f"Thumbnail generation failed, using fallback: {e}")

    # Fallback: just grab frame at 1 second, still with padding
    cmd = [
        FFMPEG_BIN, "-y",
        "-ss", "1",
        "-i", str(clip_path),
        "-vframes", "1",
        "-vf", pad_filter,
        "-q:v", "2",
        str(thumbnail_path),
    ]
    subprocess.run(cmd, capture_output=True, timeout=30,
                   creationflags=SUBPROCESS_FLAGS)
    return thumbnail_path


def extract_preview_frames(video_path: Path, count: int = 4, out_dir: Path = None) -> List[Path]:
    """
    Grab `count` JPEG frames spread across the video (for the Telegram album).

    Frames are sampled at evenly-spaced points between ~15% and ~85% of the
    runtime (skipping intro/outro) with a little jitter so they're not identical
    every run. Returns the list of frames actually written.
    """
    duration = get_video_duration(video_path)
    out_dir = out_dir or (video_path.parent / f"{video_path.stem}_preview")
    out_dir.mkdir(parents=True, exist_ok=True)

    frames: List[Path] = []
    span_start, span_end = 0.15, 0.85
    for i in range(count):
        frac = span_start + (span_end - span_start) * (i / max(1, count - 1))
        frac += random.uniform(-0.04, 0.04)
        frac = min(0.95, max(0.05, frac))
        ts = duration * frac
        out_path = out_dir / f"frame_{i + 1}.jpg"
        cmd = [
            FFMPEG_BIN, "-y",
            "-ss", f"{ts:.3f}",
            "-i", str(video_path),
            "-vframes", "1",
            "-q:v", "2",
            str(out_path),
        ]
        try:
            subprocess.run(cmd, capture_output=True, timeout=60,
                           creationflags=SUBPROCESS_FLAGS)
            if out_path.exists() and out_path.stat().st_size > 0:
                frames.append(out_path)
        except Exception as e:
            logger.warning(f"Preview frame {i + 1} failed: {e}")

    logger.info(f"Extracted {len(frames)} preview frame(s) from {video_path.name}")
    return frames


def make_collage(frame_paths: List[Path], out_path: Path = None,
                 cols: int = 2, cell_w: int = 640, gap: int = 10,
                 bg=(17, 18, 22)) -> Path:
    """
    Combine preview frames into a single grid image (a "contact sheet").

    Lets us post all the screenshots AND attach inline buttons in ONE Telegram
    message (albums can't carry buttons). Returns the collage path, or None if
    no frames were given.
    """
    from PIL import Image

    paths = [Path(p) for p in frame_paths if Path(p).exists()]
    if not paths:
        return None

    cell_h = None
    cells = []
    for p in paths:
        im = Image.open(p).convert("RGB")
        w, h = im.size
        ch = round(cell_w * h / w)
        if cell_h is None:
            cell_h = ch
        cells.append(im.resize((cell_w, cell_h)))

    n = len(cells)
    rows = (n + cols - 1) // cols
    canvas_w = cols * cell_w + (cols + 1) * gap
    canvas_h = rows * cell_h + (rows + 1) * gap
    canvas = Image.new("RGB", (canvas_w, canvas_h), bg)

    for i, im in enumerate(cells):
        r, c = divmod(i, cols)
        x = gap + c * (cell_w + gap)
        y = gap + r * (cell_h + gap)
        canvas.paste(im, (x, y))
        im.close()

    out_path = Path(out_path) if out_path else (paths[0].parent / "collage.jpg")
    canvas.save(out_path, "JPEG", quality=85)
    canvas.close()
    logger.info(f"Built collage: {out_path.name} ({n} frames, {canvas_w}x{canvas_h})")
    return out_path


def cleanup_clips(account_id: str, episode_id: int):
    """Delete all clip files for an episode."""
    clip_dir = CLIPS_DIR / account_id / str(episode_id)
    if clip_dir.exists():
        import shutil
        shutil.rmtree(clip_dir, ignore_errors=True)
        logger.info(f"Cleaned up clips: {clip_dir}")


def cleanup_single_clip(clip_path: Path):
    """Delete a single clip file after posting."""
    try:
        clip_path = Path(clip_path)
        if clip_path.exists():
            clip_path.unlink()
        # Also remove thumbnail if it exists
        thumb = clip_path.with_suffix(".jpg")
        if thumb.exists():
            thumb.unlink()
    except OSError as e:
        logger.warning(f"Failed to clean up clip {clip_path}: {e}")


# ═══════════════════════════════════════════════════════════════════════════
# Internal helpers
# ═══════════════════════════════════════════════════════════════════════════

def _calculate_clip_boundaries(
    total_duration: float,
    skip_seconds: int,
    clip_min: int,
    clip_max: int,
) -> List[Tuple[float, float]]:
    """
    Calculate (start, duration) pairs for each clip.

    Follows the PRD algorithm:
    - Skip first N seconds
    - Random clip durations between min and max
    - Absorb tail if remaining < min * 1.5
    """
    boundaries = []
    current_pos = float(skip_seconds)

    while current_pos < total_duration:
        remaining = total_duration - current_pos

        if remaining < clip_min:
            # Not enough for a full clip — if we have previous clips, extend the last one
            if boundaries:
                prev_start, prev_dur = boundaries[-1]
                boundaries[-1] = (prev_start, prev_dur + remaining)
            break

        if remaining < clip_min * 1.5:
            # Absorb tail into this clip
            clip_len = remaining
        else:
            clip_len = random.uniform(clip_min, min(clip_max, remaining))

        boundaries.append((current_pos, clip_len))
        current_pos += clip_len

    return boundaries


def _build_watermark_filter(watermark_text: str) -> str:
    """Build the FFmpeg drawtext filter string for the watermark."""
    # Escape special characters for FFmpeg drawtext
    escaped = watermark_text.replace("'", "\\'").replace(":", "\\:")

    font_path = str(WATERMARK_FONT).replace("\\", "/").replace(":", "\\:")

    return (
        f"drawtext=text='{escaped}'"
        f":fontsize=h*{WATERMARK_FONTSIZE_RATIO}"
        f":fontcolor=white@{WATERMARK_OPACITY}"
        f":shadowcolor=black@0.5:shadowx=2:shadowy=2"
        f":x=(w-tw)/2"
        f":y=h-th-h*{WATERMARK_MARGIN_RATIO}"
        f":fontfile='{font_path}'"
    )


def _encode_clip(
    input_path: Path,
    output_path: Path,
    start: float,
    duration: float,
    watermark_text: str,
):
    """
    Encode a single clip with watermark in one FFmpeg pass.

    Uses -ss before -i for fast seeking, then -t for duration.
    """
    watermark_filter = _build_watermark_filter(watermark_text)

    cmd = [
        FFMPEG_BIN,
        "-y",                            # overwrite output
        "-ss", f"{start:.3f}",           # seek (before -i = fast seek)
        "-i", str(input_path),
        "-t", f"{duration:.3f}",         # clip duration
        "-vf", watermark_filter,         # watermark filter
        "-c:v", FFMPEG_VIDEO_CODEC,
        "-preset", FFMPEG_PRESET,
        "-b:v", FFMPEG_VIDEO_BITRATE,
        "-c:a", FFMPEG_AUDIO_CODEC,
        "-b:a", FFMPEG_AUDIO_BITRATE,
        "-threads", str(FFMPEG_THREADS),
        "-movflags", "+faststart",       # web-optimized MP4
        "-avoid_negative_ts", "make_zero",
        str(output_path),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=600,  # 10 min max per clip
        creationflags=SUBPROCESS_FLAGS,
    )

    if result.returncode != 0:
        raise ClipperError(f"FFmpeg encoding failed for clip: {result.stderr[-500:]}")

    if not output_path.exists() or output_path.stat().st_size == 0:
        raise ClipperError(f"FFmpeg produced empty output: {output_path}")


# ═══════════════════════════════════════════════════════════════════════════
# Data classes & exceptions
# ═══════════════════════════════════════════════════════════════════════════

class ClipInfo:
    """Information about a generated clip."""

    def __init__(self, filepath: Path, sequence: int, duration: float):
        self.filepath = filepath
        self.sequence = sequence
        self.duration = duration

    def __repr__(self):
        return f"ClipInfo(seq={self.sequence}, dur={self.duration:.0f}s, path={self.filepath.name})"


class ClipperError(Exception):
    """Raised when video clipping fails."""
    pass
