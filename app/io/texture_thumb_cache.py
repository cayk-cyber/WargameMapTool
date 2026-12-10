"""Fast, disk-cached texture thumbnail loader.

Two-stage speedup for the Fill-tool texture browser + expand sidebar:

1. **Fast decode** — uses ``QImageReader.setScaledSize()`` so the image
   decoder produces a small thumbnail directly, without decoding then
   downscaling the full-resolution source (~10-50× faster for large JPGs
   and multi-MB PNGs).

2. **Persistent disk cache** — thumbnails are saved as PNG under
   ``%APPDATA%/WargameMapTool/thumb_cache/``.  Cache key = SHA1 of the
   absolute source path + mtime + size, so any source modification
   auto-invalidates the entry.

The first startup with a large library still pays the decode cost;
subsequent starts load thumbnails from disk in a few milliseconds each.
"""

from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPixmap

from app.io.user_data import get_app_data_dir

# Lazily resolved + mkdir'd once per process (big speedup for bulk thumb loads).
_cache_dir_cached: str | None = None


def _cache_dir() -> str:
    global _cache_dir_cached
    if _cache_dir_cached is None:
        d = os.path.join(get_app_data_dir(), "thumb_cache")
        os.makedirs(d, exist_ok=True)
        _cache_dir_cached = d
    return _cache_dir_cached


def _cache_key(path: str, size: int) -> str:
    """Stable cache key that invalidates when the source file changes."""
    try:
        st = os.stat(path)
        payload = f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}|{size}"
    except OSError:
        payload = f"{os.path.abspath(path)}|missing|{size}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _cache_path(path: str, size: int) -> str:
    return os.path.join(_cache_dir(), _cache_key(path, size) + ".png")


def load_thumb(path: str, size: int) -> QPixmap | None:
    """Load a thumbnail for ``path``, returning None if the source is missing/unreadable.

    Uses a persistent disk cache keyed on (path, mtime, filesize, size).
    """
    if not path or not os.path.isfile(path):
        return None

    cp = _cache_path(path, size)
    if os.path.isfile(cp):
        pm = QPixmap(cp)
        if not pm.isNull():
            return pm

    reader = QImageReader(path)
    reader.setAutoTransform(True)
    src_size = reader.size()
    if src_size.isValid() and (src_size.width() > 0 and src_size.height() > 0):
        # Scale-during-decode: massively faster for large sources.
        w, h = src_size.width(), src_size.height()
        if w >= h:
            new_w = size
            new_h = max(1, int(round(h * size / w)))
        else:
            new_h = size
            new_w = max(1, int(round(w * size / h)))
        reader.setScaledSize(QSize(new_w, new_h))
    image = reader.read()
    if image.isNull():
        return None

    # Some formats ignore setScaledSize; guarantee target size.
    if image.width() > size or image.height() > size:
        image = image.scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    # Save to disk cache (best-effort).
    try:
        image.save(cp, "PNG")
    except OSError:
        pass

    return QPixmap.fromImage(image)


def clear_cache() -> None:
    """Delete all cached thumbnails (called by the Texture Manager after edits)."""
    d = _cache_dir()
    for name in os.listdir(d):
        if name.endswith(".png"):
            try:
                os.remove(os.path.join(d, name))
            except OSError:
                pass
