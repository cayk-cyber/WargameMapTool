"""Draw layer - channel-mask based painting surface."""

from __future__ import annotations

import math

import numpy as np

# How many distinct viewport-keyed composites we keep around.  6 covers
# main canvas + minimap + tool preview with headroom for a second zoom
# level, matching the Asset layer's slot count so cross-layer scroll /
# zoom + hover combinations don't fight for cache slots.
_IBUF_CACHE_SLOTS = 6

# Below this pixel-area a paint() call bypasses the composite cache.
# Minimap + tool-preview paints run at tiny viewports and would otherwise
# invalidate the main canvas's _ibuf on every hover-driven frame.
_SMALL_VIEWPORT_PX = 500_000

try:
    # SciPy's EDT is C-optimised and ~10-100× faster than the pure-numpy
    # chamfer fallback — it drops the outline cost from "per-frame lag"
    # on big composites to sub-10 ms.  SciPy is already in the dep tree
    # (used elsewhere indirectly); if it is somehow missing we fall back.
    from scipy.ndimage import distance_transform_edt as _scipy_edt
    from scipy.ndimage import binary_dilation as _scipy_dilation
    _HAS_SCIPY_EDT = True
    _HAS_SCIPY_DILATION = True
except Exception:  # pragma: no cover
    _HAS_SCIPY_EDT = False
    _HAS_SCIPY_DILATION = False

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPainter,
    QPixmap,
    QRegion,
    QTransform,
    Qt,
)

from app.layers.base_layer import Layer
from app.models.draw_object import DrawChannel
from app.models.tiled_mask import TILE_SIZE


# ---------------------------------------------------------------------------
# Edge bleeding helpers (pure numpy, no external deps)
# ---------------------------------------------------------------------------

# Quality mode for edge bleeding computation.
# False (default) = Performance: downsample mask before distance field (fast).
# True            = Quality: full-resolution distance field (sharp, slow).
# Forced to True during export via set_edge_bleed_quality_mode().
_edge_bleed_quality: bool = False

# Downsample factor in performance mode (4 = 1/4 resolution = 16× fewer pixels).
_PERF_DOWNSAMPLE = 4


def set_edge_bleed_quality_mode(enabled: bool) -> None:
    """Set edge bleeding render quality (affects all DrawLayer instances)."""
    global _edge_bleed_quality
    _edge_bleed_quality = enabled

def _chamfer_distance_inner(mask_alpha: np.ndarray, max_dist: int) -> np.ndarray:
    """Approximate inner distance from mask edge using iterative 4-neighbor erosion.

    mask_alpha: 2D uint8 array (h, w), values 0-255.
    max_dist:   Cap on iterations for performance.

    Returns 2D float32 array:
      0.0 at non-painted pixels and at the painted boundary,
      increasing inward toward the center of painted areas,
      capped at max_dist.
    """
    binary = mask_alpha > 0  # True = painted
    h, w = binary.shape
    if h < 3 or w < 3:
        return np.zeros((h, w), dtype=np.float32)

    dist = np.zeros((h, w), dtype=np.float32)
    current = binary.copy()

    for k in range(1, max_dist + 1):
        # Erode: pixel stays True only if all 4-connected neighbors are True
        eroded = np.zeros_like(current)
        inner = (
            current[1:-1, 1:-1]
            & current[:-2, 1:-1]   # up
            & current[2:, 1:-1]    # down
            & current[1:-1, :-2]   # left
            & current[1:-1, 2:]    # right
        )
        eroded[1:-1, 1:-1] = inner

        # Pixels removed in this step have distance k
        removed = current & ~eroded
        dist[removed] = float(k)

        current = eroded
        if not inner.any():
            break

    # Pixels still remaining after all iterations
    dist[current] = float(max_dist)
    return dist


def _chamfer_distance_outer(binary: np.ndarray, max_dist: int) -> np.ndarray:
    """Outward distance from a binary mask (True = inside content).

    Fast path uses scipy.ndimage.distance_transform_edt (C-optimised,
    O(pixels) via Felzenszwalb/Huttenlocher) — orders of magnitude faster
    than the iterative chamfer fallback.  The fallback is a 4-neighbour
    chamfer loop capped at ``max_dist`` iterations; kept for correctness
    in environments where SciPy is unavailable.

    Returns 2D float32:
      0.0 inside the content,
      ≈ distance-in-pixels in the ring outside the content,
      clipped to max_dist + 1 at the far side.
    """
    h, w = binary.shape
    if h < 3 or w < 3:
        return np.full((h, w), float(max_dist + 1), dtype=np.float32)

    if _HAS_SCIPY_EDT:
        # distance_transform_edt computes the Euclidean distance from each
        # *False* pixel to the nearest *True* pixel.  We want distance from
        # outside-of-content to inside-of-content, so pass ~binary.  Inside
        # pixels get 0.0 automatically.  Clip to max_dist + 1 to match the
        # chamfer path semantics.
        dist = _scipy_edt(~binary).astype(np.float32)
        np.clip(dist, 0.0, float(max_dist + 1), out=dist)
        return dist

    dist = np.where(binary, 0.0, float(max_dist + 1)).astype(np.float32)
    current = binary.copy()

    for k in range(1, max_dist + 1):
        up = np.zeros_like(current)
        up[:-1, :] = current[1:, :]
        down = np.zeros_like(current)
        down[1:, :] = current[:-1, :]
        left = np.zeros_like(current)
        left[:, :-1] = current[:, 1:]
        right = np.zeros_like(current)
        right[:, 1:] = current[:, :-1]
        dilated = current | up | down | left | right

        added = dilated & ~current
        if not added.any():
            break
        dist[added] = float(k)
        current = dilated

    return dist


