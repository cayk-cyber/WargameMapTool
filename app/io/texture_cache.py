"""Module-level texture image cache to avoid repeated disk loads."""

from __future__ import annotations

from PySide6.QtGui import QImage, QPixmap

from app.io.texture_library import load_catalog

# texture_id -> QImage  (None sentinel means "known missing, don't re-check disk")
_cache: dict[str, QImage | None] = {}

# Secondary cache: QPixmap derived from QImage.  Many paint paths (textured
# pens, brushes, fills) do ``QPixmap.fromImage(get_texture_image(id))`` on
# every single paint call.  That call internally does a GPU upload, which
# shows up as per-frame lag at high texture counts.  We memoize it here so
# the GPU upload happens exactly once per texture_id until invalidation.
#
# The pixmap cache is populated LAZILY on first ``get_texture_pixmap`` call
# — not when ``get_texture_image`` fills ``_cache`` — because most code
# paths only need the QImage (edge bleed, grunge body sampling).  Only the
# per-paint stroker pens / textured brushes need the pixmap.
_pixmap_cache: dict[str, QPixmap | None] = {}

# Cap the pixmap cache so a project with hundreds of distinct textures
# doesn't balloon GPU memory.  LRU eviction via dict insertion order.
_PIXMAP_CACHE_MAX = 64


def get_texture_image(texture_id: str) -> QImage | None:
    """Load a texture image by catalog ID, with caching.

    Returns None if the texture is not found or cannot be loaded.
    """
    if texture_id in _cache:
        return _cache[texture_id]  # may be None sentinel (L18: cache misses too)

    catalog = load_catalog()
    texture = catalog.find_by_id(texture_id)
    if texture is None or not texture.exists():
        _cache[texture_id] = None  # L18: cache the miss to avoid repeated disk reads
        return None

    image = QImage(texture.file_path())
    if image.isNull():
        _cache[texture_id] = None  # L18: cache unreadable files too
        return None

    _cache[texture_id] = image
    return image


def get_texture_pixmap(texture_id: str) -> QPixmap | None:
    """Return a cached ``QPixmap`` for the texture, with LRU eviction.

    Multiple render paths (PathLayer pens, FillLayer grunge brushes,
    ShapeLayer fills, etc.) previously did ``QPixmap.fromImage(...)`` on
    every paint call — each call triggers a GPU upload.  This helper
    memoizes the conversion so the upload happens exactly once per
    texture_id.  Capped at ``_PIXMAP_CACHE_MAX`` entries; oldest
    insertion is evicted when the cap is hit.

    Returns None when the underlying image cannot be loaded.
    """
    hit = _pixmap_cache.get(texture_id)
    if hit is not None:
        # Bump to most-recently-used position in insertion-order dict.
        del _pixmap_cache[texture_id]
        _pixmap_cache[texture_id] = hit
        return hit if not hit.isNull() else None

    img = get_texture_image(texture_id)
    if img is None or img.isNull():
        _pixmap_cache[texture_id] = None
        return None

    pm = QPixmap.fromImage(img)
    if len(_pixmap_cache) >= _PIXMAP_CACHE_MAX:
        # Evict oldest insertion (LRU because we bump hits above).
        oldest = next(iter(_pixmap_cache))
        del _pixmap_cache[oldest]
    _pixmap_cache[texture_id] = pm
    return pm


def invalidate(texture_id: str | None = None) -> None:
    """Clear cached image(s) AND cached pixmaps.

    If texture_id is given, removes only that entry from both caches.
    If None, clears both caches entirely.
    """
    if texture_id is None:
        _cache.clear()
        _pixmap_cache.clear()
    else:
        _cache.pop(texture_id, None)
        _pixmap_cache.pop(texture_id, None)
