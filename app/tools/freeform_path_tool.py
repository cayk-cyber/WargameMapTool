"""Freeform path tool - draw, select, and edit freeform paths."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen

from app.commands.command_stack import CommandStack
from app.commands.freeform_path_commands import (
    ExtendFreeformPathCommand,
    JoinFreeformPathsCommand,
    MoveFreeformPathCommand,
    MoveFreeformPointCommand,
    PlaceFreeformPathCommand,
    RemoveFreeformPathCommand,
)
from app.hex.hex_math import Hex, Layout
from app.layers.freeform_path_layer import FreeformPathLayer
from app.models.freeform_path_object import FreeformPathObject
from app.models.project import Project
from app.tools.base_tool import Tool

# Handle size in screen pixels
_HANDLE_SCREEN_PX = 5.0
_HANDLE_HIT_RADIUS_PX = 10.0

# Minimum distance between consecutive raw mouse points (world pixels)
_MIN_POINT_DISTANCE = 2.0

# World-pixel threshold between press and release that distinguishes a
# click (vertex at press only) from a hold-drag (vertex at press PLUS
# vertex at release).  5 px filters hand jitter on a click without
# blocking even a small intentional drag.
_HOLD_DRAG_THRESHOLD = 5.0
# Resolution of the Bezier arc produced by the B-key "bend" gesture.
# 24 samples give a smooth curve without flooding the Douglas-Peucker
# simplifier that runs at stroke commit.
_BEND_ARC_SAMPLES = 24

# World-pixel dead-zone before the along-baseline apex shift kicks in.
# Keeps the vertex locked at the sehne midpoint for pure up/down drags
# so tiny unintended horizontal jitter does not skew the arc.
_BEND_ALONG_SHIFT_DEADZONE = 25.0
# Upper clamp for the along-baseline apex shift as a fraction of the
# baseline length.  Keeps the result looking arc-like instead of
# collapsing into an S-curve when the user drags way past the endpoint.
_BEND_ALONG_SHIFT_MAX_FRAC = 0.40


def _compute_bend_arc_points(
    anchor: tuple[float, float],
    endpoint: tuple[float, float],
    cursor: tuple[float, float],
    samples: int = _BEND_ARC_SAMPLES,
) -> list[tuple[float, float]]:
    """Return a list of points along a quadratic Bezier that goes from
    anchor to endpoint and passes through the apex derived from the
    cursor's position relative to the anchor-endpoint baseline.

    The apex has TWO degrees of freedom:
      * perpendicular to the baseline (classic Y-drag → bend depth)
      * along the baseline (X-drag → shifts the apex toward anchor or
        endpoint, making the arc asymmetric so one half tightens and
        the other opens — the "radius" appears to change smoothly as
        the user drags sideways)
    A dead-zone guards the along-baseline axis so a pure vertical
    cursor drag never picks up a tiny horizontal shift.  The shift is
    also clamped to ±``_BEND_ALONG_SHIFT_MAX_FRAC`` × baseline length
    so the arc stays visually bow-shaped even at extreme drags.

    Endpoints are included so the caller can append the whole list
    directly to the stroke buffer.  Degenerate case (anchor==endpoint)
    returns a two-point straight list.
    """
    ax, ay = anchor
    ex, ey = endpoint
    cx, cy = cursor
    mx = (ax + ex) * 0.5
    my = (ay + ey) * 0.5
    dx = ex - ax
    dy = ey - ay
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return [anchor, endpoint]
    # Along-baseline unit vector + perpendicular.
    ux = dx / length
    uy = dy / length
    nx = -uy
    ny = ux
    # Project (cursor - midpoint) onto normal AND tangent.
    px = cx - mx
    py = cy - my
    h = px * nx + py * ny            # perpendicular (bend depth)
    t_along = px * ux + py * uy      # along-baseline (apex shift)
    # Dead-zone: tiny horizontal drags do nothing; past the threshold
    # the shift grows linearly from zero (smooth transition).
    if abs(t_along) < _BEND_ALONG_SHIFT_DEADZONE:
        t_along = 0.0
    else:
        t_along = (
            t_along - _BEND_ALONG_SHIFT_DEADZONE
            if t_along > 0 else
            t_along + _BEND_ALONG_SHIFT_DEADZONE
        )
    # Clamp so the arc stays bow-shaped.
    max_shift = length * _BEND_ALONG_SHIFT_MAX_FRAC
    if t_along > max_shift:
        t_along = max_shift
    elif t_along < -max_shift:
        t_along = -max_shift
    apex_x = mx + ux * t_along + nx * h
    apex_y = my + uy * t_along + ny * h
    # Quadratic Bezier that passes through apex at t=0.5.  When the
    # apex is NOT at the midpoint of the baseline the resulting curve
    # is asymmetric — exactly what we want for the X-shift effect.
    qx = 2.0 * apex_x - mx
    qy = 2.0 * apex_y - my
    pts: list[tuple[float, float]] = []
    for i in range(samples + 1):
        t = i / samples
        omt = 1.0 - t
        bx = omt * omt * ax + 2.0 * omt * t * qx + t * t * ex
        by = omt * omt * ay + 2.0 * omt * t * qy + t * t * ey
        pts.append((bx, by))
    return pts

# Screen-pixel radius used by "Snap to endpoints" to merge a freshly drawn
# stroke with a nearby existing path endpoint.
_SNAP_SCREEN_RADIUS_PX = 12.0

# Maximum Douglas-Peucker epsilon (world pixels) at smoothness=1.0
_MAX_DP_EPSILON = 15.0


def _point_to_line_dist(
    px: float, py: float,
    ax: float, ay: float, bx: float, by: float,
) -> float:
    """Perpendicular distance from point (px, py) to line segment (ax, ay)-(bx, by)."""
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
    """Simplify a polyline using the Douglas-Peucker algorithm."""
    if len(points) <= 2:
        return list(points)

    # Find the point farthest from the line between first and last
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


class FreeformPathTool(Tool):
    # Clipboard shared across FreeformPathTool instances
    _clipboard: FreeformPathObject | None = None

    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack
        self.mode: str = "draw"  # "draw" or "select"
        self._pre_select_mode: str = "draw"
        self._mode_changed_cb = None  # type: ignore[assignment]
        self.draw_on_bottom: bool = False
        # When True, a freshly drawn stroke whose endpoint falls within
        # _SNAP_SCREEN_RADIUS_PX of an existing path's endpoint will
        # extend / join the existing path instead of creating a new one.
        # Overriding modifier: holding Ctrl during mouse_release temporarily
        # inverts this setting for a single draw.
        self.snap_to_endpoints: bool = True

        # Drawing settings
        self.smoothness: float = 0.5
        self.color: str = "#000000"
        self.width: float = 3.0
        self.line_type: str = "solid"
        self.dash_length: float = 6.0
        self.gap_length: float = 4.0
        self.dash_cap: str = "flat"
        self.texture_id: str = ""
        self.texture_zoom: float = 1.0
        self.texture_rotation: float = 0.0
        self.bg_enabled: bool = False
        self.bg_color: str = "#000000"
        self.bg_width: float = 6.0
        self.bg_line_type: str = "solid"
        self.bg_dash_length: float = 6.0
        self.bg_gap_length: float = 4.0
        self.bg_dash_cap: str = "flat"
        self.bg_texture_id: str = ""
        self.bg_texture_zoom: float = 1.0
        self.bg_texture_rotation: float = 0.0
        # Second background path (drawn UNDERNEATH bg1).  Mirrors bg1.
        self.bg2_enabled: bool = False
        self.bg2_color: str = "#000000"
        self.bg2_width: float = 9.0
        self.bg2_line_type: str = "solid"
        self.bg2_dash_length: float = 6.0
        self.bg2_gap_length: float = 4.0
        self.bg2_dash_cap: str = "flat"
        self.bg2_texture_id: str = ""
        self.bg2_texture_zoom: float = 1.0
        self.bg2_texture_rotation: float = 0.0
        self.bg2_opacity: float = 1.0
        self.bg2_hardness: float = 1.0
        self.bg2_as_ring: bool = False
        # Third background path (drawn UNDERNEATH bg2).  Mirrors bg1 / bg2.
        self.bg3_enabled: bool = False
        self.bg3_color: str = "#000000"
        self.bg3_width: float = 12.0
        self.bg3_line_type: str = "solid"
        self.bg3_dash_length: float = 6.0
        self.bg3_gap_length: float = 4.0
        self.bg3_dash_cap: str = "flat"
        self.bg3_texture_id: str = ""
        self.bg3_texture_zoom: float = 1.0
        self.bg3_texture_rotation: float = 0.0
        self.bg3_opacity: float = 1.0
        self.bg3_hardness: float = 1.0
        self.bg3_as_ring: bool = False
        self.opacity: float = 1.0
        self.bg_opacity: float = 1.0
        self.bg_as_ring: bool = False
        self.hardness: float = 1.0    # 1.0 = hard edge, <1.0 = feathered halo
        self.bg_hardness: float = 1.0

        # Draw mode state
        self._is_drawing: bool = False
        self._current_points: list[tuple[float, float]] = []

        # Shift+Click straight-line mode state
        self._shift_points: list[tuple[float, float]] = []
        self._hover_world_pos: tuple[float, float] | None = None

        # Mid-stroke Shift: when the user presses Shift WHILE a freehand
        # stroke is in progress, point-sampling pauses and the cursor
        # instead draws a straight line from this anchor to the current
        # hover position.  Releasing Shift commits the hover position as
        # the next real sample and resets the anchor; the user can then
        # continue freehand drawing (or press Shift again for the next
        # straight segment).
        self._shift_mid_anchor: tuple[float, float] | None = None
        # Bend-while-drawing: after a Shift-held straight preview exists,
        # pressing Alt snapshots the current cursor as the straight-line
        # endpoint and lets the cursor control the apex of a quadratic
        # Bezier arc between anchor + endpoint.  Releasing Alt bakes the
        # arc as sample points and moves the Shift-anchor to the arc end
        # so the next Shift segment continues from there.  Works both in
        # freehand mid-stroke mode (anchor = _shift_mid_anchor from the
        # drag stream) AND in Shift+Click polyline mode (anchor = last
        # polyline vertex; flagged via `_bend_from_polyline`).
        self._bend_endpoint: tuple[float, float] | None = None
        self._bend_from_polyline: bool = False

        # Draw-style press-hold polyline: when the user presses Shift+LMB
        # and KEEPS the mouse held down, the hover-style preview from the
        # just-committed vertex follows the cursor exactly like the Draw
        # Layer's Shift+LMB flow.  Pressing Alt mid-hold freezes the
        # cursor as the arc endpoint and the cursor drives the apex
        # (Y = bend depth, X = apex shift).  On LMB release:
        #   - if Alt was used, the arc tail is already the last vertex
        #   - else, if the cursor moved more than ``_HOLD_DRAG_THRESHOLD``
        #     world pixels from the press position, the release position
        #     is committed as the next vertex (one-gesture segment);
        #   - else, treat as a plain click — nothing extra to do, the
        #     press already added the vertex.
        self._shift_lmb_down: bool = False
        self._shift_press_pos: tuple[float, float] | None = None
        self._shift_bend_committed: bool = False

        # Select mode state
        self._selected: FreeformPathObject | None = None
        self._interaction: str | None = None  # "drag_point" | "drag_path"
        self._drag_point_index: int = -1
        self._drag_initial_pos: tuple[float, float] = (0.0, 0.0)
        self._wp_dragging: bool = False
        self._cached_inv_scale: float = 1.0
        # Whole-path drag state: anchor world pos where the drag started,
        # plus a snapshot of the path's points at press time so a delta
        # translation can be applied cleanly on every mouse-move and the
        # press-time positions survive for a single undoable command.
        self._drag_path_start_world: tuple[float, float] = (0.0, 0.0)
        self._drag_path_start_points: list[tuple[float, float]] = []

        # Selection change callback
        self.on_selection_changed = None

    def reset_to_defaults(self) -> None:
        """Reset all user-facing settings to constructor defaults."""
        self.mode = "draw"
        self.snap_to_endpoints = True
        self.smoothness = 0.5
        self.color = "#000000"
        self.width = 3.0
        self.line_type = "solid"
        self.dash_length = 6.0
        self.gap_length = 4.0
        self.dash_cap = "flat"
        self.texture_id = ""
        self.texture_zoom = 1.0
        self.texture_rotation = 0.0
        self.bg_enabled = False
        self.bg_color = "#000000"
        self.bg_width = 6.0
        self.bg_line_type = "solid"
        self.bg_dash_length = 6.0
        self.bg_gap_length = 4.0
        self.bg_dash_cap = "flat"
        self.bg_texture_id = ""
        self.bg_texture_zoom = 1.0
        self.bg_texture_rotation = 0.0
        self.bg2_enabled = False
        self.bg2_color = "#000000"
        self.bg2_width = 9.0
        self.bg2_line_type = "solid"
        self.bg2_dash_length = 6.0
        self.bg2_gap_length = 4.0
        self.bg2_dash_cap = "flat"
        self.bg2_texture_id = ""
        self.bg2_texture_zoom = 1.0
        self.bg2_texture_rotation = 0.0
        self.bg2_opacity = 1.0
        self.bg2_hardness = 1.0
        self.bg2_as_ring = False
        self.bg3_enabled = False
        self.bg3_color = "#000000"
        self.bg3_width = 12.0
        self.bg3_line_type = "solid"
        self.bg3_dash_length = 6.0
        self.bg3_gap_length = 4.0
        self.bg3_dash_cap = "flat"
        self.bg3_texture_id = ""
        self.bg3_texture_zoom = 1.0
        self.bg3_texture_rotation = 0.0
        self.bg3_opacity = 1.0
        self.bg3_hardness = 1.0
        self.bg3_as_ring = False
        self.opacity = 1.0
        self.bg_opacity = 1.0
        self.hardness = 1.0
        self.bg_hardness = 1.0
        self._is_drawing = False
        self._current_points = []
        self._shift_points = []
        self._shift_mid_anchor = None
        self._bend_endpoint = None
        self._hover_world_pos = None
        self._selected = None
        self._interaction = None
        self._wp_dragging = False

    @property
    def name(self) -> str:
        return "Path (Freeform)"

    @property
    def cursor(self) -> Qt.CursorShape:
        if self.mode == "draw":
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.ArrowCursor

    def _notify_selection(self) -> None:
        """Notify listener that the selected object changed."""
        if self.on_selection_changed:
            self.on_selection_changed(self._selected)

    def _get_active_layer(self) -> FreeformPathLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, FreeformPathLayer):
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
                # No placement-area check — freeform paths may start
                # anywhere, including outside the hex grid.
                shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                if shift:
                    # Shift+Click: accumulate straight-line points.  Also
                    # arm the hold-drag state so a press-hold-release gesture
                    # (Draw-Layer-style) can commit a second vertex at the
                    # release position and Shift+Alt during the hold can
                    # bend the live preview segment.
                    self._shift_points.append((wx, wy))
                    self._shift_lmb_down = True
                    self._shift_press_pos = (wx, wy)
                    self._shift_bend_committed = False
                elif self._shift_points:
                    # Click without Shift while polyline pending: add final
                    # point and commit straight-line path.
                    self._shift_points.append((wx, wy))
                    self._commit_shift_path(layer)
                    # Reset hold-drag state in case a shift-press-hold
                    # was interrupted without a release.
                    self._shift_lmb_down = False
                    self._shift_press_pos = None
                    self._shift_bend_committed = False
                else:
                    # Normal freehand draw
                    self._is_drawing = True
                    self._current_points = [(wx, wy)]

            elif event.button() == Qt.MouseButton.RightButton:
                if self._shift_points:
                    # Cancel pending polyline + reset hold-drag state.
                    self._shift_points.clear()
                    self._shift_lmb_down = False
                    self._shift_press_pos = None
                    self._shift_bend_committed = False
                    return
                hit = layer.hit_test(wx, wy)
                if hit:
                    cmd = RemoveFreeformPathCommand(layer, hit)
                    self._command_stack.execute(cmd)

        else:  # select mode
            if event.button() == Qt.MouseButton.RightButton:
                # Right-click deletes freeform path under cursor
                hit = layer.hit_test(wx, wy)
                if hit:
                    cmd = RemoveFreeformPathCommand(layer, hit)
                    self._command_stack.execute(cmd)
                    if self._selected and self._selected.id == hit.id:
                        self._selected = None
                        self._notify_selection()
                return
            if event.button() != Qt.MouseButton.LeftButton:
                return

            # Check if clicking on a waypoint of the selected path
            if self._selected:
                for i, (px, py) in enumerate(self._selected.points):
                    if self._hit_handle(wx, wy, px, py):
                        self._interaction = "drag_point"
                        self._drag_point_index = i
                        self._drag_initial_pos = (px, py)
                        # Hide dragged object from layer cache and rebuild once
                        self._wp_dragging = True
                        layer._drag_hidden_keys = {self._selected.id}
                        layer.mark_dirty()
                        return

            # Click on the body of the ALREADY SELECTED path = drag the
            # whole path.  The hit_test uses the standard stroked-outline
            # bounds so hovering near the line is enough to grab it.
            if self._selected:
                hit = layer.hit_test(wx, wy)
                if hit is not None and hit.id == self._selected.id:
                    self._interaction = "drag_path"
                    self._drag_path_start_world = (wx, wy)
                    self._drag_path_start_points = [
                        (float(x), float(y)) for (x, y) in self._selected.points
                    ]
                    self._wp_dragging = True
                    layer._drag_hidden_keys = {self._selected.id}
                    layer.mark_dirty()
                    return

            # Try selecting a path
            hit = layer.hit_test(wx, wy)
            if hit:
                self._selected = hit
            else:
                self._selected = None
            self._interaction = None
            self._notify_selection()

    def mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> bool | None:
        wx, wy = world_pos.x(), world_pos.y()
        self._hover_world_pos = (wx, wy)

        if self.mode == "draw":
            # Repaint for shift-point hover line
            if self._shift_points:
                return None  # always repaint
            if self._is_drawing and (event.buttons() & Qt.MouseButton.LeftButton):
                # Mid-stroke Shift: while the anchor is set, samples are
                # paused — the overlay draws a straight line from the
                # anchor to the live hover position until Shift is released.
                if self._shift_mid_anchor is not None:
                    return None
                # Distance-based sampling to avoid excessive points
                if self._current_points:
                    last_x, last_y = self._current_points[-1]
                    dist = math.hypot(wx - last_x, wy - last_y)
                    if dist < _MIN_POINT_DISTANCE:
                        return
                self._current_points.append((wx, wy))

        elif self.mode == "select":
            if self._interaction == "drag_point" and self._selected:
                layer = self._get_active_layer()
                if layer and 0 <= self._drag_point_index < len(self._selected.points):
                    self._selected.points[self._drag_point_index] = (wx, wy)
                    self._selected.increment_points_version()
            elif self._interaction == "drag_path" and self._selected:
                dx = wx - self._drag_path_start_world[0]
                dy = wy - self._drag_path_start_world[1]
                self._selected.points = [
                    (sx + dx, sy + dy)
                    for (sx, sy) in self._drag_path_start_points
                ]
                self._selected.increment_points_version()

    def mouse_release(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex,
    ) -> None:
        # Draw-style press-hold polyline: a Shift+LMB that was held long
        # enough for a visible drag — or that used Alt+bend — AUTO-COMMITS
        # the whole polyline as a single freeform path on mouse release,
        # matching the Draw layer's "press → hold → release = one finished
        # segment" semantic.  A pure click (press+release without drag,
        # without bend) stays in the classic multi-click polyline mode so
        # the user can keep chaining Shift+Click vertices + Enter.
        if (self.mode == "draw"
                and event.button() == Qt.MouseButton.LeftButton
                and self._shift_lmb_down):
            self._shift_lmb_down = False
            press = self._shift_press_pos
            self._shift_press_pos = None
            bent = self._shift_bend_committed
            self._shift_bend_committed = False
            moved = False
            if press is not None:
                rx, ry = world_pos.x(), world_pos.y()
                px, py = press
                moved = math.hypot(rx - px, ry - py) >= _HOLD_DRAG_THRESHOLD
                if not bent and moved:
                    # Hold-drag without bend → append release pos as the
                    # second vertex of the single-gesture segment.
                    self._shift_points.append((rx, ry))
            if (bent or moved) and self._shift_points:
                # Auto-commit: finalise the polyline so no stale hover
                # preview line hangs off the arc tail to the next cursor
                # position.  Matches the Draw layer's release semantics.
                layer = self._get_active_layer()
                if layer is not None:
                    self._commit_shift_path(layer)
            # Fall through so the existing freehand `_is_drawing` branch
            # below can still run if the user somehow entered both modes
            # at once (shouldn't happen but is cheap to defend).

        if self.mode == "draw":
            if event.button() == Qt.MouseButton.LeftButton and self._is_drawing:
                # Mid-stroke Shift still held when the mouse is released:
                # commit the straight-line tail segment before finalising.
                # If B is ALSO held, commit the arc instead.
                if (self._shift_mid_anchor is not None
                        and self._hover_world_pos is not None):
                    if self._bend_endpoint is not None:
                        arc = _compute_bend_arc_points(
                            self._shift_mid_anchor,
                            self._bend_endpoint,
                            self._hover_world_pos,
                        )
                        for (bx, by) in arc[1:]:
                            self._current_points.append((bx, by))
                        self._bend_endpoint = None
                    else:
                        hx, hy = self._hover_world_pos
                        ax, ay = self._shift_mid_anchor
                        if math.hypot(hx - ax, hy - ay) > _MIN_POINT_DISTANCE:
                            self._current_points.append((hx, hy))
                    self._shift_mid_anchor = None

                self._is_drawing = False

                # Need at least 2 points
                if len(self._current_points) < 2:
                    self._current_points.clear()
                    return

                # Apply Douglas-Peucker simplification
                epsilon = self.smoothness * _MAX_DP_EPSILON
                if epsilon > 0:
                    simplified = _douglas_peucker(self._current_points, epsilon)
                else:
                    simplified = list(self._current_points)

                # Need at least 2 points after simplification
                if len(simplified) < 2:
                    self._current_points.clear()
                    return

                layer = self._get_active_layer()
                if layer is None:
                    self._current_points.clear()
                    return

                obj = FreeformPathObject(
                    points=simplified,
                    smoothness=self.smoothness,
                    color=self.color,
                    width=self.width,
                    line_type=self.line_type,
                    dash_length=self.dash_length,
                    gap_length=self.gap_length,
                    dash_cap=self.dash_cap,
                    texture_id=self.texture_id,
                    texture_zoom=self.texture_zoom,
                    texture_rotation=self.texture_rotation,
                    bg_enabled=self.bg_enabled,
                    bg_color=self.bg_color,
                    bg_width=self.bg_width,
                    bg_line_type=self.bg_line_type,
                    bg_dash_length=self.bg_dash_length,
                    bg_gap_length=self.bg_gap_length,
                    bg_dash_cap=self.bg_dash_cap,
                    bg_texture_id=self.bg_texture_id,
                    bg_texture_zoom=self.bg_texture_zoom,
                    bg_texture_rotation=self.bg_texture_rotation,
                    bg2_enabled=self.bg2_enabled,
                    bg2_color=self.bg2_color,
                    bg2_width=self.bg2_width,
                    bg2_line_type=self.bg2_line_type,
                    bg2_dash_length=self.bg2_dash_length,
                    bg2_gap_length=self.bg2_gap_length,
                    bg2_dash_cap=self.bg2_dash_cap,
                    bg2_texture_id=self.bg2_texture_id,
                    bg2_texture_zoom=self.bg2_texture_zoom,
                    bg2_texture_rotation=self.bg2_texture_rotation,
                    bg2_opacity=self.bg2_opacity,
                    bg2_hardness=self.bg2_hardness,
                    bg2_as_ring=self.bg2_as_ring,
                    bg3_enabled=self.bg3_enabled,
                    bg3_color=self.bg3_color,
                    bg3_width=self.bg3_width,
                    bg3_line_type=self.bg3_line_type,
                    bg3_dash_length=self.bg3_dash_length,
                    bg3_gap_length=self.bg3_gap_length,
                    bg3_dash_cap=self.bg3_dash_cap,
                    bg3_texture_id=self.bg3_texture_id,
                    bg3_texture_zoom=self.bg3_texture_zoom,
                    bg3_texture_rotation=self.bg3_texture_rotation,
                    bg3_opacity=self.bg3_opacity,
                    bg3_hardness=self.bg3_hardness,
                    bg3_as_ring=self.bg3_as_ring,
                    opacity=self.opacity,
                    bg_opacity=self.bg_opacity,
                    bg_as_ring=self.bg_as_ring,
                    hardness=self.hardness,
                    bg_hardness=self.bg_hardness,
                )

                # Snap-to-endpoints: if enabled (or Ctrl toggles the flag
                # for this one draw), check whether either end of the new
                # stroke lands within _SNAP_SCREEN_RADIUS_PX of an
                # existing path's endpoint.  If so, merge instead of
                # placing a new path.
                ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                snap_on = self.snap_to_endpoints ^ ctrl
                merged = False
                if snap_on:
                    merged = self._try_snap_merge(layer, obj)
                if not merged:
                    cmd = PlaceFreeformPathCommand(layer, obj, bottom=self.draw_on_bottom)
                    self._command_stack.execute(cmd)
                self._current_points.clear()

        elif self.mode == "select":
            if event.button() == Qt.MouseButton.LeftButton and self._interaction == "drag_point":
                self._wp_dragging = False
                if self._selected:
                    layer = self._get_active_layer()
                    # Clear drag preview state before command (which calls mark_dirty)
                    if layer:
                        layer._drag_hidden_keys = set()
                    idx = self._drag_point_index
                    if layer and 0 <= idx < len(self._selected.points):
                        new_pos = self._selected.points[idx]
                        # Reset to initial for undo
                        self._selected.points[idx] = self._drag_initial_pos
                        self._selected.increment_points_version()
                        if new_pos != self._drag_initial_pos:
                            cmd = MoveFreeformPointCommand(
                                layer, self._selected, idx,
                                self._drag_initial_pos, new_pos,
                            )
                            self._command_stack.execute(cmd)
                        else:
                            layer.mark_dirty()  # Rebuild cache with all objects visible
                self._interaction = None
            elif event.button() == Qt.MouseButton.LeftButton and self._interaction == "drag_path":
                self._wp_dragging = False
                if self._selected:
                    layer = self._get_active_layer()
                    if layer:
                        layer._drag_hidden_keys = set()
                    wx, wy = world_pos.x(), world_pos.y()
                    dx = wx - self._drag_path_start_world[0]
                    dy = wy - self._drag_path_start_world[1]
                    # Restore press-time positions so the command's redo
                    # produces the correct final state and undo returns
                    # to the real press-time snapshot.
                    self._selected.points = list(self._drag_path_start_points)
                    self._selected.increment_points_version()
                    if dx != 0.0 or dy != 0.0:
                        cmd = MoveFreeformPathCommand(
                            layer, self._selected, dx, dy,
                        )
                        self._command_stack.execute(cmd)
                    else:
                        layer.mark_dirty()
                self._interaction = None
                self._drag_path_start_points = []

    def key_press(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # Mid-stroke Shift: if the user is currently freehand-drawing and
        # presses Shift, anchor the "straight line" at the most recent
        # sample.  While Shift is held, mouse_move stops sampling and the
        # paint_overlay draws a straight preview line to the cursor.
        if (key == Qt.Key.Key_Shift and self._is_drawing
                and self._shift_mid_anchor is None
                and self._current_points):
            self._shift_mid_anchor = self._current_points[-1]
            return

        # Mid-stroke / Shift-start Bend (Shift+Alt): activates whenever a
        # straight-line Shift preview is visible — either from mid-stroke
        # Shift (anchor set on `_shift_mid_anchor`) OR from the Shift+Click
        # polyline mode (anchor = last `_shift_points` entry).  The cursor
        # at Alt-press is snapshotted as the fixed endpoint; subsequent
        # moves control the apex of an arc between anchor and endpoint.
        if (key == Qt.Key.Key_Alt
                and self._bend_endpoint is None
                and self._hover_world_pos is not None):
            # Mid-stroke case: Shift held during a freehand drag.
            if self._is_drawing and self._shift_mid_anchor is not None:
                self._bend_endpoint = self._hover_world_pos
                return
            # Polyline case: Shift+Click sequence with at least one
            # vertex committed.  Adopt the last vertex as an implicit
            # bend anchor so the SAME Alt + mouse-move apex logic reuses
            # the mid-stroke path.  We stash the polyline flag in
            # `_shift_mid_anchor` for the arc helper; on Alt release the
            # arc is baked into `_shift_points` (not `_current_points`).
            if self._shift_points:
                self._shift_mid_anchor = self._shift_points[-1]
                self._bend_endpoint = self._hover_world_pos
                self._bend_from_polyline = True
                return

        # Straight-line polyline: Enter = commit, Escape = cancel
        if self._shift_points:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                layer = self._get_active_layer()
                if layer:
                    self._commit_shift_path(layer)
                # Commit also resets the hold-drag state.
                self._shift_lmb_down = False
                self._shift_press_pos = None
                self._shift_bend_committed = False
                return
            if key == Qt.Key.Key_Escape:
                self._shift_points.clear()
                self._shift_lmb_down = False
                self._shift_press_pos = None
                self._shift_bend_committed = False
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

        # Ctrl+C / Ctrl+V — copy whole path, paste with offset
        if ctrl and key == Qt.Key.Key_C and self._selected:
            import copy as _copy
            cb = _copy.copy(self._selected)
            import uuid as _uuid
            cb.id = str(_uuid.uuid4())
            cb.points = list(self._selected.points)
            FreeformPathTool._clipboard = cb
            return
        if ctrl and key == Qt.Key.Key_V and FreeformPathTool._clipboard is not None:
            layer = self._get_active_layer()
            if layer is not None:
                import copy as _copy
                import uuid as _uuid
                src = FreeformPathTool._clipboard
                pasted = _copy.copy(src)
                pasted.id = str(_uuid.uuid4())
                pasted.points = [(x + 15.0, y + 15.0) for x, y in src.points]
                cmd = PlaceFreeformPathCommand(layer, pasted)
                self._command_stack.execute(cmd)
                self._selected = pasted
                self._notify_selection()
                FreeformPathTool._clipboard = pasted
            return

        # Arrow nudge: translate every point of the path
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
                self._selected.points = [
                    (x + dx, y + dy) for (x, y) in self._selected.points
                ]
                try:
                    self._selected.increment_points_version()
                except Exception:
                    pass
                layer.mark_dirty()
            return

        if key == Qt.Key.Key_Delete and self._selected:
            layer = self._get_active_layer()
            if layer:
                cmd = RemoveFreeformPathCommand(layer, self._selected)
                self._command_stack.execute(cmd)
                self._selected = None
                self._notify_selection()
        elif key == Qt.Key.Key_Escape:
            self._selected = None
            self._notify_selection()

    def key_release(self, event: QKeyEvent) -> None:
        # Bend release (Alt): bake the current arc into whichever buffer
        # the bend was initiated from.  For the FREEHAND case the arc
        # samples extend `_current_points` and the Shift anchor moves
        # to the arc endpoint so a subsequent Shift-move continues the
        # straight-line preview from the arc's tail.  For the POLYLINE
        # case the arc samples are appended as polyline vertices on
        # `_shift_points` and the polyline continues from the arc end.
        if (event.key() == Qt.Key.Key_Alt
                and self._shift_mid_anchor is not None
                and self._bend_endpoint is not None):
            if self._hover_world_pos is not None:
                arc = _compute_bend_arc_points(
                    self._shift_mid_anchor,
                    self._bend_endpoint,
                    self._hover_world_pos,
                )
                if self._bend_from_polyline:
                    # Polyline mode: skip the arc's first sample (equal
                    # to the last polyline vertex already in the list).
                    for (bx, by) in arc[1:]:
                        self._shift_points.append((bx, by))
                    # The polyline continues from the arc end; clear the
                    # synthetic mid-anchor so the regular Shift+Click
                    # flow takes over again.
                    self._shift_mid_anchor = None
                    # Mark the hold-drag state so mouse_release does NOT
                    # append an extra vertex at the release position —
                    # the arc tail is already the new last vertex.
                    self._shift_bend_committed = True
                elif self._is_drawing:
                    for (bx, by) in arc[1:]:
                        self._current_points.append((bx, by))
                    self._shift_mid_anchor = self._bend_endpoint
            self._bend_endpoint = None
            self._bend_from_polyline = False
            return

        # Mid-stroke Shift: releasing Shift while a freehand stroke is
        # in progress commits the straight-line segment by appending
        # the current hover position as the next sample, then resets
        # the anchor so normal freehand sampling resumes.  When B is
        # still held, bake the arc INSTEAD of a straight line first.
        if (event.key() == Qt.Key.Key_Shift
                and self._is_drawing
                and self._shift_mid_anchor is not None):
            if (self._bend_endpoint is not None
                    and self._hover_world_pos is not None):
                arc = _compute_bend_arc_points(
                    self._shift_mid_anchor,
                    self._bend_endpoint,
                    self._hover_world_pos,
                )
                for (bx, by) in arc[1:]:
                    self._current_points.append((bx, by))
                self._bend_endpoint = None
            elif self._hover_world_pos is not None:
                hx, hy = self._hover_world_pos
                # Only commit if the cursor actually moved — otherwise
                # releasing shift on the same pixel is a no-op.
                ax, ay = self._shift_mid_anchor
                if math.hypot(hx - ax, hy - ay) > _MIN_POINT_DISTANCE:
                    self._current_points.append((hx, hy))
            self._shift_mid_anchor = None
            return

    def _commit_shift_path(self, layer: FreeformPathLayer) -> None:
        """Commit the pending Shift+Click points as a straight-line path."""
        pts = self._shift_points
        self._shift_points = []
        if len(pts) < 2:
            return
        obj = FreeformPathObject(
            points=pts,
            smoothness=self.smoothness,
            straight=True,
            color=self.color,
            width=self.width,
            line_type=self.line_type,
            dash_length=self.dash_length,
            gap_length=self.gap_length,
            dash_cap=self.dash_cap,
            texture_id=self.texture_id,
            texture_zoom=self.texture_zoom,
            texture_rotation=self.texture_rotation,
            bg_enabled=self.bg_enabled,
            bg_color=self.bg_color,
            bg_width=self.bg_width,
            bg_line_type=self.bg_line_type,
            bg_dash_length=self.bg_dash_length,
            bg_gap_length=self.bg_gap_length,
            bg_dash_cap=self.bg_dash_cap,
            bg_texture_id=self.bg_texture_id,
            bg_texture_zoom=self.bg_texture_zoom,
            bg_texture_rotation=self.bg_texture_rotation,
            bg2_enabled=self.bg2_enabled,
            bg2_color=self.bg2_color,
            bg2_width=self.bg2_width,
            bg2_line_type=self.bg2_line_type,
            bg2_dash_length=self.bg2_dash_length,
            bg2_gap_length=self.bg2_gap_length,
            bg2_dash_cap=self.bg2_dash_cap,
            bg2_texture_id=self.bg2_texture_id,
            bg2_texture_zoom=self.bg2_texture_zoom,
            bg2_texture_rotation=self.bg2_texture_rotation,
            bg2_opacity=self.bg2_opacity,
            bg2_hardness=self.bg2_hardness,
            bg2_as_ring=self.bg2_as_ring,
            bg3_enabled=self.bg3_enabled,
            bg3_color=self.bg3_color,
            bg3_width=self.bg3_width,
            bg3_line_type=self.bg3_line_type,
            bg3_dash_length=self.bg3_dash_length,
            bg3_gap_length=self.bg3_gap_length,
            bg3_dash_cap=self.bg3_dash_cap,
            bg3_texture_id=self.bg3_texture_id,
            bg3_texture_zoom=self.bg3_texture_zoom,
            bg3_texture_rotation=self.bg3_texture_rotation,
            bg3_opacity=self.bg3_opacity,
            bg3_hardness=self.bg3_hardness,
            bg3_as_ring=self.bg3_as_ring,
            opacity=self.opacity,
            bg_opacity=self.bg_opacity,
            bg_as_ring=self.bg_as_ring,
            hardness=self.hardness,
            bg_hardness=self.bg_hardness,
        )
        cmd = PlaceFreeformPathCommand(layer, obj, bottom=self.draw_on_bottom)
        self._command_stack.execute(cmd)

    # --- Snap-to-endpoints helpers ---

    def _current_scale(self) -> float:
        """Current world-to-screen scale factor, cached from paint_overlay.
        Falls back to 1.0 before the first overlay paint."""
        inv = getattr(self, "_cached_inv_scale", 1.0) or 1.0
        return 1.0 / inv if inv > 0 else 1.0

    def _snap_world_threshold(self) -> float:
        """Convert the screen-pixel snap radius to world coordinates."""
        return _SNAP_SCREEN_RADIUS_PX / self._current_scale()

    def _nearest_snap_endpoint(
        self, wx: float, wy: float,
        ignore_obj: FreeformPathObject | None = None,
    ) -> tuple[FreeformPathObject, str, tuple[float, float], float] | None:
        """Return the nearest existing path endpoint to (wx, wy) if it is
        within the snap threshold.  Returns ``(path_obj, end_name, (px, py), dist)``
        where ``end_name`` is ``"start"`` or ``"end"``.  Returns None when
        no endpoint is close enough."""
        layer = self._get_active_layer()
        if layer is None:
            return None
        thresh = self._snap_world_threshold()
        best = None
        best_dist = thresh
        for p in layer.paths.values():
            if p is ignore_obj:
                continue
            if not p.points:
                continue
            for end_name, pt in (("start", p.points[0]), ("end", p.points[-1])):
                d = math.hypot(wx - pt[0], wy - pt[1])
                if d <= best_dist:
                    best = (p, end_name, (float(pt[0]), float(pt[1])), d)
                    best_dist = d
        return best

    def _try_snap_merge(
        self, layer: FreeformPathLayer, new_obj: FreeformPathObject,
    ) -> bool:
        """Try to merge new_obj into an existing path via its endpoints.
        Returns True if a merge happened (so the caller skips Place)."""
        if not new_obj.points:
            return False
        first_pt = new_obj.points[0]
        last_pt = new_obj.points[-1]
        match_start = self._nearest_snap_endpoint(first_pt[0], first_pt[1])
        match_end = self._nearest_snap_endpoint(last_pt[0], last_pt[1])

        # Two-endpoint snap -> join two existing paths through the new stroke.
        if match_start and match_end:
            path_a, end_a, _, _ = match_start
            path_b, end_b, _, _ = match_end
            if path_a is path_b:
                # Closing the loop on a single existing path: just extend it
                # and snap its other end to the start of the merged list.
                merged = self._build_merged_points(
                    new_obj.points, path_a, end_a, snap_other=True,
                )
                self._command_stack.execute(
                    ExtendFreeformPathCommand(layer, path_a, merged),
                )
                return True
            merged = self._build_joined_points(
                path_a, end_a, new_obj.points, path_b, end_b,
            )
            self._command_stack.execute(
                JoinFreeformPathsCommand(layer, path_a, path_b, merged),
            )
            return True

        # One-endpoint snap -> extend a single existing path.
        match = match_start or match_end
        if match is None:
            return False
        path, end_name, _, _ = match
        new_points = list(new_obj.points)
        # If the END of the new stroke snapped (not the start), flip so
        # the "near" point is first.
        if match is match_end:
            new_points.reverse()
        merged = self._build_merged_points(new_points, path, end_name)
        self._command_stack.execute(
            ExtendFreeformPathCommand(layer, path, merged),
        )
        return True

    @staticmethod
    def _build_merged_points(
        new_points: list[tuple[float, float]],
        path: FreeformPathObject,
        end_name: str,
        snap_other: bool = False,
    ) -> list[tuple[float, float]]:
        """Build the merged points list for an extend operation.

        new_points[0] is the end that snapped.  When end_name == "start"
        the stroke is prepended to the path; otherwise appended.  The
        duplicate seam point is dropped.  When ``snap_other`` is True
        the far end of the stroke is also snapped onto the opposite
        endpoint of the path (used for loop-close)."""
        existing = list(path.points)
        rest = list(new_points[1:])  # drop duplicate seam point
        if end_name == "start":
            # Prepend: stroke in reverse (so the 'last' of our reversed
            # stroke sits at the start of existing)
            prefix = list(reversed(rest))
            if snap_other and prefix:
                prefix[0] = (existing[-1][0], existing[-1][1])
            return prefix + existing
        else:  # "end"
            if snap_other and rest:
                rest[-1] = (existing[0][0], existing[0][1])
            return existing + rest

    @staticmethod
    def _build_joined_points(
        path_a: FreeformPathObject, end_a: str,
        new_points: list[tuple[float, float]],
        path_b: FreeformPathObject, end_b: str,
    ) -> list[tuple[float, float]]:
        """Return the combined points list when joining two paths via a
        bridge stroke.  ``path_a`` keeps its identity and style."""
        a_pts = list(path_a.points)
        b_pts = list(path_b.points)
        bridge = list(new_points)
        # Orient a-side so the matched endpoint is at the END of a.
        if end_a == "start":
            a_pts.reverse()
        # Orient bridge so its start matches a's end.
        if math.hypot(bridge[0][0] - a_pts[-1][0], bridge[0][1] - a_pts[-1][1]) > \
           math.hypot(bridge[-1][0] - a_pts[-1][0], bridge[-1][1] - a_pts[-1][1]):
            bridge.reverse()
        # Orient b-side so its matched endpoint is at the START of b.
        if end_b == "end":
            b_pts.reverse()
        # Drop duplicate seam points on both sides.
        return a_pts + bridge[1:-1] + b_pts

    # --- Overlay rendering ---

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        # Cache inverse scale
        transform = painter.worldTransform()
        zoom_scale = transform.m11() if transform.m11() > 0 else 1.0
        self._cached_inv_scale = 1.0 / zoom_scale

        # Grid-clip path so the live preview is only visible inside the
        # hex map area — mirrors the committed path's `clip_to_grid=True`.
        grid_clip = self._project.grid_config.get_grid_clip_path()

        # Draw mode: full WYSIWYG live preview via swap-in-place.  Build
        # a temporary FreeformPathObject carrying EVERY current tool
        # setting (fg + bg + bg2 colour/line-style/opacity/hardness/
        # texture, smoothness) and render it through the FreeformPath
        # layer so dashed/dotted styles, bg underlays and ring/hardness
        # effects all become visible during drawing.
        if self.mode == "draw" and self._is_drawing and (
            len(self._current_points) >= 2
            or (self._shift_mid_anchor is not None
                and self._current_points
                and self._hover_world_pos is not None)
        ):
            layer = self._get_active_layer()
            if layer is not None:
                # If Shift is held mid-stroke, append the hover position
                # as a temporary last point so the preview visually
                # shows the pending straight-line segment.  When B is
                # ALSO held, append the whole quadratic-Bezier arc
                # (anchor → bend_endpoint, apex controlled by cursor)
                # so the user sees the curve forming live.
                preview_points = list(self._current_points)
                if (self._shift_mid_anchor is not None
                        and self._bend_endpoint is not None
                        and self._hover_world_pos is not None):
                    arc = _compute_bend_arc_points(
                        self._shift_mid_anchor,
                        self._bend_endpoint,
                        self._hover_world_pos,
                    )
                    for (bx, by) in arc[1:]:
                        preview_points.append((bx, by))
                elif (self._shift_mid_anchor is not None
                        and self._hover_world_pos is not None):
                    preview_points.append(self._hover_world_pos)
                preview_obj = FreeformPathObject(
                    points=preview_points,
                    smoothness=self.smoothness,
                    color=self.color,
                    width=self.width,
                    line_type=self.line_type,
                    dash_length=self.dash_length,
                    gap_length=self.gap_length,
                    dash_cap=self.dash_cap,
                    texture_id=self.texture_id,
                    texture_zoom=self.texture_zoom,
                    texture_rotation=self.texture_rotation,
                    bg_enabled=self.bg_enabled,
                    bg_color=self.bg_color,
                    bg_width=self.bg_width,
                    bg_line_type=self.bg_line_type,
                    bg_dash_length=self.bg_dash_length,
                    bg_gap_length=self.bg_gap_length,
                    bg_dash_cap=self.bg_dash_cap,
                    bg_texture_id=self.bg_texture_id,
                    bg_texture_zoom=self.bg_texture_zoom,
                    bg_texture_rotation=self.bg_texture_rotation,
                    bg2_enabled=self.bg2_enabled,
                    bg2_color=self.bg2_color,
                    bg2_width=self.bg2_width,
                    bg2_line_type=self.bg2_line_type,
                    bg2_dash_length=self.bg2_dash_length,
                    bg2_gap_length=self.bg2_gap_length,
                    bg2_dash_cap=self.bg2_dash_cap,
                    bg2_texture_id=self.bg2_texture_id,
                    bg2_texture_zoom=self.bg2_texture_zoom,
                    bg2_texture_rotation=self.bg2_texture_rotation,
                    bg2_opacity=self.bg2_opacity,
                    bg2_hardness=self.bg2_hardness,
                    bg2_as_ring=self.bg2_as_ring,
                    bg3_enabled=self.bg3_enabled,
                    bg3_color=self.bg3_color,
                    bg3_width=self.bg3_width,
                    bg3_line_type=self.bg3_line_type,
                    bg3_dash_length=self.bg3_dash_length,
                    bg3_gap_length=self.bg3_gap_length,
                    bg3_dash_cap=self.bg3_dash_cap,
                    bg3_texture_id=self.bg3_texture_id,
                    bg3_texture_zoom=self.bg3_texture_zoom,
                    bg3_texture_rotation=self.bg3_texture_rotation,
                    bg3_opacity=self.bg3_opacity,
                    bg3_hardness=self.bg3_hardness,
                    bg3_as_ring=self.bg3_as_ring,
                    opacity=self.opacity,
                    bg_opacity=self.bg_opacity,
                    bg_as_ring=self.bg_as_ring,
                    hardness=self.hardness,
                    bg_hardness=self.bg_hardness,
                )
                real = layer.paths
                layer.paths = {preview_obj.id: preview_obj}
                painter.save()
                painter.setClipPath(grid_clip)
                painter.setOpacity(0.5)
                try:
                    layer._paint_content(painter, viewport_rect, layout)
                finally:
                    layer.paths = real
                    painter.restore()

        # Snap-to-endpoints: highlight the nearest existing endpoint when
        # the cursor is within the snap radius (in both hover and draw).
        if self.mode == "draw" and self.snap_to_endpoints and self._hover_world_pos:
            hx, hy = self._hover_world_pos
            match = self._nearest_snap_endpoint(hx, hy)
            if match is not None:
                _, _, (ex, ey), _ = match
                inv = self._cached_inv_scale
                r = _SNAP_SCREEN_RADIUS_PX * inv
                painter.save()
                pen = QPen(QColor(50, 200, 90, 230), 2.0 * inv)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(QColor(50, 200, 90, 90))
                painter.drawEllipse(QPointF(ex, ey), r, r)
                painter.restore()

        # Shift+Click straight-line preview
        if self.mode == "draw" and len(self._shift_points) >= 1:
            inv_scale = self._cached_inv_scale
            preview_color = QColor(self.color)
            preview_color.setAlpha(128)
            pen = QPen(preview_color, max(self.width, 2.0))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.save()
            painter.setClipPath(grid_clip)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            for i in range(len(self._shift_points) - 1):
                x1, y1 = self._shift_points[i]
                x2, y2 = self._shift_points[i + 1]
                painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            painter.restore()

            # Draw hover line from last point to mouse position — or
            # the live Bezier arc when a polyline bend is in progress.
            if self._hover_world_pos:
                lx, ly = self._shift_points[-1]
                hx, hy = self._hover_world_pos
                arc_qp = None
                if (self._bend_from_polyline
                        and self._bend_endpoint is not None):
                    arc_pts = _compute_bend_arc_points(
                        self._shift_points[-1],
                        self._bend_endpoint,
                        self._hover_world_pos,
                    )
                    arc_qp = [QPointF(x, y) for (x, y) in arc_pts]

                # Outer shadow line for readability
                pen_shadow = QPen(QColor(0, 0, 0, 160), 3.0 * inv_scale)
                pen_shadow.setStyle(Qt.PenStyle.DashLine)
                pen_shadow.setCosmetic(True)
                painter.setPen(pen_shadow)
                if arc_qp is not None:
                    for i in range(len(arc_qp) - 1):
                        painter.drawLine(arc_qp[i], arc_qp[i + 1])
                else:
                    painter.drawLine(QPointF(lx, ly), QPointF(hx, hy))

                # White dashed line on top
                pen_line = QPen(QColor(255, 255, 255, 220), 1.5 * inv_scale)
                pen_line.setStyle(Qt.PenStyle.DashLine)
                pen_line.setCosmetic(True)
                painter.setPen(pen_line)
                if arc_qp is not None:
                    for i in range(len(arc_qp) - 1):
                        painter.drawLine(arc_qp[i], arc_qp[i + 1])
                else:
                    painter.drawLine(QPointF(lx, ly), QPointF(hx, hy))

            # Draw point handles
            handle_r = _HANDLE_SCREEN_PX * inv_scale
            painter.setPen(QPen(QColor(0, 120, 215), 1.5 * inv_scale))
            painter.setBrush(QColor(0, 120, 215, 140))
            for px, py in self._shift_points:
                painter.drawEllipse(QPointF(px, py), handle_r, handle_r)

        # Select mode: draw waypoint handles
        if self.mode == "select" and self._selected:
            obj = self._selected
            inv_scale = self._cached_inv_scale

            # During waypoint drag: render dragged path as overlay preview
            # (layer cache has it hidden via _drag_hidden_keys)
            if self._wp_dragging:
                layer = self._get_active_layer()
                if layer:
                    path = layer._get_cached_freeform_path(obj)
                    if not path.isEmpty():
                        # Background pass
                        if obj.bg_enabled:
                            painter.save()
                            if obj.bg_opacity < 1.0:
                                painter.setOpacity(obj.bg_opacity)
                            bg_pen = FreeformPathLayer._make_pen(
                                obj.bg_color, obj.bg_width, obj.bg_line_type,
                                obj.bg_dash_length, obj.bg_gap_length,
                                obj.bg_texture_id, obj.bg_texture_zoom,
                                obj.bg_texture_rotation, obj.bg_dash_cap,
                            )
                            painter.setPen(bg_pen)
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawPath(path)
                            painter.restore()
                        # Foreground pass
                        painter.save()
                        if obj.opacity < 1.0:
                            painter.setOpacity(obj.opacity)
                        fg_pen = FreeformPathLayer._make_pen(
                            obj.color, obj.width, obj.line_type,
                            obj.dash_length, obj.gap_length,
                            obj.texture_id, obj.texture_zoom,
                            obj.texture_rotation, obj.dash_cap,
                        )
                        painter.setPen(fg_pen)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPath(path)
                        painter.restore()

            # Draw waypoint handles
            handle_radius = _HANDLE_SCREEN_PX * inv_scale

            painter.setPen(QPen(QColor(180, 0, 0), 1.5 * inv_scale))
            painter.setBrush(QColor(255, 60, 60))

            for px, py in obj.points:
                painter.drawEllipse(
                    QPointF(px, py), handle_radius, handle_radius,
                )

    def _hit_handle(
        self, wx: float, wy: float, hx: float, hy: float,
    ) -> bool:
        hit_r = _HANDLE_HIT_RADIUS_PX * self._cached_inv_scale
        return (wx - hx) ** 2 + (wy - hy) ** 2 <= hit_r ** 2
