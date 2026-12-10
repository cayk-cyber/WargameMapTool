"""Abstract base class for all layers."""

from __future__ import annotations

import math
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap, QTransform, Qt

try:
    import numpy as np

    _HAS_NUMPY = True
except ImportError:
    _HAS_NUMPY = False

from app.hex.hex_math import Layout

# -------------------------------------------------------------------------
# Module-level emboss tile cache for structure effect
# -------------------------------------------------------------------------

_emboss_tile_cache: dict[tuple, QImage] = {}
_EMBOSS_CACHE_MAX = 32


def _compute_emboss_tile(
    pattern_id: str, angle_deg: float, invert: bool,
) -> QImage | None:
    """Compute a gradient-based bump map tile from a Structure pattern.

    Uses central-difference gradients and a directional dot-product with the
    light vector for proper 3D lighting.  The result is a neutral-gray (128)
    based image where brighter = highlight (facing light), darker = shadow.
    Cached by (pattern_id, angle rounded to 1°, invert).

    ``pattern_id`` is a Pattern-library ID (not a Texture ID) — Structure
    now has its own dedicated library managed via Edit > Edit Patterns…
    so the Structure picker is decoupled from the Texture picker.
    """
    if not _HAS_NUMPY:
        return None

    # Cache key — angle quantised to 1° for good precision without bloat
    angle_q = round(angle_deg % 360.0, 0)
    key = (pattern_id, angle_q, invert)
    cached = _emboss_tile_cache.get(key)
    if cached is not None:
        return cached

    from app.io.pattern_cache import get_pattern_image

    tex_img = get_pattern_image(pattern_id)
    if tex_img is None:
        return None

    img = tex_img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    if w < 4 or h < 4:
        return None

    ptr = img.bits()
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4).copy()

    # BGRA layout: B=0, G=1, R=2, A=3 → luminance
    gray = (
        0.114 * arr[:, :, 0].astype(np.float32)
        + 0.587 * arr[:, :, 1].astype(np.float32)
        + 0.299 * arr[:, :, 2].astype(np.float32)
    ) / 255.0  # normalise to 0..1

    if invert:
        gray = 1.0 - gray

    # Central-difference gradients (float precision, wrapping for tileable textures)
    gx = (np.roll(gray, -1, axis=1) - np.roll(gray, 1, axis=1)) * 0.5
    gy = (np.roll(gray, -1, axis=0) - np.roll(gray, 1, axis=0)) * 0.5

    # Light direction (continuous float, not quantised to integer pixels)
    rad = math.radians(angle_deg)
    lx = math.cos(rad)
    ly = -math.sin(rad)

    # Dot product: how much each surface point faces the light
    lighting = gx * lx + gy * ly

    # Scale factor — 3.0 gives good visible relief without clipping too much
    embossed = np.clip(128.0 + lighting * 255.0 * 3.0, 0.0, 255.0).astype(
        np.uint8
    )

    result_arr = np.zeros((h, w, 4), dtype=np.uint8)
    result_arr[:, :, 0] = embossed  # B
    result_arr[:, :, 1] = embossed  # G
    result_arr[:, :, 2] = embossed  # R
    result_arr[:, :, 3] = 255  # A
    result_arr = np.ascontiguousarray(result_arr)

    result_img = QImage(
        result_arr.data, w, h, w * 4, QImage.Format.Format_ARGB32,
    ).copy()  # .copy() so the QImage owns its data

    # LRU-style eviction
    if len(_emboss_tile_cache) >= _EMBOSS_CACHE_MAX:
        oldest = next(iter(_emboss_tile_cache))
        del _emboss_tile_cache[oldest]
    _emboss_tile_cache[key] = result_img
    return result_img


def clear_emboss_cache() -> None:
    """Invalidate all cached emboss tiles (e.g. after texture library changes)."""
    _emboss_tile_cache.clear()


