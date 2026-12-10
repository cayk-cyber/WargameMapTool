"""Freeform path layer - freehand-drawn paths in world space."""

from __future__ import annotations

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

from app.layers.base_layer import Layer
from app.models.freeform_path_object import FreeformPathObject


_CAP_MAP = {
    "flat": Qt.PenCapStyle.FlatCap,
    "round": Qt.PenCapStyle.RoundCap,
    "square": Qt.PenCapStyle.SquareCap,
}


class FreeformPathLayer(Layer):
    clip_to_grid = True

    @property
    def cacheable(self) -> bool:
        """Sharp lines mode: screen-res cache. Default: world-res cache."""
        return not Layer._sharp_lines

    def __init__(self, name: str = "Path (Freeform)"):
        super().__init__(name)
        # Dict keyed by UUID string
        self.paths: dict[str, FreeformPathObject] = {}
        # QPainterPath cache: obj.id -> (points_tuple, QPainterPath)
        # Self-validating: recomputed only when the points list changes.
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

        # When True, the paths are re-drawn on top of the finished
        # Shadow / Bevel / Structure composite so the visible stroke stays
        # untouched by the layer-level effects — same semantics as the
        # Hexside / Center-Path layer.
        self.outline_above_effects: bool = False

    def add_path(self, obj: FreeformPathObject, bottom: bool = False) -> None:
        if bottom:
            self.paths = {obj.id: obj, **self.paths}
        else:
            self.paths[obj.id] = obj
        self.mark_dirty()

    def remove_path(self, obj: FreeformPathObject) -> None:
        self.paths.pop(obj.id, None)
        self._path_cache.pop(obj.id, None)
        self.mark_dirty()

    def get_path_by_id(self, path_id: str) -> FreeformPathObject | None:
        return self.paths.get(path_id)

    def hit_test(
        self, world_x: float, world_y: float, threshold: float = 8.0,
    ) -> FreeformPathObject | None:
        """Find the nearest freeform path to a world point within threshold."""
        point = QPointF(world_x, world_y)
        for obj in self.paths.values():
            if len(obj.points) < 2:
                continue
            path = self._get_cached_freeform_path(obj)
            if path.isEmpty():
                continue
            stroker = QPainterPathStroker()
            stroker.setWidth(max(obj.width, threshold * 2))
            stroked = stroker.createStroke(path)
            if stroked.contains(point):
                return obj
        return None

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout) -> None:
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

        if self.outline_above_effects:
            self._paint_content(painter, viewport_rect, layout)

    def _paint_content(self, painter: QPainter, viewport_rect: QRectF, layout) -> None:
        margin = 50  # Fixed margin in world pixels
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        # Collect visible paths and pre-compute QPainterPaths
        hidden = self._drag_hidden_keys
        visible: list[tuple[FreeformPathObject, QPainterPath]] = []
        for obj in self.paths.values():
            if hidden and obj.id in hidden:
                continue
            if len(obj.points) < 2:
                continue
            # Viewport culling via cached bounding box (O(1) — see
            # FreeformPathObject.bounding_rect + bbox_cache_pattern.md).
            # Previously allocated a Python list comprehension over
            # every point per frame per object.
            bbox = obj.bounding_rect()
            if not expanded.intersects(bbox):
                continue
            path = self._get_cached_freeform_path(obj)
            if not path.isEmpty():
                visible.append((obj, path))

        # Four-pass rendering: bg3 (bottom-most) → bg2 → bg (middle) → fg (top).
        # Separate passes so one path's background never covers another
        # path's foreground.

        # Pass -1: All THIRD background paths (very bottom)
        for obj, path in visible:
            if not getattr(obj, "bg3_enabled", False):
                continue
            painter.save()
            bg3_opacity = float(getattr(obj, "bg3_opacity", 1.0))
            if bg3_opacity < 1.0:
                painter.setOpacity(bg3_opacity)
            # Ring mode gate (identical structure to bg2).
            bg3_use_ring = (
                bool(getattr(obj, "bg3_as_ring", False))
                and getattr(obj, "bg3_line_type", "solid") == "solid"
                and not getattr(obj, "bg3_texture_id", "")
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
            bg3_lt = getattr(obj, "bg3_line_type", "solid")
            if bg3_lt == "dashed":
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
            elif bg3_lt == "dotted":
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
                    bg3_lt,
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
            painter.restore()

        # Pass 0: All SECOND background paths (between bg3 and bg)
        for obj, path in visible:
            if not getattr(obj, "bg2_enabled", False):
                continue
            painter.save()
            bg2_opacity = float(getattr(obj, "bg2_opacity", 1.0))
            if bg2_opacity < 1.0:
                painter.setOpacity(bg2_opacity)
            # Ring mode: draw bg2 as a ring (bg2 stroke minus fg stroke) so
            # a semi-transparent main line doesn't leak the bg2 color.
            # Only the common case (solid, no texture, hard edge) uses the
            # ring; others fall back to the normal stroke.
            bg2_use_ring = (
                bool(getattr(obj, "bg2_as_ring", False))
                and getattr(obj, "bg2_line_type", "solid") == "solid"
                and not getattr(obj, "bg2_texture_id", "")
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
            bg2_lt = getattr(obj, "bg2_line_type", "solid")
            if bg2_lt == "dashed":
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
            elif bg2_lt == "dotted":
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
                    bg2_lt,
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
            painter.restore()

        # Pass 1: All background paths
        for obj, path in visible:
            if not obj.bg_enabled:
                continue
            painter.save()
            if obj.bg_opacity < 1.0:
                painter.setOpacity(obj.bg_opacity)
            # Ring mode: draw bg as a ring so a semi-transparent main
            # line doesn't leak the bg color.
            bg_use_ring = (
                bool(getattr(obj, "bg_as_ring", False))
                and obj.bg_line_type == "solid"
                and not obj.bg_texture_id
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
            if obj.bg_line_type == "dashed":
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
                    obj.bg_texture_id, obj.bg_texture_zoom,
                    obj.bg_texture_rotation, obj.bg_dash_cap,
                )
                self._draw_soft_stroke(
                    painter, path, pen,
                    float(getattr(obj, "bg_hardness", 1.0)),
                    cache_obj=obj, cache_slot="bg",
                )
            painter.restore()

        # Pass 2: All foreground paths (on top of all backgrounds)
        for obj, path in visible:
            painter.save()
            if obj.opacity < 1.0:
                painter.setOpacity(obj.opacity)
            if obj.line_type == "dashed":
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
                self._draw_soft_stroke(
                    painter, path, pen,
                    float(getattr(obj, "hardness", 1.0)),
                    cache_obj=obj, cache_slot="fg",
                )
            painter.restore()

    @staticmethod
    def _bounding_box(points: list[tuple[float, float]]) -> QRectF:
        """Compute the bounding box of a list of points."""
        if not points:
            return QRectF()
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
        return QRectF(min(xs), min(ys), max(w, 1.0), max(h, 1.0))

    @staticmethod
    def _draw_bg_ring(
        painter: QPainter, path: QPainterPath,
        bg_width: float, fg_width: float,
        color: QColor, cap_style_name: str = "flat",
    ) -> None:
        """Render a background stroke as a RING: outer bg stroke minus the
        inner main-line stroke.  Used when the user enables ``bg_as_ring`` /
        ``bg2_as_ring`` so a semi-transparent main line never reveals the
        full-opacity background path underneath.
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

    def _get_cached_freeform_path(self, obj: FreeformPathObject) -> QPainterPath:
        """Return a cached QPainterPath, recomputing only when the points list changes.

        The cache is self-validating via (obj.id, obj._points_version).
        This avoids allocating a new tuple over the full points list every frame;
        only a two-element tuple is created, which is O(1) regardless of path length.
        During waypoint drag only the selected path is recomputed; all others
        keep their cached paths unchanged.
        """
        cache_key = (obj.id, obj._points_version)
        entry = self._path_cache.get(obj.id)
        if entry is not None and entry[0] == cache_key:
            return entry[1]
        path = self._compute_path(obj)
        self._path_cache[obj.id] = (cache_key, path)
        return path

    def _compute_path(self, obj: FreeformPathObject) -> QPainterPath:
        """Compute the full QPainterPath for a freeform path."""
        if len(obj.points) < 2:
            return QPainterPath()

        if obj.straight:
            return self._straight_path(list(obj.points))
        return self._catmull_rom_path(list(obj.points))

    @staticmethod
    def _straight_path(points: list[tuple[float, float]]) -> QPainterPath:
        """Build a QPainterPath with straight line segments (no spline)."""
        path = QPainterPath()
        path.moveTo(QPointF(points[0][0], points[0][1]))
        for x, y in points[1:]:
            path.lineTo(QPointF(x, y))
        return path

    @staticmethod
    def _catmull_rom_path(points: list[tuple[float, float]]) -> QPainterPath:
        """Build a smooth QPainterPath through points using Catmull-Rom interpolation."""
        path = QPainterPath()
        if len(points) < 2:
            return path

        if len(points) == 2:
            path.moveTo(QPointF(points[0][0], points[0][1]))
            path.lineTo(QPointF(points[1][0], points[1][1]))
            return path

        path.moveTo(QPointF(points[0][0], points[0][1]))

        # Add phantom points at start and end
        pts = [points[0]] + list(points) + [points[-1]]

        for i in range(1, len(pts) - 2):
            p0 = pts[i - 1]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2]

            # Catmull-Rom to cubic bezier conversion
            cp1x = p1[0] + (p2[0] - p0[0]) / 6.0
            cp1y = p1[1] + (p2[1] - p0[1]) / 6.0
            cp2x = p2[0] - (p3[0] - p1[0]) / 6.0
            cp2y = p2[1] - (p3[1] - p1[1]) / 6.0

            path.cubicTo(
                QPointF(cp1x, cp1y),
                QPointF(cp2x, cp2y),
                QPointF(p2[0], p2[1]),
            )

        return path

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "freeform_path"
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
        # Bevel/Structure sub-fields always written so disabled settings
        # survive save/reload (user convenience).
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
    def deserialize(cls, data: dict) -> FreeformPathLayer:
        layer = cls(data.get("name", "Path (Freeform)"))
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
            obj = FreeformPathObject.deserialize(obj_data)
            layer.paths[obj.id] = obj
        return layer
