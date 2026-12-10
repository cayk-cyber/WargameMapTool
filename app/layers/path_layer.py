"""Path layer - lines drawn between adjacent hex centers (roads, trails, etc.)."""

from __future__ import annotations

import math
import random as _random

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QTransform,
    Qt,
)

from app.io.texture_cache import get_texture_image, get_texture_pixmap

from app.hex.hex_math import (
    HEX_DIRECTIONS,
    Hex,
    Layout,
    hex_edge_key,
    hex_to_pixel,
)
from app.layers.base_layer import Layer
from app.models.path_object import PathObject


_CAP_MAP = {
    "flat": Qt.PenCapStyle.FlatCap,
    "round": Qt.PenCapStyle.RoundCap,
    "square": Qt.PenCapStyle.SquareCap,
}


def _stable_hex_hash(q: int, r: int) -> int:
    """Deterministic hash for hex coordinates, independent of Python hash seed."""
    return ((q * 73856093) ^ (r * 19349663)) & 0x7FFFFFFF


def hex_endpoint_offset(
    q: int, r: int, amplitude: float,
) -> tuple[float, float]:
    """Return deterministic (dx, dy) world-space displacement for a hex center.

    The offset depends only on the hex coordinate, so all paths meeting at
    the same hex center will share the same displaced position, preserving
    connectivity.  Uses a stable hash (not Python's session-random hash).
    """
    if amplitude <= 0:
        return (0.0, 0.0)
    rng = _random.Random(_stable_hex_hash(q, r))
    angle = rng.uniform(0, 2 * math.pi)
    raw_mag = rng.gauss(0, 0.6)
    raw_mag = max(-1.5, min(1.5, raw_mag))
    radius = raw_mag * amplitude
    return (radius * math.cos(angle), radius * math.sin(angle))


