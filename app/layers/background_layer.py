"""Background image layer for reference/tracing."""

from __future__ import annotations

import math
import os
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QImage, QPolygonF, QTransform

from app.hex.hex_math import Layout
from app.layers.base_layer import Layer

# Hoisted module-level import — previously done inside
# _detect_gl_blend_unsupported on every frame of every layer with an
# advanced blend mode.  Guarded so the module stays importable on
# platforms without QtOpenGLWidgets.
try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget as _QOpenGLWidget
    _HAS_QT_OPENGL = True
except Exception:  # pragma: no cover
    _QOpenGLWidget = None  # type: ignore
    _HAS_QT_OPENGL = False


# Registered by LayerPanel.__init__ so BackgroundImageLayer can ask the
# panel to refresh when `gl_blend_unsupported` flips at paint time.
# Kept module-global so the layer code stays decoupled from the panel
# instance (no circular import, no QObject bookkeeping on every layer).
_layer_panel_refresh_hook = None


def register_layer_panel_refresh_hook(fn) -> None:
    """Called by LayerPanel to let layers request a name refresh."""
    global _layer_panel_refresh_hook
    _layer_panel_refresh_hook = fn


def _request_layer_panel_refresh() -> None:
    fn = _layer_panel_refresh_hook
    if fn is not None:
        try:
            fn()
        except Exception:
            pass


def _sanitize_filename_stem(name: str) -> str:
    """Return a filesystem-safe slug based on *name*.

    Keeps letters, digits, space, hyphen, underscore, parentheses; everything
    else collapses to underscore.  Empty / all-stripped → "image".  Used to
    build human-readable auto-saved image filenames such as
    ``"Grunge (baked blend)_4e64aea9.png"`` instead of the previous cryptic
    ``"4e64aea9_bg_edit.png"``.
    """
    # Replace anything that is not safe with underscore.
    slug = re.sub(r"[^A-Za-z0-9 _\-\(\)\.]", "_", name or "").strip()
    # Collapse runs of whitespace / underscores so the name stays tidy.
    slug = re.sub(r"[ _]{2,}", "_", slug)
    slug = slug.strip(" _.")
    return slug or "image"


# ---------------------------------------------------------------------------
# Blend modes ("Affect Layer Below")
# ---------------------------------------------------------------------------
# User-facing label  →  internal id  →  Qt CompositionMode constant.
# IDs are what gets serialised; labels are shown in the combo.  The order
# of this list is the order the combo items appear in the UI.
BLEND_MODES: list[tuple[str, str]] = [
    ("Normal",      "normal"),
    ("Multiply",    "multiply"),
    ("Screen",      "screen"),
    ("Overlay",     "overlay"),
    ("Darken",      "darken"),
    ("Lighten",     "lighten"),
    ("Color Dodge", "color_dodge"),
    ("Color Burn",  "color_burn"),
    ("Hard Light",  "hard_light"),
    ("Soft Light",  "soft_light"),
    ("Difference",  "difference"),
    ("Exclusion",   "exclusion"),
    ("Plus (Add)",  "plus"),
]

_BLEND_MODE_QT = {
    "normal":      QPainter.CompositionMode.CompositionMode_SourceOver,
    "multiply":    QPainter.CompositionMode.CompositionMode_Multiply,
    "screen":      QPainter.CompositionMode.CompositionMode_Screen,
    "overlay":     QPainter.CompositionMode.CompositionMode_Overlay,
    "darken":      QPainter.CompositionMode.CompositionMode_Darken,
    "lighten":     QPainter.CompositionMode.CompositionMode_Lighten,
    "color_dodge": QPainter.CompositionMode.CompositionMode_ColorDodge,
    "color_burn":  QPainter.CompositionMode.CompositionMode_ColorBurn,
    "hard_light":  QPainter.CompositionMode.CompositionMode_HardLight,
    "soft_light":  QPainter.CompositionMode.CompositionMode_SoftLight,
    "difference":  QPainter.CompositionMode.CompositionMode_Difference,
    "exclusion":   QPainter.CompositionMode.CompositionMode_Exclusion,
    "plus":        QPainter.CompositionMode.CompositionMode_Plus,
}


