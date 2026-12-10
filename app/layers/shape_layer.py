"""Shape layer - freehand-drawn filled polygon shapes in world space."""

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
from app.models.shape_object import ShapeObject


class ShapeLayer(Layer):
    clip_to_grid = True

    @property
    def cacheable(self) -> bool:
        return not Layer._sharp_lines

    def __init__(self, name: str = "Shape"):
        super().__init__(name)
        # Ordered dict keyed by UUID string (insertion = Z order, last = top)
        self.shapes: dict[str, ShapeObject] = {}
        # QPainterPath cache: obj.id -> ((id, version), QPainterPath)
        self._path_cache: dict = {}

        # ----- Layer-level shadow / bevel (same model as Hexside + Grunge) -----
        # A single combined shadow / bevel is applied to the UNION silhouette
        # of all shapes.  Mirrors the field names used by the base-class
        # helpers in base_layer.py so they can be reused directly.
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"            # "outer" | "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0
        # Bevel / emboss
        self.bevel_enabled: bool = False
        self.bevel_type: str = "inner"             # "inner" | "outer"
        self.bevel_angle: float = 120.0
        self.bevel_size: float = 3.0
        self.bevel_depth: float = 0.5
        self.bevel_highlight_color: str = "#ffffff"
        self.bevel_highlight_opacity: float = 0.75
        self.bevel_shadow_color: str = "#000000"
        self.bevel_shadow_opacity: float = 0.75
        # Structure (texture bump-map applied inside the Bevel composite).
        # Reuses base_layer._apply_structure_to_composite() and the
        # bevel_angle for the emboss lighting direction.
        self.structure_enabled: bool = False
        self.structure_pattern_id: str | None = None
        self.structure_scale: float = 1.0
        self.structure_depth: float = 50.0
        self.structure_invert: bool = False

        # When True, the outline pass (Pass 2 of _paint_content) is skipped
        # inside the Shadow / Bevel / Structure composite and redrawn on
        # TOP of the finished composite so the outline stays crisp and
        # unaffected by the layer-level effects.
        self.outline_above_effects: bool = False
        self._skip_outline_in_content: bool = False

    def add_shape(self, obj: ShapeObject, bottom: bool = False) -> None:
        if bottom:
            self.shapes = {obj.id: obj, **self.shapes}
        else:
            self.shapes[obj.id] = obj
        self.mark_dirty()

    def remove_shape(self, obj: ShapeObject) -> None:
        self.shapes.pop(obj.id, None)
        self._path_cache.pop(obj.id, None)
        self.mark_dirty()

    def get_shape_by_id(self, shape_id: str) -> ShapeObject | None:
        return self.shapes.get(shape_id)

    def hit_test(
        self, world_x: float, world_y: float, outline_threshold: float = 8.0,
    ) -> ShapeObject | None:
        """Return the topmost shape containing or near the world point."""
        point = QPointF(world_x, world_y)
        # Iterate in reverse so topmost (last added) is checked first.
        # Avoid materialising a list — reversed() over dict_values works
        # directly in Python 3.8+ because dicts preserve insertion order.
        for obj in reversed(self.shapes.values()):
            if len(obj.points) < 3:
                continue
            path = self._get_cached_path(obj)
            if path.isEmpty():
                continue
            # Hit the fill area
            if path.contains(point):
                return obj
            # Hit the outline stroke
            if obj.outline_enabled and obj.outline_width > 0:
                stroker = QPainterPathStroker()
                stroker.setWidth(max(obj.outline_width, outline_threshold * 2))
                stroked = stroker.createStroke(path)
                if stroked.contains(point):
                    return obj
        return None

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout) -> None:
        """Route through the shadow/bevel composite pipeline when the
        layer-level effects are enabled, otherwise render directly."""
        gfx = self._gfx_effects_enabled
        needs_composite = gfx and (
            self.shadow_enabled or self.bevel_enabled or self.structure_enabled
        )
        if not needs_composite:
            self._paint_content(painter, viewport_rect, layout)
            return

        self._skip_outline_in_content = bool(self.outline_above_effects)
        try:
            composite, screen_tl, device_scale, display_w, display_h = self._build_shadow_composite(
                painter, viewport_rect, layout, self._paint_content,
            )
        finally:
            self._skip_outline_in_content = False
        if composite is None:
            self._paint_content(painter, viewport_rect, layout)
            return

        # Structure is applied to a COPY (base helper never modifies the
        # source) — the body composite we actually draw is `display`.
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

        # Separate outline-only pass on TOP of all effects.
        if self.outline_above_effects:
            self._paint_outlines_only(painter, viewport_rect, layout)

    def _paint_content(self, painter: QPainter, viewport_rect: QRectF, layout) -> None:
        margin = 50
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        visible: list[tuple[ShapeObject, QPainterPath]] = []
        for obj in self.shapes.values():
            if len(obj.points) < 3:
                continue
            bbox = self._bounding_box(obj.points)
            if not expanded.intersects(bbox):
                continue
            path = self._get_cached_path(obj)
            if not path.isEmpty():
                visible.append((obj, path))

        # Pass 1: fills
        # When hardness < 1.0 the fill silhouette is rendered via
        # Layer._build_soft_fill_image (same airbrush idiom as Grunge).
        # The finished offscreen image is cached on the ShapeObject via
        # obj._soft_cache[slot], keyed by scale / hardness / brush /
        # bounding box / path element count — so an idle scene costs one
        # drawImage per shape.  Feather distance adapts to the shape's
        # smaller bounding-box dimension so small shapes don't disappear
        # under the halo and huge shapes get a visible fade band.
        xf = painter.worldTransform()
        painter_sx = max(1e-6, abs(xf.m11()))
        painter_sy = max(1e-6, abs(xf.m22()))
        for obj, path in visible:
            painter.save()
            if obj.opacity < 1.0:
                painter.setOpacity(obj.opacity * obj.fill_opacity)
            elif obj.fill_opacity < 1.0:
                painter.setOpacity(obj.fill_opacity)
            fill_brush = self._make_brush(
                obj.fill_color, obj.fill_texture_id,
                obj.fill_texture_zoom, obj.fill_texture_rotation,
            )
            painter.setPen(Qt.PenStyle.NoPen)
            hardness = float(getattr(obj, "hardness", 1.0))
            if hardness >= 0.99:
                painter.setBrush(fill_brush)
                painter.drawPath(path)
            else:
                pbr = path.boundingRect()
                feather_max = max(
                    5.0, min(0.15 * min(pbr.width(), pbr.height()), 60.0),
                )
                brush_sig = (
                    obj.fill_color.lower(),
                    obj.fill_texture_id,
                    round(float(obj.fill_texture_zoom), 3),
                    round(float(obj.fill_texture_rotation), 2),
                )
                cache_key = (
                    round(painter_sx, 3), round(painter_sy, 3),
                    round(hardness, 4), round(feather_max, 3),
                    brush_sig,
                    round(pbr.left(), 2),  round(pbr.top(), 2),
                    round(pbr.width(), 2), round(pbr.height(), 2),
                    path.elementCount(),
                )
                cache_dict = getattr(obj, "_soft_cache", None)
                if not isinstance(cache_dict, dict):
                    cache_dict = {}
                cached = cache_dict.get("fill")
                # Reject mini-view contamination (see base_layer soft_stroke).
                scale_ok = True
                if (cached is not None and cached[0] != cache_key
                        and Layer._cache_defer_active):
                    prev_sx = cached[0][0]
                    prev_sy = cached[0][1]
                    if prev_sx > 1e-6 and prev_sy > 1e-6:
                        ratio_x = max(painter_sx, prev_sx) / min(painter_sx, prev_sx)
                        ratio_y = max(painter_sy, prev_sy) / min(painter_sy, prev_sy)
                        scale_ok = (ratio_x < 2.0 and ratio_y < 2.0)
                    else:
                        scale_ok = False
                use_cached = (
                    cached is not None
                    and (cached[0] == cache_key
                         or (Layer._cache_defer_active and scale_ok))
                )
                if not use_cached:
                    img, rect = Layer._build_soft_fill_image(
                        path, fill_brush, hardness, feather_max,
                        painter_sx, painter_sy,
                    )
                    if img is not None and rect is not None:
                        cache_dict["fill"] = (cache_key, img, rect)
                        try:
                            obj._soft_cache = cache_dict
                        except (AttributeError, TypeError):
                            pass
                        cached = cache_dict["fill"]
                        use_cached = True
                if use_cached:
                    _, cimg, crect = cached
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawImage(
                        crect, cimg,
                        QRectF(0, 0, cimg.width(), cimg.height()),
                    )
                else:
                    # Over-budget fallback: hard fill.
                    painter.setBrush(fill_brush)
                    painter.drawPath(path)
            painter.restore()

        # Pass 2: outlines — skipped when building the composite for the
        # above-effects mode, redrawn separately on top via
        # _paint_outlines_only after Shadow / Bevel / Structure.
        if not self._skip_outline_in_content:
            for obj, path in visible:
                if not obj.outline_enabled or obj.outline_width <= 0:
                    continue
                painter.save()
                if obj.opacity < 1.0:
                    painter.setOpacity(obj.opacity)
                pen = self._make_pen(
                    obj.outline_color, obj.outline_width,
                    obj.outline_texture_id, obj.outline_texture_zoom,
                    obj.outline_texture_rotation,
                )
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
                painter.restore()

    def _paint_outlines_only(
        self, painter: QPainter, viewport_rect: QRectF, layout,
    ) -> None:
        """Render ONLY the shape outline pass — used when
        ``outline_above_effects`` is active so the outline sits on top
        of the Shadow / Bevel / Structure composite."""
        margin = 50
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        for obj in self.shapes.values():
            if not obj.outline_enabled or obj.outline_width <= 0:
                continue
            if len(obj.points) < 3:
                continue
            bbox = self._bounding_box(obj.points)
            if not expanded.intersects(bbox):
                continue
            path = self._get_cached_path(obj)
            if path.isEmpty():
                continue
            painter.save()
            if obj.opacity < 1.0:
                painter.setOpacity(obj.opacity)
            pen = self._make_pen(
                obj.outline_color, obj.outline_width,
                obj.outline_texture_id, obj.outline_texture_zoom,
                obj.outline_texture_rotation,
            )
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            painter.restore()

    @staticmethod
    def _bounding_box(points: list[tuple[float, float]]) -> QRectF:
        if not points:
            return QRectF()
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return QRectF(min(xs), min(ys), max(xs) - min(xs) or 1.0, max(ys) - min(ys) or 1.0)

    @staticmethod
    def _make_brush(
        color: str, texture_id: str,
        texture_zoom: float, texture_rotation: float,
    ) -> QBrush:
        if texture_id:
            pm = get_texture_pixmap(texture_id)
            if pm is not None:
                brush = QBrush(pm)
                xf = QTransform()
                if texture_rotation != 0.0:
                    xf.rotate(texture_rotation)
                if texture_zoom != 1.0:
                    xf.scale(texture_zoom, texture_zoom)
                brush.setTransform(xf)
                return brush
        return QBrush(QColor(color))

    @staticmethod
    def _make_pen(
        color: str, width: float,
        texture_id: str, texture_zoom: float, texture_rotation: float,
    ) -> QPen:
        if texture_id:
            pm = get_texture_pixmap(texture_id)
            if pm is not None:
                brush = QBrush(pm)
                xf = QTransform()
                if texture_rotation != 0.0:
                    xf.rotate(texture_rotation)
                if texture_zoom != 1.0:
                    xf.scale(texture_zoom, texture_zoom)
                brush.setTransform(xf)
                pen = QPen(brush, width)
            else:
                pen = QPen(QColor(color), width)
        else:
            pen = QPen(QColor(color), width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        return pen

    # --- Path caching ---

    def _get_cached_path(self, obj: ShapeObject) -> QPainterPath:
        cache_key = (obj.id, obj._points_version)
        entry = self._path_cache.get(obj.id)
        if entry is not None and entry[0] == cache_key:
            return entry[1]
        path = self._compute_closed_path(obj)
        self._path_cache[obj.id] = (cache_key, path)
        return path

    @staticmethod
    def _compute_closed_path(obj: ShapeObject) -> QPainterPath:
        pts = list(obj.points)
        if len(pts) < 3:
            return QPainterPath()
        if obj.smoothness <= 0.0:
            return ShapeLayer._straight_closed_path(pts)
        return ShapeLayer._catmull_rom_closed_path(pts)

    @staticmethod
    def _straight_closed_path(points: list[tuple[float, float]]) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(QPointF(points[0][0], points[0][1]))
        for x, y in points[1:]:
            path.lineTo(QPointF(x, y))
        path.closeSubpath()
        return path

    @staticmethod
    def _catmull_rom_closed_path(points: list[tuple[float, float]]) -> QPainterPath:
        """Closed Catmull-Rom spline (wraps around at endpoints)."""
        n = len(points)
        if n < 3:
            return QPainterPath()

        path = QPainterPath()
        path.moveTo(QPointF(points[0][0], points[0][1]))

        # Wrap-around phantom points
        pts = [points[-1]] + list(points) + [points[0]] + [points[1]]

        for i in range(1, n + 1):
            p0 = pts[i - 1]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2] if i + 2 < len(pts) else pts[-1]

            cp1x = p1[0] + (p2[0] - p0[0]) / 6.0
            cp1y = p1[1] + (p2[1] - p0[1]) / 6.0
            cp2x = p2[0] - (p3[0] - p1[0]) / 6.0
            cp2y = p2[1] - (p3[1] - p1[1]) / 6.0

            path.cubicTo(
                QPointF(cp1x, cp1y),
                QPointF(cp2x, cp2y),
                QPointF(p2[0], p2[1]),
            )

        path.closeSubpath()
        return path

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "shape"
        data["shapes"] = [obj.serialize() for obj in self.shapes.values()]
        # Effect sub-fields always written so configured-but-disabled
        # settings survive save/reload.
        data["shadow_enabled"] = self.shadow_enabled
        data["shadow_type"] = self.shadow_type
        data["shadow_color"] = self.shadow_color
        data["shadow_opacity"] = self.shadow_opacity
        data["shadow_angle"] = self.shadow_angle
        data["shadow_distance"] = self.shadow_distance
        data["shadow_spread"] = self.shadow_spread
        data["shadow_size"] = self.shadow_size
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
    def deserialize(cls, data: dict) -> ShapeLayer:
        layer = cls(data.get("name", "Shape"))
        layer._base_deserialize(data)
        for obj_data in data.get("shapes", []):
            obj = ShapeObject.deserialize(obj_data)
            layer.shapes[obj.id] = obj
        layer.shadow_enabled = bool(data.get("shadow_enabled", False))
        layer.shadow_type = data.get("shadow_type", "outer")
        layer.shadow_color = data.get("shadow_color", "#000000")
        layer.shadow_opacity = float(data.get("shadow_opacity", 0.5))
        layer.shadow_angle = float(data.get("shadow_angle", 120.0))
        layer.shadow_distance = float(data.get("shadow_distance", 5.0))
        layer.shadow_spread = float(data.get("shadow_spread", 0.0))
        layer.shadow_size = float(data.get("shadow_size", 5.0))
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
        return layer
