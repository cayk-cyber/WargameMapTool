"""Sketch layer - geometric shapes for administrative overlays."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform, Qt

from app.layers.base_layer import Layer
from app.models.sketch_object import SketchObject

_CAP_MAP = {
    "flat": Qt.PenCapStyle.FlatCap,
    "round": Qt.PenCapStyle.RoundCap,
    "square": Qt.PenCapStyle.SquareCap,
}


def _make_stroke_pen(obj: SketchObject, color: QColor | None = None) -> QPen:
    """Build a QPen respecting stroke_type, dash_length, gap_length, stroke_cap."""
    c = color if color is not None else QColor(obj.stroke_color)
    pen = QPen(c, obj.stroke_width)
    cap = _CAP_MAP.get(getattr(obj, "stroke_cap", "round"), Qt.PenCapStyle.RoundCap)
    pen.setCapStyle(cap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    stroke_type = getattr(obj, "stroke_type", "solid")
    if stroke_type != "solid":
        pw = max(obj.stroke_width, 0.5)
        dash_len = getattr(obj, "dash_length", 8.0)
        gap_len = getattr(obj, "gap_length", 4.0)
        if stroke_type == "dashed":
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([dash_len / pw, gap_len / pw])
        elif stroke_type == "dotted":
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.1, gap_len / pw])
    return pen


class SketchLayer(Layer):
    def __init__(self, name: str = "Sketches"):
        super().__init__(name)
        self.objects: list[SketchObject] = []
        self._over_grid_count: int = 0  # cached count of draw_over_grid objects
        # Secondary id → object index so get_by_id runs in O(1) instead of
        # O(N).  Kept in sync by add/remove/insert methods.  Lazily
        # rebuilt by _rebuild_id_index when the list is manipulated
        # outside these entry points (e.g. deserialize).
        self._id_index: dict[str, SketchObject] = {}

        # Layer-level shadow (applies to all objects as a group)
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

    def _recount_over_grid(self) -> None:
        self._over_grid_count = sum(1 for o in self.objects if o.draw_over_grid)

    def _rebuild_id_index(self) -> None:
        """Rebuild the id → object dict from self.objects."""
        self._id_index = {o.id: o for o in self.objects}

    def add_object(self, obj: SketchObject) -> None:
        self.objects.append(obj)
        self._id_index[obj.id] = obj
        if obj.draw_over_grid:
            self._over_grid_count += 1
        self.mark_dirty()

    def remove_object(self, obj: SketchObject) -> None:
        self.objects = [o for o in self.objects if o.id != obj.id]
        self._id_index.pop(obj.id, None)
        self._recount_over_grid()
        self.mark_dirty()

    def insert_object(self, index: int, obj: SketchObject) -> None:
        self.objects.insert(index, obj)
        self._id_index[obj.id] = obj
        if obj.draw_over_grid:
            self._over_grid_count += 1
        self.mark_dirty()

    def index_of(self, obj: SketchObject) -> int:
        for i, o in enumerate(self.objects):
            if o.id == obj.id:
                return i
        return -1

    def get_by_id(self, obj_id: str) -> SketchObject | None:
        # O(1) dict lookup — previously O(N) scan.  Falls back to list
        # scan if the index is empty (e.g. just after deserialize);
        # lazy-rebuilds the index on first miss so hot paths stay O(1).
        hit = self._id_index.get(obj_id)
        if hit is not None:
            return hit
        if not self._id_index and self.objects:
            self._rebuild_id_index()
            return self._id_index.get(obj_id)
        return None

    @property
    def has_over_grid_objects(self) -> bool:
        """True if any object has draw_over_grid enabled (O(1) cached)."""
        return self._over_grid_count > 0

    def notify_over_grid_changed(self) -> None:
        """Call when an object's draw_over_grid flag has been toggled."""
        self._recount_over_grid()

    def hit_test(
        self, world_x: float, world_y: float, threshold: float = 8.0,
    ) -> SketchObject | None:
        """Find the topmost sketch object at a world point."""
        for obj in reversed(self.objects):
            if obj.contains_point(world_x, world_y, threshold):
                return obj
        return None

    # --- Rendering ---

    @staticmethod
    def _paint_obj_fill(
        painter: QPainter, obj: SketchObject, path: QPainterPath,
    ) -> None:
        """Paint the fill of a sketch object (color or texture)."""
        fill_type = getattr(obj, "fill_type", "color")
        if fill_type == "texture" and getattr(obj, "fill_texture_id", ""):
            from app.io.texture_cache import get_texture_pixmap
            pm = get_texture_pixmap(obj.fill_texture_id)
            if pm is not None:
                brush_xf = QTransform()
                if obj.fill_texture_rotation != 0.0:
                    brush_xf.rotate(obj.fill_texture_rotation)
                if obj.fill_texture_zoom != 1.0:
                    brush_xf.scale(obj.fill_texture_zoom, obj.fill_texture_zoom)
                brush = QBrush(pm)
                brush.setTransform(brush_xf)
                painter.setOpacity(obj.fill_opacity)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                painter.drawPath(path)
                painter.setOpacity(1.0)
                return
        # Fallback: solid color fill
        fill_color = QColor(obj.fill_color)
        fill_color.setAlphaF(obj.fill_opacity)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(fill_color))
        painter.drawPath(path)

    def _paint_objects(
        self, painter: QPainter, viewport_rect: QRectF, layout,
        filter_over_grid: bool | None = None,
    ) -> None:
        """Paint objects without shadow.

        Args:
            filter_over_grid: None = all objects, True/False = only matching.
        """
        margin = 80
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        for obj in self.objects:
            if filter_over_grid is not None and obj.draw_over_grid != filter_over_grid:
                continue
            bbox = obj.bounding_rect()
            if not expanded.intersects(bbox):
                continue

            path = obj.build_path()
            if path.isEmpty():
                continue

            cx, cy = obj.center()

            painter.save()
            painter.translate(cx, cy)
            painter.rotate(obj.rotation)
            painter.translate(-cx, -cy)

            if obj.fill_enabled and obj.shape_type != "line":
                self._paint_obj_fill(painter, obj, path)

            if obj.stroke_enabled and obj.stroke_width > 0:
                painter.setPen(_make_stroke_pen(obj))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)

            painter.restore()

    def _needs_composite(self) -> bool:
        """True when any layer-level effect requires the off-screen composite path."""
        gfx = self._gfx_effects_enabled
        return gfx and (self.shadow_enabled or self.bevel_enabled or self.structure_enabled)

    def _paint_composite(
        self, painter: QPainter, viewport_rect: QRectF, layout,
        over_grid: bool | None = None,
    ) -> None:
        """Render all layer-level effects (shadow + bevel + structure) via composite."""
        composite, screen_tl, device_scale, display_w, display_h = self._build_shadow_composite(
            painter, viewport_rect, layout,
            lambda p, vr, ly: self._paint_objects(p, vr, ly, filter_over_grid=over_grid),
        )
        if composite is None:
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

    # Keep backward-compatible private helper used by old paint_filtered path
    def _paint_layer_shadow(
        self, painter: QPainter, viewport_rect: QRectF, layout,
        over_grid: bool | None = None,
    ) -> None:
        """Render layer-level shadow using off-screen composite (legacy helper)."""
        self._paint_composite(painter, viewport_rect, layout, over_grid=over_grid)

    def paint_filtered(
        self, painter: QPainter, viewport_rect: QRectF, layout,
        over_grid: bool,
    ) -> None:
        """Paint only objects matching the over_grid flag."""
        needs = self._needs_composite()

        if not over_grid and needs:
            # Render all effects (outer shadow, bevel, body, inner shadow) in one shot
            self._paint_composite(painter, viewport_rect, layout, over_grid=over_grid)
            return

        self._paint_objects(painter, viewport_rect, layout, filter_over_grid=over_grid)

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout) -> None:
        if self._needs_composite():
            self._paint_composite(painter, viewport_rect, layout)
            return

        self._paint_objects(painter, viewport_rect, layout)

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "sketch"
        data["objects"] = [obj.serialize() for obj in self.objects]
        # Layer-level shadow (always save so disabled settings survive round-trip)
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
        return data

    @classmethod
    def deserialize(cls, data: dict) -> SketchLayer:
        layer = cls(data.get("name", "Sketches"))
        layer._base_deserialize(data)

        # Layer-level shadow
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

        # Backward compat: layer-level draw_over_grid → apply to all objects
        layer_over_grid = data.get("draw_over_grid", False)
        for obj_data in data.get("objects", []):
            if layer_over_grid and "draw_over_grid" not in obj_data:
                obj_data["draw_over_grid"] = True
            obj = SketchObject.deserialize(obj_data)
            layer.objects.append(obj)

        # BUG-2 fix: recount over-grid objects after loading
        layer._recount_over_grid()

        # Backward compat: migrate per-object shadow to layer-level
        if not layer.shadow_enabled:
            for obj in layer.objects:
                if obj.shadow_enabled:
                    layer.shadow_enabled = True
                    layer.shadow_type = obj.shadow_type
                    layer.shadow_color = obj.shadow_color
                    layer.shadow_opacity = obj.shadow_opacity
                    layer.shadow_angle = obj.shadow_angle
                    layer.shadow_distance = obj.shadow_distance
                    layer.shadow_spread = obj.shadow_spread
                    layer.shadow_size = obj.shadow_size
                    break

        return layer
