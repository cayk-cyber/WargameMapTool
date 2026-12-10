"""Module-level pattern image cache — mirrors texture_cache.py for the
Pattern library (Structure effect)."""

from __future__ import annotations

from PySide6.QtGui import QImage

from app.io.pattern_library import load_catalog

_cache: dict[str, QImage | None] = {}


def get_pattern_image(pattern_id: str) -> QImage | None:
    """Load a pattern image by catalog ID, with caching.  None = missing."""
    if pattern_id in _cache:
        return _cache[pattern_id]

    catalog = load_catalog()
    pat = catalog.find_by_id(pattern_id)
    if pat is None or not pat.exists():
        _cache[pattern_id] = None
        return None

    image = QImage(pat.file_path())
    if image.isNull():
        _cache[pattern_id] = None
        return None

    _cache[pattern_id] = image
    return image


def invalidate(pattern_id: str | None = None) -> None:
    if pattern_id is None:
        _cache.clear()
    else:
        _cache.pop(pattern_id, None)