class PathLayer(Layer):
    clip_to_grid = True

    @property
    def cacheable(self) -> bool:
        """Sharp lines mode: screen-res cache. Default: world-res cache."""
        return not Layer._sharp_lines

    def __init__(self, name: str = "Path (Center)"):
        super().__init__(name)
        # Dict keyed by canonical edge key: ((q_a, r_a), (q_b, r_b))
        self.paths: dict[tuple[tuple[int, int], tuple[int, int]], PathObject] = {}
        # QPainterPath cache: edge_key -> (params_tuple, QPainterPath)
        # Self-validating: only recomputed when path-relevant parameters change.
        self._path_cache: dict = {}
        # Keys hidden during interactive drag (set by tool, cleared on release)
        self._drag_hidden_keys: set = set()

        # Layer-level drop shadow
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"  # "outer" or "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0
        # Bevel / emboss (layer-level)
        self.bevel_enabled: bool = False
        self.bevel_type: str = "inner"             # "inner" | "outer"
        self.bevel_angle: float = 120.0
        self.bevel_size: float = 3.0
        self.bevel_depth: float = 0.5
        self.bevel_highlight_color: str = "#ffffff"
        self.bevel_highlight_opacity: float = 0.75
        self.bevel_shadow_color: str = "#000000"
        self.bevel_shadow_opacity: float = 0.75
        # Structure (texture bump-map applied inside the Bevel composite)
        self.structure_enabled: bool = False
        self.structure_pattern_id: str | None = None
        self.structure_scale: float = 1.0
        self.structure_depth: float = 50.0
        self.structure_invert: bool = False

        # When True, the paths are drawn AGAIN on top of the finished
        # Shadow / Bevel / Structure composite, so the visible stroke stays
        # clean and the layer-level effects only act as an outer halo
        # around the silhouette — not on the paint itself.  Inner shadow
        # / inner bevel / structure effects become invisible in this mode
        # (they get covered by the over-draw), by design.
        self.outline_above_effects: bool = False

    def add_path(self, obj: PathObject, bottom: bool = False) -> None:
        if bottom:
            self.paths = {obj.edge_key(): obj, **self.paths}
        else:
            self.paths[obj.edge_key()] = obj
        self.mark_dirty()

    def remove_path(self, obj: PathObject) -> None:
        key = obj.edge_key()
        self.paths.pop(key, None)
        self._path_cache.pop(key, None)
        self.mark_dirty()

    def get_path_at_edge(self, hex_a: Hex, hex_b: Hex) -> PathObject | None:
        key = hex_edge_key(hex_a, hex_b)
        return self.paths.get(key)

    def hit_test(
        self, world_x: float, world_y: float, layout: Layout, threshold: float = 8.0,
    ) -> PathObject | None:
        """Find the nearest path to a world point within threshold."""
        point = QPointF(world_x, world_y)
        for obj in self.paths.values():
            path = self._get_cached_path(layout, obj)
            if path.isEmpty():
                continue
            stroker = QPainterPathStroker()
            stroker.setWidth(max(obj.width, threshold * 2))
            stroked = stroker.createStroke(path)
            if stroked.contains(point):
                return obj
        return None

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        gfx = self._gfx_effects_enabled
        needs_composite = gfx and (
            self.shadow_enabled or self.bevel_enabled or self.structure_enabled
        )
        if not needs_composite:
            self._paint_content(painter, viewport_rect, layout)
            return
        composite, screen_tl, device_scale, display_w, display_h = self._build_shadow_composite(
            painter, viewport_rect, layout, self._paint_content
        )
        if composite is None:
            self._paint_content(painter, viewport_rect, layout)
            return

        display = composite
        if self.structure_enabled and self.structure_pattern_id:
            display = self._apply_structure_to_composite(
                composite, zoom_scale=device_scale,
            )

        painter.save()
        painter.resetTransform()
        sx, sy = screen_tl.x(), screen_tl.y()
        if self.shadow_enabled and self.shadow_type == "outer":
            self._paint_outer_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        if self.bevel_enabled and self.bevel_type == "outer":
            self._paint_outer_bevel(painter, composite, sx, sy, device_scale, dst_w=display_w, dst_h=display_h)
        self._blit_composite(painter, screen_tl, display, display_w, display_h)
        if self.bevel_enabled and self.bevel_type == "inner":
            self._paint_inner_bevel(painter, composite, sx, sy, device_scale, dst_w=display_w, dst_h=display_h)
        if self.shadow_enabled and self.shadow_type == "inner":
            self._paint_inner_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        painter.restore()

        # When outline_above_effects is on, re-draw the complete path content
        # on top of all effects so the strokes themselves stay crisp.  The
        # finished composite below provides the Shadow / Bevel silhouette
        # halo; inner effects (inner shadow / inner bevel / structure) get
        # intentionally covered by this over-draw.
        if self.outline_above_effects:
            self._paint_content(painter, viewport_rect, layout)

    def _paint_content(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        margin = layout.size_x * 2
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        # Collect visible paths and pre-compute QPainterPaths
        hidden = self._drag_hidden_keys
        visible: list[tuple[PathObject, QPainterPath]] = []
        for obj in self.paths.values():
            if hidden and obj.edge_key() in hidden:
                continue
            cx_a, cy_a = hex_to_pixel(layout, obj.hex_a())
            cx_b, cy_b = hex_to_pixel(layout, obj.hex_b())
            mid_x = (cx_a + cx_b) / 2
            mid_y = (cy_a + cy_b) / 2
            if not expanded.contains(QPointF(mid_x, mid_y)):
                continue
            path = self._get_cached_path(layout, obj)
            if not path.isEmpty():
                visible.append((obj, path))

        # Four-pass rendering: bg3 (bottom-most) → bg2 → bg (middle) → fg (top).
        # Passes are separated so one path's background never covers another
        # path's foreground.

        # Pass -1: All THIRD background paths (very bottom)
        for obj, path in visible:
            if not getattr(obj, "bg3_enabled", False):
                continue
            painter.save()
            bg3_opacity = float(getattr(obj, "bg3_opacity", 1.0))
            if bg3_opacity < 1.0:
                painter.setOpacity(bg3_opacity)
            bg3_use_ring = (
                bool(getattr(obj, "bg3_as_ring", False))
                and getattr(obj, "bg3_line_type", "solid") == "solid"
                and not getattr(obj, "bg3_texture_id", "")
                and not (obj.random and obj.random_jitter > 0)
                and float(getattr(obj, "bg3_hardness", 1.0)) >= 0.99
            )
            if bg3_use_ring:
                self._draw_bg_ring(
                    painter, path,
                    float(getattr(obj, "bg3_width", obj.bg_width)),
                    float(obj.width),
                    QColor(getattr(obj, "bg3_color", obj.bg_color)),
                    getattr(obj, "bg3_dash_cap", "flat"),
                )
                painter.restore()
                continue
            bg3_line_type_ = getattr(obj, "bg3_line_type", "solid")
            if obj.random and obj.random_jitter > 0:
                self._draw_path_with_jitter(
                    painter, path,
                    float(getattr(obj, "bg3_width", obj.bg_width)),
                    QColor(getattr(obj, "bg3_color", obj.bg_color)),
                    obj.random_jitter, obj.random_seed,
                )
            elif bg3_line_type_ == "dashed":
                bg3_pen = self._make_pen(
                    getattr(obj, "bg3_color", obj.bg_color),
                    float(getattr(obj, "bg3_width", obj.bg_width)),
                    "solid", 0.0, 0.0,
                    getattr(obj, "bg3_texture_id", ""),
                    float(getattr(obj, "bg3_texture_zoom", 1.0)),
                    float(getattr(obj, "bg3_texture_rotation", 0.0)),
                    getattr(obj, "bg3_dash_cap", "flat"),
                )
                self._draw_dashed_along_path(
                    painter, path, bg3_pen,
                    float(getattr(obj, "bg3_dash_length", 6.0)),
                    float(getattr(obj, "bg3_gap_length", 4.0)),
                )
            elif bg3_line_type_ == "dotted":
                bg3_pen = self._make_pen(
                    getattr(obj, "bg3_color", obj.bg_color),
                    float(getattr(obj, "bg3_width", obj.bg_width)),
                    "solid", 0.0, 0.0,
                    getattr(obj, "bg3_texture_id", ""),
                    float(getattr(obj, "bg3_texture_zoom", 1.0)),
                    float(getattr(obj, "bg3_texture_rotation", 0.0)),
                    getattr(obj, "bg3_dash_cap", "flat"),
                )
                self._draw_dotted_along_path(
                    painter, path, bg3_pen,
                    float(getattr(obj, "bg3_width", obj.bg_width)),
                    float(getattr(obj, "bg3_gap_length", 4.0)),
                )
            else:
                bg3_pen = self._make_pen(
                    getattr(obj, "bg3_color", obj.bg_color),
                    float(getattr(obj, "bg3_width", obj.bg_width)),
                    bg3_line_type_,
                    float(getattr(obj, "bg3_dash_length", 6.0)),
                    float(getattr(obj, "bg3_gap_length", 4.0)),
                    getattr(obj, "bg3_texture_id", ""),
                    float(getattr(obj, "bg3_texture_zoom", 1.0)),
                    float(getattr(obj, "bg3_texture_rotation", 0.0)),
                    getattr(obj, "bg3_dash_cap", "flat"),
                )
                self._draw_soft_stroke(
                    painter, path, bg3_pen,
                    float(getattr(obj, "bg3_hardness", 1.0)),
                    cache_obj=obj, cache_slot="bg3",
                )
                # Endpoint junction disks — identical idiom to bg / bg2.
                bg3_line_type = getattr(obj, "bg3_line_type", "solid")
                bg3_tex = getattr(obj, "bg3_texture_id", "")
                if bg3_line_type == "solid":
                    r = float(getattr(obj, "bg3_width", obj.bg_width)) / 2.0
                    bg3_hard = float(getattr(obj, "bg3_hardness", 1.0))
                    bg3_col = QColor(getattr(obj, "bg3_color", obj.bg_color))
                    if bg3_tex:
                        bg3_pm = get_texture_pixmap(bg3_tex)
                        bg3_brush = None
                        if bg3_pm is not None:
                            bg3_brush = QBrush(bg3_pm)
                            brush_xf = QTransform()
                            bg3_rot = float(getattr(obj, "bg3_texture_rotation", 0.0))
                            bg3_zoom = float(getattr(obj, "bg3_texture_zoom", 1.0))
                            if bg3_rot != 0.0:
                                brush_xf.rotate(bg3_rot)
                            if bg3_zoom != 1.0:
                                brush_xf.scale(bg3_zoom, bg3_zoom)
                            bg3_brush.setTransform(brush_xf)
                    else:
                        bg3_brush = QBrush(bg3_col)
                    if bg3_brush is not None:
                        p0 = path.pointAtPercent(0.0)
                        p1 = path.pointAtPercent(1.0)
                        if bg3_hard >= 0.99:
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(bg3_brush)
                            painter.drawEllipse(p0, r, r)
                            painter.drawEllipse(p1, r, r)
                        else:
                            from PySide6.QtGui import QPainterPath as _QPainterPath
                            from PySide6.QtCore import QRectF as _QRectF
                            disk_path = _QPainterPath()
                            disk_path.addEllipse(_QRectF(p0.x() - r, p0.y() - r, r*2, r*2))
                            disk_path.addEllipse(_QRectF(p1.x() - r, p1.y() - r, r*2, r*2))
                            self._draw_soft_fill(
                                painter, disk_path, bg3_brush,
                                bg3_hard, feather_px=r,
                            )
            painter.restore()

        # Pass 0: All SECOND background paths (between bg3 and bg)
        for obj, path in visible:
            if not getattr(obj, "bg2_enabled", False):
                continue
            painter.save()
            bg2_opacity = float(getattr(obj, "bg2_opacity", 1.0))
            if bg2_opacity < 1.0:
                painter.setOpacity(bg2_opacity)
            # Ring mode: draw bg2 as a ring (bg2 stroke minus fg stroke)
            # so a semi-transparent main line doesn't leak the bg2 color.
            # Only supported for the common case: solid line, no texture,
            # no jitter, hard edge.  Other combinations fall through to
            # the regular pass below.
            bg2_use_ring = (
                bool(getattr(obj, "bg2_as_ring", False))
                and getattr(obj, "bg2_line_type", "solid") == "solid"
                and not getattr(obj, "bg2_texture_id", "")
                and not (obj.random and obj.random_jitter > 0)
                and float(getattr(obj, "bg2_hardness", 1.0)) >= 0.99
            )
            if bg2_use_ring:
                self._draw_bg_ring(
                    painter, path,
                    float(getattr(obj, "bg2_width", obj.bg_width)),
                    float(obj.width),
                    QColor(getattr(obj, "bg2_color", obj.bg_color)),
                    getattr(obj, "bg2_dash_cap", "flat"),
                )
                painter.restore()
                continue
            bg2_line_type_ = getattr(obj, "bg2_line_type", "solid")
            if obj.random and obj.random_jitter > 0:
                self._draw_path_with_jitter(
                    painter, path,
                    float(getattr(obj, "bg2_width", obj.bg_width)),
                    QColor(getattr(obj, "bg2_color", obj.bg_color)),
                    obj.random_jitter, obj.random_seed,
                )
            elif bg2_line_type_ == "dashed":
                bg2_pen = self._make_pen(
                    getattr(obj, "bg2_color", obj.bg_color),
                    float(getattr(obj, "bg2_width", obj.bg_width)),
                    "solid", 0.0, 0.0,
                    getattr(obj, "bg2_texture_id", ""),
                    float(getattr(obj, "bg2_texture_zoom", 1.0)),
                    float(getattr(obj, "bg2_texture_rotation", 0.0)),
                    getattr(obj, "bg2_dash_cap", "flat"),
                )
                self._draw_dashed_along_path(
                    painter, path, bg2_pen,
                    float(getattr(obj, "bg2_dash_length", 6.0)),
                    float(getattr(obj, "bg2_gap_length", 4.0)),
                )
            elif bg2_line_type_ == "dotted":
                bg2_pen = self._make_pen(
                    getattr(obj, "bg2_color", obj.bg_color),
                    float(getattr(obj, "bg2_width", obj.bg_width)),
                    "solid", 0.0, 0.0,
                    getattr(obj, "bg2_texture_id", ""),
                    float(getattr(obj, "bg2_texture_zoom", 1.0)),
                    float(getattr(obj, "bg2_texture_rotation", 0.0)),
                    getattr(obj, "bg2_dash_cap", "flat"),
                )
                self._draw_dotted_along_path(
                    painter, path, bg2_pen,
                    float(getattr(obj, "bg2_width", obj.bg_width)),
                    float(getattr(obj, "bg2_gap_length", 4.0)),
                )
            else:
                bg2_pen = self._make_pen(
                    getattr(obj, "bg2_color", obj.bg_color),
                    float(getattr(obj, "bg2_width", obj.bg_width)),
                    bg2_line_type_,
                    float(getattr(obj, "bg2_dash_length", 6.0)),
                    float(getattr(obj, "bg2_gap_length", 4.0)),
                    getattr(obj, "bg2_texture_id", ""),
                    float(getattr(obj, "bg2_texture_zoom", 1.0)),
                    float(getattr(obj, "bg2_texture_rotation", 0.0)),
                    getattr(obj, "bg2_dash_cap", "flat"),
                )
                self._draw_soft_stroke(
                    painter, path, bg2_pen,
                    float(getattr(obj, "bg2_hardness", 1.0)),
                    cache_obj=obj, cache_slot="bg2",
                )
                # Endpoint junction disks — identical idiom to the
                # main / bg pass (always for solid, cap-agnostic).
                bg2_line_type = getattr(obj, "bg2_line_type", "solid")
                bg2_tex = getattr(obj, "bg2_texture_id", "")
                if bg2_line_type == "solid":
                    r = float(getattr(obj, "bg2_width", obj.bg_width)) / 2.0
                    bg2_hard = float(getattr(obj, "bg2_hardness", 1.0))
                    bg2_col = QColor(getattr(obj, "bg2_color", obj.bg_color))
                    if bg2_tex:
                        bg2_pm = get_texture_pixmap(bg2_tex)
                        bg2_brush = None
                        if bg2_pm is not None:
                            bg2_brush = QBrush(bg2_pm)
                            brush_xf = QTransform()
                            bg2_rot = float(getattr(obj, "bg2_texture_rotation", 0.0))
                            bg2_zoom = float(getattr(obj, "bg2_texture_zoom", 1.0))
                            if bg2_rot != 0.0:
                                brush_xf.rotate(bg2_rot)
                            if bg2_zoom != 1.0:
                                brush_xf.scale(bg2_zoom, bg2_zoom)
                            bg2_brush.setTransform(brush_xf)
                    else:
                        bg2_brush = QBrush(bg2_col)
                    if bg2_brush is not None:
                        p0 = path.pointAtPercent(0.0)
                        p1 = path.pointAtPercent(1.0)
                        if bg2_hard >= 0.99:
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(bg2_brush)
                            painter.drawEllipse(p0, r, r)
                            painter.drawEllipse(p1, r, r)
                        else:
                            from PySide6.QtGui import QPainterPath as _QPainterPath
                            from PySide6.QtCore import QRectF as _QRectF
                            disk_path = _QPainterPath()
                            disk_path.addEllipse(_QRectF(p0.x() - r, p0.y() - r, r*2, r*2))
                            disk_path.addEllipse(_QRectF(p1.x() - r, p1.y() - r, r*2, r*2))
                            self._draw_soft_fill(
                                painter, disk_path, bg2_brush,
                                bg2_hard, feather_px=r,
                            )
            painter.restore()

        # Pass 1: All background paths
        for obj, path in visible:
            if not obj.bg_enabled:
                continue
            painter.save()
            if obj.bg_opacity < 1.0:
                painter.setOpacity(obj.bg_opacity)
            # Ring mode: draw bg as a ring (bg stroke minus fg stroke) so
            # a semi-transparent main line doesn't leak the bg color.
            bg_use_ring = (
                bool(getattr(obj, "bg_as_ring", False))
                and obj.bg_line_type == "solid"
                and not obj.bg_texture_id
                and not (obj.random and obj.random_jitter > 0)
                and float(getattr(obj, "bg_hardness", 1.0)) >= 0.99
            )
            if bg_use_ring:
                self._draw_bg_ring(
                    painter, path,
                    float(obj.bg_width),
                    float(obj.width),
                    QColor(obj.bg_color),
                    obj.bg_dash_cap,
                )
                painter.restore()
                continue
            if obj.random and obj.random_jitter > 0:
                # Mirror the foreground jitter rendering so bg and fg vary together.
                self._draw_path_with_jitter(
                    painter, path, obj.bg_width, QColor(obj.bg_color),
                    obj.random_jitter, obj.random_seed,
                )
            elif obj.bg_line_type == "dashed":
                pen = self._make_pen(
                    obj.bg_color, obj.bg_width, "solid", 0.0, 0.0,
                    obj.bg_texture_id, obj.bg_texture_zoom,
                    obj.bg_texture_rotation, obj.bg_dash_cap,
                )
                self._draw_dashed_along_path(
                    painter, path, pen,
                    float(obj.bg_dash_length), float(obj.bg_gap_length),
                )
            elif obj.bg_line_type == "dotted":
                pen = self._make_pen(
                    obj.bg_color, obj.bg_width, "solid", 0.0, 0.0,
                    obj.bg_texture_id, obj.bg_texture_zoom,
                    obj.bg_texture_rotation, obj.bg_dash_cap,
                )
                self._draw_dotted_along_path(
                    painter, path, pen,
                    float(obj.bg_width), float(obj.bg_gap_length),
                )
            else:
                pen = self._make_pen(
                    obj.bg_color, obj.bg_width, obj.bg_line_type,
                    obj.bg_dash_length, obj.bg_gap_length,
                    obj.bg_texture_id, obj.bg_texture_zoom, obj.bg_texture_rotation,
                    obj.bg_dash_cap,
                )
                # Soft outer-edge halo when bg_hardness < 1.0.
                self._draw_soft_stroke(
                    painter, path, pen,
                    float(getattr(obj, "bg_hardness", 1.0)),
                    cache_obj=obj, cache_slot="bg",
                )
                # Endpoint junction disks — same idiom as the main (fg)
                # pass below.  Segments from this layer are distinct
                # QPainterPath objects, so caps alone cannot form a
                # mitered JOIN when two segments meet at a hex-centre
                # vertex at a non-straight angle.  A filled disk at
                # each endpoint eliminates the inner-side gap regardless
                # of the chosen cap style — Main and BG must use the
                # same rule here, otherwise one looks rounded and the
                # other angular at junctions (user-reported bug).
                # Solid line type only; dashed / dotted keep their gaps.
                if obj.bg_line_type == "solid":
                    r = obj.bg_width / 2.0
                    bg_hard = float(getattr(obj, "bg_hardness", 1.0))
                    if obj.bg_texture_id:
                        bg_pm = get_texture_pixmap(obj.bg_texture_id)
                        bg_brush = None
                        if bg_pm is not None:
                            bg_brush = QBrush(bg_pm)
                            brush_xf = QTransform()
                            if obj.bg_texture_rotation != 0.0:
                                brush_xf.rotate(obj.bg_texture_rotation)
                            if obj.bg_texture_zoom != 1.0:
                                brush_xf.scale(obj.bg_texture_zoom, obj.bg_texture_zoom)
                            bg_brush.setTransform(brush_xf)
                    else:
                        bg_brush = QBrush(QColor(obj.bg_color))
                    if bg_brush is not None:
                        p0 = path.pointAtPercent(0.0)
                        p1 = path.pointAtPercent(1.0)
                        if bg_hard >= 0.99:
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(bg_brush)
                            painter.drawEllipse(p0, r, r)
                            painter.drawEllipse(p1, r, r)
                        else:
                            # Soft disks matching the feathered stroke edge.
                            from PySide6.QtGui import QPainterPath as _QPainterPath
                            from PySide6.QtCore import QRectF as _QRectF
                            disk_path = _QPainterPath()
                            disk_path.addEllipse(
                                _QRectF(p0.x() - r, p0.y() - r, r * 2, r * 2),
                            )
                            disk_path.addEllipse(
                                _QRectF(p1.x() - r, p1.y() - r, r * 2, r * 2),
                            )
                            self._draw_soft_fill(
                                painter, disk_path, bg_brush,
                                bg_hard, feather_px=r,
                            )
            painter.restore()

        # Pass 2: All foreground paths (on top of all backgrounds)
        for obj, path in visible:
            painter.save()
            if obj.opacity < 1.0:
                painter.setOpacity(obj.opacity)
            if obj.random and obj.random_jitter > 0:
                if obj.texture_id:
                    pm = get_texture_pixmap(obj.texture_id)
                    if pm is not None:
                        brush = QBrush(pm)
                        brush_xf = QTransform()
                        if obj.texture_rotation != 0.0:
                            brush_xf.rotate(obj.texture_rotation)
                        if obj.texture_zoom != 1.0:
                            brush_xf.scale(obj.texture_zoom, obj.texture_zoom)
                        brush.setTransform(brush_xf)
                        self._draw_textured_path_with_jitter(
                            painter, path, obj.width, brush,
                            obj.random_jitter, obj.random_seed,
                        )
                    else:
                        self._draw_path_with_jitter(
                            painter, path, obj.width, QColor(obj.color),
                            obj.random_jitter, obj.random_seed,
                        )
                else:
                    self._draw_path_with_jitter(
                        painter, path, obj.width, QColor(obj.color),
                        obj.random_jitter, obj.random_seed,
                    )
            elif obj.line_type == "dashed":
                # Dashed: manual per-dash rendering to avoid the
                # CustomDashLine "blob" artefact in sharp curves.
                pen = self._make_pen(
                    obj.color, obj.width, "solid", 0.0, 0.0,
                    obj.texture_id, obj.texture_zoom, obj.texture_rotation,
                    obj.dash_cap,
                )
                self._draw_dashed_along_path(
                    painter, path, pen,
                    float(obj.dash_length), float(obj.gap_length),
                )
            elif obj.line_type == "dotted":
                pen = self._make_pen(
                    obj.color, obj.width, "solid", 0.0, 0.0,
                    obj.texture_id, obj.texture_zoom, obj.texture_rotation,
                    obj.dash_cap,
                )
                self._draw_dotted_along_path(
                    painter, path, pen,
                    float(obj.width), float(obj.gap_length),
                )
            else:
                pen = self._make_pen(
                    obj.color, obj.width, obj.line_type,
                    obj.dash_length, obj.gap_length,
                    obj.texture_id, obj.texture_zoom, obj.texture_rotation,
                    obj.dash_cap,
                )
                # Soft outer-edge halo when hardness < 1.0.
                self._draw_soft_stroke(
                    painter, path, pen,
                    float(getattr(obj, "hardness", 1.0)),
                    cache_obj=obj, cache_slot="fg",
                )
                # Endpoint junction disks: segments from this layer are
                # distinct QPainterPath objects, so round / flat caps
                # cannot form a mitered JOIN when two segments meet at a
                # hex-centre vertex at a non-straight angle — the inner
                # side of the angle stays open as a visible gap.  Fill it
                # with a disk of radius = width/2 placed at each
                # endpoint.  Mirrors the existing BG disk patch idiom.
                # Solid lines only (dashed / dotted / hatch purposely
                # keep their gaps at the ends).
                if obj.line_type == "solid":
                    r = obj.width / 2.0
                    fg_hard = float(getattr(obj, "hardness", 1.0))
                    if obj.texture_id:
                        tex_pm = get_texture_pixmap(obj.texture_id)
                        fg_brush = None
                        if tex_pm is not None:
                            fg_brush = QBrush(tex_pm)
                            brush_xf = QTransform()
                            if obj.texture_rotation != 0.0:
                                brush_xf.rotate(obj.texture_rotation)
                            if obj.texture_zoom != 1.0:
                                brush_xf.scale(obj.texture_zoom, obj.texture_zoom)
                            fg_brush.setTransform(brush_xf)
                    else:
                        fg_brush = QBrush(QColor(obj.color))
                    if fg_brush is not None:
                        p0 = path.pointAtPercent(0.0)
                        p1 = path.pointAtPercent(1.0)
                        if fg_hard >= 0.99:
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(fg_brush)
                            painter.drawEllipse(p0, r, r)
                            painter.drawEllipse(p1, r, r)
                        else:
                            # Soft disks matching the stroke's feathered
                            # edge — build one QPainterPath with both
                            # circles and use the shared soft-fill helper.
                            from PySide6.QtGui import QPainterPath as _QPainterPath
                            from PySide6.QtCore import QRectF as _QRectF
                            disk_path = _QPainterPath()
                            disk_path.addEllipse(
                                _QRectF(p0.x() - r, p0.y() - r, r * 2, r * 2),
                            )
                            disk_path.addEllipse(
                                _QRectF(p1.x() - r, p1.y() - r, r * 2, r * 2),
                            )
                            self._draw_soft_fill(
                                painter, disk_path, fg_brush,
                                fg_hard, feather_px=r,
                            )
            painter.restore()

    @staticmethod
    def _draw_bg_ring(
        painter: QPainter, path: QPainterPath,
        bg_width: float, fg_width: float,
        color: QColor, cap_style_name: str = "flat",
    ) -> None:
        """Render a background stroke as a RING: outer bg stroke minus the
        inner main-line stroke.  Used when the user enables ``bg_as_ring`` /
        ``bg2_as_ring`` so a semi-transparent main line never reveals the
        full-opacity background path underneath — only the exposed band
        remains visible.
        """
        cap_map = {
            "flat": Qt.PenCapStyle.FlatCap,
            "round": Qt.PenCapStyle.RoundCap,
            "square": Qt.PenCapStyle.SquareCap,
        }
        cap = cap_map.get(cap_style_name, Qt.PenCapStyle.FlatCap)
        outer_stroker = QPainterPathStroker()
        outer_stroker.setWidth(max(0.01, bg_width))
        outer_stroker.setCapStyle(cap)
        outer_stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        outer = outer_stroker.createStroke(path)
        inner_stroker = QPainterPathStroker()
        inner_stroker.setWidth(max(0.01, fg_width))
        inner_stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        inner_stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        inner = inner_stroker.createStroke(path)
        ring = outer.subtracted(inner)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(ring)

    @staticmethod
    def _make_pen(
        color: str, width: float, line_type: str,
        dash_length: float, gap_length: float,
        texture_id: str = "", texture_zoom: float = 1.0,
        texture_rotation: float = 0.0,
        dash_cap: str = "flat",
    ) -> QPen:
        """Create a QPen with the specified line type and optional texture."""
        # Build brush: textured or solid color
        if texture_id:
            pm = get_texture_pixmap(texture_id)
            if pm is not None:
                brush = QBrush(pm)
                brush_xf = QTransform()
                if texture_rotation != 0.0:
                    brush_xf.rotate(texture_rotation)
                if texture_zoom != 1.0:
                    brush_xf.scale(texture_zoom, texture_zoom)
                brush.setTransform(brush_xf)
                pen = QPen(brush, width)
            else:
                pen = QPen(QColor(color), width)
        else:
            pen = QPen(QColor(color), width)

        cap = _CAP_MAP.get(dash_cap, Qt.PenCapStyle.FlatCap)
        pen.setCapStyle(cap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        if line_type == "dashed":
            pw = max(width, 0.5)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([dash_length / pw, gap_length / pw])
        elif line_type == "dotted":
            pw = max(width, 0.5)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.1, gap_length / pw])

        return pen

    @staticmethod
    def _draw_path_with_jitter(
        painter: QPainter, path: QPainterPath,
        base_width: float, color: QColor, jitter: float, seed: int,
        width_offset: float = 0.0, num_segments: int = 30,
    ) -> None:
        """Draw a path with varying width (jitter modulates line thickness).

        Args:
            num_segments: Ignored; computed adaptively from path length.
        """
        if path.isEmpty() or path.length() == 0:
            return

        # Adaptive segment count: 1 segment per 10 world pixels, clamped to [5, 30]
        path_len = path.length()
        num_segments = max(5, min(30, int(path_len / 10)))

        rng = _random.Random(seed + 77777)

        raw = []
        for _ in range(num_segments + 1):
            noise = rng.gauss(0, jitter)
            w = base_width + noise
            raw.append(w)

        min_w = base_width * 0.15
        raw = [max(min_w, w) for w in raw]

        widths = list(raw)
        for i in range(1, len(widths) - 1):
            widths[i] = (raw[i - 1] + raw[i] + raw[i + 1]) / 3.0

        painter.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(num_segments):
            t0 = i / num_segments
            t1 = (i + 1) / num_segments
            p0 = path.pointAtPercent(t0)
            p1 = path.pointAtPercent(t1)
            w = (widths[i] + widths[i + 1]) / 2.0 + width_offset
            pen = QPen(color, max(w, 0.5))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(p0, p1)

    @staticmethod
    def _draw_textured_path_with_jitter(
        painter: QPainter, path: QPainterPath,
        base_width: float, brush: QBrush, jitter: float, seed: int,
        width_offset: float = 0.0, num_segments: int = 30,
    ) -> None:
        """Draw a textured path with varying width (jitter modulates thickness).

        Args:
            num_segments: Ignored; computed adaptively from path length.
        """
        if path.isEmpty() or path.length() == 0:
            return

        # Adaptive segment count: 1 segment per 10 world pixels, clamped to [5, 30]
        path_len = path.length()
        num_segments = max(5, min(30, int(path_len / 10)))

        rng = _random.Random(seed + 77777)

        raw = []
        for _ in range(num_segments + 1):
            raw.append(base_width + rng.gauss(0, jitter))
        min_w = base_width * 0.15
        raw = [max(min_w, w) for w in raw]
        widths = list(raw)
        for i in range(1, len(widths) - 1):
            widths[i] = (raw[i - 1] + raw[i] + raw[i + 1]) / 3.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(brush)
        stroker = QPainterPathStroker()
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        for i in range(num_segments):
            t0 = i / num_segments
            t1 = (i + 1) / num_segments
            p0 = path.pointAtPercent(t0)
            p1 = path.pointAtPercent(t1)
            w = (widths[i] + widths[i + 1]) / 2.0 + width_offset
            w = max(w, 0.5)

            seg = QPainterPath()
            seg.moveTo(p0)
            seg.lineTo(p1)
            stroker.setWidth(w)
            painter.drawPath(stroker.createStroke(seg))

    def _find_direction(self, obj: PathObject) -> int | None:
        """Find the direction index from hex_a to hex_b."""
        dq = obj.hex_b_q - obj.hex_a_q
        dr = obj.hex_b_r - obj.hex_a_r
        for d in range(6):
            if HEX_DIRECTIONS[d].q == dq and HEX_DIRECTIONS[d].r == dr:
                return d
        return None

    def _get_cached_path(self, layout: Layout, obj: PathObject) -> QPainterPath:
        """Return a cached QPainterPath, recomputing only when any parameter changes.

        The cache is self-validating: each entry stores a params-tuple alongside the
        path. If params match the current object state the cached path is returned
        directly, so only the one object being dragged is recomputed each frame.
        """
        cache_key = (
            layout.size_x, layout.size_y,
            obj.hex_a_q, obj.hex_a_r, obj.hex_b_q, obj.hex_b_r,
            obj.ep_a[0], obj.ep_a[1], obj.ep_b[0], obj.ep_b[1],
            obj.ip_a[0], obj.ip_a[1], obj.ip_b[0], obj.ip_b[1],
            tuple(obj.control_points),
            obj.random, obj.random_seed,
            obj.random_amplitude, obj.random_distance, obj.random_endpoint, obj.random_offset,
        )
        obj_key = obj.edge_key()
        entry = self._path_cache.get(obj_key)
        if entry is not None and entry[0] == cache_key:
            return entry[1]
        path = self._compute_path(layout, obj)
        self._path_cache[obj_key] = (cache_key, path)
        return path

    def _compute_path(self, layout: Layout, obj: PathObject) -> QPainterPath:
        """Compute the full QPainterPath for a path segment between two hex centers."""
        direction = self._find_direction(obj)
        if direction is None:
            return QPainterPath()

        # Get hex center pixel positions
        c1x, c1y = hex_to_pixel(layout, obj.hex_a())
        c2x, c2y = hex_to_pixel(layout, obj.hex_b())

        # Direction vector and perpendicular
        dx = c2x - c1x
        dy = c2y - c1y
        seg_len = math.hypot(dx, dy)
        if seg_len == 0:
            return QPainterPath()

        # Perpendicular (based on original hex centers, used for random offsets)
        perp_x, perp_y = -dy / seg_len, dx / seg_len

        # Start and end points (may be displaced by random endpoint)
        # Uses hex-coordinate-based displacement so adjacent paths connect
        start_x, start_y = c1x, c1y
        end_x, end_y = c2x, c2y

        if obj.random and obj.random_endpoint > 0:
            s_dx, s_dy = hex_endpoint_offset(
                obj.hex_a_q, obj.hex_a_r, obj.random_endpoint,
            )
            e_dx, e_dy = hex_endpoint_offset(
                obj.hex_b_q, obj.hex_b_r, obj.random_endpoint,
            )
            start_x += s_dx
            start_y += s_dy
            end_x += e_dx
            end_y += e_dy

        # Recompute tangent from (possibly displaced) endpoints
        ex = end_x - start_x
        ey = end_y - start_y
        elen = math.hypot(ex, ey)
        if elen > 0:
            tx, ty = ex / elen, ey / elen
        else:
            tx, ty = dx / seg_len, dy / seg_len

        # Build point list from control points
        # t-positions may be randomized by distance parameter
        t_positions = obj.cp_t_positions()
        points: list[tuple[float, float]] = []
        num_cp = len(obj.control_points)
        for i in range(num_cp):
            if i == 0:
                # Endpoint A: 2D free offset (ep_a) from start base
                points.append((start_x + obj.ep_a[0], start_y + obj.ep_a[1]))
            elif i == num_cp - 1:
                # Endpoint B: 2D free offset (ep_b) from end base
                points.append((end_x + obj.ep_b[0], end_y + obj.ep_b[1]))
            else:
                t = t_positions[i]
                base_x = start_x + ex * t
                base_y = start_y + ey * t
                # Each inner CP gets an independent random perpendicular offset
                # (seed varies per control point index so ip_a and ip_b differ)
                if obj.random_offset != 0.0:
                    rng = _random.Random(obj.random_seed + 11111 * i)
                    off = rng.uniform(-obj.random_offset, obj.random_offset)
                    base_x += perp_x * off
                    base_y += perp_y * off
                # Inner points use free 2D offsets (ip_a at i=1, ip_b at i=2)
                ip = obj.ip_a if i == 1 else obj.ip_b
                points.append((base_x + ip[0], base_y + ip[1]))

        # Add random waviness if enabled
        if obj.random and obj.random_amplitude > 0:
            points = self._add_random_waviness(
                points, obj.random_seed, obj.random_amplitude,
                perp_x, perp_y,
            )

        # Force endpoint tangents along the straight hex-center direction so that
        # paths always depart from / arrive at the hex center in a predictable direction.
        # This prevents jagged kinks where two paths meet at a shared hex center.
        return self._catmull_rom_path(points, entry_tangent=(tx, ty), exit_tangent=(tx, ty))

    @staticmethod
    def _add_random_waviness(
        base_points: list[tuple[float, float]],
        seed: int,
        amplitude: float,
        perp_x: float,
        perp_y: float,
    ) -> list[tuple[float, float]]:
        """Add road-style random waviness between base points.

        Uses a smoothed random walk to produce broad, organic S-curves
        suitable for roads — distinct from the more jagged meandering
        used for rivers in hexside layers.  A gentle fade-out envelope
        near the start and end ensures smooth connections at hex centers.
        """
        rng = _random.Random(seed)
        n_segments = len(base_points) - 1
        if n_segments < 1:
            return list(base_points)

        pts_per_seg = 5
        total_pts = n_segments * pts_per_seg

        # Random walk with gentle mean reversion for pronounced curves
        amp_offsets: list[float] = []
        current = 0.0
        for _ in range(total_pts):
            current += rng.gauss(0, amplitude * 1.2)
            current *= 0.7  # Gentle mean reversion — allows bigger excursions
            current = max(-amplitude * 3.5, min(amplitude * 3.5, current))
            amp_offsets.append(current)

        # Single smoothing pass — removes micro-jitter but preserves broad shape
        smoothed = list(amp_offsets)
        for j in range(1, len(amp_offsets) - 1):
            smoothed[j] = (amp_offsets[j - 1] + amp_offsets[j] + amp_offsets[j + 1]) / 3
        amp_offsets = smoothed

        # Build interpolated result with gentle fade-out at endpoints
        result: list[tuple[float, float]] = []
        idx = 0
        total_interp = n_segments * pts_per_seg
        for i in range(n_segments):
            x1, y1 = base_points[i]
            x2, y2 = base_points[i + 1]
            result.append((x1, y1))

            for j in range(pts_per_seg):
                t = (j + 1) / (pts_per_seg + 1)
                mx = x1 + (x2 - x1) * t
                my = y1 + (y2 - y1) * t

                # Gentle fade: ramp from 0 at endpoints to 1 quickly
                # Only the first/last ~10% are faded (not 25% like before)
                global_t = (idx + 0.5) / total_interp
                fade = min(global_t * 8.0, (1.0 - global_t) * 8.0, 1.0)
                fade = fade * fade * (3.0 - 2.0 * fade)  # cubic ease

                off = amp_offsets[idx] * fade
                idx += 1
                result.append((mx + perp_x * off, my + perp_y * off))

        result.append(base_points[-1])
        return result

    @staticmethod
    def _catmull_rom_path(
        points: list[tuple[float, float]],
        entry_tangent: tuple[float, float] | None = None,
        exit_tangent: tuple[float, float] | None = None,
    ) -> QPainterPath:
        """Build a road-like smooth path through all control points with no S-curves.

        Uses local angle-bisector tangents: the direction at each interior point
        is the bisector of the incoming and outgoing segment unit vectors.  Handles
        are scaled by TENSION * segment_length so they stay within the segment's
        bounds.  Both handles are clamped to the forward half-plane, which
        mathematically prevents S-curves (direction reversals between any two
        consecutive control points).  C1 continuity is preserved because the same
        bisector direction is computed from both adjacent segments.

        ``entry_tangent`` / ``exit_tangent``: optional forced unit tangent vectors at
        the first / last point.  When supplied they override the default "along first/
        last segment" fallback.  Pass the straight hex-center direction to ensure
        paths always depart/arrive along the spine regardless of random waviness,
        preventing jagged kinks at hex junctions.
        """
        path = QPainterPath()
        if len(points) < 2:
            return path

        if len(points) == 2:
            path.moveTo(QPointF(points[0][0], points[0][1]))
            path.lineTo(QPointF(points[1][0], points[1][1]))
            return path

        path.moveTo(QPointF(points[0][0], points[0][1]))
        n = len(points)
        TENSION = 0.35  # handle = TENSION * segment_length (0 = straight, ~0.5 = very smooth)

        for i in range(n - 1):
            p1 = points[i]
            p2 = points[i + 1]

            seg_dx = p2[0] - p1[0]
            seg_dy = p2[1] - p1[1]
            seg_len = math.hypot(seg_dx, seg_dy)

            if seg_len < 1e-6:
                path.lineTo(QPointF(p2[0], p2[1]))
                continue

            seg_ux = seg_dx / seg_len
            seg_uy = seg_dy / seg_len
            handle = seg_len * TENSION

            # Outgoing tangent direction at p1 (bisector, or straight for first point)
            if i > 0:
                prev_dx = p1[0] - points[i - 1][0]
                prev_dy = p1[1] - points[i - 1][1]
                prev_len = math.hypot(prev_dx, prev_dy)
                if prev_len > 1e-6:
                    bx = prev_dx / prev_len + seg_ux
                    by = prev_dy / prev_len + seg_uy
                    blen = math.hypot(bx, by)
                    if blen > 1e-6 and (bx * seg_ux + by * seg_uy) > 0:
                        out_ux, out_uy = bx / blen, by / blen
                    else:
                        out_ux, out_uy = seg_ux, seg_uy  # fallback: straight
                else:
                    out_ux, out_uy = seg_ux, seg_uy
            else:
                # First point: use forced tangent if provided, else along first segment
                out_ux, out_uy = entry_tangent if entry_tangent else (seg_ux, seg_uy)

            # Incoming tangent direction at p2 (bisector, or straight for last point)
            if i < n - 2:
                next_dx = points[i + 2][0] - p2[0]
                next_dy = points[i + 2][1] - p2[1]
                next_len = math.hypot(next_dx, next_dy)
                if next_len > 1e-6:
                    bx = seg_ux + next_dx / next_len
                    by = seg_uy + next_dy / next_len
                    blen = math.hypot(bx, by)
                    if blen > 1e-6 and (bx * seg_ux + by * seg_uy) > 0:
                        in_ux, in_uy = bx / blen, by / blen
                    else:
                        in_ux, in_uy = seg_ux, seg_uy
                else:
                    in_ux, in_uy = seg_ux, seg_uy
            else:
                # Last point: use forced tangent if provided, else along last segment
                in_ux, in_uy = exit_tangent if exit_tangent else (seg_ux, seg_uy)

            cp1 = (p1[0] + out_ux * handle, p1[1] + out_uy * handle)
            cp2 = (p2[0] - in_ux * handle, p2[1] - in_uy * handle)

            path.cubicTo(
                QPointF(cp1[0], cp1[1]),
                QPointF(cp2[0], cp2[1]),
                QPointF(p2[0], p2[1]),
            )

        return path

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "path"
        data["paths"] = [obj.serialize() for obj in self.paths.values()]
        # Always save all effect fields so disabled settings survive round-trip
        data["shadow_enabled"] = self.shadow_enabled
        data["shadow_type"] = self.shadow_type
        data["shadow_color"] = self.shadow_color
        data["shadow_opacity"] = round(self.shadow_opacity, 2)
        data["shadow_angle"] = round(self.shadow_angle, 1)
        data["shadow_distance"] = round(self.shadow_distance, 1)
        data["shadow_spread"] = round(self.shadow_spread, 1)
        data["shadow_size"] = round(self.shadow_size, 1)
        # Bevel/Structure sub-fields are ALWAYS written (not only when
        # enabled) so that configuring them, disabling the toggle, saving,
        # and reloading preserves the user's slider values.  The
        # enabled-flags still gate rendering.
        data["bevel_enabled"] = self.bevel_enabled
        data["bevel_type"] = self.bevel_type
        data["bevel_angle"] = self.bevel_angle
        data["bevel_size"] = self.bevel_size
        data["bevel_depth"] = self.bevel_depth
        data["bevel_highlight_color"] = self.bevel_highlight_color
        data["bevel_highlight_opacity"] = self.bevel_highlight_opacity
        data["bevel_shadow_color"] = self.bevel_shadow_color
        data["bevel_shadow_opacity"] = self.bevel_shadow_opacity
        data["structure_enabled"] = self.structure_enabled
        if self.structure_pattern_id:
            data["structure_pattern_id"] = self.structure_pattern_id
        data["structure_scale"] = self.structure_scale
        data["structure_depth"] = self.structure_depth
        data["structure_invert"] = self.structure_invert
        if self.outline_above_effects:
            data["outline_above_effects"] = True
        return data

    @classmethod
    def deserialize(cls, data: dict) -> PathLayer:
        layer = cls(data.get("name", "Path (Center)"))
        layer._base_deserialize(data)
        layer.shadow_enabled = data.get("shadow_enabled", False)
        layer.shadow_type = data.get("shadow_type", "outer")
        layer.shadow_color = data.get("shadow_color", "#000000")
        layer.shadow_opacity = data.get("shadow_opacity", 0.5)
        layer.shadow_angle = data.get("shadow_angle", 120.0)
        layer.shadow_distance = data.get("shadow_distance", 5.0)
        layer.shadow_spread = data.get("shadow_spread", 0.0)
        layer.shadow_size = data.get("shadow_size", data.get("shadow_blur_radius", 5.0))
        layer.bevel_enabled = bool(data.get("bevel_enabled", False))
        layer.bevel_type = data.get("bevel_type", "inner")
        layer.bevel_angle = float(data.get("bevel_angle", 120.0))
        layer.bevel_size = float(data.get("bevel_size", 3.0))
        layer.bevel_depth = float(data.get("bevel_depth", 0.5))
        layer.bevel_highlight_color = data.get("bevel_highlight_color", "#ffffff")
        layer.bevel_highlight_opacity = float(data.get("bevel_highlight_opacity", 0.75))
        layer.bevel_shadow_color = data.get("bevel_shadow_color", "#000000")
        layer.bevel_shadow_opacity = float(data.get("bevel_shadow_opacity", 0.75))
        layer.structure_enabled = bool(data.get("structure_enabled", False))
        layer.structure_pattern_id = data.get("structure_pattern_id") or data.get("structure_texture_id") or None
        layer.structure_scale = float(data.get("structure_scale", 1.0))
        layer.structure_depth = float(data.get("structure_depth", 50.0))
        layer.structure_invert = bool(data.get("structure_invert", False))
        layer.outline_above_effects = bool(data.get("outline_above_effects", False))
        for obj_data in data.get("paths", []):
            obj = PathObject.deserialize(obj_data)
            layer.paths[obj.edge_key()] = obj
        return layer
