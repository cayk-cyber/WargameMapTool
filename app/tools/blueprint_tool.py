"""Blueprint tool - 4 modes: Hex / Freeform / Text / Select."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QKeyEvent, QMouseEvent, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import QInputDialog

from app.commands.blueprint_commands import (
    ClearMarkedHexCommand,
    EditBlueprintTextCommand,
    MoveBlueprintPathCommand,
    MoveBlueprintTextCommand,
    PlaceBlueprintPathCommand,
    PlaceBlueprintTextCommand,
    RemoveBlueprintPathCommand,
    RemoveBlueprintTextCommand,
    SetMarkedHexCommand,
)
from app.commands.command_stack import CommandStack
from app.hex.hex_math import Hex, Layout, hex_corners, hex_to_pixel
from app.layers.blueprint_layer import BlueprintLayer
from app.models.blueprint_objects import BlueprintPath, BlueprintText
from app.models.project import Project
from app.tools.base_tool import Tool


# Mouse / handle tuning
_MIN_POINT_DISTANCE = 2.0
_MAX_DP_EPSILON = 15.0
_HANDLE_SCREEN_PX = 5.0


def _point_to_line_dist(
    px: float, py: float,
    ax: float, ay: float, bx: float, by: float,
) -> float:
    dx, dy = bx - ax, by - ay
    len_sq = dx * dx + dy * dy
    if len_sq == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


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
    else:
        return [points[0], points[-1]]


class BlueprintTool(Tool):
    """4-mode Blueprint tool: Hex / Freeform / Text / Select."""

    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack
        self.mode: str = "hex"   # "hex" | "freeform" | "text" | "select"
        self._pre_select_mode: str = "hex"
        self._mode_changed_cb = None  # type: ignore[assignment]

        # Shared colour across the three creation modes.  Each committed
        # element stores its OWN colour, so the user may freely re-mix.
        self.current_color: str = "#1e88e5"

        # Freeform draw settings
        self.path_width: float = 4.0
        self.path_smoothness: float = 0.5

        # Text settings
        self.text_size: float = 24.0
        # Content for the NEXT text placement (edited via Tool Options)
        self.pending_text: str = ""
        # When True, a small QInputDialog opens on every Text placement
        # so the user can type the content per-click (mirrors the Text
        # layer's "Open Content on Placement" checkbox).
        self.open_content_on_placement: bool = False

        # Freeform draw state
        self._is_drawing: bool = False
        self._current_points: list[tuple[float, float]] = []

        # Select state
        self._selected_path: BlueprintPath | None = None
        self._selected_text: BlueprintText | None = None
        self._interaction: str | None = None  # "drag_path" | "drag_text"
        self._drag_start_world: tuple[float, float] = (0.0, 0.0)
        self._drag_start_points: list[tuple[float, float]] = []
        self._drag_start_xy: tuple[float, float] = (0.0, 0.0)
        self._cached_inv_scale: float = 1.0

        # Hover
        self._hover_world_pos: tuple[float, float] | None = None

        # Selection change callback
        self.on_selection_changed = None

    def reset_to_defaults(self) -> None:
        self.mode = "hex"
        self.current_color = "#1e88e5"
        self.path_width = 4.0
        self.path_smoothness = 0.5
        self.text_size = 24.0
        self.pending_text = ""
        self.open_content_on_placement = False
        self._is_drawing = False
        self._current_points = []
        self._selected_path = None
        self._selected_text = None
        self._interaction = None

    @property
    def name(self) -> str:
        return "Blueprint"

    @property
    def cursor(self) -> Qt.CursorShape:
        if self.mode in ("freeform", "text", "hex"):
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.ArrowCursor

    def _notify_selection(self) -> None:
        if self.on_selection_changed:
            self.on_selection_changed(self._selected_path, self._selected_text)

    def _get_active_layer(self) -> BlueprintLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, BlueprintLayer):
            return layer
        return None

    # ---- Mouse ----

    def mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        layer = self._get_active_layer()
        if layer is None:
            return
        wx, wy = world_pos.x(), world_pos.y()

        if self.mode == "hex":
            if event.button() == Qt.MouseButton.LeftButton:
                # Left-click ALWAYS paints the current colour onto the
                # hex.  Previously a second left-click would toggle the
                # fill off — that behaviour has been removed because it
                # made changing a hex's colour a two-click operation
                # (first click erased, second click re-painted with
                # new colour).  Right-click is now the ONLY way to clear.
                existing = layer.marked_hexes.get(hex_coord)
                if existing != self.current_color:
                    self._command_stack.execute(
                        SetMarkedHexCommand(layer, hex_coord, self.current_color),
                    )
            elif event.button() == Qt.MouseButton.RightButton:
                if hex_coord in layer.marked_hexes:
                    self._command_stack.execute(
                        ClearMarkedHexCommand(layer, hex_coord),
                    )
            return

        if self.mode == "freeform":
            if event.button() == Qt.MouseButton.LeftButton:
                self._is_drawing = True
                self._current_points = [(wx, wy)]
            elif event.button() == Qt.MouseButton.RightButton:
                # Right-click erases the path under cursor.
                hit = layer.hit_test_path(wx, wy)
                if hit:
                    self._command_stack.execute(
                        RemoveBlueprintPathCommand(layer, hit),
                    )
            return

        if self.mode == "text":
            if event.button() == Qt.MouseButton.LeftButton:
                self._place_text(layer, wx, wy)
            elif event.button() == Qt.MouseButton.RightButton:
                hit = layer.hit_test_text(wx, wy)
                if hit:
                    self._command_stack.execute(
                        RemoveBlueprintTextCommand(layer, hit),
                    )
            return

        # select mode
        if event.button() == Qt.MouseButton.RightButton:
            # Delete under cursor: text takes priority over path, hex last.
            hit_text = layer.hit_test_text(wx, wy)
            if hit_text:
                self._command_stack.execute(
                    RemoveBlueprintTextCommand(layer, hit_text),
                )
                if self._selected_text and self._selected_text.id == hit_text.id:
                    self._selected_text = None
                    self._notify_selection()
                return
            hit_path = layer.hit_test_path(wx, wy)
            if hit_path:
                self._command_stack.execute(
                    RemoveBlueprintPathCommand(layer, hit_path),
                )
                if self._selected_path and self._selected_path.id == hit_path.id:
                    self._selected_path = None
                    self._notify_selection()
                return
            if hex_coord in layer.marked_hexes:
                self._command_stack.execute(
                    ClearMarkedHexCommand(layer, hex_coord),
                )
                return
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        # LMB: try text first, then path, then hex (text/path drag; hex just selects).
        hit_text = layer.hit_test_text(wx, wy)
        if hit_text:
            self._selected_text = hit_text
            self._selected_path = None
            self._interaction = "drag_text"
            self._drag_start_world = (wx, wy)
            self._drag_start_xy = (hit_text.x, hit_text.y)
            layer._drag_hidden_text_ids = {hit_text.id}
            layer.mark_dirty()
            self._notify_selection()
            return

        hit_path = layer.hit_test_path(wx, wy)
        if hit_path:
            self._selected_path = hit_path
            self._selected_text = None
            self._interaction = "drag_path"
            self._drag_start_world = (wx, wy)
            self._drag_start_points = [
                (float(x), float(y)) for (x, y) in hit_path.points
            ]
            layer._drag_hidden_path_ids = {hit_path.id}
            layer.mark_dirty()
            self._notify_selection()
            return

        self._selected_path = None
        self._selected_text = None
        self._interaction = None
        self._notify_selection()

    def mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> bool | None:
        wx, wy = world_pos.x(), world_pos.y()
        self._hover_world_pos = (wx, wy)

        if self.mode == "hex" and (event.buttons() & Qt.MouseButton.LeftButton):
            # Drag-paint hexes: only set hexes that are NOT yet marked with
            # the current colour (prevents paint-over-paint toggle thrash).
            layer = self._get_active_layer()
            if layer is not None:
                existing = layer.marked_hexes.get(hex_coord)
                if existing != self.current_color:
                    self._command_stack.execute(
                        SetMarkedHexCommand(layer, hex_coord, self.current_color),
                    )
            return

        if self.mode == "freeform":
            if self._is_drawing and (event.buttons() & Qt.MouseButton.LeftButton):
                if self._current_points:
                    lx, ly = self._current_points[-1]
                    if math.hypot(wx - lx, wy - ly) < _MIN_POINT_DISTANCE:
                        return
                self._current_points.append((wx, wy))
            return

        if self.mode == "select":
            if self._interaction == "drag_path" and self._selected_path:
                dx = wx - self._drag_start_world[0]
                dy = wy - self._drag_start_world[1]
                self._selected_path.points = [
                    (sx + dx, sy + dy) for (sx, sy) in self._drag_start_points
                ]
                self._selected_path.increment_points_version()
            elif self._interaction == "drag_text" and self._selected_text:
                dx = wx - self._drag_start_world[0]
                dy = wy - self._drag_start_world[1]
                self._selected_text.x = self._drag_start_xy[0] + dx
                self._selected_text.y = self._drag_start_xy[1] + dy

    def mouse_release(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        if self.mode == "freeform":
            if event.button() == Qt.MouseButton.LeftButton and self._is_drawing:
                self._is_drawing = False
                if len(self._current_points) < 2:
                    self._current_points.clear()
                    return
                epsilon = self.path_smoothness * _MAX_DP_EPSILON
                if epsilon > 0:
                    simplified = _douglas_peucker(self._current_points, epsilon)
                else:
                    simplified = list(self._current_points)
                if len(simplified) < 2:
                    self._current_points.clear()
                    return
                layer = self._get_active_layer()
                if layer is None:
                    self._current_points.clear()
                    return
                obj = BlueprintPath(
                    points=simplified,
                    color=self.current_color,
                    width=self.path_width,
                    smoothness=self.path_smoothness,
                )
                self._command_stack.execute(
                    PlaceBlueprintPathCommand(layer, obj),
                )
                self._current_points.clear()
            return

        if self.mode == "select":
            layer = self._get_active_layer()
            if self._interaction == "drag_path" and self._selected_path and layer:
                layer._drag_hidden_path_ids = set()
                wx, wy = world_pos.x(), world_pos.y()
                dx = wx - self._drag_start_world[0]
                dy = wy - self._drag_start_world[1]
                # Restore pre-drag positions so the command's redo can apply
                # the delta cleanly.
                self._selected_path.points = list(self._drag_start_points)
                self._selected_path.increment_points_version()
                if dx != 0.0 or dy != 0.0:
                    self._command_stack.execute(
                        MoveBlueprintPathCommand(
                            layer, self._selected_path, dx, dy,
                        ),
                    )
                else:
                    layer.mark_dirty()
                self._interaction = None
                self._drag_start_points = []
            elif self._interaction == "drag_text" and self._selected_text and layer:
                layer._drag_hidden_text_ids = set()
                wx, wy = world_pos.x(), world_pos.y()
                dx = wx - self._drag_start_world[0]
                dy = wy - self._drag_start_world[1]
                # Restore pre-drag xy then push command.
                self._selected_text.x = self._drag_start_xy[0]
                self._selected_text.y = self._drag_start_xy[1]
                if dx != 0.0 or dy != 0.0:
                    self._command_stack.execute(
                        MoveBlueprintTextCommand(
                            layer, self._selected_text, dx, dy,
                        ),
                    )
                else:
                    layer.mark_dirty()
                self._interaction = None

    def mouse_double_click(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        """In Select mode, double-click a text to edit its content."""
        if self.mode != "select":
            return
        layer = self._get_active_layer()
        if layer is None:
            return
        hit_text = layer.hit_test_text(world_pos.x(), world_pos.y())
        if hit_text:
            new_text, ok = QInputDialog.getText(
                None, "Edit Text", "Text:", text=hit_text.text,
            )
            if ok:
                self._command_stack.execute(
                    EditBlueprintTextCommand(layer, hit_text, text=new_text),
                )

    def _place_text(
        self, layer: BlueprintLayer, wx: float, wy: float,
    ) -> None:
        # Optional per-placement prompt — mirrors TextTool behaviour.
        # QInputDialog's line edit is auto-focused so the user can type
        # immediately and hit Enter.  Confirmed text becomes the new
        # pending_text (reused on subsequent placements until the user
        # changes it via the Tool Options field).
        if self.open_content_on_placement:
            text, ok = QInputDialog.getText(
                None,
                "Place Blueprint Text",
                "Content:",
                text=self.pending_text,
            )
            if not ok:
                return
            text = text.strip()
            if not text:
                return
            self.pending_text = text
        if not self.pending_text:
            return
        obj = BlueprintText(
            x=wx, y=wy,
            text=self.pending_text,
            color=self.current_color,
            size=self.text_size,
        )
        self._command_stack.execute(PlaceBlueprintTextCommand(layer, obj))

    # ---- Keys ----

    def key_press(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # V = toggle Select mode
        if key == Qt.Key.Key_V and not ctrl and not shift:
            if self.mode == "select":
                self.mode = self._pre_select_mode
            else:
                self._pre_select_mode = self.mode
                self.mode = "select"
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

        if key == Qt.Key.Key_Delete:
            layer = self._get_active_layer()
            if layer is None:
                return
            if self._selected_text:
                self._command_stack.execute(
                    RemoveBlueprintTextCommand(layer, self._selected_text),
                )
                self._selected_text = None
                self._notify_selection()
                return
            if self._selected_path:
                self._command_stack.execute(
                    RemoveBlueprintPathCommand(layer, self._selected_path),
                )
                self._selected_path = None
                self._notify_selection()
                return

        if key == Qt.Key.Key_Escape:
            self._selected_path = None
            self._selected_text = None
            self._notify_selection()

        # Arrow nudge for selected text / path.
        if self.mode == "select" and key in (
            Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
        ):
            step = 10.0 if shift else 1.0
            dx = (-step if key == Qt.Key.Key_Left else
                  step if key == Qt.Key.Key_Right else 0.0)
            dy = (-step if key == Qt.Key.Key_Up else
                  step if key == Qt.Key.Key_Down else 0.0)
            layer = self._get_active_layer()
            if layer is None:
                return
            if self._selected_text is not None:
                self._command_stack.execute(
                    MoveBlueprintTextCommand(
                        layer, self._selected_text, dx, dy,
                    ),
                )
            elif self._selected_path is not None:
                self._command_stack.execute(
                    MoveBlueprintPathCommand(
                        layer, self._selected_path, dx, dy,
                    ),
                )

    # ---- Overlay ----

    def paint_overlay(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        transform = painter.worldTransform()
        zoom_scale = transform.m11() if transform.m11() > 0 else 1.0
        self._cached_inv_scale = 1.0 / zoom_scale

        # Hex hover highlight when in Hex mode
        if self.mode == "hex" and hover_hex is not None:
            corners = hex_corners(layout, hover_hex)
            poly = QPainterPath()
            if corners:
                poly.moveTo(corners[0][0], corners[0][1])
                for x, y in corners[1:]:
                    poly.lineTo(x, y)
                poly.closeSubpath()
                c = QColor(self.current_color)
                c.setAlpha(80)
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setBrush(c)
                outline = QColor(self.current_color)
                outline.setAlpha(220)
                pen = QPen(outline, 2.2 * self._cached_inv_scale)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawPath(poly)
                painter.restore()

        # Text hover preview: show the pending text at the cursor so the user
        # sees position/size/colour before clicking.
        if (
            self.mode == "text"
            and self.pending_text
            and self._hover_world_pos is not None
        ):
            hx, hy = self._hover_world_pos
            font = QFont()
            font.setPointSizeF(max(1.0, self.text_size))
            fm = QFontMetricsF(font)
            br = fm.boundingRect(self.pending_text)
            rect = QRectF(
                hx - br.width() / 2.0,
                hy - br.height() / 2.0,
                br.width(),
                br.height(),
            )
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setFont(font)
            c = QColor(self.current_color)
            c.setAlpha(170)
            painter.setPen(c)
            painter.drawText(
                rect, int(Qt.AlignmentFlag.AlignCenter), self.pending_text,
            )
            inv = self._cached_inv_scale
            guide = QColor(self.current_color)
            guide.setAlpha(120)
            pen = QPen(guide, 1.0 * inv, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            painter.restore()

        # Freeform live preview
        if self.mode == "freeform" and self._is_drawing and len(self._current_points) >= 2:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(self.current_color), max(0.5, self.path_width))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            # Straight-line preview; smoothing is applied only on commit.
            path = QPainterPath()
            px, py = self._current_points[0]
            path.moveTo(QPointF(px, py))
            for x, y in self._current_points[1:]:
                path.lineTo(QPointF(x, y))
            painter.setOpacity(0.7)
            painter.drawPath(path)
            painter.restore()

        # Select handles on selected path
        if self.mode == "select" and self._selected_path:
            obj = self._selected_path
            layer = self._get_active_layer()
            if layer is not None and self._interaction == "drag_path":
                path = layer._get_cached_path(obj)
                if not path.isEmpty():
                    pen = QPen(QColor(obj.color), max(0.5, float(obj.width)))
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.save()
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(path)
                    painter.restore()
            inv = self._cached_inv_scale
            handle_r = _HANDLE_SCREEN_PX * inv
            painter.setPen(QPen(QColor(180, 0, 0), 1.5 * inv))
            painter.setBrush(QColor(255, 60, 60))
            for px, py in obj.points:
                painter.drawEllipse(QPointF(px, py), handle_r, handle_r)

        # Select bounding box around selected text
        if self.mode == "select" and self._selected_text:
            layer = self._get_active_layer()
            if layer is not None:
                rect = layer._text_world_rect(self._selected_text)
                if self._interaction == "drag_text":
                    font = QFont()
                    font.setPointSizeF(max(1.0, self._selected_text.size))
                    painter.save()
                    painter.setFont(font)
                    painter.setPen(QColor(self._selected_text.color))
                    painter.drawText(
                        rect, int(Qt.AlignmentFlag.AlignCenter),
                        self._selected_text.text,
                    )
                    painter.restore()
                inv = self._cached_inv_scale
                pen = QPen(QColor(0, 120, 215), 1.5 * inv, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(rect)
