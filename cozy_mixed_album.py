"""Cozy Asia: safe mixed Telegram album sender (9 photos + 1 video).

Import-safe: does not publish on import. Requires an already-authorized
Telethon client, a channel entity, and local media paths.
"""
from pathlib import Path


async def send_mixed_album(client, channel, photos, video, caption,
                           formatting_entities=None):
    """Send one 10-item album, with caption on its first photo.

    No Telegram request is made until all files pass validation.
    """
    if len(photos) != 9:
        raise ValueError("Expected exactly nine photographs")
    files = [Path(p) for p in photos] + [Path(video)]
    if len(set(map(str, files))) != 10:
        raise ValueError("Duplicate media paths")
    if any(not f.is_file() or f.stat().st_size == 0 for f in files):
        raise FileNotFoundError("One or more media files are missing or empty")
    if files[-1].suffix.lower() not in {".mp4", ".mov"}:
        raise ValueError("Last item must be a video")
    if any(f.suffix.lower() not in {".jpg", ".jpeg", ".png"} for f in files[:9]):
        raise ValueError("First nine items must be photographs")
    if not caption or len(caption) > 1024:
        raise ValueError("Telegram album caption must be 1–1024 characters")
    # Telethon sends a list as a single media group. Caption/entities belong
    # to the first item, not duplicated on all ten items.
    return await client.send_file(
        channel, [str(f) for f in files], caption=caption,
        formatting_entities=formatting_entities,
        supports_streaming=True,
    )