class BackgroundImageLayer(Layer):
    def __init__(self, name: str = "Background"):
        super().__init__(name)
        self.image_path: str | None = None
        self.edited_image_path: str | None = None  # relative path to saved edit PNG
        self.offset_x: float = 0.0
        self.offset_y: float = 0.0
        self.scale: float = 1.0
        self._qimage: QImage | None = None       # source of truth for pixels
        self._pixmap: QPixmap | None = None      # render cache, rebuilt from _qimage
        # Edit-version counter used by _clip_cache_key instead of
        # QImage.cacheKey().  Only bumped on BIG edits (load, set_qimage,
        # import).  Per-stamp erase / paint do NOT bump this → the pre-
        # built _clipped_pixmap survives the whole stroke, no full-image
        # rebuild per mouse-move.  Massive win for large reference images.
        self._qimage_edit_version: int = 0
        self._has_edits: bool = False            # True once any edit operation has been applied
        # Set by project_io before serialize() so we can save the edit PNG there
        self.project_dir: str | None = None

        # Hex-grid anchor (set by "Define Hexgrid" in the Background tool).
        # `hex_anchor_px` is the image-pixel that was identified as a hex
        # center; combined with `scale` and `offset` it maps to a world-space
        # hex center.  Used by "Snap image hex to map" to preserve alignment
        # during dragging.
        self.hex_anchor_px: tuple[float, float] | None = None
        # Detected hex orientation of the image content ("flat" or "pointy").
        # Used to warn the user when the image orientation differs from the
        # map's grid orientation.
        self.hex_anchor_orientation: str | None = None

        # ---- Corner-morph (per-corner warp via projective transform) ----
        # When enabled, the image is mapped from its native pixel rectangle
        # (0,0)–(w,h) onto an arbitrary 4-sided quadrilateral in world space
        # via QTransform.quadToQuad.  Each of the 4 corners can be dragged
        # independently to skew / change the aspect ratio of the image.
        # When disabled, the regular offset + uniform scale path is used.
        self.morph_enabled: bool = False
        # Corners in world space, order: Top-Left, Top-Right, Bottom-Right,
        # Bottom-Left.  None means "derive from offset+scale at next access".
        self.morph_corners: list[tuple[float, float]] | None = None

        # ---- Cut-at-edges accelerator (pre-masked pixmap cache) ----
        # When clip_to_grid is on, pre-compose the image with the hex-grid
        # clip path once and reuse the resulting pixmap on every repaint —
        # otherwise Qt's software rasterizer re-evaluates the point-in-
        # polygon test for the huge WindingFill grid_clip at every output
        # pixel on every repaint, which gets very expensive.  Rebuilt only
        # when the image, transform, morph corners OR grid clip change.
        self._clipped_pixmap: QPixmap | None = None
        self._clipped_pixmap_key: tuple | None = None

        # ---- Blend mode ("Affect Layer Below") ----
        # Photoshop-style blend applied at paint time against whatever is
        # already drawn under the Image Layer.  "normal" leaves the layer
        # behaving like a regular overlay.  The underlying pixel data of
        # both this image and the layers below is NEVER modified — this
        # is purely a render-time compositing step.
        self.blend_mode: str = "normal"
        # 0.0 = blend has no effect (image invisible), 1.0 = full blend.
        # Applied as an opacity multiplier INSIDE the blend path only;
        # independent of the layer-level opacity slider.  Only relevant
        # when ``blend_mode != "normal"``.
        self.blend_strength: float = 1.0

        # Set to True by paint() the first time it detects that this
        # layer's advanced blend_mode cannot execute on the current
        # GL paint engine.  Cleared by set_blend_mode() / normal path.
        # The Layer panel reads this and suffixes the layer name with
        # a warning so the user knows why the layer is invisible.
        self.gl_blend_unsupported: bool = False

        # ---- "Blend If"-style luminance mask ----
        # Per-pixel alpha is scaled by a Rec.709 luma-based window so the
        # user can restrict the blend to shadows / mid-tones / highlights
        # only.  Defaults let every pixel through (equivalent to today's
        # behaviour).  Values are 0..100 for all three sliders.
        #
        #   * blend_luma_min:     pixels with luma < this cutoff become
        #                          transparent (dark exclusion).
        #   * blend_luma_max:     pixels with luma > this cutoff become
        #                          transparent (highlight exclusion).
        #   * blend_luma_feather: soft falloff width around both cutoffs
        #                          (0 = hard edge).
        #
        # Only applied when ``blend_mode != "normal"``; "normal" ignores
        # the mask entirely so disabling the blend toggle also disables
        # the per-pixel masking.
        self.blend_luma_min: float = 0.0
        self.blend_luma_max: float = 100.0
        self.blend_luma_feather: float = 0.0
        # Cached luma-masked pixmap (rebuilt lazily when the mask inputs
        # change).  Keyed by (image_cache_key, min, max, feather).
        self._luma_masked_pixmap: QPixmap | None = None
        self._luma_masked_pixmap_key: tuple | None = None

        # ---- World-space erase mask ----
        # QImage in Format_Alpha8 whose pixel at (x, y) is 255 where the
        # image is visible and 0 where the user has erased.  Pixel
        # coordinates equal MAP WORLD coordinates (1 mask px = 1 world
        # unit), so the mask persists across image drag, re-scale and
        # — crucially — Tile mode where the same image pixel appears on
        # every tile instance.  The classic in-pixel erase path remains
        # available for backward compatibility: when ``world_erase_mask``
        # is None and the user starts erasing on a non-tile layer, the
        # tool still falls back to modifying ``_qimage`` in place.  As
        # soon as tile mode is enabled OR the user flips the "world
        # erase" preference on, erase strokes write into the mask
        # instead.
        self.world_erase_mask: QImage | None = None
        # World-space top-left corner of mask pixel (0, 0).  Always set
        # when ``world_erase_mask`` is populated.
        self.world_erase_mask_origin: tuple[float, float] = (0.0, 0.0)

        # Per-layer "Lock position and zoom" state.  Mirrors the
        # Background tool's lock checkbox so the setting survives across
        # project save/load (the tool's own `locked` flag is global
        # tool-state, so without this layer field the UI would reopen
        # unlocked for every image layer after reload).
        self.locked: bool = False

        # ---- Tile mode ----
        # When True, the image is repeated across the whole map area in
        # both X and Y so one small pattern image can cover unlimited
        # terrain.  The tile unit is the current scaled image size
        # (image_width * scale, image_height * scale); morph warp is
        # ignored while tiling — tiles are always rectangular.  REQUIRES
        # clip_to_grid=True (enforced in the Options UI) so the repeat
        # is cut to the map's hex-polygon footprint; without the clip
        # the tiled image would spill infinitely across the canvas.
        self.tile_enabled: bool = False

    # ------------------------------------------------------------------
    # Image access
    # ------------------------------------------------------------------

    def get_qimage(self) -> QImage | None:
        return self._qimage

    def set_qimage(self, img: QImage) -> None:
        """Replace the working image, invalidate pixmap cache, mark layer dirty."""
        self._qimage = img if (img is not None and not img.isNull()) else None  # L01: explicit None check
        self._pixmap = None
        self._qimage_edit_version += 1  # big edit → force _clipped_pixmap rebuild
        self._has_edits = True
        self.mark_dirty()

    def patch_erased_region_world(
        self,
        world_cx: float,
        world_cy: float,
        world_radius: float,
        hardness: float = 1.0,
    ) -> None:
        """Carve a transparent circle at world (cx, cy) into ALL render
        caches in one pass — no cache invalidation.

        Big win for erase strokes on huge background images:
        * before → every stamp did ``self._pixmap = None`` → next paint
          rebuilt the ENTIRE QPixmap from the full QImage (100–400 ms for
          a 10 000×10 000 image).  Dragging the eraser was a slideshow.
        * after → the circle is drawn into _qimage AND _pixmap AND, if
          present, the pre-clipped _clipped_pixmap, all incrementally.
          Each stamp is O(radius²) instead of O(image_area).

        Call from the Background-Tool's _erase_at instead of mutating
        _qimage + nulling _pixmap by hand.  Does NOT bump
        _qimage_edit_version so the _clipped_pixmap cache stays warm.
        """
        if self._qimage is None or self._qimage.isNull():
            return
        img_x, img_y = self.world_to_pixel(world_cx, world_cy)
        # World-radius → image-pixel radius (uniform scale only; morph
        # intentionally ignored — erasing on a warped image is a corner case).
        r_img = world_radius / self.scale if self.scale > 0 else world_radius
        if r_img < 0.5:
            return

        def _carve(p: QPainter, cx: float, cy: float, r: float) -> None:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 0))
            p.drawEllipse(QPointF(cx, cy), r, r)

        # 1) _qimage (source of truth)
        p1 = QPainter(self._qimage)
        _carve(p1, img_x, img_y, r_img)
        p1.end()

        # 2) _pixmap (render cache) — same image coords.
        if self._pixmap is not None and not self._pixmap.isNull():
            p2 = QPainter(self._pixmap)
            _carve(p2, img_x, img_y, r_img)
            p2.end()

        # 3) _clipped_pixmap (grid-clip fast-path).  World-space pixmap
        #    offset by _clipped_pixmap_rect.topLeft() → map world coord
        #    into that local coord system.
        if (self._clipped_pixmap is not None
                and not self._clipped_pixmap.isNull()
                and getattr(self, "_clipped_pixmap_rect", None) is not None):
            rect = self._clipped_pixmap_rect
            local_cx = world_cx - rect.x()
            local_cy = world_cy - rect.y()
            # world_radius stays world-sized because _clipped_pixmap is in
            # world-pixel space (1 world unit = 1 pixel).
            p3 = QPainter(self._clipped_pixmap)
            _carve(p3, local_cx, local_cy, world_radius)
            p3.end()

    @property
    def has_edits(self) -> bool:
        """True once any paint/edit operation has been applied to this layer. L22"""
        return self._has_edits

    def has_image(self) -> bool:
        return self._qimage is not None and not self._qimage.isNull()

    def image_width(self) -> int:
        return self._qimage.width() if self.has_image() else 0

    def image_height(self) -> int:
        return self._qimage.height() if self.has_image() else 0

    # ------------------------------------------------------------------
    # Auto-unload hooks (base-class machinery fires these 5 s after hide)
    # ------------------------------------------------------------------

    def unload_render_caches(self) -> None:
        """Drop every heavy pixel buffer this layer holds.

        Image layers are by far the biggest RAM consumers (a 10 000×10 000
        reference image = ~400 MB in QImage + another ~400 MB in QPixmap).
        Hiding one for >5 s drops ALL of that:
          * render caches (_pixmap / _clipped_pixmap / _luma_masked_pixmap)
          * source QImage (reloadable from disk on next visibility toggle)

        Unsaved edits are PRESERVED: when ``_has_edits`` is True and no
        on-disk edit path exists yet we skip the ``_qimage`` drop — the
        render caches still go, but the dirty pixels stay in memory until
        the next ``save_project()`` persists them.
        """
        self._pixmap = None
        self._clipped_pixmap = None
        self._clipped_pixmap_key = None
        self._luma_masked_pixmap = None
        self._luma_masked_pixmap_key = None
        # Tile-mask offscreen buffer (lazy) — drop so it rebuilds on first
        # paint after visibility returns.
        if hasattr(self, "_tile_mask_buf"):
            self._tile_mask_buf = None
        # Default-morph-corners cache (perf-audit Phase 6).
        if hasattr(self, "_default_morph_cache"):
            self._default_morph_cache = None

        # Can we safely drop the QImage?  Yes if there's a reloadable
        # source on disk and no unsaved in-memory edits that aren't
        # already written out.
        has_disk_copy = bool(self.image_path or self.edited_image_path)
        if has_disk_copy:
            # _has_edits means in-memory edits exist.  They may or may
            # not match edited_image_path on disk.  Keep QImage to be
            # safe — only drop it when either no edits ever happened,
            # or when a fresh save has written them out (which bumps
            # edit_version but we don't track that against the disk).
            if not self._has_edits:
                self._qimage = None

        super().unload_render_caches()

    def reload_source_if_unloaded(self) -> None:
        """Re-open the QImage from disk if we previously unloaded it.

        Triggered by ``Layer.visible`` setter when the layer becomes
        visible again.  Load priority: ``edited_image_path`` (if any)
        then plain ``image_path``.  Silent no-op when nothing needs
        reloading.  Load errors are caught so a missing file just
        leaves the layer blank (the paint path already handles this).
        """
        if self._qimage is not None and not self._qimage.isNull():
            return
        import os as _os
        candidates: list[str] = []
        if self.edited_image_path and self.project_dir:
            candidates.append(_os.path.join(self.project_dir, self.edited_image_path))
        if self.image_path:
            candidates.append(self.image_path)
        for path in candidates:
            if not _os.path.isfile(path):
                continue
            try:
                img = QImage(path)
                if img.isNull():
                    continue
                self._qimage = img.convertToFormat(QImage.Format.Format_ARGB32)
                # Do NOT bump _qimage_edit_version here — the pixels are
                # identical to what the _clipped_pixmap cache was built
                # from previously (edit_version was already in sync).
                return
            except Exception:
                continue

    # ------------------------------------------------------------------
    # Coordinate mapping
    # ------------------------------------------------------------------

    def world_to_pixel(self, wx: float, wy: float) -> tuple[int, int]:
        """Convert world coordinates to image pixel coordinates."""
        if self.scale == 0:
            return (0, 0)
        ix = int((wx - self.offset_x) / self.scale)
        iy = int((wy - self.offset_y) / self.scale)
        return (ix, iy)

    def pixel_to_world(self, px: int, py: int) -> tuple[float, float]:
        """Convert image pixel coordinates to world coordinates."""
        wx = px * self.scale + self.offset_x
        wy = py * self.scale + self.offset_y
        return (wx, wy)

    def pixel_in_bounds(self, px: int, py: int) -> bool:
        if not self.has_image():
            return False
        return 0 <= px < self._qimage.width() and 0 <= py < self._qimage.height()

    # ------------------------------------------------------------------
    # Load
    # ------------------------------------------------------------------

    def load_image(self, path: str) -> bool:
        img = QImage(path)
        if img.isNull():
            return False
        self._qimage = img.convertToFormat(QImage.Format.Format_ARGB32)
        self._pixmap = None
        self.image_path = path
        self._has_edits = False
        self.mark_dirty()
        return True

    # ------------------------------------------------------------------
    # Pixmap cache
    # ------------------------------------------------------------------

    def _get_pixmap(self) -> QPixmap | None:
        if self._qimage is None or self._qimage.isNull():
            return None
        if self._pixmap is None:
            self._pixmap = QPixmap.fromImage(self._qimage)
        return self._pixmap

    def _get_render_pixmap(self) -> QPixmap | None:
        """Return the pixmap to blit at paint time.

        Applies — in order — the per-layer HSL/contrast adjustment
        (color_hue / color_saturation / color_brightness /
        color_contrast, written by the Adjust Image dialog) and the
        Blend-If luma mask (only when blend_mode != "normal" AND any
        of the three luma controls deviates from its default).  When
        neither applies, returns the plain base pixmap unchanged.
        The adjusted variant is cached and rebuilt only when any of
        its inputs changes.
        """
        pm = self._get_pixmap()
        if pm is None:
            return None
        need_hsl = self.has_color_adjustment()
        need_mask = (
            self.blend_mode and self.blend_mode != "normal"
            and (
                float(self.blend_luma_min) > 0.0
                or float(self.blend_luma_max) < 100.0
            )
        )
        if not need_hsl and not need_mask:
            return pm
        img = self._qimage
        # IMPORTANT: use _qimage_edit_version (bumped only by set_qimage),
        # NOT img.cacheKey() — the latter flips on every per-pixel write
        # into the QImage (e.g. each erase stamp in the Erase tool).  With
        # img.cacheKey() the luma/HSL pipeline rebuilt the FULL numpy pass
        # (float32 arrays for a 10 000×10 000 image ≈ 400 MB working set)
        # on every erase mouse-move.  The edit_version version stays
        # stable across erase strokes because they call
        # patch_erased_region_world() which deliberately doesn't bump it.
        key = (
            int(self._qimage_edit_version),
            round(float(self.color_hue), 3),
            round(float(self.color_saturation), 3),
            round(float(self.color_brightness), 3),
            round(float(self.color_contrast), 3),
            round(float(self.blend_luma_min), 3),
            round(float(self.blend_luma_max), 3),
            round(float(self.blend_luma_feather), 3),
            bool(need_mask),
        )
        if (self._luma_masked_pixmap is not None
                and self._luma_masked_pixmap_key == key):
            return self._luma_masked_pixmap
        # Step 1: HSL/contrast.  Returns a NEW QImage; the base
        # self._qimage is left untouched.
        work = img
        if need_hsl:
            work = self.apply_color_adjustment(img)
        # Step 2: Luma-based alpha mask for the Blend-If feature.
        if not need_mask:
            self._luma_masked_pixmap = QPixmap.fromImage(work)
            self._luma_masked_pixmap_key = key
            return self._luma_masked_pixmap
        try:
            import numpy as _np
        except Exception:
            self._luma_masked_pixmap = QPixmap.fromImage(work)
            self._luma_masked_pixmap_key = key
            return self._luma_masked_pixmap
        try:
            src = work.convertToFormat(QImage.Format.Format_ARGB32)
            w, h = src.width(), src.height()
            if w <= 0 or h <= 0:
                self._luma_masked_pixmap = QPixmap.fromImage(work)
                self._luma_masked_pixmap_key = key
                return self._luma_masked_pixmap
            bpl = src.bytesPerLine()
            ptr = src.constBits()
            raw = _np.frombuffer(
                ptr, dtype=_np.uint8, count=bpl * h,
            ).reshape((h, bpl))
            rgba = raw[:, : w * 4].reshape((h, w, 4)).copy()
            # ARGB32 memory order (little-endian): B, G, R, A.
            b = rgba[:, :, 0].astype(_np.float32)
            g = rgba[:, :, 1].astype(_np.float32)
            r = rgba[:, :, 2].astype(_np.float32)
            a = rgba[:, :, 3].astype(_np.float32)
            # Rec.709 luma 0..255.
            luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
            lo = float(self.blend_luma_min) / 100.0 * 255.0
            hi = float(self.blend_luma_max) / 100.0 * 255.0
            feather = max(0.0, float(self.blend_luma_feather)) / 100.0 * 255.0
            if feather <= 0.0:
                mask = ((luma >= lo) & (luma <= hi)).astype(_np.float32)
            else:
                # Smooth linear falloff of width `feather` at both ends.
                dark_mask = _np.clip((luma - (lo - feather)) / feather, 0.0, 1.0)
                light_mask = _np.clip(((hi + feather) - luma) / feather, 0.0, 1.0)
                mask = dark_mask * light_mask
            new_a = (a * mask).clip(0.0, 255.0).astype(_np.uint8)
            rgba[:, :, 3] = new_a
            out_bytes = rgba.tobytes()
            out_img = QImage(
                out_bytes, w, h, w * 4, QImage.Format.Format_ARGB32,
            ).copy()
            self._luma_masked_pixmap = QPixmap.fromImage(out_img)
            self._luma_masked_pixmap_key = key
            return self._luma_masked_pixmap
        except Exception:
            self._luma_masked_pixmap = QPixmap.fromImage(work)
            self._luma_masked_pixmap_key = key
            return self._luma_masked_pixmap

    # ------------------------------------------------------------------
    # Tile helper
    # ------------------------------------------------------------------

    def _draw_tiles(
        self, painter: QPainter, viewport_rect: QRectF, pm: QPixmap,
    ) -> None:
        """Draw repeating tile rects covering ``viewport_rect`` in world
        coords.  Anchors each tile at (offset_x + i*scaled_w,
        offset_y + j*scaled_h) so panning the map does not shift the
        pattern (only the index range changes)."""
        scaled_w = max(1.0, float(self.image_width()) * float(self.scale))
        scaled_h = max(1.0, float(self.image_height()) * float(self.scale))
        ox = float(self.offset_x)
        oy = float(self.offset_y)
        vp_left = viewport_rect.left()
        vp_right = viewport_rect.right()
        vp_top = viewport_rect.top()
        vp_bottom = viewport_rect.bottom()
        i_start = int(math.floor((vp_left - ox) / scaled_w)) - 1
        i_end = int(math.ceil((vp_right - ox) / scaled_w)) + 1
        j_start = int(math.floor((vp_top - oy) / scaled_h)) - 1
        j_end = int(math.ceil((vp_bottom - oy) / scaled_h)) + 1
        total_tiles = max(0, i_end - i_start) * max(0, j_end - j_start)
        if total_tiles > 2000:
            return
        src_rect = QRectF(0.0, 0.0, pm.width(), pm.height())
        for j in range(j_start, j_end):
            world_y = oy + j * scaled_h
            for i in range(i_start, i_end):
                world_x = ox + i * scaled_w
                painter.drawPixmap(
                    QRectF(world_x, world_y, scaled_w, scaled_h),
                    pm, src_rect,
                )

    # ------------------------------------------------------------------
    # World-space erase mask
    # ------------------------------------------------------------------

    def ensure_world_erase_mask(self, map_bounds: QRectF) -> None:
        """Create the world-space erase mask if it doesn't exist yet.
        The mask is sized to the map's pixel bounds at 1:1 scale
        (1 mask px == 1 world unit) and filled with white = fully
        visible.  No-op when the mask already exists."""
        if self.world_erase_mask is not None:
            return
        w = max(1, int(math.ceil(map_bounds.width())))
        h = max(1, int(math.ceil(map_bounds.height())))
        img = QImage(w, h, QImage.Format.Format_Alpha8)
        img.fill(255)  # every pixel initially "kept"
        self.world_erase_mask = img
        self.world_erase_mask_origin = (map_bounds.x(), map_bounds.y())

    def erase_at_world(
        self, wx: float, wy: float, radius: float, hardness: float = 1.0,
    ) -> None:
        """Punch a (soft or hard) circular hole into the world erase
        mask at world coord (wx, wy).  ``radius`` is in world units.
        ``hardness`` is 0..1: 1 = sharp edge, 0 = full radial
        soft-falloff.  Must be preceded by a successful
        ``ensure_world_erase_mask`` call."""
        if self.world_erase_mask is None:
            return
        ox, oy = self.world_erase_mask_origin
        mx = wx - ox
        my = wy - oy
        r_px = max(0.5, float(radius))
        hardness = max(0.0, min(1.0, float(hardness)))
        p = QPainter(self.world_erase_mask)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            # DestinationOut: dest_alpha *= (1 - src_alpha).  We paint
            # white with the desired alpha profile to carve out the mask.
            p.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationOut,
            )
            p.setPen(Qt.PenStyle.NoPen)
            if hardness >= 0.999:
                p.setBrush(QColor(255, 255, 255, 255))
            else:
                from PySide6.QtGui import QRadialGradient
                grad = QRadialGradient(QPointF(mx, my), r_px)
                grad.setColorAt(0.0, QColor(255, 255, 255, 255))
                grad.setColorAt(max(0.0, hardness), QColor(255, 255, 255, 255))
                grad.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.setBrush(grad)
            p.drawEllipse(QPointF(mx, my), r_px, r_px)
        finally:
            p.end()
        # World mask also invalidates the clipped-pixmap cache.
        self.mark_dirty()

    def _apply_world_erase_mask(self, painter: QPainter) -> None:
        """Apply the world erase mask on ``painter``'s current destination
        via DestinationIn — i.e. keep pixels only where the mask is
        opaque.  Caller is expected to have already drawn the image /
        tiles under the SAME painter transform the mask expects (world
        coords).  No-op when no mask exists."""
        if self.world_erase_mask is None:
            return
        ox, oy = self.world_erase_mask_origin
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationIn,
        )
        painter.drawImage(
            QRectF(
                float(ox), float(oy),
                float(self.world_erase_mask.width()),
                float(self.world_erase_mask.height()),
            ),
            self.world_erase_mask,
        )

    # ------------------------------------------------------------------
    # Paint
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Corner-morph helpers
    # ------------------------------------------------------------------

    def _default_morph_corners(self) -> list[tuple[float, float]] | None:
        """Return the 4 corners (TL, TR, BR, BL) of the image as currently
        laid out by offset + uniform scale, in world coordinates.  Used as
        the starting positions when the user first enables morph mode.

        Cached — the clip_cache_key calls ``has_custom_morph`` every paint
        which previously re-allocated this 4-tuple list per frame.  Key
        only invalidates when offset / scale / image-dims change.
        """
        if not self.has_image():
            return None
        w_img = self.image_width()
        h_img = self.image_height()
        cache_key = (
            round(self.offset_x, 4),
            round(self.offset_y, 4),
            round(self.scale, 6),
            w_img, h_img,
        )
        cached = getattr(self, "_default_morph_cache", None)
        cached_key = getattr(self, "_default_morph_cache_key", None)
        if cached is not None and cached_key == cache_key:
            return cached
        w = w_img * self.scale
        h = h_img * self.scale
        x = self.offset_x
        y = self.offset_y
        result = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        self._default_morph_cache = result
        self._default_morph_cache_key = cache_key
        return result

    def get_morph_corners(self) -> list[tuple[float, float]] | None:
        """Return the active morph corners, lazily initialising to the
        default rectangle derived from offset+scale on first access."""
        if self.morph_corners is None:
            self.morph_corners = self._default_morph_corners()
        return self.morph_corners

    def reset_morph_corners(self) -> None:
        """Snap the 4 morph corners back to the rectangular layout dictated
        by the current offset + uniform scale."""
        self.morph_corners = self._default_morph_corners()
        self.mark_dirty()

    def has_custom_morph(self) -> bool:
        """Return True when ``morph_corners`` are set to a non-default
        (user-warped) quadrilateral.  Used to decide whether the
        projective warp should be applied at paint time INDEPENDENT of
        the ``morph_enabled`` edit-mode flag — so turning the Morph
        Corners button off keeps the warped view instead of snapping
        back to the straight rectangle."""
        if self.morph_corners is None:
            return False
        default = self._default_morph_corners()
        if default is None:
            return True
        if len(self.morph_corners) != len(default):
            return True
        for (ax, ay), (bx, by) in zip(self.morph_corners, default):
            if abs(ax - bx) > 1e-4 or abs(ay - by) > 1e-4:
                return True
        return False

    def _clip_cache_key(self, grid_clip_key: tuple) -> tuple:
        """Cache key covering everything that can invalidate the pre-masked
        pixmap: image identity, offset+scale, morph corners, grid clip.

        NOTE: uses ``_qimage_edit_version`` instead of QImage.cacheKey() so
        per-stamp erase / paint strokes do NOT force a full clipped-pixmap
        rebuild on every mouse-move.  Per-stamp operations patch the
        clipped pixmap directly via ``patch_erased_region_world`` and
        leave the version alone.  Only a full replacement (set_qimage)
        bumps the version.
        """
        morph_key = (
            tuple(self.morph_corners) if self.has_custom_morph() else None
        )
        return (
            self._qimage_edit_version,
            round(self.offset_x, 3), round(self.offset_y, 3),
            round(self.scale, 6),
            morph_key,
            grid_clip_key,
            bool(self.tile_enabled),
            float(self.color_hue),
            round(float(self.color_saturation), 3),
            round(float(self.color_brightness), 3),
            round(float(self.color_contrast), 3),
            round(float(self.blend_luma_min), 3),
            round(float(self.blend_luma_max), 3),
            round(float(self.blend_luma_feather), 3),
        )

    def _build_clipped_pixmap(
        self, grid_clip_world: "QPainterPath", grid_clip_key: tuple,
    ) -> QPixmap | None:
        """Pre-compose the image masked by ``grid_clip_world``.

        The resulting pixmap is in WORLD-pixel space, sized to the
        intersection of the image's world bounding rect with the grid
        clip's bounding rect.  Returns ``(pixmap, world_top_left)``
        via self._clipped_pixmap / self._clipped_pixmap_rect.
        """
        pm = self._get_render_pixmap()
        if pm is None:
            return None

        # World-space rect of the image (handles both uniform-scale and morph)
        w_img = self.image_width()
        h_img = self.image_height()
        use_morph = self.has_custom_morph() or (
            self.morph_enabled and self.morph_corners is not None
        )
        if use_morph:
            corners = self.get_morph_corners() or []
            xs = [c[0] for c in corners]
            ys = [c[1] for c in corners]
            img_rect = QRectF(
                min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys),
            )
        else:
            img_rect = QRectF(
                self.offset_x, self.offset_y,
                w_img * self.scale, h_img * self.scale,
            )
        clip_rect = grid_clip_world.boundingRect()
        target = img_rect.intersected(clip_rect)
        if target.isEmpty():
            return None

        import math
        tl_x = math.floor(target.left())
        tl_y = math.floor(target.top())
        tw = int(math.ceil(target.right() - tl_x))
        th = int(math.ceil(target.bottom() - tl_y))
        if tw <= 0 or th <= 0 or tw * th > 25_000_000:
            return None

        from PySide6.QtCore import Qt as _Qt
        out = QPixmap(tw, th)
        out.fill(_Qt.GlobalColor.transparent)
        p = QPainter(out)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            # Shift the world origin so (tl_x, tl_y) maps to (0, 0) in out
            p.translate(-tl_x, -tl_y)
            # Clip to the grid path (world coords)
            p.setClipPath(grid_clip_world)
            # Paint the image using the same transform the live paint uses
            if use_morph:
                src = QPolygonF([
                    QPointF(0, 0), QPointF(w_img, 0),
                    QPointF(w_img, h_img), QPointF(0, h_img),
                ])
                dst = QPolygonF([QPointF(px, py) for (px, py) in self.get_morph_corners()])
                tf = QTransform()
                if QTransform.quadToQuad(src, dst, tf):
                    p.setTransform(tf, True)
                    p.drawPixmap(QPointF(0, 0), pm)
                else:
                    # Degenerate quad: fall back to uniform scale
                    p.translate(self.offset_x, self.offset_y)
                    p.scale(self.scale, self.scale)
                    p.drawPixmap(QPointF(0, 0), pm)
            else:
                p.translate(self.offset_x, self.offset_y)
                p.scale(self.scale, self.scale)
                p.drawPixmap(QPointF(0, 0), pm)
        finally:
            p.end()

        self._clipped_pixmap = out
        self._clipped_pixmap_rect = QRectF(tl_x, tl_y, tw, th)
        self._clipped_pixmap_key = self._clip_cache_key(grid_clip_key)
        return out

    def paint_with_grid_clip(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
        grid_clip_world: "QPainterPath", grid_clip_key: tuple,
    ) -> None:
        """Fast path for ``clip_to_grid=True``: pre-compose image + hex
        mask once, then blit the resulting pixmap without re-evaluating
        the grid clip on every output pixel of every repaint."""
        if self._qimage is None or self._qimage.isNull():
            return
        # Tile mode intentionally skips the pre-composed pixmap cache —
        # the tiled result's bbox is unbounded (grows with the map) so
        # caching it would duplicate the whole map area.  Fall back to
        # the direct-clip path which uses `paint()`'s drawTiledPixmap.
        if self.tile_enabled:
            painter.save()
            painter.setClipPath(grid_clip_world)
            self.paint(painter, viewport_rect, layout)
            painter.restore()
            return
        key = self._clip_cache_key(grid_clip_key)
        if self._clipped_pixmap_key != key or self._clipped_pixmap is None:
            self._build_clipped_pixmap(grid_clip_world, grid_clip_key)
        pm = self._clipped_pixmap
        rect = getattr(self, "_clipped_pixmap_rect", None)
        if pm is None or rect is None:
            # Fallback to the slow path so we don't silently drop the layer.
            painter.save()
            painter.setClipPath(grid_clip_world)
            self.paint(painter, viewport_rect, layout)
            painter.restore()
            return
        # Same advanced-blend + GL detection as in paint() so the fast
        # clip path also surfaces the warning in the Layer panel.
        unsupported = self._update_gl_blend_flag(painter)
        if unsupported:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        mode = self.get_composition_mode()
        if mode is not None:
            painter.setCompositionMode(mode)
            # Blend strength scales the SRC alpha just before composition,
            # which for every blend mode means "how strongly the formula
            # affects the destination".  At 0 the destination is left
            # untouched; at 1 the full blend formula applies.
            strength = max(0.0, min(1.0, float(self.blend_strength)))
            if strength < 1.0:
                painter.setOpacity(painter.opacity() * strength)
        painter.drawPixmap(rect.topLeft(), pm)
        painter.restore()

    # Blend modes whose Qt raster-engine implementation uses the
    # GL_KHR_blend_equation_advanced extension when on an OpenGL paint
    # engine.  Several drivers accept the extension but fail to compile
    # Qt's generated fragment shader → the draw call is silently dropped
    # and the Image Layer disappears.  canvas_widget.paintEvent looks at
    # this attribute to detect such frames and falls back to CPU-raster
    # rendering for the whole frame so the blend is executed correctly.
    _ADVANCED_BLEND_IDS: frozenset = frozenset({
        "soft_light", "overlay", "hard_light",
        "color_dodge", "color_burn", "darken", "lighten",
    })

    def uses_advanced_gl_blend(self) -> bool:
        """True when this layer's blend_mode needs the GL advanced-blend
        extension to run on the GL paint engine (= unreliable on many
        drivers, so canvas_widget falls back to CPU raster for the frame)."""
        return (
            bool(self.visible)
            and (self.blend_mode in BackgroundImageLayer._ADVANCED_BLEND_IDS)
        )

    def get_composition_mode(self) -> QPainter.CompositionMode | None:
        """Return the Qt CompositionMode for this layer's blend_mode, or
        None when the mode is "normal" (no blending — default SourceOver).

        The BackgroundImageLayer is rendered directly on the canvas
        painter (see canvas_widget.py: BackgroundImageLayer bypasses the
        generic ``_paint_layer`` cache system).  That means the composition
        mode set inside this layer's ``paint()`` applies against the live
        composite of every previously-drawn layer — exactly the
        destination Photoshop blend formulas are defined against.  No
        per-layer pixmap cache gets in the way.
        """
        if not self.blend_mode or self.blend_mode == "normal":
            return None
        return _BLEND_MODE_QT.get(self.blend_mode)

    def _update_gl_blend_flag(self, painter: QPainter) -> bool:
        """Update the sticky ``gl_blend_unsupported`` flag AND decide
        whether the CURRENT paint call should skip rendering.

        Two independent concerns:
          1. **Panel warning (sticky)** — ``self.gl_blend_unsupported``
             mirrors "has a GL paint confirmed the driver can't do it?"
             This is what the Layer panel surfaces as a name suffix.
             Only cleared when the blend mode changes to something safe.
             Raster paints (minimap, preview, export) never clear it so
             the warning stays stable across such frames.
          2. **Should THIS paint skip?** — purely a function of the
             CURRENT painter: if it's GL + unsupported, yes; otherwise
             NO — Raster painters (= export, thumbnail, tile cache) can
             always render the blend via CPU, so they must NEVER be
             skipped even when a prior GL paint set the sticky flag.

        Returns True only when the CURRENT painter cannot render.
        """
        prev = self.gl_blend_unsupported
        if not self.uses_advanced_gl_blend():
            # Clear — the blend mode changed to something safe.
            if prev:
                self.gl_blend_unsupported = False
                self._nudge_layer_panel()
            return False
        # Current painter check.  True ⇒ GL + unsupported ⇒ must skip.
        current_unsupported = self._detect_gl_blend_unsupported(painter)
        if current_unsupported and not prev:
            self.gl_blend_unsupported = True
            self._nudge_layer_panel()
        # Return value reflects CURRENT painter situation only — raster
        # paints (export, thumbnails) always render regardless of the
        # sticky warning flag.  This is what makes PDF/PNG export
        # contain the blend even when GPU-rendering is on in the live
        # canvas.
        return current_unsupported

    @staticmethod
    def _nudge_layer_panel() -> None:
        try:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, _request_layer_panel_refresh)
        except Exception:
            pass

    def _detect_gl_blend_unsupported(
        self, painter: QPainter,
    ) -> bool:
        """True when the painter is Qt's OpenGL paint engine AND this
        layer's blend_mode is one of the advanced modes Qt implements via
        GL_KHR_blend_equation_advanced.  Several GPU drivers advertise the
        extension but then fail to compile Qt's generated shader → the
        layer gets dropped from the frame entirely.  We detect this and
        flip a flag that the Layer panel surfaces as a name suffix so the
        user knows why the blend isn't rendering.

        Detection uses two signals:
         - the paint device is a QOpenGLWidget subclass, OR
         - the paint engine's type is anything other than Raster.
        Either condition flags GL mode (robust to Qt enum changes and
        to the canvas being wrapped in a scrollarea / viewport)."""
        if not self.uses_advanced_gl_blend():
            return False
        try:
            dev = painter.device()
            # Direct instance check — most reliable path.  Uses the
            # module-hoisted import to avoid per-frame dict-lookup.
            if (_HAS_QT_OPENGL and _QOpenGLWidget is not None
                    and dev is not None
                    and isinstance(dev, _QOpenGLWidget)):
                return True
            # Fallback: ask the engine type.  Raster = CPU → no GL path.
            engine = painter.paintEngine()
            if engine is None:
                return False
            from PySide6.QtGui import QPaintEngine
            try:
                raster = QPaintEngine.Type.Raster
            except AttributeError:
                raster = QPaintEngine.Raster  # older PySide6 enum access
            return engine.type() != raster
        except Exception:
            return False

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        pm = self._get_render_pixmap()
        if pm is None:
            return

        # Advanced-blend + GL combo: Qt's OpenGL paint engine needs the
        # GL_KHR_blend_equation_advanced extension for Soft Light /
        # Overlay / Hard Light / Color Dodge/Burn / Darken / Lighten.
        # Several drivers report "supported" but then fail to compile
        # Qt's shader → the draw call silently disappears.  Rather than
        # pretend-render the layer (invisible result, user confused),
        # we flag it and SKIP the draw so the Layer-panel can surface
        # the state as a name suffix.  The user can either turn GPU
        # Rendering off in Performance or bake the blend to a normal
        # image via "Bake Blend to New Layer".
        unsupported = self._update_gl_blend_flag(painter)
        if unsupported:
            return  # explicit no-render — user sees the warning in the panel

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        mode = self.get_composition_mode()
        if mode is not None:
            painter.setCompositionMode(mode)
            strength = max(0.0, min(1.0, float(self.blend_strength)))
            if strength < 1.0:
                painter.setOpacity(painter.opacity() * strength)
        # --- Tile mode: repeat the image across the viewport in both
        # axes.  The caller is expected to have Cut-at-Edges on (UI
        # enforces it), so the surrounding clip path trims the infinite
        # repeat to the map polygon.  Morph warp is intentionally
        # ignored here because tiling a non-rectangular warped quad
        # would require seam-stitching that doesn't make sense visually.
        #
        # Anchoring: each tile sits at WORLD coordinate
        #   (offset_x + i * scaled_w, offset_y + j * scaled_h)
        # for integer indices (i, j).  The anchor depends ONLY on the
        # image's offset_x / offset_y and the scaled image size — NOT
        # on the viewport.  That means:
        #   * panning the map changes viewport_rect but not the tile
        #     world positions, so the pattern stays put under the
        #     cursor (which is what the user expects from a tiled
        #     "map background").
        #   * zooming the map scales the painter's world transform
        #     only; the tile world positions don't change, so the
        #     pattern zooms with the map rather than drifting.
        #   * dragging the image updates offset_x / offset_y → the
        #     whole tile pattern shifts with the drag.  Lets the user
        #     fine-tune where the seams sit even while tiling.
        if self.tile_enabled:
            if self.world_erase_mask is None:
                # Fast path — no mask, draw tiles straight to the canvas
                # painter in world coords.
                self._draw_tiles(painter, viewport_rect, pm)
                painter.restore()
                return
            # Masked path — render tiles into an off-screen screen-pixel
            # buffer so DestinationIn can safely apply the world erase
            # mask without touching the layers already composited below.
            xform = painter.worldTransform()
            m11 = float(xform.m11())
            m22 = float(xform.m22())
            if m11 <= 0.0 or m22 <= 0.0:
                self._draw_tiles(painter, viewport_rect, pm)
                painter.restore()
                return
            sw = int(math.ceil(viewport_rect.width() * m11))
            sh = int(math.ceil(viewport_rect.height() * m22))
            if sw <= 0 or sh <= 0 or sw * sh > 25_000_000:
                # Safety cap: 25 Mpx (~100 MB in ARGB32) is enough for a
                # full-screen 4K viewport.  Beyond that we silently skip
                # the mask rather than allocating a huge buffer.
                self._draw_tiles(painter, viewport_rect, pm)
                painter.restore()
                return
            # Reuse the tile-mask offscreen buffer across frames when the
            # dimensions match — allocating a 32 MB QImage every frame
            # at 4K is pure GC pressure.  ``fill(transparent)`` is much
            # cheaper than re-allocation.  Lazy-attribute ensures layers
            # without tile+mask never pay the init cost.
            buf = getattr(self, "_tile_mask_buf", None)
            if buf is None or buf.width() != sw or buf.height() != sh or buf.isNull():
                buf = QImage(sw, sh, QImage.Format.Format_ARGB32_Premultiplied)
                self._tile_mask_buf = buf
            buf.fill(Qt.GlobalColor.transparent)
            bp = QPainter(buf)
            try:
                bp.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, True,
                )
                # World coord (vp_left, vp_top) → buffer pixel (0, 0).
                bp.translate(
                    -viewport_rect.left() * m11,
                    -viewport_rect.top() * m22,
                )
                bp.scale(m11, m22)
                self._draw_tiles(bp, viewport_rect, pm)
                self._apply_world_erase_mask(bp)
            finally:
                bp.end()
            # Blit the finished tile buffer back at screen coords.  The
            # canvas painter still has its blend-mode / strength from
            # earlier; DrawImage goes through those unchanged.
            painter.save()
            painter.resetTransform()
            screen_tl = xform.map(
                QPointF(viewport_rect.left(), viewport_rect.top()),
            )
            painter.drawImage(QPointF(screen_tl), buf)
            painter.restore()
            painter.restore()
            return
        # Apply the projective warp whenever the morph corners differ from
        # the default rectangle OR when the morph edit mode is currently
        # active (so the user sees the handles track the warp even right
        # after initial enable, before dragging).  Turning off the edit
        # mode now PRESERVES a custom warp instead of snapping back.
        use_morph = self.has_custom_morph() or (
            self.morph_enabled and self.morph_corners is not None
        )
        if use_morph:
            # Projective warp: map the image's pixel rectangle onto the
            # user-defined quadrilateral so each corner can move independently.
            w = self.image_width()
            h = self.image_height()
            src = QPolygonF([
                QPointF(0, 0), QPointF(w, 0),
                QPointF(w, h), QPointF(0, h),
            ])
            dst = QPolygonF([
                QPointF(px, py) for (px, py) in self.get_morph_corners()
            ])
            tf = QTransform()
            if QTransform.quadToQuad(src, dst, tf):
                painter.setTransform(tf, True)
                painter.drawPixmap(QPointF(0, 0), pm)
                painter.restore()
                return
            # Fall through to uniform-scale path if the quad is degenerate.
        painter.translate(self.offset_x, self.offset_y)
        painter.scale(self.scale, self.scale)
        painter.drawPixmap(QPointF(0, 0), pm)
        painter.restore()

    # ------------------------------------------------------------------
    # Serialization
    # ------------------------------------------------------------------

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "background"
        data["image_path"] = self.image_path or ""
        data["offset_x"] = self.offset_x
        data["offset_y"] = self.offset_y
        data["scale"] = self.scale
        data["clip_to_grid"] = self.clip_to_grid
        data["locked"] = bool(self.locked)
        if self.tile_enabled:
            data["tile_enabled"] = True
        if self.hex_anchor_px is not None:
            data["hex_anchor_x"] = float(self.hex_anchor_px[0])
            data["hex_anchor_y"] = float(self.hex_anchor_px[1])
        if self.hex_anchor_orientation:
            data["hex_anchor_orientation"] = self.hex_anchor_orientation
        if self.morph_enabled:
            data["morph_enabled"] = True
        if self.morph_corners is not None:
            data["morph_corners"] = [
                [float(x), float(y)] for (x, y) in self.morph_corners
            ]
        if self.blend_mode and self.blend_mode != "normal":
            data["blend_mode"] = self.blend_mode
            if self.blend_strength != 1.0:
                data["blend_strength"] = round(float(self.blend_strength), 4)
            if self.blend_luma_min != 0.0:
                data["blend_luma_min"] = round(float(self.blend_luma_min), 3)
            if self.blend_luma_max != 100.0:
                data["blend_luma_max"] = round(float(self.blend_luma_max), 3)
            if self.blend_luma_feather != 0.0:
                data["blend_luma_feather"] = round(
                    float(self.blend_luma_feather), 3,
                )

        # Save edited image if present — must never silently lose pixel data.
        # Filename is "{sanitized_layer_name}_{id}.png" — the ID keeps it
        # unique across renames, the name makes it recognisable on disk.
        if self._has_edits and self._qimage and not self._qimage.isNull():
            if self.project_dir:
                stem = _sanitize_filename_stem(self.name)
                edit_filename = f"{stem}_{self.id}.png"
                edit_path = os.path.join(self.project_dir, edit_filename)
                # Guarantee the directory exists — serialize() may run
                # before project_io has created project_dir on disk (e.g.
                # first Save-As after Render Layer to Image).
                try:
                    os.makedirs(self.project_dir, exist_ok=True)
                except OSError:
                    pass
                # QImageWriter exposes errorString() so the warning is
                # actionable; QImage.save() only returns a bool.
                from PySide6.QtGui import QImageWriter
                writer = QImageWriter(edit_path, b"PNG")
                ok = writer.write(self._qimage)
                if not ok:
                    import logging
                    logging.warning(
                        "Failed to save edited image: %s (%s)",
                        edit_path, writer.errorString(),
                    )
                else:
                    # If a previous save wrote under a different name
                    # (layer was renamed, or legacy "{id}_bg_edit.png"
                    # naming) delete the orphan so the project directory
                    # stays tidy.
                    prev = self.edited_image_path
                    if prev and prev != edit_filename:
                        try:
                            old_path = os.path.join(self.project_dir, prev)
                            if os.path.isfile(old_path):
                                os.remove(old_path)
                        except OSError:
                            pass
                    data["edited_image_path"] = edit_filename
                    self.edited_image_path = edit_filename
            elif self.edited_image_path:
                data["edited_image_path"] = self.edited_image_path

        # World erase mask (tile-mode map-space erase).  Stored next to
        # the project as "{sanitized_layer_name}_{id}_erase.png" with
        # the mask's world-coord origin inlined in the JSON so the mask
        # can be re-anchored on load.
        if (self.world_erase_mask is not None
                and not self.world_erase_mask.isNull()):
            if self.project_dir:
                stem = _sanitize_filename_stem(self.name)
                mask_filename = f"{stem}_{self.id}_erase.png"
                mask_path = os.path.join(self.project_dir, mask_filename)
                if self.world_erase_mask.save(mask_path, "PNG"):
                    data["world_erase_mask_path"] = mask_filename
                    data["world_erase_mask_origin_x"] = float(
                        self.world_erase_mask_origin[0],
                    )
                    data["world_erase_mask_origin_y"] = float(
                        self.world_erase_mask_origin[1],
                    )

        return data

    @classmethod
    def deserialize(cls, data: dict) -> BackgroundImageLayer:
        layer = cls(data.get("name", "Background"))
        layer._base_deserialize(data)
        layer.offset_x = data.get("offset_x", 0.0)
        layer.offset_y = data.get("offset_y", 0.0)
        layer.scale = data.get("scale", 1.0)
        layer.clip_to_grid = data.get("clip_to_grid", False)
        layer.locked = bool(data.get("locked", False))
        layer.tile_enabled = bool(data.get("tile_enabled", False))
        # Defensive invariant: Tile requires Cut-at-Edges.  If an older
        # file ends up with an inconsistent combo, prefer disabling tile.
        if layer.tile_enabled and not layer.clip_to_grid:
            layer.tile_enabled = False
        if "hex_anchor_x" in data and "hex_anchor_y" in data:
            layer.hex_anchor_px = (
                float(data["hex_anchor_x"]), float(data["hex_anchor_y"]),
            )
        layer.hex_anchor_orientation = data.get("hex_anchor_orientation") or None
        layer.morph_enabled = bool(data.get("morph_enabled", False))
        mc = data.get("morph_corners")
        if mc and len(mc) == 4:
            layer.morph_corners = [(float(p[0]), float(p[1])) for p in mc]
        # Blend mode (defaults to "normal" for files from before the feature)
        bm = data.get("blend_mode", "normal") or "normal"
        if bm in _BLEND_MODE_QT:
            layer.blend_mode = bm
        bs = data.get("blend_strength", 1.0)
        try:
            layer.blend_strength = max(0.0, min(1.0, float(bs)))
        except (TypeError, ValueError):
            layer.blend_strength = 1.0
        try:
            layer.blend_luma_min = max(
                0.0, min(100.0, float(data.get("blend_luma_min", 0.0))),
            )
        except (TypeError, ValueError):
            layer.blend_luma_min = 0.0
        try:
            layer.blend_luma_max = max(
                0.0, min(100.0, float(data.get("blend_luma_max", 100.0))),
            )
        except (TypeError, ValueError):
            layer.blend_luma_max = 100.0
        try:
            layer.blend_luma_feather = max(
                0.0, min(100.0, float(data.get("blend_luma_feather", 0.0))),
            )
        except (TypeError, ValueError):
            layer.blend_luma_feather = 0.0

        # Load edited image first (takes priority), then original
        edited_path = data.get("edited_image_path", "")
        if edited_path and os.path.isfile(edited_path):
            img = QImage(edited_path)
            if not img.isNull():
                layer._qimage = img.convertToFormat(QImage.Format.Format_ARGB32)
                layer._has_edits = True
                layer.edited_image_path = os.path.basename(edited_path)
                layer.image_path = data.get("image_path", "") or None
                return layer

        image_path = data.get("image_path", "")
        if image_path:
            layer.load_image(image_path)
            layer._has_edits = False  # reset: this is the original

        # World erase mask round-trip (tile-mode map-space erase).
        mask_path = data.get("world_erase_mask_path", "")
        if mask_path and layer.project_dir:
            full = os.path.join(layer.project_dir, mask_path)
            if os.path.isfile(full):
                mask_img = QImage(full)
                if not mask_img.isNull():
                    layer.world_erase_mask = mask_img.convertToFormat(
                        QImage.Format.Format_Alpha8,
                    )
                    layer.world_erase_mask_origin = (
                        float(data.get("world_erase_mask_origin_x", 0.0)),
                        float(data.get("world_erase_mask_origin_y", 0.0)),
                    )
        return layer
