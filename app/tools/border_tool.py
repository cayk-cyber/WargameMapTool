"""Border tool - place, select, and edit border objects along hex edges."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen

from app.commands.command import CompoundCommand
from app.commands.command_stack import CommandStack
from app.commands.border_commands import (
    PlaceBorderCommand,
    RemoveBorderCommand,
)
from app.hex.hex_math import (
    Hex,
    Layout,
    hex_edge_key,
    hex_edge_vertices,
    hex_neighbor,
    hex_to_pixel,
    nearest_hex_edge,
)
from app.layers.border_layer import BorderLayer
from app.models.border_object import BorderObject
from app.models.project import Project
from app.tools.base_tool import Tool


class BorderTool(Tool):
    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack
        self.mode: str = "place"  # "place" or "select"
        self._pre_select_mode: str = "place"
        self._mode_changed_cb = None  # type: ignore[assignment]

        # Placement settings
        self.color: str = "#000000"
        self.width: float = 3.0
        self.line_type: str = "solid"
        self.element_size: float = 4.0
        self.gap_size: float = 4.0
        self.dash_cap: str = "round"  # "flat", "round", "square"
        self.hatch_rotation: float = 45.0  # for line_type == "hatch"
        # Fixed-count distribution: when > 0 the stroke contains exactly
        # this many evenly spaced dots / dashes / hatches, overriding
        # element_size / gap_size.
        self.element_count: int = 0
        # Only used when element_count > 0: when True, the first and
        # last elements sit ON the hex corners; when False the corners
        # stay empty and all elements sit INSIDE the stroke.
        self.include_corners: bool = True
        self.opacity: float = 1.0
        self.outline: bool = False
        self.outline_color: str = "#000000"
        self.outline_width: float = 1.0
        self.outline_opacity: float = 1.0
        self.offset: float = 0.0

        # Hover state
        self._hover_edge: tuple[Hex, int] | None = None  # (hex, direction)
        self._hover_offset_sign: float = 1.0
        self._last_world_pos: QPointF = QPointF(0, 0)

        # Drag state (place mode)
        self._is_dragging: bool = False
        self._drag_command: CompoundCommand | None = None
        self._placed_edges_in_drag: set = set()

        # Select mode state
        self._selected: BorderObject | None = None
        self._interaction = None

        # Selection change callback
        self.on_selection_changed = None

        # ---- Placement staging (shared stage-then-commit workflow) ----
        # placement_mode: "quality" = render on click, "performance" =
        # stage click into _staged_borders; MainWindow shows a floating
        # Commit bar that aggregates staged items across all tools.
        # Only applies in mode == "place"; Select mode ignores staging.
        self.placement_mode: str = "quality"
        # Keyed by (hex_q, hex_r, direction) = the owner-placement slot,
        # which matches ``_placed_edges_in_drag`` so dedup rules stay
        # consistent between Quality and Performance paths.
        self._staged_borders: dict[tuple, BorderObject] = {}
        # Callback fires with the current staged count after any add /
        # remove / commit / discard so MainWindow can update the bar.
        self._staged_changed_cb = None  # type: ignore[assignment]

    def reset_to_defaults(self) -> None:
        """Reset all user-facing settings to constructor defaults."""
        self.mode = "place"
        self.color = "#000000"
        self.width = 3.0
        self.line_type = "solid"
        self.element_size = 4.0
        self.gap_size = 4.0
        self.dash_cap = "round"
        self.hatch_rotation = 45.0
        self.element_count = 0
        self.include_corners = True
        self.outline = False
        self.outline_color = "#000000"
        self.outline_width = 1.0
        self.offset = 0.0
        self._hover_edge = None
        self._selected = None
        self._interaction = None
        self._is_dragging = False
        self._drag_command = None
        self._placed_edges_in_drag = set()

    @property
    def name(self) -> str:
        return "Border"

    @property
    def cursor(self) -> Qt.CursorShape:
        if self.mode == "place":
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.ArrowCursor

    def _get_active_border_layer(self) -> BorderLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, BorderLayer):
            return layer
        return None

    def _get_layout(self) -> Layout:
        return self._project.grid_config.create_layout()

    def _notify_selection(self) -> None:
        """Notify listener that the selected object changed."""
        if self.on_selection_changed:
            self.on_selection_changed(self._selected)

    # --- Place mode helpers ---

    def _place_at_hover(self, layer: BorderLayer, layout: Layout) -> None:
        """Place a border owned by the currently-hovered hex on its nearest edge.

        With the owner-based storage model, two borders can coexist on the
        same shared edge — one anchored to each adjacent hex.  Hovering
        inside hex A gives A ownership; hovering inside hex B gives B
        ownership.  Offset is signed: cursor position relative to the edge
        midpoint determines which side the line is shifted toward.
        """
        if self._hover_edge is None:
            return

        hex_c, direction = self._hover_edge
        neighbor = hex_neighbor(hex_c, direction)
        placement_key = (hex_c.q, hex_c.r, direction)

        if placement_key in self._placed_edges_in_drag:
            return
        if layer.get_border_owned_by(hex_c, direction) is not None:
            return  # Owner-slot already occupied (the OTHER hex can still have its own border)

        # Performance mode: owner-slot may already be in the STAGE too;
        # skip re-staging the same slot in a single drag.
        if (self.placement_mode == "performance"
                and placement_key in self._staged_borders):
            return
        self._placed_edges_in_drag.add(placement_key)

        obj = BorderObject(
            hex_a_q=hex_c.q,
            hex_a_r=hex_c.r,
            hex_b_q=neighbor.q,
            hex_b_r=neighbor.r,
            color=self.color,
            width=self.width,
            line_type=self.line_type,
            element_size=self.element_size,
            gap_size=self.gap_size,
            dash_cap=self.dash_cap,
            hatch_rotation=self.hatch_rotation,
            element_count=self.element_count,
            include_corners=self.include_corners,
            opacity=self.opacity,
            outline=self.outline,
            outline_color=self.outline_color,
            outline_width=self.outline_width,
            outline_opacity=self.outline_opacity,
            offset=self.offset * self._hover_offset_sign,
        )

        if self.placement_mode == "performance":
            # Performance path: stash the fully-constructed BorderObject,
            # don't execute the command yet.  MainWindow's Commit bar will
            # flush the staged dict into one CompoundCommand later.
            self._staged_borders[placement_key] = obj
            self._notify_staged_changed()
            return

        cmd = PlaceBorderCommand(layer, obj)
        cmd.execute()
        if self._drag_command:
            self._drag_command._commands.append(cmd)

    # --- Mouse events ---

    def mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        layer = self._get_active_border_layer()
        if layer is None:
            return

        wx, wy = world_pos.x(), world_pos.y()
        layout = self._get_layout()

        if self.mode == "place":
            if event.button() == Qt.MouseButton.LeftButton:
                self._is_dragging = True
                self._drag_command = CompoundCommand("Place borders")
                self._placed_edges_in_drag = set()
                self._place_at_hover(layer, layout)

            elif event.button() == Qt.MouseButton.RightButton:
                if self._hover_edge:
                    hex_c, direction = self._hover_edge
                    placement_key = (hex_c.q, hex_c.r, direction)
                    # Staging takes priority: if the hovered slot is still
                    # in the stage, pull it OUT instead of deleting any
                    # committed border.  Mirrors Fill's Ctrl+RMB removal.
                    if placement_key in self._staged_borders:
                        self._staged_borders.pop(placement_key, None)
                        self._notify_staged_changed()
                        return
                    # Only remove the border owned by the HOVERED hex (the
                    # other-side hex may still own its own border at this edge).
                    existing = layer.get_border_owned_by(hex_c, direction)
                    if existing:
                        cmd = RemoveBorderCommand(layer, existing)
                        self._command_stack.execute(cmd)

        else:  # select mode
            if event.button() == Qt.MouseButton.RightButton:
                # Right-click deletes border under cursor (same as Place mode)
                hit = layer.hit_test(wx, wy, layout)
                if hit:
                    cmd = RemoveBorderCommand(layer, hit)
                    self._command_stack.execute(cmd)
                    if self._selected and self._selected is hit:
                        self._selected = None
                        self._notify_selection()
                return
            if event.button() != Qt.MouseButton.LeftButton:
                return

            # Try selecting a border
            hit = layer.hit_test(wx, wy, layout)
            if hit:
                self._selected = hit
                self._notify_selection()
            else:
                self._selected = None
                self._notify_selection()

    def mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        self._last_world_pos = world_pos
        wx, wy = world_pos.x(), world_pos.y()

        layer = self._get_active_border_layer()
        if layer is None:
            self._hover_edge = None
            return

        layout = self._get_layout()

        if self.mode == "place":
            # Update hover edge — only within valid hexes
            if not self._project.grid_config.is_valid_hex(hex_coord):
                self._hover_edge = None
            else:
                direction, dist = nearest_hex_edge(layout, hex_coord, wx, wy)
                if dist < self._project.grid_config.hex_size * 0.6:
                    self._hover_edge = (hex_coord, direction)
                    # Compute offset sign: positive = toward canonical hex_b, negative = toward hex_a
                    if self.offset != 0.0:
                        neighbor = hex_neighbor(hex_coord, direction)
                        c_ax, c_ay = hex_to_pixel(layout, hex_coord)
                        c_bx, c_by = hex_to_pixel(layout, neighbor)
                        ndx, ndy = c_bx - c_ax, c_by - c_ay
                        nlen = math.hypot(ndx, ndy)
                        if nlen > 0:
                            nx, ny = ndx / nlen, ndy / nlen
                            v1, v2 = hex_edge_vertices(layout, hex_coord, direction)
                            emx = (v1[0] + v2[0]) / 2
                            emy = (v1[1] + v2[1]) / 2
                            dot = (wx - emx) * nx + (wy - emy) * ny
                            # Normal points hex_coord → neighbour.  In the
                            # owner-based model `hex_coord` is always the
                            # owner, so dot > 0 ⇔ cursor is on the neighbour
                            # side of the edge midpoint → shift toward
                            # neighbour (positive).  dot < 0 → cursor inside
                            # the owner hex → shift inward (negative).
                            self._hover_offset_sign = 1.0 if dot >= 0 else -1.0
                else:
                    self._hover_edge = None

            # Handle drag placement
            if self._is_dragging and (event.buttons() & Qt.MouseButton.LeftButton):
                self._place_at_hover(layer, layout)

    def mouse_release(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        if self.mode == "place":
            if event.button() == Qt.MouseButton.LeftButton and self._is_dragging:
                self._is_dragging = False
                if self._drag_command and not self._drag_command.is_empty:
                    self._command_stack.push_compound(self._drag_command)
                self._drag_command = None
                self._placed_edges_in_drag.clear()

    def key_press(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # Enter / Esc on staged items — mirror the Fill-tool workflow.
        if self._staged_borders:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.commit_staged()
                return
            if key == Qt.Key.Key_Escape:
                self.discard_staged()
                return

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

        if key == Qt.Key.Key_Delete and self._selected:
            layer = self._get_active_border_layer()
            if layer:
                cmd = RemoveBorderCommand(layer, self._selected)
                self._command_stack.execute(cmd)
                self._selected = None
                self._notify_selection()
        elif key == Qt.Key.Key_Escape:
            self._selected = None
            self._notify_selection()

    # --- Overlay rendering ---

    # ------------------------------------------------------------------
    # Placement staging (stage-then-commit workflow)
    # ------------------------------------------------------------------

    def _notify_staged_changed(self) -> None:
        if self._staged_changed_cb is None:
            return
        try:
            self._staged_changed_cb(len(self._staged_borders))
        except Exception:
            pass

    def has_staged(self) -> bool:
        return bool(self._staged_borders)

    def staged_count(self) -> int:
        return len(self._staged_borders)

    def discard_staged(self) -> None:
        """Throw away any staged-but-not-committed borders."""
        if not self._staged_borders:
            return
        self._staged_borders.clear()
        self._notify_staged_changed()

    def commit_staged(self) -> None:
        """Flush every staged border into one CompoundCommand → single
        undo step.  Owner-slots still occupied by a real border on the
        layer at commit time are silently skipped (user may have added
        one via Quality-mode click meanwhile)."""
        if not self._staged_borders:
            return
        layer = self._get_active_border_layer()
        if layer is None:
            self._staged_borders.clear()
            self._notify_staged_changed()
            return
        staged = list(self._staged_borders.values())
        self._staged_borders.clear()
        compound = CompoundCommand(f"Commit {len(staged)} staged border(s)")
        for obj in staged:
            _q, _r, direction = obj.key()
            if layer.get_border_owned_by(obj.hex_a(), direction) is not None:
                continue
            cmd = PlaceBorderCommand(layer, obj)
            cmd.execute()
            compound._commands.append(cmd)
        if compound._commands:
            self._command_stack.push_compound(compound)
        self._notify_staged_changed()

    def _paint_staged_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
    ) -> None:
        """Draw every staged border as a semi-transparent preview in its
        own target style.  Swap-trick: temporarily replace the active
        BorderLayer's .borders dict with the staged dict, call the
        layer's _paint_content, then restore.  This reuses the FULL
        layer rendering (solid / dashed / dotted / hatch + outline) at
        50 % opacity without duplicating any code."""
        if not self._staged_borders:
            return
        layer = self._get_active_border_layer()
        if layer is None:
            return
        real = layer.borders
        # Build a {id → obj} dict matching BorderLayer's storage.
        staged_by_id = {obj.id: obj for obj in self._staged_borders.values()}
        layer.borders = staged_by_id
        painter.save()
        painter.setOpacity(0.5)
        try:
            layer._paint_content(painter, viewport_rect, layout)
        finally:
            layer.borders = real
            painter.restore()

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        # Staged placement preview — always drawn first so hover-highlight
        # (below) and selection-handle rendering stays on top.
        self._paint_staged_overlay(painter, viewport_rect, layout)

        # Place mode: full WYSIWYG hover preview via swap-in-place —
        # construct a temp BorderObject at the hover edge mirroring every
        # tool setting, swap it into the layer and call _paint_content.
        # This reflects opacity, outline_opacity, element_count,
        # include_corners, hatch_rotation, miter-trim etc. that the
        # manual pen-only preview was ignoring.
        if self.mode == "place" and self._hover_edge:
            layer = self._get_active_border_layer()
            if layer is not None:
                hex_c, direction = self._hover_edge
                neighbor = hex_neighbor(hex_c, direction)
                obj = BorderObject(
                    hex_a_q=hex_c.q,
                    hex_a_r=hex_c.r,
                    hex_b_q=neighbor.q,
                    hex_b_r=neighbor.r,
                    color=self.color,
                    width=self.width,
                    line_type=self.line_type,
                    element_size=self.element_size,
                    gap_size=self.gap_size,
                    dash_cap=self.dash_cap,
                    hatch_rotation=self.hatch_rotation,
                    element_count=self.element_count,
                    include_corners=self.include_corners,
                    opacity=self.opacity,
                    outline=self.outline,
                    outline_color=self.outline_color,
                    outline_width=self.outline_width,
                    outline_opacity=self.outline_opacity,
                    offset=self.offset * self._hover_offset_sign,
                )
                real = layer.borders
                layer.borders = {obj.id: obj}
                painter.save()
                painter.setOpacity(0.5)
                try:
                    layer._paint_content(painter, viewport_rect, layout)
                finally:
                    layer.borders = real
                    painter.restore()

        # Select mode: draw selection highlight
        if self.mode == "select" and self._selected:
            obj = self._selected
            layer = self._get_active_border_layer()
            if layer:
                path = layer._compute_border_path(layout, obj)
                if not path.isEmpty():
                    effective_width = obj.width
                    if obj.line_type == "dotted":
                        effective_width = max(obj.width, obj.element_size)
                    sel_pen = QPen(QColor(0, 120, 255), max(effective_width + 4, 6))
                    sel_pen.setCosmetic(False)
                    sel_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    sel_pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(sel_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(path)
