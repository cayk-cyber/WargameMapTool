"""Shape tool - freehand-drawn filled polygon shapes."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen, QBrush

from app.commands.command_stack import CommandStack
from app.commands.shape_commands import (
    MoveShapeCommand,
    PlaceShapeCommand,
    RemoveShapeCommand,
)
from app.hex.hex_math import Hex, Layout
from app.layers.shape_layer import ShapeLayer
from app.models.shape_object import ShapeObject
from app.models.project import Project
from app.tools.base_tool import Tool

# Handle size in screen pixels
_HANDLE_SCREEN_PX = 5.0
_HANDLE_HIT_RADIUS_PX = 10.0

# Minimum distance between consecutive raw mouse points (world pixels)
_MIN_POINT_DISTANCE = 2.0

# Maximum Douglas-Peucker epsilon at smoothness=1.0
_MAX_DP_EPSILON = 15.0


def _point_to_line_dist(
    px: float, py: float,
    ax: float, ay: float, bx: float, by: float,
) -> float:
    dx, dy = bx - ax, by - ay
    len_sq = dx * dx + dy * dy
    if len_sq == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _douglas_peucker(
    points: list[tuple[float, float]], epsilon: float,
) -> list[tuple[float, float]]:
    if len(points) <= 2:
        return list(points)
    dmax = 0.0
    index = 0
    ax, ay = points[0]
    bx, by = points[-1]
    for i in range(1, len(points) - 1):
        d = _point_to_line_dist(points[i][0], points[i][1], ax, ay, bx, by)
        if d > dmax:
            dmax = d
            index = i
    if dmax > epsilon:
        left = _douglas_peucker(points[: index + 1], epsilon)
        right = _douglas_peucker(points[index:], epsilon)
        return left[:-1] + right
    return [points[0], points[-1]]


class ShapeTool(Tool):
    # Clipboard shared across ShapeTool instances
    _clipboard: ShapeObject | None = None

    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack
        self.mode: str = "draw"  # "draw" or "select"
        self._pre_select_mode: str = "draw"
        self._mode_changed_cb = None  # type: ignore[assignment]

        # Draw settings
        self.smoothness: float = 0.5
        self.fill_color: str = "#3399ff"
        self.fill_texture_id: str = ""
        self.fill_texture_zoom: float = 1.0
        self.fill_texture_rotation: float = 0.0
        self.fill_opacity: float = 1.0
        self.outline_enabled: bool = False
        self.outline_color: str = "#000000"
        self.outline_width: float = 2.0
        self.outline_texture_id: str = ""
        self.outline_texture_zoom: float = 1.0
        self.outline_texture_rotation: float = 0.0
        self.opacity: float = 1.0
        # Outer-edge hardness for the fill: 1.0 = crisp, lower = soft feather.
        self.hardness: float = 1.0

        # Draw mode state
        self._is_drawing: bool = False
        self._current_points: list[tuple[float, float]] = []
        self._hover_world_pos: tuple[float, float] | None = None

        # Select mode state
        self._selected: ShapeObject | None = None
        self._drag_active: bool = False
        self._drag_start: tuple[float, float] = (0.0, 0.0)
        self._drag_origin_points: list[tuple[float, float]] = []
        self._cached_inv_scale: float = 1.0

        self.on_selection_changed = None

    def reset_to_defaults(self) -> None:
        self.mode = "draw"
        self.smoothness = 0.5
        self.fill_color = "#3399ff"
        self.fill_texture_id = ""
        self.fill_texture_zoom = 1.0
        self.fill_texture_rotation = 0.0
        self.fill_opacity = 1.0
        self.outline_enabled = False
        self.outline_color = "#000000"
        self.outline_width = 2.0
        self.outline_texture_id = ""
        self.outline_texture_zoom = 1.0
        self.outline_texture_rotation = 0.0
        self.opacity = 1.0
        self.hardness = 1.0
        self._is_drawing = False
        self._current_points = []
        self._hover_world_pos = None
        self._selected = None
        self._drag_active = False

    @property
    def name(self) -> str:
        return "Shape"

    @property
    def cursor(self) -> Qt.CursorShape:
        if self.mode == "draw":
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.ArrowCursor

    def _notify_selection(self) -> None:
        if self.on_selection_changed:
            self.on_selection_changed(self._selected)

    def _get_active_layer(self) -> ShapeLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, ShapeLayer):
            return layer
        return None

    # --- Mouse events ---

    def mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        layer = self._get_active_layer()
        if layer is None:
            return

        wx, wy = world_pos.x(), world_pos.y()

        if self.mode == "draw":
            if event.button() == Qt.MouseButton.LeftButton:
                self._is_drawing = True
                self._current_points = [(wx, wy)]
            elif event.button() == Qt.MouseButton.RightButton:
                hit = layer.hit_test(wx, wy)
                if hit:
                    cmd = RemoveShapeCommand(layer, hit)
                    self._command_stack.execute(cmd)

        else:  # select mode
            if event.button() == Qt.MouseButton.RightButton:
                # Right-click deletes shape under cursor (same as Draw mode)
                hit = layer.hit_test(wx, wy)
                if hit:
                    cmd = RemoveShapeCommand(layer, hit)
                    self._command_stack.execute(cmd)
                    if self._selected and self._selected.id == hit.id:
                        self._selected = None
                        self._notify_selection()
                return
            if event.button() != Qt.MouseButton.LeftButton:
                return

            hit = layer.hit_test(wx, wy)
            if hit and self._selected and hit.id == self._selected.id:
                # Click on the already-selected shape: start drag
                self._drag_active = True
                self._drag_start = (wx, wy)
                self._drag_origin_points = list(self._selected.points)
            elif hit:
                # Click on a different shape: select it
                self._selected = hit
                self._notify_selection()
            else:
                # Click on empty space: deselect
                self._selected = None
                self._notify_selection()

    def mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> bool | None:
        wx, wy = world_pos.x(), world_pos.y()
        self._hover_world_pos = (wx, wy)

        if self.mode == "draw":
            if self._is_drawing and (event.buttons() & Qt.MouseButton.LeftButton):
                if self._current_points:
                    last_x, last_y = self._current_points[-1]
                    if math.hypot(wx - last_x, wy - last_y) < _MIN_POINT_DISTANCE:
                        return
                self._current_points.append((wx, wy))

        elif self.mode == "select":
            if self._drag_active and self._selected:
                sx, sy = self._drag_start
                dx, dy = wx - sx, wy - sy
                self._selected.points = [
                    (ox + dx, oy + dy) for ox, oy in self._drag_origin_points
                ]
                self._selected.increment_points_version()
                layer = self._get_active_layer()
                if layer:
                    layer.mark_dirty()

    def _commit_current_drawing(self) -> None:
        """Finalise and place a ShapeObject from the currently-drawn points.

        Shared by mouse-release and the Enter-key commit path so users can
        finish a freehand shape without needing to release the mouse at a
        specific point.
        """
        self._is_drawing = False

        if len(self._current_points) < 3:
            self._current_points.clear()
            return

        epsilon = self.smoothness * _MAX_DP_EPSILON
        simplified = (
            _douglas_peucker(self._current_points, epsilon)
            if epsilon > 0
            else list(self._current_points)
        )

        if len(simplified) < 3:
            self._current_points.clear()
            return

        layer = self._get_active_layer()
        if layer is None:
            self._current_points.clear()
            return

        obj = ShapeObject(
            points=simplified,
            smoothness=self.smoothness,
            fill_color=self.fill_color,
            fill_texture_id=self.fill_texture_id,
            fill_texture_zoom=self.fill_texture_zoom,
            fill_texture_rotation=self.fill_texture_rotation,
            fill_opacity=self.fill_opacity,
            outline_enabled=self.outline_enabled,
            outline_color=self.outline_color,
            outline_width=self.outline_width,
            outline_texture_id=self.outline_texture_id,
            outline_texture_zoom=self.outline_texture_zoom,
            outline_texture_rotation=self.outline_texture_rotation,
            opacity=self.opacity,
            hardness=self.hardness,
        )
        cmd = PlaceShapeCommand(layer, obj)
        self._command_stack.execute(cmd)
        self._current_points.clear()

    def mouse_release(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        if self.mode == "draw":
            if event.button() == Qt.MouseButton.LeftButton and self._is_drawing:
                self._commit_current_drawing()

        elif self.mode == "select":
            if event.button() == Qt.MouseButton.LeftButton and self._drag_active:
                self._drag_active = False
                if self._selected:
                    layer = self._get_active_layer()
                    if layer:
                        wx, wy = world_pos.x(), world_pos.y()
                        sx, sy = self._drag_start
                        dx, dy = wx - sx, wy - sy
                        # Restore origin for undo correctness
                        self._selected.points = list(self._drag_origin_points)
                        self._selected.increment_points_version()
                        if dx != 0.0 or dy != 0.0:
                            cmd = MoveShapeCommand(layer, self._selected, dx, dy)
                            self._command_stack.execute(cmd)
                        else:
                            layer.mark_dirty()

    def key_press(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # V = toggle select mode
        if key == Qt.Key.Key_V and not ctrl and not shift:
            if self.mode == "select":
                self.mode = self._pre_select_mode
            else:
                self._pre_select_mode = self.mode
                self.mode = "select"
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

        # Ctrl+C / Ctrl+V
        if ctrl and key == Qt.Key.Key_C and self._selected:
            import copy as _copy
            cb = _copy.copy(self._selected)
            import uuid as _uuid
            cb.id = str(_uuid.uuid4())
            cb.points = list(self._selected.points)
            ShapeTool._clipboard = cb
            return
        if ctrl and key == Qt.Key.Key_V and ShapeTool._clipboard is not None:
            layer = self._get_active_layer()
            if layer is not None:
                import copy as _copy
                import uuid as _uuid
                src = ShapeTool._clipboard
                pasted = _copy.copy(src)
                pasted.id = str(_uuid.uuid4())
                pasted.points = [(x + 15.0, y + 15.0) for x, y in src.points]
                try:
                    pasted.increment_points_version()
                except Exception:
                    pass
                cmd = PlaceShapeCommand(layer, pasted)
                self._command_stack.execute(cmd)
                self._selected = pasted
                self._notify_selection()
                ShapeTool._clipboard = pasted
            return

        # Arrow nudge: translate all points of selected shape
        if self._selected and self.mode == "select" and key in (
            Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
        ):
            step = 10.0 if shift else 1.0
            dx = (-step if key == Qt.Key.Key_Left else
                  step if key == Qt.Key.Key_Right else 0.0)
            dy = (-step if key == Qt.Key.Key_Up else
                  step if key == Qt.Key.Key_Down else 0.0)
            layer = self._get_active_layer()
            if layer is not None:
                cmd = MoveShapeCommand(layer, self._selected, dx, dy)
                self._command_stack.execute(cmd)
            return

        # Enter = commit freehand draw (treat like mouse-release-equivalent)
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._is_drawing:
            self._commit_current_drawing()
            return

        if key == Qt.Key.Key_Delete and self._selected:
            layer = self._get_active_layer()
            if layer:
                cmd = RemoveShapeCommand(layer, self._selected)
                self._command_stack.execute(cmd)
                self._selected = None
                self._notify_selection()
        elif key == Qt.Key.Key_Escape:
            if self._is_drawing:
                self._is_drawing = False
                self._current_points.clear()
            else:
                self._selected = None
                self._notify_selection()

    # --- Overlay rendering ---

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        transform = painter.worldTransform()
        zoom_scale = transform.m11() if transform.m11() > 0 else 1.0
        self._cached_inv_scale = 1.0 / zoom_scale

        # Draw mode: full WYSIWYG preview by swapping a temp ShapeObject
        # built from the collected points (+ rubber-band endpoint) into
        # the active ShapeLayer and calling _paint_content at 50 %.  This
        # shows the actual fill colour / fill texture / outline colour /
        # outline texture / smoothness / hardness / opacity in situ.
        if self.mode == "draw" and self._is_drawing and self._current_points:
            pts = list(self._current_points)
            # Include the current cursor as the live rubber-band endpoint
            # so the preview closes properly.
            if self._hover_world_pos and (
                not pts or pts[-1] != tuple(self._hover_world_pos)
            ):
                pts = pts + [tuple(self._hover_world_pos)]
            if len(pts) >= 2:
                layer = self._get_active_layer()
                if layer is not None:
                    preview_obj = ShapeObject(
                        points=pts,
                        smoothness=self.smoothness,
                        fill_color=self.fill_color,
                        fill_texture_id=self.fill_texture_id,
                        fill_texture_zoom=self.fill_texture_zoom,
                        fill_texture_rotation=self.fill_texture_rotation,
                        fill_opacity=self.fill_opacity,
                        outline_enabled=self.outline_enabled,
                        outline_color=self.outline_color,
                        outline_width=self.outline_width,
                        outline_texture_id=self.outline_texture_id,
                        outline_texture_zoom=self.outline_texture_zoom,
                        outline_texture_rotation=self.outline_texture_rotation,
                        opacity=self.opacity,
                        hardness=self.hardness,
                    )
                    real = layer.shapes
                    layer.shapes = {preview_obj.id: preview_obj}
                    painter.save()
                    painter.setOpacity(0.5)
                    try:
                        layer._paint_content(painter, viewport_rect, layout)
                    finally:
                        layer.shapes = real
                        painter.restore()
            # Keep a thin dashed outline so the user always sees the
            # raw polygon edges even before smoothing kicks in and even
            # while the preview fill is near-transparent.
            stroke_color = QColor(self.fill_color)
            stroke_color.setAlpha(200)
            pen = QPen(stroke_color, max(self.outline_width if self.outline_enabled else 2.0, 2.0))
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            # Draw collected segments
            for i in range(len(pts) - 1):
                painter.drawLine(QPointF(pts[i][0], pts[i][1]), QPointF(pts[i + 1][0], pts[i + 1][1]))
            # Closing segment back to start
            if len(pts) >= 2 and self._hover_world_pos:
                painter.drawLine(QPointF(*self._hover_world_pos), QPointF(pts[0][0], pts[0][1]))

        # Select mode: selection highlight (dashed bounding box)
        if self.mode == "select" and self._selected:
            obj = self._selected
            inv_scale = self._cached_inv_scale
            if obj.points:
                bbox = ShapeLayer._bounding_box(obj.points)
                sel_pen = QPen(QColor(0, 120, 215), 1.5 * inv_scale)
                sel_pen.setStyle(Qt.PenStyle.DashLine)
                sel_pen.setCosmetic(True)
                painter.setPen(sel_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(bbox)