class Layer(ABC):
    # Subclasses that should be clipped to the hex grid boundary set this to True
    clip_to_grid: bool = False
    # Subclasses that render better without the pixmap cache (e.g. vector/direct layers)
    cacheable: bool = True
    # Global toggle: when False, shadow/bevel/structure effects are suppressed
    # across ALL layers.  Outline (DrawLayer only) is NOT affected.
    _gfx_effects_enabled: bool = True
    # Global toggle: when True, vector line layers (Hexside, Path, FreeformPath,
    # Border) use screen-resolution caching for sharp rendering at any zoom.
    _sharp_lines: bool = False
    # Global flag: True while the canvas is in a "deferred rebuild" window
    # — either the layer-cache-rebuild timer or the zoom-settle timer is
    # still running.  While True, the per-object soft-stroke and
    # per-group grunge-union caches must **not** be re-rendered even when
    # their key no longer matches (stale frame is displayed instead,
    # mirroring the layer-pixmap cache behaviour at zoom).  Canvas resets
    # it to False once the timers have fired and the next paint can
    # safely rebuild.
    _cache_defer_active: bool = False

    # Delay between layer-hidden and auto-unload of render caches.
    # 5 s = toggling visibility back and forth stays instant; leaving a
    # layer hidden for any real length of time frees its RAM.
    _UNLOAD_DELAY_MS: int = 5000

    def __init__(self, name: str):
        self.id: str = str(uuid.uuid4())
        self.name: str = name
        self._visible: bool = True
        # Auto-unload machinery: when a layer is hidden for more than
        # _UNLOAD_DELAY_MS milliseconds, its render caches (and for
        # Background layers its source QImage) get dropped so a hidden
        # layer no longer eats RAM.  Toggling back to visible cancels
        # the pending unload and the next paint rebuilds whatever is
        # needed.  Lazy-created to avoid instantiating a QTimer per
        # layer at import time.
        self._unload_timer = None  # type: QTimer | None
        self.opacity: float = 1.0
        # Per-layer colour adjustment (identity values keep the look).
        # Hue is a shift in degrees (-180..+180), Saturation / Brightness /
        # Contrast are multipliers around 1.0.  Range chosen so the sliders
        # give meaningful visual change without clipping too fast:
        #   hue        : -180 .. +180  (degrees)
        #   saturation :    0 .. +2    (0 = grayscale, 1 = unchanged, 2 = double)
        #   brightness :    0 .. +2    (0 = black, 1 = unchanged, 2 = double)
        #   contrast   :    0 .. +2    (0 = flat gray, 1 = unchanged, 2 = double)
        self.color_hue: float = 0.0
        self.color_saturation: float = 1.0
        self.color_brightness: float = 1.0
        self.color_contrast: float = 1.0
        # Optional colour tag: thin coloured stripe next to the layer
        # row in the Layer Panel.  "" = no tag (default).  Stored as a
        # hex colour string ("#rrggbb") when set.
        self.color_tag: str = ""
        # Pixmap cache for fast pan/zoom (managed by canvas_widget)
        self._cache_dirty: bool = True
        self._cache_pixmap: QPixmap | None = None
        self._cache_bounds: QRectF | None = None

    def mark_dirty(self) -> None:
        """Mark layer cache as stale. Call from all data mutation methods."""
        self._cache_dirty = True
        self._cache_pixmap = None

    # -------------------------------------------------------------------------
    # Visibility + auto-unload machinery (saves RAM on long-hidden layers)
    # -------------------------------------------------------------------------

    @property
    def visible(self) -> bool:
        return self._visible

    @visible.setter
    def visible(self, value) -> None:
        new_val = bool(value)
        if new_val == self._visible:
            return
        self._visible = new_val
        if new_val:
            # Became visible → cancel any pending unload and reload source
            # data that was previously unloaded (BG layer _qimage etc.).
            if self._unload_timer is not None:
                self._unload_timer.stop()
            try:
                self.reload_source_if_unloaded()
            except Exception:
                pass
        else:
            # Became invisible → schedule the unload after a delay so
            # quick on/off toggles don't thrash.
            self._schedule_unload()

    def _schedule_unload(self) -> None:
        """Start (or restart) the 5 s single-shot timer that will fire
        ``_do_unload_render_caches`` when it elapses."""
        from PySide6.QtCore import QTimer
        if self._unload_timer is None:
            self._unload_timer = QTimer()
            self._unload_timer.setSingleShot(True)
            self._unload_timer.timeout.connect(self._do_unload_render_caches)
        self._unload_timer.start(self._UNLOAD_DELAY_MS)

    def _do_unload_render_caches(self) -> None:
        """Timer callback — bail if the layer is visible again."""
        if self._visible:
            return
        try:
            self.unload_render_caches()
        except Exception:
            pass

    def unload_render_caches(self) -> None:
        """Drop everything that can be rebuilt lazily on the next paint.

        Base implementation drops the generic ``_cache_pixmap`` managed by
        canvas_widget.  Subclasses with additional heavy caches (Draw
        channel caches, Asset composite slots, Background _qimage, …)
        override this method and call ``super().unload_render_caches()``
        at the end to also clear the generic cache.
        """
        self._cache_pixmap = None
        self._cache_dirty = True

    def reload_source_if_unloaded(self) -> None:
        """Hook for subclasses to re-load source data dropped by
        ``unload_render_caches`` (e.g. BackgroundImageLayer re-opening
        its QImage from disk).  Default is a no-op because most layer
        types only hold render caches, not heavy source data."""
        pass

    @abstractmethod
    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        pass

    @abstractmethod
    def serialize(self) -> dict:
        pass

    @classmethod
    @abstractmethod
    def deserialize(cls, data: dict) -> Layer:
        pass

    def _base_serialize(self) -> dict:
        d = {
            "id": self.id,
            "name": self.name,
            "visible": self.visible,
            "opacity": self.opacity,
        }
        # Only write colour-adjustment values when they differ from the
        # identity defaults so unchanged layers keep the on-disk JSON lean.
        if self.color_hue != 0.0:
            d["color_hue"] = round(float(self.color_hue), 3)
        if self.color_saturation != 1.0:
            d["color_saturation"] = round(float(self.color_saturation), 3)
        if self.color_brightness != 1.0:
            d["color_brightness"] = round(float(self.color_brightness), 3)
        if self.color_contrast != 1.0:
            d["color_contrast"] = round(float(self.color_contrast), 3)
        if self.color_tag:
            d["color_tag"] = self.color_tag
        return d

    def _base_deserialize(self, data: dict) -> None:
        self.id = data.get("id", self.id)
        self.name = data.get("name", self.name)
        # Write directly to the backing attribute so the auto-unload
        # timer doesn't fire during project load (no render caches
        # exist yet, scheduling a drop is pointless noise).
        self._visible = bool(data.get("visible", True))
        self.opacity = data.get("opacity", 1.0)
        self.color_hue = float(data.get("color_hue", 0.0))
        self.color_saturation = float(data.get("color_saturation", 1.0))
        self.color_brightness = float(data.get("color_brightness", 1.0))
        self.color_contrast = float(data.get("color_contrast", 1.0))
        self.color_tag = str(data.get("color_tag", ""))

    def has_color_adjustment(self) -> bool:
        """True when at least one colour-adjustment slider is off its default."""
        return (
            self.color_hue != 0.0
            or self.color_saturation != 1.0
            or self.color_brightness != 1.0
            or self.color_contrast != 1.0
        )

    def apply_color_adjustment(self, img: QImage) -> QImage:
        """Return a copy of ``img`` with the per-layer colour adjustment
        applied.  No-op (returns the input image unchanged) when all
        adjustments are at their identity defaults.
        """
        if not self.has_color_adjustment():
            return img
        try:
            import numpy as np
        except Exception:
            return img  # numpy missing → fail safe, no adjustment
        if img.isNull() or img.width() == 0 or img.height() == 0:
            return img
        src = img
        if src.format() != QImage.Format.Format_ARGB32_Premultiplied:
            src = src.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        w, h = src.width(), src.height()
        ptr = src.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape(h, w, 4).copy()
        a = arr[:, :, 3].astype(np.float32)
        # Un-premultiply so we can do colour math in straight RGB.
        alpha_safe = np.where(a > 0, a, 1.0)
        b = arr[:, :, 0].astype(np.float32) * 255.0 / alpha_safe
        g = arr[:, :, 1].astype(np.float32) * 255.0 / alpha_safe
        r = arr[:, :, 2].astype(np.float32) * 255.0 / alpha_safe
        # Zero-alpha pixels: colour is undefined; leave as 0.
        mask = a <= 0
        r[mask] = 0.0
        g[mask] = 0.0
        b[mask] = 0.0

        # Brightness: multiplier around 1.0.
        if self.color_brightness != 1.0:
            m = float(self.color_brightness)
            r *= m; g *= m; b *= m

        # Contrast: pivot around mid-grey (128).
        if self.color_contrast != 1.0:
            c = float(self.color_contrast)
            r = (r - 128.0) * c + 128.0
            g = (g - 128.0) * c + 128.0
            b = (b - 128.0) * c + 128.0

        # Hue shift: rotate in HSV, keeping V and S intact.
        if self.color_hue != 0.0:
            mx = np.maximum.reduce([r, g, b])
            mn = np.minimum.reduce([r, g, b])
            v = mx
            delta = mx - mn
            s = np.where(mx > 0, delta / np.where(mx > 0, mx, 1.0), 0.0)
            hue = np.zeros_like(r)
            nz = delta > 0
            rmax = (mx == r) & nz
            gmax = (mx == g) & nz
            bmax = (mx == b) & nz
            hue[rmax] = ((g[rmax] - b[rmax]) / delta[rmax]) % 6.0
            hue[gmax] = ((b[gmax] - r[gmax]) / delta[gmax]) + 2.0
            hue[bmax] = ((r[bmax] - g[bmax]) / delta[bmax]) + 4.0
            hue = hue * 60.0
            hue = (hue + float(self.color_hue)) % 360.0
            c_chroma = v * s
            hp = hue / 60.0
            x = c_chroma * (1.0 - np.abs((hp % 2.0) - 1.0))
            m = v - c_chroma
            r_ = np.zeros_like(r); g_ = np.zeros_like(r); b_ = np.zeros_like(r)
            sel0 = (hp >= 0) & (hp < 1); r_[sel0] = c_chroma[sel0]; g_[sel0] = x[sel0]
            sel1 = (hp >= 1) & (hp < 2); r_[sel1] = x[sel1];        g_[sel1] = c_chroma[sel1]
            sel2 = (hp >= 2) & (hp < 3); g_[sel2] = c_chroma[sel2]; b_[sel2] = x[sel2]
            sel3 = (hp >= 3) & (hp < 4); g_[sel3] = x[sel3];        b_[sel3] = c_chroma[sel3]
            sel4 = (hp >= 4) & (hp < 5); r_[sel4] = x[sel4];        b_[sel4] = c_chroma[sel4]
            sel5 = (hp >= 5) & (hp < 6); r_[sel5] = c_chroma[sel5]; b_[sel5] = x[sel5]
            r = r_ + m
            g = g_ + m
            b = b_ + m

        # Saturation: luma-based lerp between grayscale and original — this
        # keeps the perceived brightness constant, unlike HSV's "value" axis
        # where a fully desaturated pure red would turn WHITE (V = max(r,g,b))
        # instead of a mid-grey.  Uses Rec.601 luma coefficients.
        if self.color_saturation != 1.0:
            s = float(self.color_saturation)
            luma = 0.299 * r + 0.587 * g + 0.114 * b
            r = luma + (r - luma) * s
            g = luma + (g - luma) * s
            b = luma + (b - luma) * s

        # Clip, re-premultiply, write back as ARGB32_Premultiplied BGRA bytes.
        r = np.clip(r, 0.0, 255.0)
        g = np.clip(g, 0.0, 255.0)
        b = np.clip(b, 0.0, 255.0)
        af = a / 255.0
        arr[:, :, 0] = np.clip(b * af, 0, 255).astype(np.uint8)
        arr[:, :, 1] = np.clip(g * af, 0, 255).astype(np.uint8)
        arr[:, :, 2] = np.clip(r * af, 0, 255).astype(np.uint8)
        arr[:, :, 3] = a.astype(np.uint8)
        arr_c = np.ascontiguousarray(arr)
        out = QImage(
            arr_c.data, w, h, w * 4,
            QImage.Format.Format_ARGB32_Premultiplied,
        ).copy()
        return out

    # -------------------------------------------------------------------------
    # Shared shadow helpers (used by any layer that has shadow_* fields)
    # -------------------------------------------------------------------------

    # Composite-size cap.  Interactive rendering stays under this via
    # viewport culling.  Exports produce bigger buffers (export at 300 DPI
    # on an A3 sheet lands around 17 M pixels per layer — multiple of
    # those fit in 400 M).  Too-big composites silently used to disable
    # Shadow / Bevel / Structure entirely in exports — now raised so all
    # effects render at export quality.
    _SHADOW_COMPOSITE_CAP_PIXELS = 400_000_000
    # Runtime override (set by export wrapper to raise the cap for a
    # specific job based on image size × DPI).  When None the default
    # cap applies.  None means "not overridden"; 0 would disable cap.
    _shadow_composite_cap_override: int | None = None

    def _build_shadow_composite(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        paint_fn: Callable[[QPainter, QRectF, Layout], None],
    ) -> tuple[QImage | None, QPointF, float, float, float]:
        """Render layer content into an off-screen QImage for shadow application.

        Returns ``(image, screen_top_left, device_scale, display_w, display_h)``.
        The returned ``device_scale`` is ALWAYS the ORIGINAL painter scale,
        so offset / blur radius calculations stay correct.
        ``display_w / display_h`` are the SCREEN-pixel dimensions at which
        the composite (and derived shadow buffers) should be blitted — in
        the common case these equal ``image.width() / image.height()``;
        when the cap triggered a downscale, they are LARGER (full display
        size).  Shadow helpers and the layer paint() blit sites use these
        dims to stretch via ``drawImage(QRectF, img, srcRect)``.

        Returns ``(None, screen_tl, device_scale, 0.0, 0.0)`` only in
        truly degenerate cases (image allocation failure).
        """
        xf = painter.worldTransform()
        device_scale = math.sqrt(xf.m11() ** 2 + xf.m21() ** 2)
        if device_scale < 0.01:
            device_scale = 1.0

        bx, by = viewport_rect.x(), viewport_rect.y()
        screen_tl = xf.map(QPointF(bx, by))

        display_w = viewport_rect.width() * device_scale
        display_h = viewport_rect.height() * device_scale

        pw = max(1, int(math.ceil(display_w)))
        ph = max(1, int(math.ceil(display_h)))

        cap = (Layer._shadow_composite_cap_override
               if Layer._shadow_composite_cap_override is not None
               else Layer._SHADOW_COMPOSITE_CAP_PIXELS)

        composite_scale = device_scale
        if pw * ph > cap:
            # Option D: downscale fallback.  Build composite at REDUCED
            # scale so it (and every shadow-helper buffer allocated from
            # its size) fits under the cap.  Caller blits stretched via
            # display_w/display_h so the on-canvas footprint is correct;
            # shadow blur appears slightly softer (acceptable since blur
            # is diffuse by nature).
            sf = math.sqrt(cap / (pw * ph))
            composite_scale = device_scale * sf
            pw = max(1, int(math.ceil(viewport_rect.width() * composite_scale)))
            ph = max(1, int(math.ceil(viewport_rect.height() * composite_scale)))
            # Track the downscale so the export wrapper can report it
            # to the user as a "slightly reduced effect quality" note.
            Layer._shadow_composite_downscaled_layers = (
                getattr(Layer, "_shadow_composite_downscaled_layers", 0) + 1
            )

        composite = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
        if composite.isNull():
            Layer._shadow_composite_dropped_layers = (
                getattr(Layer, "_shadow_composite_dropped_layers", 0) + 1
            )
            return None, screen_tl, device_scale, display_w, display_h
        composite.fill(Qt.GlobalColor.transparent)
        cp = QPainter(composite)
        cp.setRenderHint(QPainter.RenderHint.Antialiasing)
        cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cp.scale(composite_scale, composite_scale)
        cp.translate(-bx, -by)
        paint_fn(cp, viewport_rect, layout)
        cp.end()
        return composite, screen_tl, device_scale, display_w, display_h

    # -------------------------------------------------------------------------
    # Soft-edge helpers (used by Hexside, Path, Freeform Path, Fill-Grunge)
    # -------------------------------------------------------------------------

    @staticmethod
    def _build_arc_length_samples(path: "QPainterPath") -> tuple[list, list]:
        """Densely sample ``path`` and return parallel lists
        ``(points, cum_lengths)`` so a true arc-length-based point lookup
        is possible.  Qt's ``QPainterPath.pointAtPercent`` is NOT
        arc-length-linear in curves, which produces visibly uneven dash
        spacing — this helper fixes that.
        """
        import math
        # Dense sampling: about one sample per world-unit, with a floor
        # that still gives smooth curves on tiny paths.
        total_hint = max(1.0, path.length())
        n = max(200, int(total_hint * 2))
        points = []
        cum = [0.0]
        prev = path.pointAtPercent(0.0)
        points.append(prev)
        for i in range(1, n + 1):
            t = i / n
            p = path.pointAtPercent(t)
            d = math.hypot(p.x() - prev.x(), p.y() - prev.y())
            cum.append(cum[-1] + d)
            points.append(p)
            prev = p
        return points, cum

    @staticmethod
    def _point_at_arc_length(
        points: list, cum: list, s: float,
    ) -> "QPointF":
        """Return the point on the pre-sampled path at arc length ``s``
        (0..total).  Does a binary search on ``cum`` then linearly
        interpolates between the two neighbouring sample points."""
        total = cum[-1]
        if s <= 0.0:
            return points[0]
        if s >= total:
            return points[-1]
        # Binary search for the first cum >= s
        lo, hi = 0, len(cum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cum[mid] < s:
                lo = mid + 1
            else:
                hi = mid
        i = lo
        # Interpolate between points[i-1] and points[i]
        d_prev = cum[i - 1]
        d_curr = cum[i]
        seg = d_curr - d_prev
        if seg <= 0:
            return points[i]
        f = (s - d_prev) / seg
        p0, p1 = points[i - 1], points[i]
        return QPointF(p0.x() + f * (p1.x() - p0.x()),
                       p0.y() + f * (p1.y() - p0.y()))

    @staticmethod
    def _extract_subpath_by_arc_length(
        points: list, cum: list, s0: float, s1: float,
    ) -> "QPainterPath":
        """Return a QPainterPath that follows the pre-sampled path from
        arc length ``s0`` to ``s1``.  Includes every intermediate sample
        between the two endpoints, so the result traces the curve rather
        than cutting a chord across it."""
        from PySide6.QtGui import QPainterPath as _QPainterPath
        sub = _QPainterPath()
        if s1 <= s0 or not points:
            return sub
        sub.moveTo(Layer._point_at_arc_length(points, cum, s0))
        # Append every sample whose cumulative arc length lies strictly
        # between s0 and s1 — this keeps each dash hugging the curve.
        # Binary search for the first index with cum > s0.
        lo, hi = 0, len(cum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cum[mid] <= s0:
                lo = mid + 1
            else:
                hi = mid
        i = lo
        while i < len(cum) and cum[i] < s1:
            sub.lineTo(points[i])
            i += 1
        sub.lineTo(Layer._point_at_arc_length(points, cum, s1))
        return sub

    @staticmethod
    def _draw_dashed_along_path(
        painter: "QPainter", path: "QPainterPath", pen: "QPen",
        dash_length: float, gap_length: float,
    ) -> None:
        """Render dashes manually along ``path``.  Each dash is a
        STRAIGHT short line centred on the path at the dash's mid-arc
        position and oriented along the local tangent.  That keeps
        every dash visually identical (same length, same width) and
        avoids the sub-path self-overlap blobs that curved-subpath
        rendering produces in sharp bends.
        """
        import math
        length = path.length()
        step = max(0.01, dash_length + gap_length)
        if length <= 0 or step <= 0:
            return
        points, cum = Layer._build_arc_length_samples(path)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        half = dash_length / 2.0
        # Tangent is sampled with a tiny baseline so it tracks curvature.
        tangent_eps = max(0.5, dash_length * 0.1)
        pos = half
        # Place one dash centred at `pos`.  The first dash's centre sits
        # at half the dash length in, so its leading edge aligns with
        # the path start (identical to the classic dash pattern).
        while pos - half <= length:
            centre = Layer._point_at_arc_length(points, cum, pos)
            s0 = max(0.0, pos - tangent_eps)
            s1 = min(length, pos + tangent_eps)
            p_a = Layer._point_at_arc_length(points, cum, s0)
            p_b = Layer._point_at_arc_length(points, cum, s1)
            dx = p_b.x() - p_a.x()
            dy = p_b.y() - p_a.y()
            tlen = math.hypot(dx, dy)
            if tlen > 1e-9:
                dx /= tlen
                dy /= tlen
                painter.drawLine(
                    QPointF(centre.x() - dx * half, centre.y() - dy * half),
                    QPointF(centre.x() + dx * half, centre.y() + dy * half),
                )
            pos += step
        painter.restore()

    @staticmethod
    def _draw_dotted_along_path(
        painter: "QPainter", path: "QPainterPath", pen: "QPen",
        dot_diameter: float, gap_length: float,
    ) -> None:
        """Render dots manually along ``path`` — one QPoint per dot
        with a RoundCap pen whose width equals ``dot_diameter``.  Uses
        true arc-length spacing so every dot is equidistant.
        """
        length = path.length()
        step = max(0.01, dot_diameter + gap_length)
        if length <= 0 or step <= 0:
            return
        points, cum = Layer._build_arc_length_samples(path)
        painter.save()
        dot_pen = QPen(pen)
        dot_pen.setWidthF(max(0.5, dot_diameter))
        dot_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        dot_pen.setStyle(Qt.PenStyle.SolidLine)
        painter.setPen(dot_pen)
        pos = 0.0
        while pos <= length:
            painter.drawPoint(Layer._point_at_arc_length(points, cum, pos))
            pos += step
        painter.restore()

    @staticmethod
    def _draw_soft_stroke(
        painter: "QPainter", path: "QPainterPath",
        pen: "QPen", hardness: float,
        cache_obj: object | None = None,
        cache_slot: str = "default",
    ) -> None:
        """Draw a stroked path with a soft/feathered outer edge.

        ``hardness`` is in [0.0, 1.0]:
          * 1.0 (or ≥ 0.99) = classic hard edge; identical to a plain
            ``painter.setPen(pen); painter.drawPath(path)``.
          * < 1.0 = multi-pass halo.  The TOTAL stroke width stays equal
            to ``pen.widthF()`` — the opaque CORE shrinks to
            ``base_w * hardness`` and the feather zone fills the remaining
            ``base_w * (1 - hardness)`` so the overall footprint doesn't
            grow when hardness is lowered.

        Rendering is isolated to a small per-stroke offscreen image sized
        to the path's bounding box; the N narrow drawPath halo passes run
        on that tiny surface instead of the full world-sized layer cache
        and are blitted back once.  For a 1000-object layer this reduces
        per-frame drawPath rasterisation cost by orders of magnitude.

        When ``cache_obj`` is given (typically the model object owning the
        stroke), the finished offscreen image is cached on it in a
        ``_soft_cache`` dict under the ``cache_slot`` key, so an object
        that renders multiple strokes (e.g. Path foreground + background)
        can keep separate cache entries.  The cache key is derived from
        scale, pen signature, hardness and the path's bounding rect +
        element count — object edits that change geometry / pen /
        hardness automatically invalidate it.
        """
        import math as _math
        from PySide6.QtCore import QRectF as _QRectF, Qt as _Qt
        from PySide6.QtGui import QColor as _QColor, QImage as _QImage
        from PySide6.QtGui import QPainter as _QPainter, QPen as _QPen

        painter.setBrush(Qt.BrushStyle.NoBrush)
        if hardness >= 0.99:
            painter.setPen(pen)
            painter.drawPath(path)
            return
        base_w = pen.widthF()
        hardness = max(0.0, min(1.0, float(hardness)))
        core_w = base_w * hardness
        halo_range = base_w - core_w  # total feather extent (within base_w)
        if halo_range <= 0.01 or base_w <= 0.5:
            painter.setPen(pen)
            painter.drawPath(path)
            return

        # Detect whether the pen draws a texture (QPen(QBrush(QPixmap))) or a
        # solid colour.  For textured pens we must NOT read ``pen.color()`` —
        # Qt returns black for pens whose brush has no solid colour, which
        # produced visible BLACK halos around textured strokes.  Instead the
        # halo passes keep the original pen (texture intact) and only the
        # per-pass painter opacity is reduced.
        brush = pen.brush()
        is_textured = brush.style() == Qt.BrushStyle.TexturePattern
        if is_textured:
            # Cache-key discriminator: the texture image's cacheKey() is
            # stable across loads of the same pixmap content.
            try:
                tex_sig = int(brush.texture().cacheKey())
            except Exception:
                tex_sig = id(brush)
            base_c = None
        else:
            base_c = pen.color()
            tex_sig = 0

        xf = painter.worldTransform()
        sx = max(1e-6, abs(xf.m11()))
        sy = max(1e-6, abs(xf.m22()))
        margin = base_w * 0.5 + 2.0
        br = path.boundingRect().adjusted(-margin, -margin, margin, margin)
        img_w = max(1, int(_math.ceil(br.width() * sx)))
        img_h = max(1, int(_math.ceil(br.height() * sy)))

        def _draw_halo_passes(ip_, into_painter_opacity_ok: bool) -> None:
            """Draw the halo + core onto ``ip_`` honouring hardness."""
            n_passes = max(10, min(18, int(halo_range * 0.8) + 8))
            for i in range(n_passes, 0, -1):
                t = i / n_passes
                w = core_w + halo_range * t
                frac = (1.0 - t)
                a_frac = frac * frac * 0.6
                if is_textured:
                    # Keep the textured brush intact, drop opacity.
                    pen_i = QPen(pen)
                    pen_i.setWidthF(w)
                    prior = ip_.opacity()
                    ip_.setOpacity(prior * a_frac)
                    ip_.setPen(pen_i)
                    ip_.drawPath(path)
                    ip_.setOpacity(prior)
                else:
                    c = _QColor(base_c)
                    c.setAlpha(max(0, min(255, int(base_c.alpha() * a_frac))))
                    pen_i = QPen(pen)
                    pen_i.setColor(c)
                    pen_i.setWidthF(w)
                    ip_.setPen(pen_i)
                    ip_.drawPath(path)
            # Opaque core on top (width = core_w, full alpha / full texture)
            core_pen = QPen(pen)
            core_pen.setWidthF(max(0.5, core_w))
            ip_.setPen(core_pen)
            ip_.drawPath(path)

        if img_w * img_h > 16_000_000:
            # Degenerate case (massive single-path): fallback to direct
            # multi-pass render.  No cache on this branch.
            _draw_halo_passes(painter, into_painter_opacity_ok=True)
            return

        # -------- Per-object cache lookup --------
        # Key covers every input that affects the rendered pixels.  The
        # path's element count + bounding rect catches most shape mutations
        # without hashing the full point list.
        cache_key = None
        cache_dict = None
        if cache_obj is not None:
            colour_sig = base_c.rgba() if base_c is not None else 0
            cache_key = (
                round(sx, 3), round(sy, 3),
                colour_sig,
                tex_sig,
                round(base_w, 3),
                round(hardness, 4),
                round(br.left(),  2), round(br.top(),    2),
                round(br.width(), 2), round(br.height(), 2),
                path.elementCount(),
                pen.style(),
            )
            cache_dict = getattr(cache_obj, "_soft_cache", None)
            if not isinstance(cache_dict, dict):
                cache_dict = None
            if cache_dict is not None:
                cached = cache_dict.get(cache_slot)
                if cached is not None:
                    # Defer window: reuse stale cache even on key mismatch
                    # so rapid slider edits / active zoom don't thrash
                    # the offscreen rasteriser.  BUT: a cached image built
                    # by a mini-viewport (Minimap / Tool-Preview) at a
                    # tiny zoom (e.g. sx=0.059) must NEVER be served to
                    # the main canvas at a very different zoom — it would
                    # bilinear-stretch to viewport size producing visible
                    # blur that persists for the whole defer window.
                    # Only accept stale cache when the scales are within
                    # 2× of each other (handles minor sub-pixel drift
                    # without allowing the mini-view contamination).
                    scale_ok = True
                    if cached[0] != cache_key and Layer._cache_defer_active:
                        prev_sx = cached[0][0]
                        prev_sy = cached[0][1]
                        if prev_sx > 1e-6 and prev_sy > 1e-6:
                            ratio_x = max(sx, prev_sx) / min(sx, prev_sx)
                            ratio_y = max(sy, prev_sy) / min(sy, prev_sy)
                            scale_ok = (ratio_x < 2.0 and ratio_y < 2.0)
                        else:
                            scale_ok = False
                    if ((cached[0] == cache_key
                            or (Layer._cache_defer_active and scale_ok))):
                        _, cimg, cbr = cached
                        painter.setPen(_Qt.PenStyle.NoPen)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawImage(cbr, cimg, _QRectF(cimg.rect()))
                        return

        # -------- Render to small offscreen image --------
        img = _QImage(img_w, img_h, _QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(_Qt.GlobalColor.transparent)
        ip = _QPainter(img)
        ip.setRenderHint(_QPainter.RenderHint.Antialiasing)
        ip.scale(sx, sy)
        ip.translate(-br.left(), -br.top())

        _draw_halo_passes(ip, into_painter_opacity_ok=True)
        ip.end()

        target_rect = _QRectF(br.left(), br.top(), br.width(), br.height())

        # Stash on the owning object for cross-frame reuse.
        if cache_obj is not None and cache_key is not None:
            try:
                if cache_dict is None:
                    cache_dict = {}
                    cache_obj._soft_cache = cache_dict
                cache_dict[cache_slot] = (cache_key, img, target_rect)
            except (AttributeError, TypeError):
                pass  # frozen / slotted dataclasses silently skip cache

        painter.setPen(_Qt.PenStyle.NoPen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawImage(target_rect, img, _QRectF(0, 0, img_w, img_h))

    @staticmethod
    def _build_soft_fill_image(
        path: "QPainterPath", brush: "QBrush",
        hardness: float, feather_px: float, sx: float, sy: float,
        erode: float = 0.0, erode_seed: int = 0,
        erode_uniform: bool = False,
        erode_cell_world: float = 10.0,
        erode_outline_brush: "QBrush | None" = None,
        erode_outline_width: float = 0.0,
        carve_path: "QPainterPath | None" = None,
        carve_cap=None,
    ) -> tuple["QImage | None", "QRectF | None"]:
        """Render a soft-fill into an offscreen QImage and return (img, world_rect).

        Returns ``(None, None)`` when neither the soft feather nor the
        erode step would produce visible holes (hardness ≥ 0.99 AND
        ``erode`` ≤ 0), or when the requested image exceeds the memory
        cap.  Pulled out of ``_draw_soft_fill`` so callers can cache the
        finished image across paints (big perf win for the Grunge layer
        where the carve runs on every single repaint of a large union
        silhouette).

        ``erode`` ∈ [0, 1] punches irregular holes into the filled mask.
        Pattern is seeded by ``erode_seed`` so it stays stable across
        paints of the same object.

        ``erode_uniform``: when True the hole density is constant across
        the whole silhouette (used for Fill Grunge — holes must cover
        merged multi-hex areas evenly).  When False (default) the holes
        are biased stronger near the silhouette boundary — matches the
        Draw-brush Random Shape Erode.

        ``erode_cell_world`` — approximate size of one noise "cell" in
        world units.  Smaller values = more and smaller holes.  Used
        only when ``erode_uniform`` is True; the bias-mode path uses
        image-size-relative frequencies.
        """
        import math as _math
        from PySide6.QtCore import QRectF as _QRectF, Qt as _Qt
        from PySide6.QtGui import QColor as _QColor, QImage as _QImage
        from PySide6.QtGui import QPainter as _QPainter, QPen as _QPen

        has_feather = hardness < 0.99
        erode = max(0.0, min(1.0, float(erode)))
        has_erode = erode > 1e-4
        if not has_feather and not has_erode:
            return None, None
        feather = max(0.0, (1.0 - hardness) * feather_px) if has_feather else 0.0

        margin = max(2.0, feather)
        br = path.boundingRect().adjusted(-margin, -margin, margin, margin)
        img_w = max(1, int(_math.ceil(br.width()  * sx)))
        img_h = max(1, int(_math.ceil(br.height() * sy)))
        if img_w * img_h > 16_000_000:
            return None, None

        img = _QImage(img_w, img_h, _QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(_Qt.GlobalColor.transparent)
        ip = _QPainter(img)
        ip.setRenderHint(_QPainter.RenderHint.Antialiasing)
        ip.scale(sx, sy)
        ip.translate(-br.left(), -br.top())
        ip.setPen(_Qt.PenStyle.NoPen)
        ip.setBrush(brush)
        ip.drawPath(path)

        # --- Soft feather carve (hardness < 1) ---
        if has_feather and feather > 0.5:
            ip.setCompositionMode(
                _QPainter.CompositionMode.CompositionMode_DestinationOut
            )
            ip.setBrush(Qt.BrushStyle.NoBrush)
            # If a dedicated carve_path is supplied, stroke that
            # instead of the full fill polygon.  Callers use this to
            # restrict the feather carve to only certain boundary
            # segments (e.g. only the in-map edges of a Grunge blob
            # with extend_at_edge, leaving OOM-adjacent sides hard).
            # The caller may also choose a flat cap so the pen stroke
            # ends abruptly at polyline endpoints instead of radiating
            # beyond them.
            stroke_path = carve_path if carve_path is not None else path
            cap = carve_cap if carve_cap is not None else Qt.PenCapStyle.RoundCap
            n_passes = 32
            for i in range(n_passes):
                w = feather * 2.0 * (1.0 - i / n_passes)
                if w <= 0.1:
                    continue
                alpha_f = 1.0 / float(n_passes - i + 1)
                a_byte = max(1, min(255, int(round(alpha_f * 255.0))))
                pen_i = _QPen(_QColor(0, 0, 0, a_byte), w)
                pen_i.setCapStyle(cap)
                pen_i.setJoinStyle(_Qt.PenJoinStyle.RoundJoin)
                ip.setPen(pen_i)
                ip.drawPath(stroke_path)
        ip.end()

        # --- Erode: punch irregular holes via DestinationIn mask ---
        if has_erode:
            try:
                import numpy as _np
                import random as _random
                import math as _math2
                nrng = _random.Random(int(erode_seed) ^ 0xBEEF9A17)
                xs = _np.arange(img_w, dtype=_np.float32)
                ys = _np.arange(img_h, dtype=_np.float32)
                xx, yy = _np.meshgrid(xs, ys)
                noise = _np.zeros(xx.shape, dtype=_np.float32)

                if erode_uniform:
                    # Fill-Grunge path.  BLOB STAMPING with INVERTED
                    # polarity: the stamped blobs are the SOLID remnants
                    # (round-ish islands of colour / texture that remain
                    # after erosion); everything OUTSIDE the blobs
                    # becomes a hole.  So erode=0 → very high blob
                    # density → fully covered; erode=1 → zero blobs →
                    # fully eroded.  Edges are HARD (soft outer-edge
                    # feather is handled separately by the Hardness
                    # slider upstream).
                    base_cell_px = max(4.0, float(erode_cell_world) * max(sx, sy))
                    density = _np.zeros((img_h, img_w), dtype=_np.float32)
                    # Blob density is inverted vs. erode: more erosion
                    # = fewer solid blobs remaining.  Tuned so that at
                    # erode=1.0 almost nothing remains, erode=0.0 leaves
                    # a nearly solid fill (blobs overlap everywhere).
                    blobs_per_cell = max(0.02, 3.0 * (1.0 - erode))
                    cell_area = base_cell_px * base_cell_px
                    n_blobs = max(1, int(img_w * img_h * blobs_per_cell / cell_area))
                    n_blobs = min(n_blobs, 6000)
                    rng_np = _np.random.default_rng(int(erode_seed) ^ 0xC0FFEE42)
                    cxs = rng_np.uniform(0.0, img_w, size=n_blobs).astype(_np.float32)
                    cys = rng_np.uniform(0.0, img_h, size=n_blobs).astype(_np.float32)
                    # Radii: lognormal → natural mix of small/medium/
                    # occasional large blobs.
                    mean_r = base_cell_px * 0.35
                    radii = rng_np.lognormal(
                        mean=_math2.log(mean_r), sigma=0.45, size=n_blobs,
                    ).astype(_np.float32)
                    radii = _np.clip(radii, 2.0, base_cell_px * 1.2)
                    for k in range(n_blobs):
                        cx = float(cxs[k]); cy = float(cys[k]); r = float(radii[k])
                        pad = int(_math2.ceil(2.5 * r))
                        x0 = max(0, int(cx) - pad)
                        x1 = min(img_w, int(cx) + pad + 1)
                        y0 = max(0, int(cy) - pad)
                        y1 = min(img_h, int(cy) + pad + 1)
                        if x1 <= x0 or y1 <= y0:
                            continue
                        patch_xx = xx[y0:y1, x0:x1]
                        patch_yy = yy[y0:y1, x0:x1]
                        dx = patch_xx - cx
                        dy = patch_yy - cy
                        d_sq = dx * dx + dy * dy
                        r_sq = r * r
                        sigma_sq = r_sq / 2.25
                        density[y0:y1, x0:x1] += _np.exp(-d_sq / (2.0 * sigma_sq))
                    # Density is HIGH inside blobs, LOW outside.  We
                    # KEEP where density is above threshold → SOLID is
                    # the blob interior, HOLE is everything else.
                    noise = density
                    threshold = 0.45
                    # Hardness controls the SOFTNESS of the hole edges:
                    # hardness=1.0 → band_half ≈ 0.005 (hard cut),
                    # hardness=0.0 → band_half ≈ 0.25 (soft feathered
                    # hole fringes).  Independent of the outer-silhouette
                    # feather (which uses `feather` above based on the
                    # same hardness value).
                    band_half = max(0.005, (1.0 - hardness) * 0.25)
                else:
                    pass
                    # Draw-brush path: shape-relative frequency + edge bias.
                    base_freq = 3.0 / max(1.0, min(img_w, img_h))
                    n_bands = 5
                    total_amp = 0.0
                    for b in range(n_bands):
                        band_scale = 2.0 ** b
                        fx = base_freq * band_scale * nrng.uniform(0.7, 1.3)
                        fy = base_freq * band_scale * nrng.uniform(0.7, 1.3)
                        px_phase = nrng.uniform(0.0, 2.0 * _math2.pi)
                        py_phase = nrng.uniform(0.0, 2.0 * _math2.pi)
                        theta_band = nrng.uniform(0.0, 2.0 * _math2.pi)
                        ct_b = _math2.cos(theta_band); st_b = _math2.sin(theta_band)
                        u = xx * ct_b - yy * st_b
                        v = xx * st_b + yy * ct_b
                        amp = 1.0 / band_scale
                        total_amp += amp
                        noise += amp * _np.sin(fx * u + px_phase) * _np.sin(fy * v + py_phase)
                    if total_amp > 0:
                        noise /= total_amp

                # Build the keep-mask.  For the uniform path we restrict
                # erosion to pixels INSIDE the already-filled silhouette
                # so holes don't extend into the transparent border.
                ptr = img.constBits()
                size = img_h * img.bytesPerLine()
                arr = _np.frombuffer(ptr, dtype=_np.uint8, count=size).reshape(
                    (img_h, img.bytesPerLine()),
                )
                alpha_row = arr[:, 3::4][:, :img_w].astype(_np.float32) / 255.0

                if erode_uniform:
                    # Blob mode: density is HIGH at blob centres (where
                    # the solid remnants are).  Keep pixels where
                    # density is ABOVE threshold.  With band_half ≈ 0.01
                    # the threshold is effectively a hard cut.
                    keep_mask = _np.clip(
                        (noise - threshold) / (2.0 * band_half) + 0.5,
                        0.0, 1.0,
                    ).astype(_np.float32)
                    # Only erode where the fill has coverage — keeps
                    # transparent border untouched.
                    inside = (alpha_row > 0.02).astype(_np.float32)
                    keep_mask = inside * keep_mask + (1.0 - inside) * 1.0
                else:
                    # Edge-bias mode (Draw brush).
                    edge_frac = 1.0 - alpha_row
                    base_prob = erode * 0.30
                    edge_prob = erode * 0.70
                    hole_prob = base_prob + edge_prob * edge_frac
                    threshold = -1.0 + 2.0 * hole_prob
                    band_half = 0.08
                    keep_mask = _np.clip(
                        (noise - threshold) / (2.0 * band_half) + 0.5,
                        0.0, 1.0,
                    ).astype(_np.float32)

                keep_u8 = _np.clip(_np.round(keep_mask * 255), 0, 255).astype(_np.uint8)
                mask_img = _QImage(img_w, img_h, _QImage.Format.Format_ARGB32_Premultiplied)
                mask_img.fill(_Qt.GlobalColor.transparent)
                mptr = mask_img.bits()
                mbpl = mask_img.bytesPerLine()
                marr = _np.frombuffer(mptr, dtype=_np.uint8, count=img_h * mbpl).reshape(
                    (img_h, mbpl),
                )
                for c_off in range(4):
                    marr[:, c_off:img_w * 4:4] = keep_u8
                ip2 = _QPainter(img)
                ip2.setCompositionMode(
                    _QPainter.CompositionMode.CompositionMode_DestinationIn
                )
                ip2.resetTransform()
                ip2.drawImage(0, 0, mask_img)
                ip2.end()

                # --- Outline the ACTUAL visible solid boundaries ---
                # When an outline brush was provided, dilate the solid
                # region and fill the resulting ring (= pixels within
                # outline_width of solid, but NOT solid themselves) with
                # the outline brush.  This traces:
                #   * the outer boundary of every visible solid region
                #     (= silhouette outer boundary when no erosion)
                #   * the perimeter of every hole (inside the grunge)
                # which is what the user means by "outline follows the
                # actual visible solid".  The caller is expected to
                # SKIP the path-based outer outline whenever erosion is
                # active, otherwise the outer edge gets a doubled
                # outline (path + pixel).
                if (erode_uniform
                        and erode_outline_brush is not None
                        and erode_outline_width > 0):
                    outline_px = max(
                        1, int(round(erode_outline_width * max(sx, sy))),
                    )
                    aptr = img.constBits()
                    aarr = _np.frombuffer(
                        aptr, dtype=_np.uint8,
                        count=img_h * img.bytesPerLine(),
                    ).reshape((img_h, img.bytesPerLine()))
                    solid = (aarr[:, 3::4][:, :img_w] > 128)
                    # 4-connected dilation via numpy rolls — fast enough
                    # for a few-px outline width.
                    dilated = solid.copy()
                    for _ in range(outline_px):
                        d = dilated.copy()
                        d[1:, :] |= dilated[:-1, :]
                        d[:-1, :] |= dilated[1:, :]
                        d[:, 1:] |= dilated[:, :-1]
                        d[:, :-1] |= dilated[:, 1:]
                        dilated = d
                    # Edge pixels: in dilated, NOT in original solid.
                    # No silhouette clip — the outline needs to wrap the
                    # FULL visible solid boundary including into the
                    # transparent border just outside the grunge path.
                    edge = dilated & (~solid)
                    # Build the outline brush image + clip via DestinationIn.
                    edge_img_q = _QImage(
                        img_w, img_h,
                        _QImage.Format.Format_ARGB32_Premultiplied,
                    )
                    edge_img_q.fill(_Qt.GlobalColor.transparent)
                    ep = _QPainter(edge_img_q)
                    ep.fillRect(edge_img_q.rect(), erode_outline_brush)
                    edge_u8 = (edge.astype(_np.uint8)) * 255
                    emask = _QImage(
                        img_w, img_h,
                        _QImage.Format.Format_ARGB32_Premultiplied,
                    )
                    emask.fill(_Qt.GlobalColor.transparent)
                    embpl = emask.bytesPerLine()
                    emarr = _np.frombuffer(
                        emask.bits(), dtype=_np.uint8,
                        count=img_h * embpl,
                    ).reshape((img_h, embpl))
                    for c_off in range(4):
                        emarr[:, c_off:img_w * 4:4] = edge_u8
                    ep.setCompositionMode(
                        _QPainter.CompositionMode.CompositionMode_DestinationIn,
                    )
                    ep.drawImage(0, 0, emask)
                    ep.end()
                    # Composite outline on top of the body.
                    ip3 = _QPainter(img)
                    ip3.drawImage(0, 0, edge_img_q)
                    ip3.end()
            except Exception:
                # Numpy / buffer failure → silently skip erosion; blob
                # still renders without holes rather than crashing.
                pass

        return img, _QRectF(br.left(), br.top(), br.width(), br.height())

    @staticmethod
    def _draw_soft_fill(
        painter: "QPainter", path: "QPainterPath",
        brush: "QBrush", hardness: float, feather_px: float,
    ) -> None:
        """Fill a closed path with a soft/feathered outer edge.

        The shape's overall FOOTPRINT doesn't change when hardness is
        lowered — the feather is carved INWARD from the path boundary so
        the outer silhouette stays identical.

        Rendering is isolated to a per-shape offscreen QImage so the
        feathering can't eat into content already drawn below (the
        terrain colour fill, neighbouring grunge blobs, the background).
        After carving, the finished image is composited onto the target
        painter with SourceOver — only the grunge itself fades out.

        ``hardness`` in [0.0, 1.0] — 1.0 = hard edge (no halo).
        ``feather_px`` is the maximum inward feather thickness at
        hardness = 0 (world pixels).
        """
        from PySide6.QtCore import QRectF as _QRectF, Qt as _Qt

        painter.setPen(_Qt.PenStyle.NoPen)
        xf = painter.worldTransform()
        sx = max(1e-6, abs(xf.m11()))
        sy = max(1e-6, abs(xf.m22()))
        img, rect = Layer._build_soft_fill_image(
            path, brush, hardness, feather_px, sx, sy,
        )
        if img is None or rect is None:
            # Fast path: hard edge OR out-of-budget — direct fill.
            painter.setBrush(brush)
            painter.drawPath(path)
            return
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawImage(rect, img, _QRectF(0, 0, img.width(), img.height()))

    @staticmethod
    def _shadow_offset(angle_deg: float, distance: float) -> tuple[float, float]:
        """Convert Photoshop-style angle+distance to (ox, oy) world-space offset."""
        rad = math.radians(180.0 - angle_deg)
        return distance * math.cos(rad), distance * math.sin(rad)

    @staticmethod
    def _blit_composite(
        painter: QPainter, screen_tl: QPointF, composite: QImage,
        display_w: float, display_h: float,
    ) -> None:
        """Blit the shadow-composite (possibly downscaled) to the screen.

        Uses the fast ``drawImage(QPointF, img)`` when composite is at
        natural (display) size; stretches via ``drawImage(QRectF, img, src)``
        when the downscale fallback was applied (composite smaller than
        intended display dimensions).  Callers always pass the display
        size returned by ``_build_shadow_composite``.
        """
        if (display_w > 0 and display_h > 0
                and (abs(display_w - composite.width()) > 1.0
                     or abs(display_h - composite.height()) > 1.0)):
            painter.drawImage(
                QRectF(screen_tl.x(), screen_tl.y(), display_w, display_h),
                composite, QRectF(composite.rect()),
            )
        else:
            painter.drawImage(screen_tl, composite)

    def _paint_outer_shadow(
        self,
        painter: QPainter,
        composite: QImage,
        screen_tl: QPointF,
        device_scale: float = 1.0,
        display_w: float = 0.0,
        display_h: float = 0.0,
    ) -> None:
        """Outer drop shadow via multi-offset radial technique.

        Expects painter to have no world transform (screen space).
        When ``display_w / display_h`` > 0 (and differ from the
        composite's natural size) the shadow_img is blitted STRETCHED
        via QRectF — used by the downscale path in _build_shadow_composite.
        """
        shadow_img = QImage(composite.size(), QImage.Format.Format_ARGB32_Premultiplied)
        if shadow_img.isNull():
            return
        shadow_img.fill(Qt.GlobalColor.transparent)
        sp = QPainter(shadow_img)
        sp.drawImage(0, 0, composite)
        sp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        color = QColor(self.shadow_color)  # type: ignore[attr-defined]
        color.setAlphaF(1.0)
        sp.fillRect(shadow_img.rect(), color)
        sp.end()

        raw_ox, raw_oy = self._shadow_offset(
            self.shadow_angle, self.shadow_distance,  # type: ignore[attr-defined]
        )
        ox = raw_ox * device_scale
        oy = raw_oy * device_scale
        spread = getattr(self, "shadow_spread", 0.0)  # type: ignore[attr-defined]
        blur = self.shadow_size * max(0.0, 1.0 - spread / 100.0) * device_scale  # type: ignore[attr-defined]
        sx, sy = screen_tl.x(), screen_tl.y()

        # Choose blit form: when the shadow_img is natural-size (no cap
        # downscale), use fast QPointF blit; when downscaled, stretch
        # via QRectF to the intended display dimensions.
        dw = float(display_w) if display_w > 0 else float(shadow_img.width())
        dh = float(display_h) if display_h > 0 else float(shadow_img.height())
        need_stretch = (
            abs(dw - shadow_img.width()) > 1.0
            or abs(dh - shadow_img.height()) > 1.0
        )
        src = QRectF(shadow_img.rect()) if need_stretch else None

        def _blit(tx: float, ty: float) -> None:
            if need_stretch:
                painter.drawImage(QRectF(tx, ty, dw, dh), shadow_img, src)
            else:
                painter.drawImage(QPointF(tx, ty), shadow_img)

        painter.save()
        if blur <= 0:
            painter.setOpacity(self.shadow_opacity)  # type: ignore[attr-defined]
            _blit(sx + ox, sy + oy)
            painter.restore()
            return

        num_passes = 12
        alpha_per_pass = self.shadow_opacity / (num_passes + 1)  # type: ignore[attr-defined]
        for i in range(num_passes):
            angle = 2.0 * math.pi * i / num_passes
            dx = math.cos(angle) * blur * 0.5
            dy = math.sin(angle) * blur * 0.5
            painter.setOpacity(alpha_per_pass)
            _blit(sx + ox + dx, sy + oy + dy)
        painter.setOpacity(self.shadow_opacity * 0.5)  # type: ignore[attr-defined]
        _blit(sx + ox, sy + oy)
        painter.restore()

    def _paint_inner_shadow(
        self,
        painter: QPainter,
        composite: QImage,
        screen_tl: QPointF,
        device_scale: float = 1.0,
        display_w: float = 0.0,
        display_h: float = 0.0,
    ) -> None:
        """Inner shadow via inverted-alpha clipped technique.

        Expects painter to have no world transform (screen space).
        When ``display_w / display_h`` > 0 and differ from the composite
        size, the final blit is STRETCHED via QRectF — used by the
        downscale path in _build_shadow_composite.
        """
        w, h = composite.width(), composite.height()

        inverted = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        if inverted.isNull():
            return
        inverted.fill(QColor(self.shadow_color))  # type: ignore[attr-defined]
        ip = QPainter(inverted)
        ip.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        ip.drawImage(0, 0, composite)
        ip.end()

        raw_ox, raw_oy = self._shadow_offset(
            self.shadow_angle, self.shadow_distance,  # type: ignore[attr-defined]
        )
        ox = raw_ox * device_scale
        oy = raw_oy * device_scale
        spread = getattr(self, "shadow_spread", 0.0)  # type: ignore[attr-defined]
        blur = self.shadow_size * max(0.0, 1.0 - spread / 100.0) * device_scale  # type: ignore[attr-defined]

        shadow_result = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        shadow_result.fill(Qt.GlobalColor.transparent)
        sp = QPainter(shadow_result)
        if blur <= 0:
            sp.setOpacity(self.shadow_opacity)  # type: ignore[attr-defined]
            sp.drawImage(QPointF(ox, oy), inverted)
        else:
            num_passes = 12
            alpha_per_pass = self.shadow_opacity / (num_passes + 1)  # type: ignore[attr-defined]
            for i in range(num_passes):
                angle = 2.0 * math.pi * i / num_passes
                dx = math.cos(angle) * blur * 0.5
                dy = math.sin(angle) * blur * 0.5
                sp.setOpacity(alpha_per_pass)
                sp.drawImage(QPointF(ox + dx, oy + dy), inverted)
            sp.setOpacity(self.shadow_opacity * 0.5)  # type: ignore[attr-defined]
            sp.drawImage(QPointF(ox, oy), inverted)
        sp.setOpacity(1.0)
        sp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        sp.drawImage(0, 0, composite)
        sp.end()

        dw = float(display_w) if display_w > 0 else float(w)
        dh = float(display_h) if display_h > 0 else float(h)
        if abs(dw - w) > 1.0 or abs(dh - h) > 1.0:
            painter.drawImage(
                QRectF(screen_tl.x(), screen_tl.y(), dw, dh),
                shadow_result, QRectF(shadow_result.rect()),
            )
        else:
            painter.drawImage(screen_tl, shadow_result)

    # -------------------------------------------------------------------------
    # Shared bevel & emboss helpers (used by layers with bevel_* fields)
    # -------------------------------------------------------------------------

    def _paint_inner_bevel(
        self,
        painter: QPainter,
        composite: QImage,
        pos_x: float,
        pos_y: float,
        scale: float,
        dst_w: float = 0.0,
        dst_h: float = 0.0,
    ) -> None:
        """Inner bevel: highlight and shadow edges rendered inside content.

        When *dst_w* > 0 the images are drawn via QRectF (DrawLayer path for
        non-native resolution).  Otherwise QPointF is used (HexsideLayer path).
        Uses self.bevel_angle / bevel_size / bevel_depth /
        bevel_highlight_color / bevel_highlight_opacity /
        bevel_shadow_color / bevel_shadow_opacity.
        """
        size_px = self.bevel_size * scale  # type: ignore[attr-defined]
        if size_px < 0.5:
            return

        w, h = composite.width(), composite.height()

        # Direction vector: compute inline to avoid subclass override conflicts
        # with _shadow_offset (DrawLayer/AssetLayer redefine the signature).
        rad = math.radians(180.0 - self.bevel_angle)  # type: ignore[attr-defined]
        shadow_dx, shadow_dy = math.cos(rad), math.sin(rad)

        num_passes = max(1, min(4, int(math.ceil(size_px))))

        highlight = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        highlight.fill(Qt.GlobalColor.transparent)
        shadow_img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        shadow_img.fill(Qt.GlobalColor.transparent)
        temp = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)

        per_alpha = 1.0 / num_passes

        for i in range(1, num_passes + 1):
            offset = i * size_px / num_passes

            # Highlight: shift composite in shadow direction → exposes
            # the edge facing the light.
            temp.fill(Qt.GlobalColor.transparent)
            tp = QPainter(temp)
            tp.drawImage(0, 0, composite)
            tp.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationOut,
            )
            tp.drawImage(
                QPointF(shadow_dx * offset, shadow_dy * offset), composite,
            )
            tp.end()

            hp = QPainter(highlight)
            hp.setOpacity(per_alpha)
            hp.drawImage(0, 0, temp)
            hp.end()

            # Shadow: shift composite in light direction (opposite).
            temp.fill(Qt.GlobalColor.transparent)
            tp = QPainter(temp)
            tp.drawImage(0, 0, composite)
            tp.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationOut,
            )
            tp.drawImage(
                QPointF(-shadow_dx * offset, -shadow_dy * offset), composite,
            )
            tp.end()

            sp = QPainter(shadow_img)
            sp.setOpacity(per_alpha)
            sp.drawImage(0, 0, temp)
            sp.end()

        # Colorize highlight
        hp = QPainter(highlight)
        hp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn,
        )
        hp.fillRect(
            highlight.rect(),
            QColor(self.bevel_highlight_color),  # type: ignore[attr-defined]
        )
        hp.end()

        # Colorize shadow
        sp = QPainter(shadow_img)
        sp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn,
        )
        sp.fillRect(
            shadow_img.rect(),
            QColor(self.bevel_shadow_color),  # type: ignore[attr-defined]
        )
        sp.end()

        # Clip to content alpha so bevel only appears over visible strokes
        hp = QPainter(highlight)
        hp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationIn,
        )
        hp.drawImage(0, 0, composite)
        hp.end()

        sp = QPainter(shadow_img)
        sp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationIn,
        )
        sp.drawImage(0, 0, composite)
        sp.end()

        depth = self.bevel_depth  # type: ignore[attr-defined]
        use_rectf = dst_w > 0

        painter.save()
        if use_rectf:
            src_rect = QRectF(highlight.rect())
            dst = QRectF(pos_x, pos_y, dst_w, dst_h)
            painter.setOpacity(depth * self.bevel_highlight_opacity)  # type: ignore[attr-defined]
            painter.drawImage(dst, highlight, src_rect)
            painter.setOpacity(depth * self.bevel_shadow_opacity)  # type: ignore[attr-defined]
            painter.drawImage(dst, shadow_img, src_rect)
        else:
            pt = QPointF(pos_x, pos_y)
            painter.setOpacity(depth * self.bevel_highlight_opacity)  # type: ignore[attr-defined]
            painter.drawImage(pt, highlight)
            painter.setOpacity(depth * self.bevel_shadow_opacity)  # type: ignore[attr-defined]
            painter.drawImage(pt, shadow_img)
        painter.restore()

    def _paint_outer_bevel(
        self,
        painter: QPainter,
        composite: QImage,
        pos_x: float,
        pos_y: float,
        scale: float,
        dst_w: float = 0.0,
        dst_h: float = 0.0,
    ) -> None:
        """Outer bevel: highlight and shadow halos outside the content.

        Same API as _paint_inner_bevel.
        """
        size_px = self.bevel_size * scale  # type: ignore[attr-defined]
        if size_px < 0.5:
            return

        w, h = composite.width(), composite.height()
        rad = math.radians(180.0 - self.bevel_angle)  # type: ignore[attr-defined]
        shadow_dx, shadow_dy = math.cos(rad), math.sin(rad)

        num_passes = max(1, min(4, int(math.ceil(size_px))))

        highlight = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        highlight.fill(Qt.GlobalColor.transparent)
        shadow_img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        shadow_img.fill(Qt.GlobalColor.transparent)
        temp = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)

        per_alpha = 1.0 / num_passes

        for i in range(1, num_passes + 1):
            offset = i * size_px / num_passes

            # Outer highlight: shift composite toward light, then subtract
            # original → halo on the light side.
            temp.fill(Qt.GlobalColor.transparent)
            tp = QPainter(temp)
            tp.drawImage(
                QPointF(-shadow_dx * offset, -shadow_dy * offset), composite,
            )
            tp.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationOut,
            )
            tp.drawImage(0, 0, composite)
            tp.end()

            hp = QPainter(highlight)
            hp.setOpacity(per_alpha)
            hp.drawImage(0, 0, temp)
            hp.end()

            # Outer shadow: shift composite away from light, subtract original.
            temp.fill(Qt.GlobalColor.transparent)
            tp = QPainter(temp)
            tp.drawImage(
                QPointF(shadow_dx * offset, shadow_dy * offset), composite,
            )
            tp.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationOut,
            )
            tp.drawImage(0, 0, composite)
            tp.end()

            sp = QPainter(shadow_img)
            sp.setOpacity(per_alpha)
            sp.drawImage(0, 0, temp)
            sp.end()

        # Colorize
        hp = QPainter(highlight)
        hp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn,
        )
        hp.fillRect(
            highlight.rect(),
            QColor(self.bevel_highlight_color),  # type: ignore[attr-defined]
        )
        hp.end()

        sp = QPainter(shadow_img)
        sp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn,
        )
        sp.fillRect(
            shadow_img.rect(),
            QColor(self.bevel_shadow_color),  # type: ignore[attr-defined]
        )
        sp.end()

        depth = self.bevel_depth  # type: ignore[attr-defined]
        use_rectf = dst_w > 0

        painter.save()
        if use_rectf:
            src_rect = QRectF(highlight.rect())
            dst = QRectF(pos_x, pos_y, dst_w, dst_h)
            painter.setOpacity(depth * self.bevel_highlight_opacity)  # type: ignore[attr-defined]
            painter.drawImage(dst, highlight, src_rect)
            painter.setOpacity(depth * self.bevel_shadow_opacity)  # type: ignore[attr-defined]
            painter.drawImage(dst, shadow_img, src_rect)
        else:
            pt = QPointF(pos_x, pos_y)
            painter.setOpacity(depth * self.bevel_highlight_opacity)  # type: ignore[attr-defined]
            painter.drawImage(pt, highlight)
            painter.setOpacity(depth * self.bevel_shadow_opacity)  # type: ignore[attr-defined]
            painter.drawImage(pt, shadow_img)
        painter.restore()

    # -------------------------------------------------------------------------
    # Shared structure (texture bump) helpers
    # -------------------------------------------------------------------------

    def _apply_structure_to_composite(
        self,
        composite: QImage,
        zoom_scale: float = 1.0,
    ) -> QImage:
        """Apply structure texture bump mapping to composite.

        Uses a gradient-based emboss tile split into per-pixel highlight
        (white) and shadow (black) masks for a proper 3D lighting look.

        ``zoom_scale`` is the current world→screen pixel scale (i.e. the
        canvas zoom level).  Multiplied into the brush transform so the
        structure pattern stays the SAME SIZE IN WORLD COORDS as the
        user zooms in and out — without this the tile is pinned to
        screen pixels and the apparent pattern scale drifts with zoom.
        Pass 1.0 when the composite is already in world coords or when
        zoom is unknown (callers before the fix).

        Returns a NEW QImage (never modifies *composite* in place).
        Uses self.structure_pattern_id / structure_scale / structure_depth /
        structure_invert and self.bevel_angle for the emboss direction.
        """
        if not _HAS_NUMPY:
            return composite

        # Prefer the new pattern_id field; fall back to the legacy
        # texture_id field so pre-pattern-library projects keep rendering
        # Structure until the user re-picks via the new Pattern Manager.
        pattern_id = getattr(self, "structure_pattern_id", None)
        if not pattern_id:
            pattern_id = getattr(self, "structure_pattern_id", None)
        if not pattern_id:
            return composite

        depth = self.structure_depth  # type: ignore[attr-defined]
        if depth <= 0:
            return composite

        angle = getattr(self, "bevel_angle", 120.0)
        tile = _compute_emboss_tile(
            pattern_id,
            angle,
            self.structure_invert,  # type: ignore[attr-defined]
        )
        if tile is None:
            return composite

        w, h = composite.width(), composite.height()

        # --- 1. Tile the emboss map across composite dimensions ---
        structure = QImage(w, h, QImage.Format.Format_ARGB32)
        structure.fill(QColor(128, 128, 128, 255))
        sp = QPainter(structure)
        tile_pixmap = QPixmap.fromImage(tile)
        brush = QBrush(tile_pixmap)
        # Multiply user scale by zoom so the tile stays the SAME size
        # in world coords regardless of canvas zoom.  structure_scale
        # is interpreted in "world-units per tile pixel".
        scale = self.structure_scale * zoom_scale  # type: ignore[attr-defined]
        if abs(scale - 1.0) > 0.001:
            xf = QTransform()
            xf.scale(scale, scale)
            brush.setTransform(xf)
        sp.fillRect(structure.rect(), brush)
        sp.end()

        # --- 2. Extract emboss values and composite alpha via numpy ---
        s_ptr = structure.bits()
        s_arr = np.frombuffer(s_ptr, dtype=np.uint8).reshape(h, w, 4).copy()
        emboss = s_arr[:, :, 0].astype(np.float32)  # grayscale (all channels equal)

        comp_a = composite.convertToFormat(QImage.Format.Format_ARGB32)
        ca_ptr = comp_a.bits()
        ca_arr = np.frombuffer(ca_ptr, dtype=np.uint8).reshape(h, w, 4)
        comp_alpha = ca_arr[:, :, 3].astype(np.float32) / 255.0

        depth_factor = min(depth / 100.0, 1.0)

        # --- 3. Build highlight mask (white, alpha proportional to brightness above 128) ---
        hl_strength = np.maximum(emboss - 128.0, 0.0) / 127.0  # 0..1
        hl_alpha = np.clip(
            hl_strength * depth_factor * comp_alpha * 255.0, 0, 255
        ).astype(np.uint8)

        hi_arr = np.empty((h, w, 4), dtype=np.uint8)
        hi_arr[:, :, 0] = 255  # B
        hi_arr[:, :, 1] = 255  # G
        hi_arr[:, :, 2] = 255  # R
        hi_arr[:, :, 3] = hl_alpha
        hi_arr = np.ascontiguousarray(hi_arr)
        hi_img = QImage(
            hi_arr.data, w, h, w * 4, QImage.Format.Format_ARGB32
        ).copy()

        # --- 4. Build shadow mask (black, alpha proportional to darkness below 128) ---
        sh_strength = np.maximum(128.0 - emboss, 0.0) / 128.0  # 0..1
        sh_alpha = np.clip(
            sh_strength * depth_factor * comp_alpha * 255.0, 0, 255
        ).astype(np.uint8)

        sh_arr = np.zeros((h, w, 4), dtype=np.uint8)
        sh_arr[:, :, 3] = sh_alpha
        sh_arr = np.ascontiguousarray(sh_arr)
        sh_img = QImage(
            sh_arr.data, w, h, w * 4, QImage.Format.Format_ARGB32
        ).copy()

        # --- 5. Composite highlight + shadow onto result ---
        result = QImage(composite)  # copy preserves format
        rp = QPainter(result)
        rp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        rp.drawImage(0, 0, hi_img)
        rp.drawImage(0, 0, sh_img)
        rp.end()

        return result
