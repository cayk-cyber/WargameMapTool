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

from app.io.texture_cache import get_texture_image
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
        # Iterate in reverse so topmost (last added) is checked first
        for obj in reversed(list(self.shapes.values())):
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
        self._paint_content(painter, viewport_rect, layout)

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
            painter.setBrush(fill_brush)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(path)
            painter.restore()

        # Pass 2: outlines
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
            img = get_texture_image(texture_id)
            if img is not None:
                brush = QBrush(QPixmap.fromImage(img))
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
            img = get_texture_image(texture_id)
            if img is not None:
                brush = QBrush(QPixmap.fromImage(img))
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
        return data

    @classmethod
    def deserialize(cls, data: dict) -> ShapeLayer:
        layer = cls(data.get("name", "Shape"))
        layer._base_deserialize(data)
        for obj_data in data.get("shapes", []):
            obj = ShapeObject.deserialize(obj_data)
            layer.shapes[obj.id] = obj
        return layer