def _value_noise_2d(h: int, w: int, seed: int, scale: float = 1.0) -> np.ndarray:
    """Generate seeded 2D value noise in range [0, 1].

    Uses 3 octaves of bilinear-interpolated random grids.
    scale controls grain size: 1.0 = coarse (~32px cells), higher = finer.
    """
    rng = np.random.default_rng(seed)
    result = np.zeros((h, w), dtype=np.float32)
    amplitude = 1.0
    total_amplitude = 0.0
    cell_size = max(4, int(32 / max(0.1, scale)))

    for _ in range(3):
        grid_h = max(2, h // cell_size + 2)
        grid_w = max(2, w // cell_size + 2)
        grid = rng.random((grid_h, grid_w), dtype=np.float32)

        # Pixel positions in grid space
        yy = np.arange(h, dtype=np.float32) / cell_size
        xx = np.arange(w, dtype=np.float32) / cell_size
        y0 = np.clip(yy.astype(np.intp), 0, grid_h - 2)
        x0 = np.clip(xx.astype(np.intp), 0, grid_w - 2)
        fy = yy - y0.astype(np.float32)
        fx = xx - x0.astype(np.float32)

        # Bilinear interpolation via broadcasting
        fy2d = fy[:, np.newaxis]
        fx2d = fx[np.newaxis, :]
        y0_2d = y0[:, np.newaxis]
        x0_2d = x0[np.newaxis, :]
        interp = (
            grid[y0_2d, x0_2d] * (1 - fy2d) * (1 - fx2d)
            + grid[y0_2d + 1, x0_2d] * fy2d * (1 - fx2d)
            + grid[y0_2d, x0_2d + 1] * (1 - fy2d) * fx2d
            + grid[y0_2d + 1, x0_2d + 1] * fy2d * fx2d
        )
        result += interp * amplitude
        total_amplitude += amplitude
        amplitude *= 0.5
        cell_size = max(2, cell_size // 2)

    return result / total_amplitude


class DrawLayer(Layer):
    clip_to_grid = True
    # Bypass the full-map pixmap cache in _paint_layer; DrawLayer manages its
    # own viewport-sized composite buffer so only the visible area is rebuilt
    # on each paint call (typically 800×600 instead of the full map).
    cacheable = False

    def __init__(self, name: str = "Draw"):
        super().__init__(name)
        self.channels: list[DrawChannel] = []
        # Optional callback invoked whenever the channel list changes.
        # Set by the tool options panel to keep its UI in sync.
        self._channels_changed_cb = None

        # Layer-level outline effect
        self.outline_enabled: bool = False
        # Paint mode: "color" (flat color fill) or "texture" (tiled texture fill).
        self.outline_paint_mode: str = "color"
        self.outline_color: str = "#000000"
        # Texture outline: when outline_paint_mode == "texture" the outline
        # ring is filled with this texture (same catalog as the Draw
        # channel + Hexside outline textures).
        self.outline_texture_id: str = ""
        self.outline_texture_zoom: float = 1.0
        self.outline_texture_rotation: float = 0.0
        self.outline_width: float = 2.0
        # Outline opacity (0.0–1.0): independent of channel content opacity.
        # 1.0 = fully opaque outline.  Lets the user fade the outline on its
        # own without touching the per-channel content opacity slider.
        self.outline_opacity: float = 1.0
        # When True, the outline is drawn AFTER the composite + bevel + inner
        # shadow (final top layer).  When False (default), it is drawn
        # BEFORE the composite — so shadow sits under it and bevel paints
        # over it (classic look).
        self.outline_above_effects: bool = False

        # Layer-level drop shadow effect
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"  # "outer" or "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0

        # Layer-level bevel & emboss
        self.bevel_enabled: bool = False
        self.bevel_type: str = "inner"  # "inner" or "outer"
        self.bevel_angle: float = 120.0
        self.bevel_size: float = 3.0
        self.bevel_depth: float = 0.5
        self.bevel_highlight_color: str = "#ffffff"
        self.bevel_highlight_opacity: float = 0.75
        self.bevel_shadow_color: str = "#000000"
        self.bevel_shadow_opacity: float = 0.75

        # Layer-level structure (texture bump)
        self.structure_enabled: bool = False
        self.structure_pattern_id: str | None = None
        self.structure_scale: float = 1.0
        self.structure_depth: float = 50.0
        self.structure_invert: bool = False
        # Cache for the structure-bumped composite.  Uncached, this
        # effect allocates ~6× full-composite QImages + numpy ops per
        # frame (5–20 ms at 1920×1080).  The cache survives pan + zoom
        # as long as the composite silhouette + structure params are
        # unchanged; it busts on any mask edit via _silhouette_version.
        self._structure_cache_image: QImage | None = None
        self._structure_cache_key: tuple | None = None
        # Same story for inner shadow (allocates 2× full-composite QImages
        # plus a 12-pass blur every frame).  Outer shadow already has
        # _shadow_cache; this is its inner-shadow counterpart.
        self._inner_shadow_cache: QImage | None = None
        self._inner_shadow_key: tuple | None = None
        # Bevel highlight + shadow intermediate images — both inner and
        # outer variants allocate 3× full-composite QImages per frame.
        # Shared cache field (bevel is either "inner" or "outer", never
        # both at once).  Key encodes type + geometry + silhouette.
        self._bevel_cache_highlight: QImage | None = None
        self._bevel_cache_shadow: QImage | None = None
        self._bevel_cache_key: tuple | None = None

        # Viewport-sized composite buffer.  Valid as long as neither the layer
        # data, viewport region, nor zoom scale has changed.  Cleared by mark_dirty().
        self._ibuf: QImage | None = None
        self._ibuf_bounds: QRectF = QRectF()
        self._ibuf_scale: tuple[float, float] = (1.0, 1.0)
        # Multi-entry LRU of composite buffers keyed by
        # (bounds.x, bounds.y, bounds.w, bounds.h, zoom_x, zoom_y) so main
        # canvas + minimap + tool preview each keep their own composite
        # alive.  Prevents the single _ibuf from being invalidated every
        # frame when multiple callers paint at different viewports.
        self._ibuf_slots: "dict[tuple, tuple[QImage, QRectF, tuple[float, float]]]" = {}

        # Full-layer QPixmap cache for fast pan/zoom after a stroke completes.
        # Built by build_full_cache() (called from draw_tool after mouse_release).
        # Cleared by mark_dirty() when data changes.
        # _paint_layer in canvas_widget detects this attribute and uses it as a
        # fast-path that bypasses the standard full-map cache rebuild.
        self._managed_cache_pixmap: QPixmap | None = None
        self._managed_cache_bounds: QRectF = QRectF()

        # Last zoom scale seen in paint().  Used by build_full_cache() so the
        # managed pixmap is built at screen-pixel resolution (same as the live
        # rendering path) and therefore looks identical to an active stroke.
        self._last_paint_zoom: tuple[float, float] = (1.0, 1.0)

        # Per-channel rendered QImage cache keyed by channel.id.
        # When only one channel's mask changes (e.g. during a brush stroke),
        # mark_channel_dirty() removes only that channel's entry so all other
        # channels can be composited from cache instead of being re-rendered.
        # Invalidated (cleared completely) by mark_dirty() and when render_bounds
        # or scale change between frames.
        self._channel_cache: dict[str, QImage | None] = {}
        self._channel_cache_bounds: QRectF = QRectF()
        self._channel_cache_scale: tuple[float, float] = (1.0, 1.0)

        # Per-channel edge-bleeding cache at mask resolution.
        # Keyed by channel.id → (params_key, QImage).
        # Survives pan/zoom (viewport-independent); invalidated by
        # mark_channel_dirty() and mark_dirty().
        self._edge_bleed_cache: dict[str, tuple[tuple, QImage, int, int]] = {}

        # Effect image caches — avoid re-creating per frame.
        self._outline_cache: QImage | None = None
        self._outline_cache_key: tuple | None = None
        # Outline is a padded buffer; this is the top-left padding in
        # screen-pixels used to anchor it against the composite.
        self._outline_cache_offset: tuple[int, int] = (0, 0)

        # NEW: Mask-space outline cache.  Built once per silhouette change
        # (not per frame, not per zoom!).  The image is in mask-pixel
        # resolution and is scaled to screen-space at paint time via
        # QPainter.drawImage.  Survives pan + zoom because none of those
        # affect the mask-space geometry.  _silhouette_version is bumped
        # by mark_dirty / mark_channel_dirty / update_composite_dirty_rect
        # so the cache key auto-invalidates when any channel mask changes.
        self._outline_mask_image: QImage | None = None
        self._outline_mask_key: tuple | None = None
        # World-space offset of the padded outline image's top-left
        # corner, so we can place it correctly at paint time.
        self._outline_mask_world_offset: tuple[float, float] = (0.0, 0.0)
        # Mask world-scale (mask_px per world unit) used to size the
        # outline image when drawing.
        self._outline_mask_world_scale: float = 1.0
        # Bumped on any content change — used in the outline cache key.
        self._silhouette_version: int = 0
        self._shadow_cache: QImage | None = None
        self._shadow_cache_key: tuple | None = None

        # Full-layer effects cache (outline/shadow baked in, screen-pixel resolution).
        # Valid as long as neither the layer data nor the zoom scale has changed.
        # Built by canvas_widget._paint_layer() so panning is O(1) even with effects.
        # Invalidated by mark_dirty() / mark_channel_dirty() and on zoom change.
        self._effects_cache_pixmap: QPixmap | None = None
        self._effects_cache_bounds: QRectF = QRectF()
        self._effects_cache_scale: float = 0.0

    # -------------------------------------------------------------------------
    # Data mutation
    # -------------------------------------------------------------------------

    def mark_dirty(self) -> None:
        super().mark_dirty()
        self._ibuf = None
        self._ibuf_slots.clear()
        self._managed_cache_pixmap = None
        self._effects_cache_pixmap = None
        self._channel_cache.clear()
        self._edge_bleed_cache.clear()
        self._outline_cache = None
        self._shadow_cache = None
        self._inner_shadow_cache = None
        self._inner_shadow_key = None
        self._structure_cache_image = None
        self._structure_cache_key = None
        self._bevel_cache_highlight = None
        self._bevel_cache_shadow = None
        self._bevel_cache_key = None
        # Any mask change invalidates the mask-space outline silhouette too.
        self._silhouette_version += 1

    def mark_channel_dirty(self, channel_id: str) -> None:
        """Partially invalidate caches for a single channel only.

        Use this instead of mark_dirty() when exactly one channel's mask has
        changed (e.g. every stamp during a brush stroke).  All other channels
        keep their cached rendered QImages so only the modified channel is
        re-rendered on the next paint call.
        """
        # Invalidate composite buffers (they include the changed channel).
        super().mark_dirty()
        self._ibuf = None
        self._ibuf_slots.clear()
        self._managed_cache_pixmap = None
        self._effects_cache_pixmap = None
        # Remove only the painted channel from the per-channel cache.
        self._channel_cache.pop(channel_id, None)
        self._edge_bleed_cache.pop(channel_id, None)
        self._outline_cache = None
        self._shadow_cache = None
        # Structure / Bevel / Inner-shadow depend on the composite +
        # silhouette — drop them whenever any channel's mask changes.
        self._inner_shadow_cache = None
        self._inner_shadow_key = None
        self._structure_cache_image = None
        self._structure_cache_key = None
        self._bevel_cache_highlight = None
        self._bevel_cache_shadow = None
        self._bevel_cache_key = None
        # Silhouette has changed → mask-space outline cache invalidates
        # automatically via the version bump in the cache key.
        self._silhouette_version += 1

    def unload_render_caches(self) -> None:
        """Drop every render cache 5 s after the layer was hidden.

        Keeps the TiledMask tiles — those ARE the user's painted data,
        not caches — and every per-channel mask stays intact.  On the
        next paint everything gets rebuilt lazily from the masks.
        """
        self._ibuf = None
        self._ibuf_slots.clear()
        self._managed_cache_pixmap = None
        self._effects_cache_pixmap = None
        self._channel_cache.clear()
        self._edge_bleed_cache.clear()
        self._outline_cache = None
        self._shadow_cache = None
        # Effect caches added in perf audit phase 1
        self._inner_shadow_cache = None
        self._inner_shadow_key = None
        self._structure_cache_image = None
        self._structure_cache_key = None
        self._bevel_cache_highlight = None
        self._bevel_cache_shadow = None
        self._bevel_cache_key = None
        super().unload_render_caches()

    def _trace_composite(self, msg: str) -> None:
        """Mirror of TiledMask._trace — only active when the same env
        var is set so there's one toggle for the whole seam diagnostic."""
        import os
        if not os.environ.get("WMT_TRACE_MASK_SEAMS", ""):
            return
        try:
            from app.io.debug_log import write_entry
            write_entry("draw_layer", msg)
        except Exception:
            import sys
            print(f"[draw_layer] {msg}", file=sys.stderr)

    @staticmethod
    def _sample_alpha_row(img, y, x_start, count):
        if img is None or y < 0 or y >= img.height():
            return "(y OOB)"
        out = []
        for i in range(count):
            x = x_start + i
            if 0 <= x < img.width():
                c = img.pixelColor(x, y)
                out.append(str(c.alpha()))
            else:
                out.append("--")
        return " ".join(out)

    def update_composite_dirty_rect(
        self, channel_id: str, dirty_world_rect: QRectF
    ) -> None:
        """Mark the channel as dirty so the next paint rebuilds it via
        the authoritative full-render path (_render_channel_to_image).

        Previously this method took a fast-path: it incrementally
        re-rendered just the dirty region of the channel image and the
        _ibuf composite.  That optimisation produced subtle mask-sample
        differences at the boundaries of the dirty region (bilinear
        interpolation reads neighbour pixels from a sub-extracted mask
        region, which differ from the sampling on a fully-extracted
        painted_mask).  The accumulated differences manifested as
        brush-stamp-shaped "island" artefacts when the user re-traced
        through an already-painted area — visible until the stroke
        ended and a full rebuild cleaned them up.

        Falling back to the full channel rebuild per stamp guarantees
        bit-for-bit identical output on every frame, at the cost of
        re-rendering the viewport-sized channel image once per paint
        instead of just the stamp-sized sub-rect.  The cost is
        acceptable for mask painting (a few MB blit per frame).
        """
        self.mark_channel_dirty(channel_id)

    def _notify_channels_changed(self) -> None:
        if self._channels_changed_cb is not None:
            self._channels_changed_cb()

    def add_channel(self, channel: DrawChannel) -> None:
        self.channels.append(channel)
        self.mark_dirty()
        self._notify_channels_changed()

    def remove_channel(self, channel: DrawChannel) -> None:
        self.channels = [c for c in self.channels if c.id != channel.id]
        self.mark_dirty()
        self._notify_channels_changed()

    def insert_channel(self, index: int, channel: DrawChannel) -> None:
        self.channels.insert(index, channel)
        self.mark_dirty()
        self._notify_channels_changed()

    def index_of(self, channel: DrawChannel) -> int:
        for i, c in enumerate(self.channels):
            if c.id == channel.id:
                return i
        return -1

    def find_channel(self, channel_id: str) -> DrawChannel | None:
        for c in self.channels:
            if c.id == channel_id:
                return c
        return None

    # -------------------------------------------------------------------------
    # Bounds
    # -------------------------------------------------------------------------

    def _calculate_bounds(self) -> QRectF:
        """Combined world-space bounds of all visible channel masks + effects margin."""
        bounds = QRectF()
        for ch in self.channels:
            if not ch.visible or ch.mask is None:
                continue
            mx_off, my_off = ch.mask.world_offset
            mask_w_world = ch.mask.width() / ch.mask.world_scale
            mask_h_world = ch.mask.height() / ch.mask.world_scale
            ch_rect = QRectF(mx_off, my_off, mask_w_world, mask_h_world)
            if bounds.isEmpty():
                bounds = ch_rect
            else:
                bounds = bounds.united(ch_rect)

        if bounds.isEmpty():
            return QRectF()

        gfx = self._gfx_effects_enabled
        margin = 0.0
        if self.outline_enabled:
            margin = max(margin, self.outline_width + 2.0)
        if gfx and self.shadow_enabled:
            margin = max(
                margin,
                self.shadow_distance + self.shadow_size + 2.0,
            )
        if gfx and self.bevel_enabled and self.bevel_type == "outer":
            margin = max(margin, self.bevel_size + 2.0)
        if margin > 0:
            bounds = bounds.adjusted(-margin, -margin, margin, margin)
        return bounds

    # -------------------------------------------------------------------------
    # Full-layer managed cache
    # -------------------------------------------------------------------------

    def build_full_cache(
        self, viewport_rect: QRectF | None = None,
        main_zoom: tuple[float, float] | None = None,
    ) -> None:
        """Build a QPixmap cache after a stroke completes for fast pan/zoom.

        Called from draw_tool after a stroke completes (mouse_release).
        Stores the result in _managed_cache_pixmap, which _paint_layer picks
        up as a fast-path for the first paint call after the stroke.

        When *viewport_rect* is provided the cache covers exactly the
        viewport–layer intersection (same region paint() would render).
        This guarantees pixel-perfect sharpness because the pixmap is built
        at screen resolution and never needs to be up-scaled.

        Skipped silently if the layer has no visible content.
        """
        visible = [ch for ch in self.channels if ch.visible and ch.mask is not None]
        if not visible:
            return

        layer_bounds = self._calculate_bounds()
        if layer_bounds.isEmpty():
            return

        # Prefer the PAINTED union over the viewport intersection so
        # subsequent panning stays within the cached region (= free blit
        # in canvas_widget).  The viewport-only cache that used to live
        # here invalidated on every pan, forcing a full channel-cache
        # rebuild per frame = the main source of the 6–15 fps drop when
        # multiple DrawLayers were visible.  When the painted union at
        # screen resolution would exceed the budget we fall back to the
        # viewport intersection (same as before).
        gfx = self._gfx_effects_enabled
        margin = 0.0
        if self.outline_enabled:
            margin = max(margin, self.outline_width + 2.0)
        if gfx and self.shadow_enabled:
            margin = max(
                margin,
                self.shadow_distance + self.shadow_size + 2.0,
            )

        painted_union: QRectF | None = None
        for ch in visible:
            pwb = ch.mask.painted_world_bounds()
            if pwb is None:
                continue
            painted_union = QRectF(pwb) if painted_union is None else painted_union.united(pwb)
        if painted_union is not None and margin > 0:
            painted_union = painted_union.adjusted(-margin, -margin, margin, margin)

        if main_zoom is not None:
            cand_zoom = (float(main_zoom[0]), float(main_zoom[1]))
        else:
            cand_zoom = self._last_paint_zoom

        # Cap the painted-union cache at 64 M pixels (≈ 256 MB RGBA) to
        # bound worst-case memory.  Beyond that we fall back to the
        # viewport slice as before.
        _CACHE_PIXEL_BUDGET = 64_000_000
        use_painted = False
        if painted_union is not None and not painted_union.isEmpty():
            pw = painted_union.width() * cand_zoom[0]
            ph = painted_union.height() * cand_zoom[1]
            if pw * ph <= _CACHE_PIXEL_BUDGET:
                use_painted = True

        if use_painted and painted_union is not None:
            bounds = painted_union.intersected(layer_bounds)
        elif viewport_rect is not None:
            expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
            bounds = layer_bounds.intersected(expanded)
        else:
            bounds = layer_bounds

        if bounds.isEmpty():
            return

        # Prefer the caller-provided main-canvas zoom.  Fall back to
        # _last_paint_zoom only when no caller zoom is available —
        # which is UNSAFE because Minimap and Tool-Preview paints can
        # have overwritten it with their own tiny zoom, producing a
        # 30× too-small managed pixmap that gets bilinear-upscaled to
        # viewport size = classic "mask suddenly blurry" bug.
        if main_zoom is not None:
            scale_x, scale_y = float(main_zoom[0]), float(main_zoom[1])
        else:
            scale_x, scale_y = self._last_paint_zoom
        w = max(1, int(math.ceil(bounds.width() * scale_x)))
        h = max(1, int(math.ceil(bounds.height() * scale_y)))

        # Safety cap (should rarely trigger with viewport-scoped bounds).
        if w * h > 100_000_000:
            sf = math.sqrt(100_000_000 / (w * h))
            w = max(1, int(w * sf))
            h = max(1, int(h * sf))
            scale_x = w / bounds.width()
            scale_y = h / bounds.height()

        # use_channel_cache=True: reuse cached channel images for unchanged
        # channels (only the active channel was removed from the cache by
        # mark_channel_dirty).
        composite = self._build_composite_image(bounds, w, h, scale_x, scale_y, visible, use_channel_cache=True)
        if composite is None:
            return

        # Bake per-layer colour adjustment into the cached composite so
        # pan/zoom cost nothing extra.  Identity defaults short-circuit.
        if self.has_color_adjustment():
            composite = self.apply_color_adjustment(composite)
        self._managed_cache_pixmap = QPixmap.fromImage(composite)
        self._managed_cache_bounds = bounds

    # -------------------------------------------------------------------------
    # Rendering helpers
    # -------------------------------------------------------------------------

    def _get_channel_image(
        self,
        ch: DrawChannel,
        render_bounds: QRectF,
        w: int,
        h: int,
        scale_x: float,
        scale_y: float,
    ) -> QImage | None:
        """Return the per-channel rendered image from cache, or render and cache it.

        The cache is keyed by channel.id and is valid only for a specific
        render_bounds + scale combination.  When either changes, the entire
        per-channel cache is cleared and rebuilt from scratch.
        """
        new_scale = (scale_x, scale_y)
        if self._channel_cache_bounds != render_bounds or self._channel_cache_scale != new_scale:
            self._channel_cache.clear()
            self._channel_cache_bounds = render_bounds
            self._channel_cache_scale = new_scale

        if ch.id not in self._channel_cache:
            self._channel_cache[ch.id] = self._render_channel_to_image(
                ch, render_bounds, w, h, scale_x, scale_y
            )
        return self._channel_cache[ch.id]

    def _build_composite_image(
        self,
        render_bounds: QRectF,
        w: int,
        h: int,
        scale_x: float,
        scale_y: float,
        visible: list[DrawChannel],
        use_channel_cache: bool = True,
    ) -> QImage | None:
        """Build a w×h composite QImage for render_bounds from visible channels.

        When use_channel_cache=True (the default), each channel's rendered image
        is fetched from (or stored into) _channel_cache.  Pass False for
        build_full_cache() so the viewport-bounds cache is not overwritten.
        """
        composite = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        if composite.isNull():
            return None
        composite.fill(Qt.GlobalColor.transparent)
        cp = QPainter(composite)
        cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for ch in reversed(visible):
            if use_channel_cache:
                ch_img = self._get_channel_image(ch, render_bounds, w, h, scale_x, scale_y)
            else:
                ch_img = self._render_channel_to_image(ch, render_bounds, w, h, scale_x, scale_y)
            if ch_img is None:
                continue
            cp.setOpacity(ch.opacity)
            cp.drawImage(0, 0, ch_img)
        cp.setOpacity(1.0)
        cp.end()
        return composite

    # -------------------------------------------------------------------------
    # Rendering
    # -------------------------------------------------------------------------

    def _render_channel_to_image(
        self,
        ch: DrawChannel,
        composite_bounds: QRectF,
        w: int,
        h: int,
        scale_x: float,
        scale_y: float,
    ) -> QImage | None:
        """Render one channel to a w×h QImage matching composite_bounds.

        Only the actually-painted region of the mask is touched: color
        fill is clipped to the union of allocated tile rects and the
        DestinationIn blit iterates ``mask.iter_tiles()`` instead of
        stitching the full mask into a single QImage.  A one-pixel stamp
        in a 100 × 100-hex Draw layer therefore does O(1) work instead of
        O(map_area).

        Returns None if the channel has no mask or no painted tiles, or
        if the painted region does not overlap ``composite_bounds``.
        """
        if ch.mask is None or ch.mask.tile_count() == 0:
            return None

        # Painted-region early-exit: nothing inside the composite viewport.
        painted_wb = ch.mask.painted_world_bounds()
        if painted_wb is None or not painted_wb.intersects(composite_bounds):
            return None

        # Edge bleeding path (only when the channel content is in Color
        # mode, same as before — Edge Bleed blends INTO ch.color).
        if ch.edge_enabled and not ch.texture_id and self._gfx_effects_enabled:
            return self._render_channel_with_edge_bleeding(
                ch, composite_bounds, w, h, scale_x, scale_y
            )

        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        if img.isNull():
            return None
        img.fill(Qt.GlobalColor.transparent)

        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # Mask-pixel → composite-pixel transform.
        world_scale = ch._mask_world_scale
        if world_scale <= 0.0:
            p.end()
            return None
        comp_sx = scale_x / world_scale
        comp_sy = scale_y / world_scale
        base_x = (ch._mask_world_offset[0] - composite_bounds.x()) * scale_x
        base_y = (ch._mask_world_offset[1] - composite_bounds.y()) * scale_y

        # --- Build the per-channel composite in ONE fill + ONE mask pass ---
        # Legacy approach (now fixed): per-tile loop with 1-px inflation.
        # Problems it caused:
        #   * At Flow<1 or Hardness<1, overlapping 1-px inflation made
        #     DestinationIn multiply the alpha TWICE at every tile seam
        #     → visible 256-pixel grid of darker stripes.
        #   * The fill rect was `img.rect()` (the whole composite) but
        #     the mask only covered allocated tiles, so a solid-color
        #     rectangle leaked outside the painted blob.
        #
        # Fix (what this block does):
        #   1. Compute the TIGHT painted-mask bounds (only pixels that
        #      actually have mask coverage from the user's strokes).
        #   2. Stitch the mask once via read_region (no per-tile blend).
        #   3. Clip the fill to the same painted rect → only pixels that
        #      WILL get masked get filled.
        #   4. ONE DestinationIn blit covers the whole fill at once → no
        #      inter-tile multiplication can happen anywhere.
        from PySide6.QtCore import QRect as _QRect
        mask_full = _QRect(0, 0, ch.mask.mask_width, ch.mask.mask_height)
        painted_mask = ch.mask.painted_bounds() or mask_full
        painted_mask = painted_mask.intersected(mask_full)
        if painted_mask.isEmpty():
            p.end()
            return img

        # Target rect in composite pixels covering the mask's painted
        # region.  Used for BOTH the fill clip AND the DestinationIn
        # blit so no untouched edge pixels can remain.
        target_x = base_x + painted_mask.x() * comp_sx
        target_y = base_y + painted_mask.y() * comp_sy
        target_w = painted_mask.width() * comp_sx
        target_h = painted_mask.height() * comp_sy
        fill_rect = QRectF(target_x, target_y, target_w, target_h)

        # Fill only inside the painted-mask rect → no leaked color
        # outside the brush footprint (would otherwise show as a
        # rectangle around the blob).
        p.setClipRect(fill_rect)
        if ch.texture_id:
            self._fill_texture(p, img, ch, composite_bounds, scale_x, scale_y)
        else:
            p.fillRect(fill_rect, QColor(ch.color))
        p.setClipping(False)

        # Mask the fill via DestinationIn in ONE pass using the stitched
        # mask region (seams are impossible because read_region uses
        # CompositionMode_Source and writes byte-exact tile content).
        stitched = ch.mask.read_region(painted_mask)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.drawImage(fill_rect, stitched)
        p.end()

        return img

    def _render_channel_with_edge_bleeding(
        self,
        ch: DrawChannel,
        composite_bounds: QRectF,
        w: int,
        h: int,
        scale_x: float,
        scale_y: float,
    ) -> QImage | None:
        """Render channel with edge-to-center color gradient transition.

        The expensive distance-field + noise computation runs at mask resolution
        and is cached in _edge_bleed_cache.  Only the cheap QPainter scale/draw
        into the composite-sized output runs on every viewport change.
        """
        payload = self._get_edge_bleed_image(ch)
        if payload is None:
            return None
        mask_img, sub_x, sub_y = payload
        if mask_img is None:
            return None

        # Place cached mask-resolution image into composite-sized result
        result = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        if result.isNull():
            return None
        result.fill(Qt.GlobalColor.transparent)
        p = QPainter(result)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        ox = (ch._mask_world_offset[0] - composite_bounds.x()) * scale_x
        oy = (ch._mask_world_offset[1] - composite_bounds.y()) * scale_y
        sx = scale_x / ch._mask_world_scale
        sy = scale_y / ch._mask_world_scale
        p.translate(ox, oy)
        p.scale(sx, sy)
        p.drawImage(QPointF(float(sub_x), float(sub_y)), mask_img)
        p.end()

        return result

    def _get_edge_bleed_image(
        self, ch: DrawChannel,
    ) -> tuple[QImage, int, int] | None:
        """Return ``(sub_image, sub_x_mask_px, sub_y_mask_px)`` for the edge-
        bleed render, built from cache if possible.

        The distance field + noise computation runs ONLY on the sub-rectangle
        covered by allocated tiles instead of the full mask — a single tile
        costs ~65 k pixels of work regardless of mask size.  The returned
        offset positions ``sub_image`` within the mask coordinate frame so
        the caller places it at ``mask_world_offset + sub/world_scale`` in
        world space.

        In quality mode the distance field is computed at full sub-region
        resolution; in performance mode it is downsampled first (16× fewer
        pixels).  Cache key includes the quality flag so switching modes
        rebuilds.  Invalidated by mark_channel_dirty() / mark_dirty() when
        the mask or params change.
        """
        if ch.mask is None:
            return None
        painted_mask_bounds = ch.mask.painted_bounds()
        if painted_mask_bounds is None or painted_mask_bounds.isEmpty():
            return None

        # Load ONLY the painted sub-region of the mask.  ``read_region``
        # iterates allocated tiles internally, so the allocation here scales
        # with the stroke size, not the mask size.
        sub_img = ch.mask.read_region(painted_mask_bounds)
        if sub_img.isNull():
            return None
        if sub_img.format() != QImage.Format.Format_ARGB32_Premultiplied:
            sub_img = sub_img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        sub_x = painted_mask_bounds.x()
        sub_y = painted_mask_bounds.y()
        mask_w = sub_img.width()
        mask_h = sub_img.height()
        quality = _edge_bleed_quality
        # Edge paint mode details must be in the cache key so Color↔Texture
        # swaps + texture/zoom/rotation changes invalidate correctly.
        use_tex = (
            ch.edge_paint_mode == "texture" and bool(ch.edge_texture_id)
        )
        cache_key = (
            ch.edge_paint_mode,
            ch.edge_color, ch.edge_distance, ch.edge_noise,
            ch.edge_texture_id if use_tex else "",
            round(ch.edge_texture_zoom, 3) if use_tex else 0.0,
            round(ch.edge_texture_rotation, 2) if use_tex else 0.0,
            round(ch._mask_world_scale, 6) if use_tex else 0.0,
            ch._mask_world_offset if use_tex else (0.0, 0.0),
            ch.color, sub_x, sub_y, mask_w, mask_h, quality,
        )

        cached = self._edge_bleed_cache.get(ch.id)
        if cached is not None and cached[0] == cache_key:
            return cached[1], cached[2], cached[3]

        # --- Expensive path: compute distance field + noise + color blend ---
        ptr = sub_img.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(mask_h, mask_w, 4).copy()
        mask_alpha_full = arr[:, :, 3]

        edge_dist_px = max(1.0, ch.edge_distance)

        # Performance mode: downsample mask before computing distance field
        ds = 1 if quality else _PERF_DOWNSAMPLE
        if ds > 1 and mask_h > ds * 4 and mask_w > ds * 4:
            # Block-average downsample via reshape
            sh = (mask_h // ds) * ds
            sw = (mask_w // ds) * ds
            cropped = mask_alpha_full[:sh, :sw]
            small = cropped.reshape(sh // ds, ds, sw // ds, ds).max(axis=(1, 3))
            small_dist_px = edge_dist_px / ds
            max_iter = min(int(math.ceil(small_dist_px)), 200)
            dist_small = _chamfer_distance_inner(small, max_iter)
            dist_small = np.clip(dist_small, 0.0, small_dist_px)

            if ch.edge_noise > 0.001:
                # Organic > 0: smooth gradient with noise
                t_small = dist_small / small_dist_px
                seed = hash(ch.id) & 0x7FFFFFFF
                noise = _value_noise_2d(small.shape[0], small.shape[1], seed)
                noise = noise * 2.0 - 1.0
                t_small = np.clip(t_small + noise * ch.edge_noise, 0.0, 1.0)
            else:
                # Organic == 0: hard binary boundary
                t_small = (dist_small >= small_dist_px).astype(np.float32)

            t_small[small == 0] = 0.0

            # Upscale t back to full resolution via nearest-neighbor repeat
            t = t_small.repeat(ds, axis=0).repeat(ds, axis=1)
            # Pad back to original size if mask wasn't evenly divisible
            if t.shape[0] < mask_h or t.shape[1] < mask_w:
                t_full = np.zeros((mask_h, mask_w), dtype=np.float32)
                t_full[:t.shape[0], :t.shape[1]] = t
                t = t_full
            mask_alpha = mask_alpha_full
        else:
            # Quality mode (or mask too small to downsample)
            mask_alpha = mask_alpha_full
            max_iter = min(int(math.ceil(edge_dist_px)), 200)
            dist_field = _chamfer_distance_inner(mask_alpha, max_iter)
            dist_field = np.clip(dist_field, 0.0, edge_dist_px)

            if ch.edge_noise > 0.001:
                # Organic > 0: smooth gradient with noise
                t = dist_field / edge_dist_px
                seed = hash(ch.id) & 0x7FFFFFFF
                noise = _value_noise_2d(mask_h, mask_w, seed)
                noise = noise * 2.0 - 1.0
                t = np.clip(t + noise * ch.edge_noise, 0.0, 1.0)
            else:
                # Organic == 0: hard binary boundary
                t = (dist_field >= edge_dist_px).astype(np.float32)

            t[mask_alpha == 0] = 0.0

        # Blend: edge source → main color.  t in [0,1]: 0 at the outer edge
        # (full edge source), 1 in the interior (full main color).
        main_c = QColor(ch.color)
        mr, mg, mb = main_c.red(), main_c.green(), main_c.blue()
        t_f = t.astype(np.float32)

        if use_tex:
            # Rasterise the edge texture at the sub-image resolution, then
            # lerp per-pixel.  Falls back to the color path when the texture
            # cannot be loaded.
            tex_rgb = self._sample_edge_texture_bgr(ch, sub_x, sub_y, mask_w, mask_h)
            if tex_rgb is None:
                use_tex = False

        if use_tex:
            tex_b = tex_rgb[:, :, 0].astype(np.float32)
            tex_g = tex_rgb[:, :, 1].astype(np.float32)
            tex_r = tex_rgb[:, :, 2].astype(np.float32)
            r = np.clip(tex_r + (mr - tex_r) * t_f, 0, 255).astype(np.uint8)
            g = np.clip(tex_g + (mg - tex_g) * t_f, 0, 255).astype(np.uint8)
            b = np.clip(tex_b + (mb - tex_b) * t_f, 0, 255).astype(np.uint8)
        else:
            edge_c = QColor(ch.edge_color)
            er, eg, eb = edge_c.red(), edge_c.green(), edge_c.blue()
            r = np.clip(er + (mr - er) * t_f, 0, 255).astype(np.uint8)
            g = np.clip(eg + (mg - eg) * t_f, 0, 255).astype(np.uint8)
            b = np.clip(eb + (mb - eb) * t_f, 0, 255).astype(np.uint8)
        a = mask_alpha

        # Pack BGRA premultiplied
        blended = np.zeros((mask_h, mask_w, 4), dtype=np.uint8)
        a_f = a.astype(np.float32) / 255.0
        blended[:, :, 0] = np.clip(b.astype(np.float32) * a_f, 0, 255).astype(np.uint8)
        blended[:, :, 1] = np.clip(g.astype(np.float32) * a_f, 0, 255).astype(np.uint8)
        blended[:, :, 2] = np.clip(r.astype(np.float32) * a_f, 0, 255).astype(np.uint8)
        blended[:, :, 3] = a

        blended_c = np.ascontiguousarray(blended)
        result_img = QImage(
            blended_c.data, mask_w, mask_h, mask_w * 4,
            QImage.Format.Format_ARGB32_Premultiplied,
        ).copy()

        self._edge_bleed_cache[ch.id] = (cache_key, result_img, sub_x, sub_y)
        return result_img, sub_x, sub_y

    def _sample_edge_texture_bgr(
        self,
        ch: DrawChannel,
        sub_x: int,
        sub_y: int,
        sub_w: int,
        sub_h: int,
    ) -> np.ndarray | None:
        """Rasterise ch.edge_texture into a ``(sub_h × sub_w × 4)`` BGRA
        numpy array sized to the Edge Bleed sub-region.

        World-locked tiling: the texture tiles from the world origin and
        is scaled/rotated according to ``edge_texture_zoom`` and
        ``edge_texture_rotation`` so adjacent channels stay aligned.
        Returns None when the texture cannot be loaded.
        """
        from app.io.texture_cache import get_texture_image

        tex_img = get_texture_image(ch.edge_texture_id)
        if tex_img is None:
            return None

        tex_pixmap = QPixmap.fromImage(tex_img)
        brush = QBrush(tex_pixmap)

        # Map sub-image pixels ↔ world coordinates.  sub_img pixel (x, y)
        # corresponds to world point:
        #   wx = world_offset_x + (sub_x + x) / mask_scale
        # To render world-locked tiling, we translate so that mask pixel
        # (sub_x, sub_y) sits at the world point above.
        world_scale = ch._mask_world_scale
        if world_scale <= 0.0:
            return None
        inv = 1.0 / world_scale
        world_tl_x = ch._mask_world_offset[0] + sub_x * inv
        world_tl_y = ch._mask_world_offset[1] + sub_y * inv

        xf = QTransform()
        xf.translate(-world_tl_x / inv, -world_tl_y / inv)
        # Scale: 1 brush pixel covers (inv * zoom) world units at mask res
        # Rearranged: brush pixel scale factor = 1 / (inv * zoom) = world_scale / zoom
        zoom = max(0.01, float(ch.edge_texture_zoom))
        if zoom != 1.0:
            xf.scale(zoom, zoom)
        if ch.edge_texture_rotation != 0.0:
            xf.rotate(float(ch.edge_texture_rotation))
        brush.setTransform(xf)

        buf = QImage(sub_w, sub_h, QImage.Format.Format_ARGB32_Premultiplied)
        buf.fill(Qt.GlobalColor.transparent)
        p = QPainter(buf)
        p.fillRect(buf.rect(), brush)
        p.end()

        ptr = buf.constBits()
        return np.frombuffer(ptr, dtype=np.uint8).reshape(sub_h, sub_w, 4).copy()

    @staticmethod
    def _fill_texture(
        p: QPainter,
        img: QImage,
        ch: DrawChannel,
        bounds: QRectF,
        scale_x: float,
        scale_y: float,
    ) -> None:
        """Fill img with a world-locked tiled texture."""
        from app.io.texture_cache import get_texture_pixmap

        # Shared pixmap cache — avoids the per-paint GPU upload that
        # ``QPixmap.fromImage(get_texture_image(id))`` triggered previously.
        tex_pixmap = get_texture_pixmap(ch.texture_id)
        if tex_pixmap is None:
            p.fillRect(img.rect(), QColor(ch.color))
            return

        brush = QBrush(tex_pixmap)
        xf = QTransform()
        # World-lock: composite_px(0,0) ↔ world(bounds.x(), bounds.y())
        # Translate so that texture tiles from world origin (0, 0).
        xf.translate(-bounds.x() * scale_x, -bounds.y() * scale_y)
        # Scale brush by the composite scale so texture tiles stay world-locked:
        # one texture pixel covers the same world area regardless of zoom level.
        xf.scale(scale_x, scale_y)
        if ch.texture_zoom != 1.0:
            xf.scale(ch.texture_zoom, ch.texture_zoom)
        if ch.texture_rotation != 0.0:
            xf.rotate(ch.texture_rotation)
        brush.setTransform(xf)
        p.fillRect(img.rect(), brush)

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout) -> None:
        # Filter: ``mask is None`` skips never-painted channels (zero cost),
        # ``tile_count() > 0`` skips ensured-but-fully-erased channels so
        # the renderer never allocates a composite for a blank layer.
        visible = [
            ch for ch in self.channels
            if ch.visible and ch.mask is not None and ch.mask.tile_count() > 0
        ]
        if not visible:
            return

        bounds = self._calculate_bounds()
        if bounds.isEmpty():
            return

        # Viewport culling
        gfx = self._gfx_effects_enabled
        margin = 0.0
        if self.outline_enabled:
            margin = max(margin, self.outline_width + 2.0)
        if gfx and self.shadow_enabled:
            margin = max(
                margin,
                self.shadow_distance + self.shadow_size + 2.0,
            )
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        if not expanded.intersects(bounds):
            return

        # Clip composite to the visible area.
        # Renders only the intersection of layer bounds and (viewport + effect margin).
        render_bounds = bounds.intersected(expanded)
        if render_bounds.isEmpty():
            return

        # Further shrink to the union of each channel's painted bounds (plus
        # the effect margin so the shadow blur / outline ring are not clipped).
        # This is what makes the shadow / outline / inner-shadow buffers scale
        # with the painted area instead of with the viewport — a 1-pixel
        # stroke in a huge map allocates a tiny composite (plus margin) and
        # every downstream effect buffer follows suit.
        painted_union: QRectF | None = None
        for ch in visible:
            pwb = ch.mask.painted_world_bounds()
            if pwb is None:
                continue
            painted_union = QRectF(pwb) if painted_union is None else painted_union.united(pwb)
        if painted_union is None:
            return
        painted_union = painted_union.adjusted(-margin, -margin, margin, margin)

        # Derive screen-pixel scale from the world transform so the composite is
        # built at the actual display resolution.  At zoom 0.5 this halves both
        # dimensions (4× fewer pixels); at zoom 2 it doubles them.  Rounded to 4
        # decimal places to avoid spurious cache misses from floating-point noise.
        xf = painter.worldTransform()
        zoom_x = round(max(0.01, abs(xf.m11())), 4)
        zoom_y = round(max(0.01, abs(xf.m22())), 4)
        self._last_paint_zoom = (zoom_x, zoom_y)

        # Pick render_bounds so pan does NOT invalidate the composite /
        # channel caches.  Prefer painted_union (pan-stable) when it fits
        # the pixel budget at current zoom — the user then pans within a
        # single cached composite and every frame is a trivial blit of
        # _ibuf.  When painted_union is too big we fall back to the
        # viewport slice (old behaviour — cache invalidates on pan but
        # the composite stays cheap to rebuild).
        _PAINT_PIXEL_BUDGET = 64_000_000
        pu_w = painted_union.width() * zoom_x
        pu_h = painted_union.height() * zoom_y
        if pu_w * pu_h <= _PAINT_PIXEL_BUDGET:
            render_bounds = painted_union.intersected(bounds)
        else:
            render_bounds = render_bounds.intersected(painted_union)
        if render_bounds.isEmpty():
            return

        # SMALL-VIEWPORT BYPASS: minimap / tool-preview paints run at
        # tiny PAINTER viewports — if they go through the shared _ibuf
        # cache they evict the main canvas's entry every hover frame.
        # Important: check the PAINTER'S viewport_rect, NOT the layer's
        # render_bounds (= intersection of painted content and viewport).
        # Otherwise a tiny painted area in the main canvas would also be
        # misclassified as "small viewport" → cache always bypassed →
        # every frame rebuilds on hover.  That's the opposite of what
        # the bypass is for.
        vp_w_px = int(math.ceil(viewport_rect.width() * zoom_x))
        vp_h_px = int(math.ceil(viewport_rect.height() * zoom_y))
        skip_cache = (vp_w_px * vp_h_px) < _SMALL_VIEWPORT_PX

        # Fast path: multi-slot composite lookup (keyed by bounds + zoom).
        slot_key = (
            round(render_bounds.x(), 1), round(render_bounds.y(), 1),
            round(render_bounds.width(), 1), round(render_bounds.height(), 1),
            zoom_x, zoom_y,
        )
        if not skip_cache:
            slot_hit = self._ibuf_slots.get(slot_key)
            if slot_hit is not None:
                img, _rb, _sc = slot_hit
                # Bump MRU
                del self._ibuf_slots[slot_key]
                self._ibuf_slots[slot_key] = slot_hit
                # Legacy single-slot attrs stay pointing at the hit entry
                # so consumers like paint_overlay keep working.
                self._ibuf = img
                self._ibuf_bounds = render_bounds
                self._ibuf_scale = (zoom_x, zoom_y)
                self._draw_composite_screen(painter, img, render_bounds, zoom_x, zoom_y)
                return

        # Composite needs rebuilding (pan/zoom changed render_bounds or scale).
        # Effect caches (outline/shadow) contain the silhouette of the old composite,
        # so they must be invalidated here — otherwise they lag behind during panning.
        self._outline_cache = None
        self._shadow_cache = None

        # Build composite at screen-pixel resolution (zoom_x/y pixels per world unit).
        w = max(1, int(math.ceil(render_bounds.width() * zoom_x)))
        h = max(1, int(math.ceil(render_bounds.height() * zoom_y)))
        scale_x, scale_y = zoom_x, zoom_y
        if w * h > 100_000_000:
            sf = math.sqrt(100_000_000 / (w * h))
            w = max(1, int(w * sf))
            h = max(1, int(h * sf))
            scale_x = w / render_bounds.width()
            scale_y = h / render_bounds.height()

        # Build composite from all visible channels.
        # Reversed so channels[0] (top of list) is drawn last = on top.
        composite = self._build_composite_image(render_bounds, w, h, scale_x, scale_y, visible)

        # Store in viewport buffer so identical subsequent repaints are free.
        self._ibuf = composite
        self._ibuf_bounds = render_bounds
        self._ibuf_scale = (scale_x, scale_y)
        # Also add to the multi-slot LRU so callers at a different viewport
        # size (minimap, preview) each keep their own cached composite.
        # Small viewports still bypass the LRU to avoid thrashing.
        if not skip_cache:
            # Build the key with the FINAL scale (may differ from zoom_x/zoom_y
            # if the 100M pixel-budget downsampled the composite).
            final_key = (
                round(render_bounds.x(), 1), round(render_bounds.y(), 1),
                round(render_bounds.width(), 1), round(render_bounds.height(), 1),
                scale_x, scale_y,
            )
            if len(self._ibuf_slots) >= _IBUF_CACHE_SLOTS:
                oldest = next(iter(self._ibuf_slots))
                del self._ibuf_slots[oldest]
            self._ibuf_slots[final_key] = (composite, QRectF(render_bounds), (scale_x, scale_y))

        self._draw_composite_screen(painter, composite, render_bounds, scale_x, scale_y)

    def _draw_composite_screen(
        self,
        painter: QPainter,
        composite: QImage,
        bounds: QRectF,
        scale_x: float,
        scale_y: float,
    ) -> None:
        """Draw composite at screen coordinates (without world transform).

        Converts bounds.topLeft() from world space to screen space using the
        painter's current world transform, then draws with resetTransform so
        the pre-scaled composite pixels map 1:1 to device pixels.  Effect
        offsets are multiplied by zoom_x/zoom_y (actual device scale) to stay
        in screen pixels.

        When the composite is at native screen resolution (no 100M-cap
        downsampling), drawImage(QPointF) is used so the image maps 1:1 to
        device pixels with no bilinear sub-pixel softening.  This keeps
        hard brush strokes crisp.  When downsampled, QRectF is used to
        upscale to the correct display size.
        """
        xf = painter.worldTransform()
        sx = bounds.x() * xf.m11() + xf.dx()
        sy = bounds.y() * xf.m22() + xf.dy()
        # Actual device-pixel scale from the world transform (not the possibly
        # reduced composite scale).  Used to size the destination rect and
        # effect offsets so the layer always appears at the correct size.
        zoom_x = abs(xf.m11())
        zoom_y = abs(xf.m22())
        dst_w = bounds.width() * zoom_x
        dst_h = bounds.height() * zoom_y

        # When composite was built at native screen resolution (scale matches
        # zoom), draw at natural pixel size to avoid bilinear sub-pixel
        # softening.  The ceil()-vs-exact difference is at most 1 device pixel.
        native = (abs(scale_x - zoom_x) < 0.001 and abs(scale_y - zoom_y) < 0.001)

        gfx = self._gfx_effects_enabled
        has_effects = (
            self.outline_enabled
            or (gfx and self.shadow_enabled)
            or (gfx and self.bevel_enabled)
            or (gfx and self.structure_enabled)
        )

        painter.save()
        painter.resetTransform()

        if not has_effects:
            if native:
                painter.drawImage(QPointF(round(sx), round(sy)), composite)
            else:
                painter.drawImage(QRectF(sx, sy, dst_w, dst_h), composite, QRectF(composite.rect()))
            painter.restore()
            return

        # Integer base position for effects — keeps outline/shadow aligned
        # with the main composite (offset error ≤ 0.5 device pixels).
        bsx = round(sx) if native else sx
        bsy = round(sy) if native else sy

        # --- Outer effects (behind composite) ---
        if gfx and self.shadow_enabled and self.shadow_type == "outer":
            self._paint_outer_shadow(painter, composite, bsx, bsy, zoom_x, zoom_y, dst_w, dst_h)

        # Outline sits BELOW the composite by default (classic behaviour:
        # shadow under outline, bevel on top).  When outline_above_effects
        # is on we skip it here and re-draw it as the very last pass so
        # it stays crisp above Shadow + Bevel + Structure.
        if self.outline_enabled and not self.outline_above_effects:
            self._paint_outline(painter, composite, bsx, bsy, zoom_x, zoom_y, dst_w, dst_h)

        if gfx and self.bevel_enabled and self.bevel_type == "outer":
            avg_zoom = (zoom_x + zoom_y) * 0.5
            self._paint_bevel_cached(
                "outer", painter, composite, bsx, bsy, avg_zoom, dst_w, dst_h,
            )

        # --- Apply structure to a copy before drawing ---
        # Cached: _apply_structure_to_composite allocates ~6× composite
        # images + numpy ops per call (5–20 ms at 1920×1080).  Key
        # includes composite identity (cacheKey) + all structure params
        # + zoom so pan is free and zoom/stroke/param change invalidates.
        draw_composite = composite
        if gfx and self.structure_enabled and self.structure_pattern_id:
            s_key = (
                composite.cacheKey(),
                self.structure_pattern_id,
                round(self.structure_scale, 4),
                round(self.structure_depth, 2),
                bool(self.structure_invert),
                round(float(getattr(self, "bevel_angle", 120.0)), 2),
                round((zoom_x + zoom_y) * 0.5, 4),
            )
            if (self._structure_cache_image is not None
                    and self._structure_cache_key == s_key):
                draw_composite = self._structure_cache_image
            else:
                draw_composite = self._apply_structure_to_composite(
                    composite, zoom_scale=(zoom_x + zoom_y) * 0.5,
                )
                self._structure_cache_image = draw_composite
                self._structure_cache_key = s_key

        painter.setOpacity(1.0)
        if native:
            painter.drawImage(QPointF(bsx, bsy), draw_composite)
        else:
            painter.drawImage(QRectF(sx, sy, dst_w, dst_h), draw_composite, QRectF(draw_composite.rect()))

        # --- Inner effects (over composite) ---
        if gfx and self.bevel_enabled and self.bevel_type == "inner":
            avg_zoom = (zoom_x + zoom_y) * 0.5
            self._paint_bevel_cached(
                "inner", painter, composite, bsx, bsy, avg_zoom, dst_w, dst_h,
            )

        if gfx and self.shadow_enabled and self.shadow_type == "inner":
            self._paint_inner_shadow_cached(
                painter, composite, bsx, bsy, scale_x, scale_y, dst_w, dst_h,
            )

        # Outline on TOP of all effects when requested.
        if self.outline_enabled and self.outline_above_effects:
            self._paint_outline(painter, composite, bsx, bsy, zoom_x, zoom_y, dst_w, dst_h)

        painter.restore()

    @staticmethod
    def _build_binary_silhouette(composite: QImage) -> QImage:
        """Return an ARGB32_Premultiplied image where alpha is 0 or 255.

        Pixels with any alpha in *composite* become fully opaque white
        (B=G=R=A=255 — premultiplied); fully transparent pixels stay
        transparent.  Used as the DestinationOut source when carving the
        content shape out of the 16-stamp outline ring, so semi-transparent
        content fully erases the outline underneath instead of only
        proportionally reducing it.
        """
        w, h = composite.width(), composite.height()
        src = composite
        if src.format() != QImage.Format.Format_ARGB32_Premultiplied:
            src = src.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

        ptr = src.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4)
        alpha = arr[:, :, 3]
        mask = (alpha > 0).astype(np.uint8) * 255

        out = np.empty((h, w, 4), dtype=np.uint8)
        out[:, :, 0] = mask  # B
        out[:, :, 1] = mask  # G
        out[:, :, 2] = mask  # R
        out[:, :, 3] = mask  # A
        out_c = np.ascontiguousarray(out)
        return QImage(
            out_c.data, w, h, w * 4,
            QImage.Format.Format_ARGB32_Premultiplied,
        ).copy()

    def _build_textured_outline_image(
        self, padded_w: int, padded_h: int, alpha_u8: np.ndarray,
        w_px: int, composite_bounds,
    ) -> QImage:
        """Build the outline buffer filled with a tiled texture.

        The ``alpha_u8`` array is the ring-shaped alpha mask already
        pre-scaled to the outline opacity.  We fill a transparent image
        with the texture, then carve the ring via DestinationIn with a
        binary-alpha QImage derived from ``alpha_u8``.  Returns a
        premultiplied ARGB32 QImage of size (padded_w × padded_h).
        """
        from app.io.texture_cache import get_texture_image
        tex_img = get_texture_image(self.outline_texture_id)
        if tex_img is None:
            # Texture missing — fall back to solid color so the user
            # still sees an outline instead of nothing.
            oc = QColor(self.outline_color)
            or_, og, ob = oc.red(), oc.green(), oc.blue()
            af = alpha_u8.astype(np.float32) / 255.0
            out = np.empty((padded_h, padded_w, 4), dtype=np.uint8)
            out[:, :, 0] = np.clip(ob * af, 0, 255).astype(np.uint8)
            out[:, :, 1] = np.clip(og * af, 0, 255).astype(np.uint8)
            out[:, :, 2] = np.clip(or_ * af, 0, 255).astype(np.uint8)
            out[:, :, 3] = alpha_u8
            out_c = np.ascontiguousarray(out)
            return QImage(
                out_c.data, padded_w, padded_h, padded_w * 4,
                QImage.Format.Format_ARGB32_Premultiplied,
            ).copy()

        # Build the alpha-mask QImage (a 1-channel image stored as
        # premultiplied gray white) that will be used for DestinationIn.
        mask_px = np.empty((padded_h, padded_w, 4), dtype=np.uint8)
        mask_px[:, :, 0] = alpha_u8
        mask_px[:, :, 1] = alpha_u8
        mask_px[:, :, 2] = alpha_u8
        mask_px[:, :, 3] = alpha_u8
        mask_c = np.ascontiguousarray(mask_px)
        mask_img = QImage(
            mask_c.data, padded_w, padded_h, padded_w * 4,
            QImage.Format.Format_ARGB32_Premultiplied,
        ).copy()

        out_img = QImage(padded_w, padded_h, QImage.Format.Format_ARGB32_Premultiplied)
        out_img.fill(Qt.GlobalColor.transparent)
        p = QPainter(out_img)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # Tile the texture across the whole padded image.  The texture
        # moves with the outline (no world-locking) — simpler and visually
        # consistent at every zoom level.
        tex_pixmap = QPixmap.fromImage(tex_img)
        brush = QBrush(tex_pixmap)
        xf = QTransform()
        if self.outline_texture_zoom != 1.0:
            xf.scale(self.outline_texture_zoom, self.outline_texture_zoom)
        if self.outline_texture_rotation != 0.0:
            xf.rotate(self.outline_texture_rotation)
        brush.setTransform(xf)
        p.fillRect(out_img.rect(), brush)

        # Carve the ring shape via DestinationIn with the ring alpha mask.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mask_img)
        p.end()
        return out_img

    # ---------------------------------------------------------------------
    # Mask-space outline (cache survives pan + zoom)
    # ---------------------------------------------------------------------

    def _get_or_build_outline_mask_space(self):
        """Return the outline as a mask-space QImage (+ anchor metadata).

        The outline is computed ONCE per silhouette change (bumped by
        mark_dirty / mark_channel_dirty / update_composite_dirty_rect)
        and stored in MASK resolution.  At paint time the cached image
        is scaled to the composite via QPainter.drawImage.  The cache
        is independent of zoom and viewport → survives pan + zoom
        without any numpy work.

        Returns:
            (QImage, world_top_left, mask_scale) when the cache is valid
            and the layer's visible channels share the same mask anchor,
            otherwise (None, None, None) — the caller then falls back
            to the composite-space path.
        """
        visible = [ch for ch in self.channels
                   if ch.visible and ch.mask is not None]
        if not visible:
            return None, None, None
        first = visible[0]
        # All channels must share mask offset + scale for the combined
        # silhouette to be well-defined.  Mixed anchors would need per-
        # channel distance transforms — fall back to composite-space.
        for ch in visible:
            if (ch.mask.world_offset != first.mask.world_offset
                    or abs(ch.mask.world_scale - first.mask.world_scale) > 0.001):
                return None, None, None

        mask_scale = first.mask.world_scale
        mask_w = first.mask.mask_width
        mask_h = first.mask.mask_height
        # Outline band width in MASK pixels (world units × mask scale).
        w_px = max(1, int(math.ceil(self.outline_width * mask_scale)))
        w_px = min(w_px, 128)

        # Shrink the work to the actually painted region: union of each
        # channel's painted_bounds in MASK pixels, inflated by w_px so the
        # outer dilation ring still has room on every side.
        pb_union: QRect | None = None
        for ch in visible:
            pb = ch.mask.painted_bounds()
            if pb is None or pb.isEmpty():
                continue
            pb_union = QRect(pb) if pb_union is None else pb_union.united(pb)
        if pb_union is None or pb_union.isEmpty():
            return None, None, None
        # Inflate by w_px and clamp to the logical mask bounds so tile loads
        # never fall outside the mask.
        sub = pb_union.adjusted(-w_px, -w_px, w_px, w_px)
        sub = sub.intersected(QRect(0, 0, mask_w, mask_h))
        if sub.isEmpty():
            return None, None, None

        sub_x = sub.x()
        sub_y = sub.y()
        sub_w = sub.width()
        sub_h = sub.height()

        cache_key = (
            self._silhouette_version,
            sub_x, sub_y, sub_w, sub_h,
            w_px, mask_scale,
            self.outline_color,
            self.outline_width,
            round(self.outline_opacity, 3),
            self.outline_paint_mode,
            self.outline_texture_id,
            round(float(self.outline_texture_zoom), 3),
            round(float(self.outline_texture_rotation), 2),
        )
        if (self._outline_mask_image is not None
                and self._outline_mask_key == cache_key):
            return (self._outline_mask_image,
                    self._outline_mask_world_offset,
                    self._outline_mask_world_scale)

        img = self._build_outline_mask_image(
            visible, mask_scale, sub_x, sub_y, sub_w, sub_h, w_px,
        )
        self._outline_mask_image = img
        self._outline_mask_key = cache_key
        if img is None:
            return None, None, None
        # Image covers [sub_x - w_px .. sub_x + sub_w + w_px] in mask-pixel
        # space.  Its (0, 0) therefore maps to this world point:
        inv_s = 1.0 / max(1e-6, mask_scale)
        wtl = (
            first.mask.world_offset[0] + (sub_x - w_px) * inv_s,
            first.mask.world_offset[1] + (sub_y - w_px) * inv_s,
        )
        self._outline_mask_world_offset = wtl
        self._outline_mask_world_scale = mask_scale
        return img, wtl, mask_scale

    def _build_outline_mask_image(
        self, visible_channels, mask_scale, sub_x, sub_y, sub_w, sub_h, w_px,
    ):
        """Build the actual mask-space outline QImage.

        Works on the sub-rectangle ``(sub_x, sub_y, sub_w, sub_h)`` of the
        mask — the union of each channel's painted_bounds — plus a ``w_px``
        pad on every side.  Every downstream buffer (combined alpha array,
        dilation result, final QImage) therefore scales with the painted
        area, not with the full mask.

        Returns a premultiplied QImage of size (sub_w+2·w_px, sub_h+2·w_px),
        or None when the silhouette is empty.
        """
        padded_w = sub_w + 2 * w_px
        padded_h = sub_h + 2 * w_px
        combined = np.zeros((padded_h, padded_w), dtype=np.uint8)
        # Tile-wise alpha combination: iterate only allocated tiles that
        # intersect the sub-rect so a small stroke in a huge mask does
        # O(tile_count) work with sub-sized buffers.
        for ch in visible_channels:
            if ch.mask is None or ch.mask.tile_count() == 0:
                continue
            for (tx, ty), tile in ch.mask.iter_tiles():
                tile_x = tx * TILE_SIZE
                tile_y = ty * TILE_SIZE
                # Intersect tile rect with sub-rect in mask-pixel space.
                ix0 = max(tile_x, sub_x)
                iy0 = max(tile_y, sub_y)
                ix1 = min(tile_x + TILE_SIZE, sub_x + sub_w)
                iy1 = min(tile_y + TILE_SIZE, sub_y + sub_h)
                if ix1 <= ix0 or iy1 <= iy0:
                    continue

                src = tile
                if src.format() != QImage.Format.Format_ARGB32_Premultiplied:
                    src = src.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                ptr = src.constBits()
                tile_arr = np.frombuffer(ptr, dtype=np.uint8).reshape(
                    TILE_SIZE, TILE_SIZE, 4,
                )
                # Source slice inside the tile (alpha channel only),
                # destination slice inside the padded combined buffer
                # (shifted by w_px on each side).
                tile_alpha = tile_arr[
                    iy0 - tile_y: iy1 - tile_y,
                    ix0 - tile_x: ix1 - tile_x,
                    3,
                ]
                dx0 = w_px + (ix0 - sub_x)
                dy0 = w_px + (iy0 - sub_y)
                dx1 = dx0 + (ix1 - ix0)
                dy1 = dy0 + (iy1 - iy0)
                slot = combined[dy0:dy1, dx0:dx1]
                np.maximum(slot, tile_alpha, out=slot)

        peak = int(combined.max())
        if peak == 0:
            return None
        threshold = max(1, int(peak * 0.8))
        binary = combined >= threshold
        if not binary.any():
            return None

        # Fast path: SciPy binary_dilation.  Linear in w_px — a small
        # constant-time C loop per iteration.  For small outline widths
        # (w_px ≤ 20, the typical case) this is ~3-5× faster than EDT.
        # For larger widths EDT scales better, so we switch above the
        # threshold.
        if _HAS_SCIPY_DILATION and w_px <= 20:
            dilated = _scipy_dilation(binary, iterations=w_px)
            in_ring = dilated & ~binary
        else:
            dist = _chamfer_distance_outer(binary, w_px)
            in_ring = (dist > 0) & (dist <= w_px)

        ring_alpha = int(round(max(0.0, min(1.0, self.outline_opacity)) * 255))
        alpha_u8 = in_ring.astype(np.uint8) * np.uint8(ring_alpha)

        if (self.outline_paint_mode == "texture"
                and bool(self.outline_texture_id)):
            return self._build_textured_outline_image(
                padded_w, padded_h, alpha_u8, w_px, composite_bounds=None,
            )

        oc = QColor(self.outline_color)
        or_, og, ob = oc.red(), oc.green(), oc.blue()
        af = alpha_u8.astype(np.float32) / 255.0
        out = np.empty((padded_h, padded_w, 4), dtype=np.uint8)
        out[:, :, 0] = np.clip(ob * af, 0, 255).astype(np.uint8)
        out[:, :, 1] = np.clip(og * af, 0, 255).astype(np.uint8)
        out[:, :, 2] = np.clip(or_ * af, 0, 255).astype(np.uint8)
        out[:, :, 3] = alpha_u8
        out_c = np.ascontiguousarray(out)
        return QImage(
            out_c.data, padded_w, padded_h, padded_w * 4,
            QImage.Format.Format_ARGB32_Premultiplied,
        ).copy()

    def _paint_outline(
        self,
        painter: QPainter,
        composite: QImage,
        sx: float,
        sy: float,
        zoom_x: float,
        zoom_y: float,
        dst_w: float,
        dst_h: float,
    ) -> None:
        """Render outline via a true distance-transform ring.

        Uses the mask-space outline cache first (survives pan + zoom).
        Falls back to the composite-space path only when channels have
        mixed mask offsets/scales, which is uncommon.
        """
        # --- FAST PATH: mask-space outline (built once per mask change) ---
        ol_img, world_tl, mask_scale = self._get_or_build_outline_mask_space()
        if ol_img is not None and world_tl is not None:
            # Translate world → current screen space using the known
            # composite anchor (self._ibuf_bounds was set in paint()).
            bx = self._ibuf_bounds.x() if self._ibuf_bounds else 0.0
            by = self._ibuf_bounds.y() if self._ibuf_bounds else 0.0
            target_x = sx + (world_tl[0] - bx) * zoom_x
            target_y = sy + (world_tl[1] - by) * zoom_y
            img_world_w = ol_img.width() / mask_scale
            img_world_h = ol_img.height() / mask_scale
            target_w = img_world_w * zoom_x
            target_h = img_world_h * zoom_y
            painter.drawImage(
                QRectF(target_x, target_y, target_w, target_h),
                ol_img,
                QRectF(ol_img.rect()),
            )
            return

        # --- FALLBACK: composite-space outline (original behaviour) --------
        comp_w, comp_h = composite.width(), composite.height()
        if comp_w <= 0 or comp_h <= 0:
            return
        avg_zoom = max(0.001, (zoom_x + zoom_y) * 0.5)
        w_px = max(1, int(math.ceil(self.outline_width * avg_zoom)))
        # Hard cap so an extreme zoom + outline-width combo does not blow up
        # memory or the chamfer iteration count.
        w_px = min(w_px, 128)

        # Outline Opacity + paint-mode + texture params go into the cache
        # key so slider / mode / texture changes invalidate the
        # pre-multiplied buffer immediately.
        cache_key = (
            comp_w, comp_h, self.outline_color,
            self.outline_width, w_px,
            round(zoom_x, 4), round(zoom_y, 4),
            round(self.outline_opacity, 3),
            self.outline_paint_mode,
            self.outline_texture_id,
            round(float(self.outline_texture_zoom), 3),
            round(float(self.outline_texture_rotation), 2),
        )
        if self._outline_cache is None or self._outline_cache_key != cache_key:
            # Extract composite alpha into a numpy array.
            src = composite
            if src.format() != QImage.Format.Format_ARGB32_Premultiplied:
                src = src.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            ptr = src.constBits()
            comp_arr = np.frombuffer(ptr, dtype=np.uint8).reshape(comp_h, comp_w, 4)

            # Zero-pad by w_px so the ring has room to extend outside composite.
            padded_h = comp_h + 2 * w_px
            padded_w = comp_w + 2 * w_px
            padded_alpha = np.zeros((padded_h, padded_w), dtype=np.uint8)
            padded_alpha[w_px:w_px + comp_h, w_px:w_px + comp_w] = comp_arr[:, :, 3]

            # Binary silhouette: threshold at ~80 % of the composite's peak
            # alpha so the AA fringe counts as "outside".  Adaptive instead
            # of a fixed cut-off because the composite is already multiplied
            # by Channel-Content Opacity — at opacity 0.2 the peak alpha is
            # only ~51, so a fixed 200 threshold would wipe the whole
            # silhouette and the outline would vanish.  Using 80 % of the
            # actual peak keeps the ring anchored to the real content edge
            # at any opacity level.
            peak_alpha = int(padded_alpha.max())
            if peak_alpha == 0:
                self._outline_cache = None
                self._outline_cache_key = cache_key
                self._outline_cache_offset = (w_px, w_px)
                return
            # Threshold at 80 % of peak alpha — fully RELATIVE so the
            # silhouette survives at any Channel Content Opacity.  Previous
            # version clamped threshold to >= 16 which wiped the whole mask
            # when the composite peak was already below 16 (e.g. opacity
            # below ~0.06) — the outline then vanished instead of staying
            # visible at reduced strength.  Floor at 1 so a totally
            # transparent composite still returns cleanly via the peak==0
            # early-out above.
            threshold = max(1, int(peak_alpha * 0.8))
            binary = padded_alpha >= threshold
            if not binary.any():
                # Nothing painted on-screen → nothing to outline.
                self._outline_cache = None
                self._outline_cache_key = cache_key
                self._outline_cache_offset = (w_px, w_px)
                return

            # Outward chamfer: 0 inside content, 1..w_px in the ring.
            dist = _chamfer_distance_outer(binary, w_px)

            # Ring alpha comes directly from the Outline Opacity slider —
            # independent of channel content opacity so the user can dial
            # the outline in/out without touching the per-channel sliders.
            ring_alpha = int(round(
                max(0.0, min(1.0, self.outline_opacity)) * 255
            ))
            in_ring = (dist > 0) & (dist <= w_px)
            alpha_u8 = in_ring.astype(np.uint8) * np.uint8(ring_alpha)

            is_textured = (self.outline_paint_mode == "texture"
                           and bool(self.outline_texture_id))
            if is_textured:
                # Texture outline: build a transparent ring image sized to
                # the padded buffer, use the alpha mask to carve the ring
                # shape, and blit the tiled texture through it.
                self._outline_cache = self._build_textured_outline_image(
                    padded_w, padded_h, alpha_u8, w_px, composite_bounds=None,
                )
            else:
                # Premultiplied BGRA for the outline color.
                oc = QColor(self.outline_color)
                or_, og, ob = oc.red(), oc.green(), oc.blue()
                af = alpha_u8.astype(np.float32) / 255.0
                out = np.empty((padded_h, padded_w, 4), dtype=np.uint8)
                out[:, :, 0] = np.clip(ob * af, 0, 255).astype(np.uint8)
                out[:, :, 1] = np.clip(og * af, 0, 255).astype(np.uint8)
                out[:, :, 2] = np.clip(or_ * af, 0, 255).astype(np.uint8)
                out[:, :, 3] = alpha_u8
                out_c = np.ascontiguousarray(out)
                self._outline_cache = QImage(
                    out_c.data, padded_w, padded_h, padded_w * 4,
                    QImage.Format.Format_ARGB32_Premultiplied,
                ).copy()
            self._outline_cache_key = cache_key
            self._outline_cache_offset = (w_px, w_px)

        if self._outline_cache is None:
            return
        ox, oy = self._outline_cache_offset
        painter.drawImage(QPointF(sx - ox, sy - oy), self._outline_cache)

    def _shadow_offset(self) -> tuple[float, float]:
        """Compute X/Y offset from angle (degrees) and distance."""
        rad = math.radians(180.0 - self.shadow_angle)
        return (
            self.shadow_distance * math.cos(rad),
            self.shadow_distance * math.sin(rad),
        )

    def _paint_bevel_cached(
        self,
        which: str,
        painter: QPainter,
        composite: QImage,
        bsx: float,
        bsy: float,
        avg_zoom: float,
        dst_w: float,
        dst_h: float,
    ) -> None:
        """Cache-wrapped bevel paint — stops the per-frame 9.6 MB alloc.

        The base-class bevel methods allocate 3 full-composite QImages
        (highlight / shadow / temp) and run 1–4 passes of QPainter ops on
        every call.  We render the combined bevel result (with depth +
        opacity already baked in) into a cached intermediate QImage, so
        subsequent paints with an unchanged composite + bevel params are
        a single ``drawImage`` call.

        Cache key encodes composite identity (``cacheKey()``) plus every
        bevel parameter that affects the output, so a stroke / zoom /
        slider change invalidates automatically.
        """
        size_px = self.bevel_size * avg_zoom
        if size_px < 0.5:
            return
        key = (
            which,
            composite.cacheKey(),
            round(float(self.bevel_angle), 2),
            round(float(self.bevel_depth), 4),
            round(float(self.bevel_size), 3),
            self.bevel_highlight_color,
            round(float(self.bevel_highlight_opacity), 3),
            self.bevel_shadow_color,
            round(float(self.bevel_shadow_opacity), 3),
            round(avg_zoom, 4),
        )
        if (self._bevel_cache_key == key
                and self._bevel_cache_highlight is not None
                and not self._bevel_cache_highlight.isNull()):
            cached_img = self._bevel_cache_highlight
        else:
            w, h = composite.width(), composite.height()
            if w <= 0 or h <= 0:
                return
            cached_img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            cached_img.fill(Qt.GlobalColor.transparent)
            bp = QPainter(cached_img)
            try:
                # Delegate to the real bevel method, painting at origin
                # with natural size (dst_w=0 → use_rectf=False branch).
                # Opacity + depth are baked in by the method itself.
                if which == "outer":
                    self._paint_outer_bevel(bp, composite, 0.0, 0.0, avg_zoom, 0.0, 0.0)
                else:
                    self._paint_inner_bevel(bp, composite, 0.0, 0.0, avg_zoom, 0.0, 0.0)
            finally:
                bp.end()
            self._bevel_cache_highlight = cached_img
            self._bevel_cache_key = key

        painter.save()
        if dst_w > 0:
            painter.drawImage(
                QRectF(bsx, bsy, dst_w, dst_h), cached_img,
                QRectF(cached_img.rect()),
            )
        else:
            painter.drawImage(QPointF(bsx, bsy), cached_img)
        painter.restore()

    def _paint_inner_shadow_cached(
        self,
        painter: QPainter,
        composite: QImage,
        bsx: float,
        bsy: float,
        scale_x: float,
        scale_y: float,
        dst_w: float,
        dst_h: float,
    ) -> None:
        """Cache-wrapped inner-shadow paint.

        The base-class ``_paint_inner_shadow`` allocates 2 full-composite
        QImages + runs a 12-pass fake blur on every call (~6.4 MB/frame
        at 1080p).  We bake the final visual into a cached QImage and
        reuse it across frames where composite + shadow params are
        unchanged.
        """
        if self.shadow_distance <= 0 and self.shadow_size <= 0:
            return
        key = (
            composite.cacheKey(),
            round(float(self.shadow_angle), 2),
            round(float(self.shadow_distance), 3),
            round(float(self.shadow_spread), 3),
            round(float(self.shadow_size), 3),
            round(float(self.shadow_opacity), 3),
            self.shadow_color,
            round(scale_x, 4), round(scale_y, 4),
        )
        if (self._inner_shadow_key == key
                and self._inner_shadow_cache is not None
                and not self._inner_shadow_cache.isNull()):
            cached_img = self._inner_shadow_cache
        else:
            w, h = composite.width(), composite.height()
            if w <= 0 or h <= 0:
                return
            cached_img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            cached_img.fill(Qt.GlobalColor.transparent)
            bp = QPainter(cached_img)
            try:
                # Bake at native composite resolution: dst rect must be
                # (0, 0, w, h) so _paint_inner_shadow's final drawImage
                # fills the cache buffer 1:1.  Passing 0, 0 for dst_w/h
                # produced a zero-sized target rect → empty cache →
                # inner shadow invisible / extremely faint.
                self._paint_inner_shadow(
                    bp, composite, 0.0, 0.0, scale_x, scale_y, float(w), float(h),
                )
            finally:
                bp.end()
            self._inner_shadow_cache = cached_img
            self._inner_shadow_key = key

        painter.save()
        if dst_w > 0:
            painter.drawImage(
                QRectF(bsx, bsy, dst_w, dst_h), cached_img,
                QRectF(cached_img.rect()),
            )
        else:
            painter.drawImage(QPointF(bsx, bsy), cached_img)
        painter.restore()

    def _paint_outer_shadow(
        self,
        painter: QPainter,
        composite: QImage,
        sx: float,
        sy: float,
        zoom_x: float,
        zoom_y: float,
        dst_w: float,
        dst_h: float,
    ) -> None:
        """Render outer drop shadow using multi-offset radial technique."""
        cache_key = (composite.width(), composite.height(), self.shadow_color)
        if self._shadow_cache is None or self._shadow_cache_key != cache_key:
            shadow_img = QImage(composite.size(), QImage.Format.Format_ARGB32_Premultiplied)
            if shadow_img.isNull():
                return
            shadow_img.fill(Qt.GlobalColor.transparent)
            sp = QPainter(shadow_img)
            sp.drawImage(0, 0, composite)
            sp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            color = QColor(self.shadow_color)
            color.setAlphaF(1.0)
            sp.fillRect(shadow_img.rect(), color)
            sp.end()
            self._shadow_cache = shadow_img
            self._shadow_cache_key = cache_key

        off_x, off_y = self._shadow_offset()
        ox = off_x * zoom_x
        oy = off_y * zoom_y
        blur = self.shadow_size * (zoom_x + zoom_y) * 0.5
        # Spread reduces the soft zone: at 100% the shadow is fully solid
        solid_fraction = max(0.0, min(1.0, self.shadow_spread / 100.0))
        src_rect = QRectF(self._shadow_cache.rect())

        if blur <= 0 or solid_fraction >= 1.0:
            painter.setOpacity(self.shadow_opacity)
            painter.drawImage(QRectF(sx + ox, sy + oy, dst_w, dst_h), self._shadow_cache, src_rect)
            painter.setOpacity(1.0)
            return

        num_passes = 12
        soft_blur = blur * (1.0 - solid_fraction)
        alpha_per_pass = self.shadow_opacity / (num_passes + 1)
        for i in range(num_passes):
            angle = 2.0 * math.pi * i / num_passes
            dx = math.cos(angle) * soft_blur * 0.5
            dy = math.sin(angle) * soft_blur * 0.5
            painter.setOpacity(alpha_per_pass)
            painter.drawImage(QRectF(sx + ox + dx, sy + oy + dy, dst_w, dst_h), self._shadow_cache, src_rect)

        painter.setOpacity(self.shadow_opacity * 0.5)
        painter.drawImage(QRectF(sx + ox, sy + oy, dst_w, dst_h), self._shadow_cache, src_rect)
        painter.setOpacity(1.0)

    def _paint_inner_shadow(
        self,
        painter: QPainter,
        composite: QImage,
        sx: float,
        sy: float,
        scale_x: float,
        scale_y: float,
        dst_w: float,
        dst_h: float,
    ) -> None:
        """Render inner shadow by inverting alpha and clipping to content."""
        w, h = composite.width(), composite.height()

        inverted = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        if inverted.isNull():
            return
        inverted.fill(QColor(self.shadow_color))
        ip = QPainter(inverted)
        ip.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        ip.drawImage(0, 0, composite)
        ip.end()

        off_x, off_y = self._shadow_offset()
        ox = off_x * scale_x
        oy = off_y * scale_y
        blur = self.shadow_size * (scale_x + scale_y) * 0.5
        solid_fraction = max(0.0, min(1.0, self.shadow_spread / 100.0))

        shadow_result = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        if shadow_result.isNull():
            return
        shadow_result.fill(Qt.GlobalColor.transparent)
        sp = QPainter(shadow_result)

        if blur <= 0 or solid_fraction >= 1.0:
            sp.setOpacity(self.shadow_opacity)
            sp.drawImage(QPointF(ox, oy), inverted)
        else:
            num_passes = 12
            soft_blur = blur * (1.0 - solid_fraction)
            alpha_per_pass = self.shadow_opacity / (num_passes + 1)
            for i in range(num_passes):
                angle = 2.0 * math.pi * i / num_passes
                dx = math.cos(angle) * soft_blur * 0.5
                dy = math.sin(angle) * soft_blur * 0.5
                sp.setOpacity(alpha_per_pass)
                sp.drawImage(QPointF(ox + dx, oy + dy), inverted)
            sp.setOpacity(self.shadow_opacity * 0.5)
            sp.drawImage(QPointF(ox, oy), inverted)

        sp.setOpacity(1.0)
        sp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        sp.drawImage(0, 0, composite)
        sp.end()

        painter.drawImage(QRectF(sx, sy, dst_w, dst_h), shadow_result, QRectF(shadow_result.rect()))

    # -------------------------------------------------------------------------
    # Serialization
    # -------------------------------------------------------------------------

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "draw"
        data["channels"] = [ch.serialize() for ch in self.channels]
        # Always save all effect fields so disabled settings survive round-trip
        data["outline_enabled"] = self.outline_enabled
        data["outline_paint_mode"] = self.outline_paint_mode
        data["outline_color"] = self.outline_color
        if self.outline_texture_id:
            data["outline_texture_id"] = self.outline_texture_id
            data["outline_texture_zoom"] = round(self.outline_texture_zoom, 3)
            data["outline_texture_rotation"] = round(self.outline_texture_rotation, 2)
        data["outline_width"] = round(self.outline_width, 2)
        data["outline_opacity"] = round(self.outline_opacity, 3)
        data["outline_above_effects"] = self.outline_above_effects
        data["shadow_enabled"] = self.shadow_enabled
        data["shadow_type"] = self.shadow_type
        data["shadow_color"] = self.shadow_color
        data["shadow_opacity"] = round(self.shadow_opacity, 2)
        data["shadow_angle"] = round(self.shadow_angle, 1)
        data["shadow_distance"] = round(self.shadow_distance, 1)
        data["shadow_spread"] = round(self.shadow_spread, 1)
        data["shadow_size"] = round(self.shadow_size, 1)
        data["bevel_enabled"] = self.bevel_enabled
        data["bevel_type"] = self.bevel_type
        data["bevel_angle"] = round(self.bevel_angle, 1)
        data["bevel_size"] = round(self.bevel_size, 2)
        data["bevel_depth"] = round(self.bevel_depth, 3)
        data["bevel_highlight_color"] = self.bevel_highlight_color
        data["bevel_highlight_opacity"] = round(self.bevel_highlight_opacity, 2)
        data["bevel_shadow_color"] = self.bevel_shadow_color
        data["bevel_shadow_opacity"] = round(self.bevel_shadow_opacity, 2)
        data["structure_enabled"] = self.structure_enabled
        if self.structure_pattern_id is not None:
            data["structure_pattern_id"] = self.structure_pattern_id
        data["structure_scale"] = round(self.structure_scale, 3)
        data["structure_depth"] = round(self.structure_depth, 1)
        data["structure_invert"] = self.structure_invert
        return data

    @classmethod
    def deserialize(cls, data: dict) -> DrawLayer:
        layer = cls(data.get("name", "Draw"))
        layer._base_deserialize(data)
        layer.outline_enabled = data.get("outline_enabled", False)
        layer.outline_paint_mode = data.get("outline_paint_mode", "color")
        layer.outline_color = data.get("outline_color", "#000000")
        layer.outline_texture_id = data.get("outline_texture_id", "")
        layer.outline_texture_zoom = float(data.get("outline_texture_zoom", 1.0))
        layer.outline_texture_rotation = float(data.get("outline_texture_rotation", 0.0))
        layer.outline_width = data.get("outline_width", 2.0)
        layer.outline_opacity = float(data.get("outline_opacity", 1.0))
        layer.outline_above_effects = bool(data.get("outline_above_effects", False))
        layer.shadow_enabled = data.get("shadow_enabled", False)
        layer.shadow_type = data.get("shadow_type", "outer")
        layer.shadow_color = data.get("shadow_color", "#000000")
        layer.shadow_opacity = data.get("shadow_opacity", 0.5)
        layer.shadow_angle = data.get("shadow_angle", 120.0)
        layer.shadow_distance = data.get("shadow_distance", 5.0)
        layer.shadow_spread = data.get("shadow_spread", 0.0)
        layer.shadow_size = data.get("shadow_size", data.get("shadow_blur_radius", 5.0))
        layer.bevel_enabled = data.get("bevel_enabled", False)
        layer.bevel_type = data.get("bevel_type", "inner")
        layer.bevel_angle = data.get("bevel_angle", 120.0)
        layer.bevel_size = data.get("bevel_size", 3.0)
        layer.bevel_depth = data.get("bevel_depth", 0.5)
        layer.bevel_highlight_color = data.get("bevel_highlight_color", "#ffffff")
        layer.bevel_highlight_opacity = data.get("bevel_highlight_opacity", 0.75)
        layer.bevel_shadow_color = data.get("bevel_shadow_color", "#000000")
        layer.bevel_shadow_opacity = data.get("bevel_shadow_opacity", 0.75)
        layer.structure_enabled = data.get("structure_enabled", False)
        layer.structure_pattern_id = data.get("structure_pattern_id") or data.get("structure_texture_id") or None
        layer.structure_scale = data.get("structure_scale", 1.0)
        layer.structure_depth = data.get("structure_depth", 50.0)
        layer.structure_invert = data.get("structure_invert", False)
        for ch_data in data.get("channels", []):
            layer.channels.append(DrawChannel.deserialize(ch_data))
        # Note: old format with "strokes" key is silently ignored (incompatible).
        # Pre-build the managed cache so loaded projects pan/zoom instantly.
        layer.build_full_cache()
        return layer
