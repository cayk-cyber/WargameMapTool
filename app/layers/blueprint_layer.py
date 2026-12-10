"""Blueprint layer - quick sketching layer for map layout planning.

Combines three element types:
  * marked hexes: semi-transparent fill + coloured outline per hex (free colour)
  * freeform paths: freehand-drawn strokes with per-path colour / size / smoothness
  * text labels: simple text placed at a world point, free colour / size
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    Qt,
)

from app.hex.hex_math import Hex, Layout, hex_corners, hex_to_pixel
from app.layers.base_layer import Layer
from app.models.blueprint_objects import BlueprintPath, BlueprintText


# Marked hexes render at full opacity, matching the freeform-path look.
_HEX_FILL_ALPHA = 255
_HEX_OUTLINE_ALPHA = 255
_HEX_OUTLINE_WIDTH = 2.2     # world units at scale=1


class BlueprintLayer(Layer):
    # Clip every Blueprint element to the hex-grid outline so freehand
    # strokes drawn past the map edge stay contained inside the grid
    # bounds (canvas, export, and minimap all honour this flag).
    clip_to_grid = True

    def __init__(self, name: str = "Blueprint"):
        super().__init__(name)
        # Hex markings: axial Hex -> "#rrggbb" colour
        self.marked_hexes: dict[Hex, str] = {}
        # Freeform paths keyed by id
        self.paths: dict[str, BlueprintPath] = {}
        # Text labels keyed by id
        self.texts: dict[str, BlueprintText] = {}

        # QPainterPath cache for paths: id -> (version, QPainterPath)
        self._path_cache: dict[str, tuple[int, QPainterPath]] = {}
        # Hex-polygon cache: Hex -> QPainterPath.  Invalidated on
        # layout change via _hex_poly_cache_key.
        self._hex_poly_cache: dict[Hex, QPainterPath] = {}
        self._hex_poly_cache_key: tuple | None = None
        # Text bbox cache: id -> ((text, size), QRectF).  QFont +
        # QFontMetricsF alloc per hit-test / cull was the bottleneck.
        self._text_bbox_cache: dict[str, tuple[tuple, QRectF]] = {}
        # Keys hidden during interactive drag (set by tool, cleared on release)
        self._drag_hidden_path_ids: set = set()
        self._drag_hidden_text_ids: set = set()

    # --- Marked hex ops ---

    def set_marked_hex(self, hex_coord: Hex, color: str) -> None:
        self.marked_hexes[hex_coord] = color
        self.mark_dirty()

    def clear_marked_hex(self, hex_coord: Hex) -> None:
        self.marked_hexes.pop(hex_coord, None)
        self.mark_dirty()

    def get_marked_hex_color(self, hex_coord: Hex) -> str | None:
        return self.marked_hexes.get(hex_coord)

    # --- Path ops ---

    def add_path(self, obj: BlueprintPath) -> None:
        self.paths[obj.id] = obj
        self.mark_dirty()

    def remove_path(self, obj: BlueprintPath) -> None:
        self.paths.pop(obj.id, None)
        self._path_cache.pop(obj.id, None)
        self.mark_dirty()

    def hit_test_path(
        self, world_x: float, world_y: float, threshold: float = 8.0,
    ) -> BlueprintPath | None:
        point = QPointF(world_x, world_y)
        for obj in self.paths.values():
            if len(obj.points) < 2:
                continue
            path = self._get_cached_path(obj)
            if path.isEmpty():
                continue
            stroker = QPainterPathStroker()
            stroker.setWidth(max(obj.width, threshold * 2))
            stroked = stroker.createStroke(path)
            if stroked.contains(point):
                return obj
        return None

    # --- Text ops ---

    def add_text(self, obj: BlueprintText) -> None:
        self.texts[obj.id] = obj
        self.mark_dirty()

    def remove_text(self, obj: BlueprintText) -> None:
        self.texts.pop(obj.id, None)
        self.mark_dirty()

    def hit_test_text(
        self, world_x: float, world_y: float,
    ) -> BlueprintText | None:
        """Hit-test every text at (world_x, world_y).  Returns the top-most hit."""
        # Reverse iteration so the LAST-added text wins (matches render order).
        # reversed() over dict_values works directly in Python 3.8+ because
        # dicts preserve insertion order — avoids the per-call list copy.
        for obj in reversed(self.texts.values()):
            rect = self._text_world_rect(obj)
            if rect.contains(QPointF(world_x, world_y)):
                return obj
        return None

    def _text_world_rect(self, obj: BlueprintText) -> QRectF:
        """Cached world-rect for a BlueprintText.

        Previously allocated QFont + QFontMetricsF + boundingRect per
        call — and this is called from both per-frame cull (_paint_texts)
        and per-click hit-test (hit_test_text).  Cached by (text, size,
        x, y) so identical labels at the same position share a rect.
        """
        key = (obj.text or " ", round(float(obj.size), 3),
               round(float(obj.x), 3), round(float(obj.y), 3))
        hit = self._text_bbox_cache.get(obj.id)
        if hit is not None and hit[0] == key:
            return hit[1]
        font = QFont()
        font.setPointSizeF(max(1.0, obj.size))
        fm = QFontMetricsF(font)
        br = fm.boundingRect(obj.text or " ")
        rect = QRectF(
            obj.x - br.width() / 2.0,
            obj.y - br.height() / 2.0,
            br.width(),
            br.height(),
        )
        self._text_bbox_cache[obj.id] = (key, rect)
        return rect

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        self._paint_marked_hexes(painter, viewport_rect, layout)
        self._paint_paths(painter, viewport_rect)
        self._paint_texts(painter, viewport_rect)

    def _paint_marked_hexes(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        if not self.marked_hexes:
            return
        margin = layout.size_x
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        # Hex polygons depend only on layout — cache per hex, invalidate
        # the whole dict when the layout changes (size + orientation).
        layout_key = (round(layout.size_x, 4), round(layout.size_y, 4),
                      getattr(layout, "flat", None))
        if self._hex_poly_cache_key != layout_key:
            self._hex_poly_cache.clear()
            self._hex_poly_cache_key = layout_key
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for h, color_hex in self.marked_hexes.items():
            cx, cy = hex_to_pixel(layout, h)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            poly = self._hex_poly_cache.get(h)
            if poly is None:
                corners = hex_corners(layout, h)
                poly = QPainterPath()
                if corners:
                    poly.moveTo(corners[0][0], corners[0][1])
                    for x, y in corners[1:]:
                        poly.lineTo(x, y)
                    poly.closeSubpath()
                self._hex_poly_cache[h] = poly
            fill_c = QColor(color_hex)
            fill_c.setAlpha(_HEX_FILL_ALPHA)
            outline_c = QColor(color_hex)
            outline_c.setAlpha(_HEX_OUTLINE_ALPHA)
            painter.setBrush(fill_c)
            pen = QPen(outline_c, _HEX_OUTLINE_WIDTH)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawPath(poly)
        painter.restore()

    def _paint_paths(self, painter: QPainter, viewport_rect: QRectF) -> None:
        if not self.paths:
            return
        margin = 80.0
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hidden = self._drag_hidden_path_ids
        for obj in self.paths.values():
            if hidden and obj.id in hidden:
                continue
            if len(obj.points) < 2:
                continue
            bbox = self._bounding_box(obj.points)
            if not expanded.intersects(bbox):
                continue
            path = self._get_cached_path(obj)
            if path.isEmpty():
                continue
            pen = QPen(QColor(obj.color), max(0.5, float(obj.width)))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        painter.restore()

    def _paint_texts(self, painter: QPainter, viewport_rect: QRectF) -> None:
        if not self.texts:
            return
        margin = 100.0
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hidden = self._drag_hidden_text_ids
        # Per-size font cache — most label sizes recur across texts, so
        # we reuse the QFont instead of constructing one per text.
        # Cache is thrown away at method end to avoid stale fonts across
        # layout changes.
        font_cache: dict[float, QFont] = {}
        for obj in self.texts.values():
            if hidden and obj.id in hidden:
                continue
            if not obj.text:
                continue
            rect = self._text_world_rect(obj)
            if not expanded.intersects(rect):
                continue
            size = round(max(1.0, obj.size), 3)
            font = font_cache.get(size)
            if font is None:
                font = QFont()
                font.setPointSizeF(size)
                font_cache[size] = font
            painter.setFont(font)
            painter.setPen(QColor(obj.color))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), obj.text)
        painter.restore()

    # --- Path cache helpers ---

    def _get_cached_path(self, obj: BlueprintPath) -> QPainterPath:
        key = obj._points_version
        entry = self._path_cache.get(obj.id)
        if entry is not None and entry[0] == key:
            return entry[1]
        path = self._compute_path(obj)
        self._path_cache[obj.id] = (key, path)
        return path

    @staticmethod
    def _compute_path(obj: BlueprintPath) -> QPainterPath:
        pts = obj.points
        if len(pts) < 2:
            return QPainterPath()
        if obj.smoothness <= 0.01:
            return BlueprintLayer._straight_path(list(pts))
        return BlueprintLayer._catmull_rom_path(list(pts))

    @staticmethod
    def _straight_path(points: list[tuple[float, float]]) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(QPointF(points[0][0], points[0][1]))
        for x, y in points[1:]:
            path.lineTo(QPointF(x, y))
        return path

    @staticmethod
    def _catmull_rom_path(points: list[tuple[float, float]]) -> QPainterPath:
        path = QPainterPath()
        if len(points) < 2:
            return path
        if len(points) == 2:
            path.moveTo(QPointF(points[0][0], points[0][1]))
            path.lineTo(QPointF(points[1][0], points[1][1]))
            return path
        path.moveTo(QPointF(points[0][0], points[0][1]))
        pts = [points[0]] + list(points) + [points[-1]]
        for i in range(1, len(pts) - 2):
            p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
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

    @staticmethod
    def _bounding_box(points: list[tuple[float, float]]) -> QRectF:
        if not points:
            return QRectF()
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return QRectF(
            min(xs), min(ys),
            max(1.0, max(xs) - min(xs)),
            max(1.0, max(ys) - min(ys)),
        )

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "blueprint"
        data["marked_hexes"] = [
            [h.q, h.r, c] for h, c in self.marked_hexes.items()
        ]
        data["paths"] = [p.serialize() for p in self.paths.values()]
        data["texts"] = [t.serialize() for t in self.texts.values()]
        return data

    @classmethod
    def deserialize(cls, data: dict) -> BlueprintLayer:
        layer = cls(data.get("name", "Blueprint"))
        layer._base_deserialize(data)
        for entry in data.get("marked_hexes", []):
            if len(entry) >= 3:
                q, r, color = entry[0], entry[1], entry[2]
                layer.marked_hexes[Hex(int(q), int(r))] = str(color)
        for pd in data.get("paths", []):
            obj = BlueprintPath.deserialize(pd)
            layer.paths[obj.id] = obj
        for td in data.get("texts", []):
            obj = BlueprintText.deserialize(td)
            layer.texts[obj.id] = obj
        return layer
