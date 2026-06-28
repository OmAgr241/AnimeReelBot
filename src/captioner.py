"""
AnimeReelBot — Auto-captioning system.

Generates Instagram captions in the format:
    {ANIME_NAME} PART {N}
    {episode_title}
    {hashtags}
"""

from typing import List


def generate_caption(
    anime_name: str,
    episode_title: str,
    clip_sequence: int,
    hashtags: List[str],
    is_last_clip: bool = False,
) -> str:
    """
    Generate a caption for a clip.

    Args:
        anime_name: The anime series name (will be uppercased).
        episode_title: User-provided episode title (rendered as-is).
        clip_sequence: Clip number within the episode (1, 2, 3...).
        hashtags: List of hashtags (e.g. ["#naruto", "#anime"]).
        is_last_clip: If True, uses "LAST PART" instead of "PART N".

    Returns:
        Formatted caption string.
    """
    part_label = "LAST PART" if is_last_clip else f"PART {clip_sequence}"
    lines = [
        f"{anime_name.upper()} {part_label}",
        episode_title,
    ]

    if hashtags:
        lines.append(" ".join(hashtags))

    return "\n".join(lines)
