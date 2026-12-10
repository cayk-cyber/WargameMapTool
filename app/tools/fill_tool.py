"""Fill tool - click or drag to fill hexes with color or texture."""

from __future__ import annotations

import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QMouseEvent, QPainter, QPainterPath,
    QPen, QPixmap, QPolygonF, QTransform,
)
from PySide6.QtWidgets import QWidget

from app.commands.command import CompoundCommand
from app.commands.command_stack import CommandStack
from app.commands.fill_commands import (
    ClearCoordColorCommand,
    ClearDotColorCommand,
    ClearHexCoordHiddenCommand,
    ClearHexEdgeCommand,
    ClearHexFillCommand,
    ClearHexGrungeCommand,
    ClearHexHiddenCommand,
    ClearHexStippleCommand,
    ClearHexTextureCommand,
    SetCoordColorCommand,
    SetDotColorCommand,
    SetHexCoordHiddenCommand,
    SetHexEdgeCommand,
    SetHexFillCommand,
    SetHexGrungeCommand,
    SetHexHiddenCommand,
    SetHexStippleCommand,
    SetHexTextureCommand,
)
from app.hex.hex_math import Hex, Layout, axial_to_offset, hex_corners, hex_distance, hex_to_pixel
from app.io import texture_cache
from app.layers.fill_layer import (
    FillLayer, GrungeFill, HexEdgeFill, HexStipple, HexTexture, _compute_inset_polygon,
)
from app.models.project import Project
from app.tools.base_tool import Tool


class FillTool(Tool):
    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack
        self.current_color: QColor = QColor("#c3d89b")
        self.fill_radius: int = 0
        # Per-paint-stroke overlay for Hex fills (color + texture sub-mode).
        # fill_opacity 1.0 = normal, < 1 = translucent hex.
        # fill_hardness 1.0 = crisp polygon edges (default), < 1 = feather
        # inward on edges whose neighbour has a DIFFERENT fill or none.
        self.fill_opacity: float = 1.0
        self.fill_hardness: float = 1.0
        # When True AND fill_hardness < 1.0, hex sides that face an
        # out-of-map neighbour stay HARD (no inward fade) so the grid
        # clip produces a crisp cut at the map boundary.  Mirrors the
        # Grunge-mode mechanism of the same name.
        self.fill_extend_at_edge: bool = False
        # Grunge-mode body opacity (1.0 = full opacity of the grunge blob).
        self.grunge_opacity: float = 1.0
        # Fired when the radius changes via [ / ] so the UI slider / spinbox
        # can follow the keyboard adjustment.  Set by fill_options.
        self._radius_changed_cb = None  # type: ignore[assignment]
        # Fired after a Select-mode pickup so the tool-options panel can
        # refresh every widget to show the picked-up style.  Set by
        # fill_options to a bound method of refresh_ui_from_tool().
        self._selection_pickup_cb = None  # type: ignore[assignment]
        self.paint_mode: str = "hex_fill"  # "hex_fill", "dot_color", "coord_color", "texture", "hex_edge", "stipple", "grunge", "hide_hex", or "select"
        # In "select" mode, left-click picks up the clicked hex's style
        # (color/texture fill OR grunge) and copies every setting onto
        # the tool so the user can switch back to a paint mode and keep
        # drawing with identical settings.  ``select_target`` controls
        # which layer item the pickup targets.
        self.select_target: str = "hex"  # "hex" | "grunge"
        self.edge_width: float = 2.0  # Edge fill width in world units (mm)
        self.edge_outline: bool = False  # Whether to draw inner outline
        self.edge_outline_color: QColor = QColor("#000000")
        self.edge_outline_width: float = 0.5  # Outline width in mm
        # Hex Edge line type: "solid" | "dashed" | "dotted".  Dashed
        # draws short strokes along the edge, Dotted draws round dots.
        self.edge_line_type: str = "solid"
        self.edge_dash_length: float = 4.0  # mm along the edge
        self.edge_gap_length: float = 2.0   # mm along the edge
        # Fixed-count placement (mirrors BorderLayer):
        # 0 = classic dash/gap repeat along the full perimeter;
        # >0 = exactly N elements per hex edge (consistent look at
        # any hex size).  Only applied when edge_line_type is
        # "dashed" or "dotted".
        self.edge_element_count: int = 0
        self.edge_include_corners: bool = True
        # Per-hex overall opacity for the whole edge-fill (main + outline).
        self.edge_opacity: float = 1.0
        # Hide-mode target: "full" hides dot + coord + hexsides; "coord"
        # hides ONLY the coordinate label (dot + hexsides stay visible).
        self.hide_target: str = "full"
        # Texture state
        self.current_texture_id: str | None = None
        self.texture_zoom: float = 1.0
        self.texture_offset_x: float = 0.0
        self.texture_offset_y: float = 0.0
        self.texture_rotation: float = 0.0
        # Stipple state
        self.stipple_color: QColor = QColor("#6b8c42")
        self.stipple_spread: float = 6.0
        self.stipple_falloff: float = 1.0
        self.stipple_jitter: float = 0.4
        self.stipple_priority: int = 0
        self.stipple_inset: float = 0.0
        self.stipple_inset_falloff: float = 1.0
        self.stipple_texture_id: str | None = None
        self.stipple_texture_zoom: float = 1.0
        self.stipple_texture_rotation: float = 0.0
        # Grunge state ("Automatic Boundaries"-style contour fills)
        self.grunge_paint_mode: str = "color"        # "color" | "texture"
        self.grunge_distance: float = 0.2            # -0.3..0.5 fraction of hex R
                                                     # (negative = bleed outward past hex edges)
        self.grunge_in_shift: float = 1.0            # 0..2 (default 1.0 — no pinch)
        self.grunge_out_shift: float = 1.2           # 0..2 (default 1.2)
        self.grunge_points: int = 7                  # 0..10
        self.grunge_jitter: float = 0.4              # 0..1
        self.grunge_hardness: float = 1.0            # 1.0 = hard edge,
                                                     # <1.0 = feathered outer halo
        # Erode: 0 = pristine blob, 1 = max erosion.  Punches irregular
        # holes out of the grunge body alpha mask — stronger near the
        # silhouette edge but with some baseline holes inside too.
        self.grunge_erode: float = 0.0
        self.grunge_outline: bool = False
        self.grunge_outline_paint_mode: str = "color"
        self.grunge_outline_color: QColor = QColor("#000000")
        self.grunge_outline_texture_id: str | None = None
        self.grunge_outline_width: float = 3.0
        self.grunge_outline_tex_scale: float = 1.0
        self.grunge_outline_tex_rotation: float = 0.0
        self.grunge_outline_opacity: float = 1.0
        self.grunge_extend_at_edge: bool = False
        # Placement mode: "quality" | "grunge" | "performance"
        #   quality     — immediate render on click (both Hex and Grunge)
        #   grunge      — stage→commit for Grunge only, Hex immediate
        #   performance — stage→commit for BOTH Hex and Grunge
        # When staging, clicks don't execute the Set*Command immediately
        # — they stash the hex + payload into _staged_grunges / _staged_
        # fills.  The canvas draws a cheap overlay per staged hex and
        # shows a floating "Commit" bar; clicking it executes every
        # staged command as one CompoundCommand.
        # ``grunge_placement_quality`` is kept as a backward-compat
        # property that maps to the new mode.
        self.placement_mode: str = "quality"
        self._staged_grunges: dict[Hex, "GrungeFill"] = {}
        # Each entry: dict(kind="color"|"texture", ... per-mode payload).
        # Keyed by Hex so a right-click can find-and-remove by coord.
        self._staged_fills: dict[Hex, dict] = {}
        # Committed-Delete staging: Ctrl+RMB in Hex or Grunge mode queues
        # the clicked hex here instead of running the Clear command
        # immediately.  A hex sits in this set until the user commits
        # (floating button / Enter) or discards (Esc) — mirrors the
        # placement stage but in reverse.  Each hex stores the paint_mode
        # at Ctrl+RMB time so one batch can contain mixed Hex + Grunge
        # deletions.  Independent of ``placement_mode`` — Ctrl+RMB
        # ALWAYS stages, regardless of the Performance dialog setting.
        self._staged_deletes: dict[Hex, str] = {}
        # Callback fired when the staged set changes (empty→non-empty or
        # vice versa).  Canvas uses this to show/hide the Commit button.
        self._staged_changed_cb = None  # type: ignore[assignment]
        # Separate callback for staged DELETIONS so the canvas can show
        # a second (red) commit button distinct from the placement one.
        self._staged_deletes_changed_cb = None  # type: ignore[assignment]
        self._is_dragging = False
        self._drag_command: CompoundCommand | None = None
        self._filled_hexes_in_drag: set[Hex] = set()

    def reset_to_defaults(self) -> None:
        """Reset all user-facing settings to constructor defaults."""
        self.current_color = QColor("#c3d89b")
        self.fill_radius = 0
        self.fill_opacity = 1.0
        self.fill_hardness = 1.0
        self.fill_extend_at_edge = False
        self.grunge_opacity = 1.0
        self.paint_mode = "hex_fill"
        self.select_target = "hex"
        self.edge_width = 2.0
        self.edge_outline = False
        self.edge_outline_color = QColor("#000000")
        self.edge_outline_width = 0.5
        self.edge_line_type = "solid"
        self.edge_dash_length = 4.0
        self.edge_gap_length = 2.0
        self.edge_element_count = 0
        self.edge_include_corners = True
        self.edge_opacity = 1.0
        self.hide_target = "full"
        self.current_texture_id = None
        self.texture_zoom = 1.0
        self.texture_offset_x = 0.0
        self.texture_offset_y = 0.0
        self.texture_rotation = 0.0
        self.stipple_color = QColor("#6b8c42")
        self.stipple_spread = 6.0
        self.stipple_falloff = 1.0
        self.stipple_jitter = 0.4
        self.stipple_priority = 0
        self.stipple_inset = 0.0
        self.stipple_inset_falloff = 1.0
        self.stipple_texture_id = None
        self.stipple_texture_zoom = 1.0
        self.stipple_texture_rotation = 0.0
        self.grunge_paint_mode = "color"
        self.grunge_distance = 0.2
        self.grunge_in_shift = 1.0
        self.grunge_out_shift = 1.2
        self.grunge_points = 7
        self.grunge_jitter = 0.4
        self.grunge_hardness = 1.0
        self.grunge_erode = 0.0
        self.grunge_outline = False
        self.grunge_outline_paint_mode = "color"
        self.grunge_outline_color = QColor("#000000")
        self.grunge_outline_texture_id = None
        self.grunge_outline_width = 3.0
        self.grunge_outline_tex_scale = 1.0
        self.grunge_outline_tex_rotation = 0.0
        self.grunge_outline_opacity = 1.0
        self.grunge_extend_at_edge = False
        # NOTE: ``placement_mode`` is a USER PREFERENCE (lives in the
        # Performance dialog + app_settings.json), not a per-layer
        # setting.  It is pushed in from the main window on startup and
        # whenever the Performance dialog changes it, and MUST survive a
        # layer-add tool-reset — otherwise adding a new Fill layer silently
        # switches back to immediate-render and the user's Performance-
        # mode choice is lost until they reopen the dialog.
        self._is_dragging = False
        self._drag_command = None
        self._filled_hexes_in_drag = set()

    @property
    def name(self) -> str:
        return "Fill"

    # Legacy compat: callers still toggle this boolean.
    @property
    def grunge_placement_quality(self) -> bool:
        return self.placement_mode == "quality"

    @grunge_placement_quality.setter
    def grunge_placement_quality(self, value: bool) -> None:
        self.placement_mode = "quality" if value else "grunge"

    def _grunge_staging_active(self) -> bool:
        """Grunge clicks should stage iff placement_mode is grunge or
        performance (= anything but 'quality')."""
        return self.placement_mode in ("grunge", "performance")

    def _hex_staging_active(self) -> bool:
        """Hex (color / texture) clicks should stage iff placement_mode
        is 'performance'."""
        return self.placement_mode == "performance"

    @property
    def cursor(self) -> Qt.CursorShape:
        return Qt.CursorShape.CrossCursor

    def _get_active_fill_layer(self) -> FillLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, FillLayer):
            return layer
        return None

    def _is_valid(self, hex_coord: Hex) -> bool:
        return self._project.grid_config.is_valid_hex(hex_coord)

    def _get_hexes_in_radius(self, center: Hex, radius: int) -> list[Hex]:
        """Return all valid hexes within the given radius of center."""
        if radius <= 0:
            if self._is_valid(center):
                return [center]
            return []
        results = []
        for q in range(center.q - radius, center.q + radius + 1):
            for r in range(center.r - radius, center.r + radius + 1):
                h = Hex(q, r)
                if hex_distance(center, h) <= radius and self._is_valid(h):
                    results.append(h)
        return results

    def _get_paint_hexes(self, hex_coord: Hex) -> list[Hex]:
        """Hexes to affect by a click/drag at hex_coord.  Every mode
        (including Hide Hex and Grunge) honours the current
        ``fill_radius``."""
        return self._get_hexes_in_radius(hex_coord, self.fill_radius)

    def mouse_press(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        layer = self._get_active_fill_layer()
        if layer is None:
            return

        # Select mode: left-click picks up the clicked hex's style
        # (Hex fill OR Grunge, controlled by ``select_target``) onto
        # the tool.  No drawing, no undo entry — just a pickup so the
        # user can switch back to paint mode and keep drawing with
        # identical settings.  Right-click still does normal clear.
        if (self.paint_mode == "select"
                and event.button() == Qt.MouseButton.LeftButton):
            self._pickup_from_hex(layer, hex_coord)
            return

        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = True
            self._drag_command = CompoundCommand("Fill hexes")
            self._filled_hexes_in_drag = set()
            for h in self._get_paint_hexes(hex_coord):
                self._fill_hex(layer, h)
        elif event.button() == Qt.MouseButton.RightButton:
            # Staged-hex removal: if a right-clicked hex is currently in
            # the stage (Hex or Grunge), un-stage it instead of running
            # the normal "clear" command.  Only when at least one hex
            # in the radius is actually staged — otherwise fall through
            # to the normal clear behaviour.
            paint_hexes = self._get_paint_hexes(hex_coord)
            any_staged_hit = any(
                (h in self._staged_grunges or h in self._staged_fills)
                for h in paint_hexes
            )
            if any_staged_hit:
                for h in paint_hexes:
                    self._staged_grunges.pop(h, None)
                    self._staged_fills.pop(h, None)
                self._notify_staged_changed()
                return
            # Committed-Delete: Ctrl+RMB in Hex or Grunge mode stages the
            # deletion instead of running the Clear command immediately.
            # The hex is highlighted red; the user commits a whole batch
            # as ONE undo step via the floating red button (or Enter).
            # A second Ctrl+RMB on an already-staged hex un-stages it.
            # Works the same regardless of placement_mode.
            ctrl_held = bool(
                event.modifiers() & Qt.KeyboardModifier.ControlModifier
            )
            can_stage_delete = self.paint_mode in ("hex_fill", "texture", "grunge")
            if ctrl_held and can_stage_delete:
                any_in_stage = any(h in self._staged_deletes for h in paint_hexes)
                if any_in_stage:
                    # Second Ctrl+RMB on staged hex = un-stage
                    for h in paint_hexes:
                        self._staged_deletes.pop(h, None)
                else:
                    for h in paint_hexes:
                        self._staged_deletes[h] = self.paint_mode
                self._notify_staged_deletes_changed()
                return
            for h in paint_hexes:
                if self.paint_mode == "hex_edge":
                    cmd = ClearHexEdgeCommand(layer, h)
                elif self.paint_mode == "texture":
                    cmd = ClearHexTextureCommand(layer, h)
                elif self.paint_mode == "dot_color":
                    cmd = ClearDotColorCommand(layer, h)
                elif self.paint_mode == "coord_color":
                    cmd = ClearCoordColorCommand(layer, h)
                elif self.paint_mode == "stipple":
                    cmd = ClearHexStippleCommand(layer, h)
                elif self.paint_mode == "grunge":
                    cmd = ClearHexGrungeCommand(layer, h)
                elif self.paint_mode == "hide_hex":
                    if self.hide_target == "coord":
                        cmd = ClearHexCoordHiddenCommand(layer, h)
                    else:
                        cmd = ClearHexHiddenCommand(layer, h)
                else:
                    cmd = ClearHexFillCommand(layer, h)
                self._command_stack.execute(cmd)

    def mouse_move(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> bool:
        if self._is_dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            layer = self._get_active_fill_layer()
            if layer is not None:
                for h in self._get_paint_hexes(hex_coord):
                    self._fill_hex(layer, h)
            return True
        # Hover only: hex highlight is handled by canvas hover_changed check.
        return False

    def mouse_release(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._is_dragging:
            self._is_dragging = False
            if self._drag_command and not self._drag_command.is_empty:
                self._command_stack.push_compound(self._drag_command)
            self._drag_command = None
            self._filled_hexes_in_drag.clear()

    def key_press(self, event) -> None:
        key = event.key()
        # Esc discards any staged hexes (grunge / fill / deletes).
        if key == Qt.Key.Key_Escape and (
            self._staged_grunges or self._staged_fills or self._staged_deletes
        ):
            self.discard_staged_grunges()
            self.discard_staged_fills()
            self.discard_staged_deletes()
            return
        # Enter commits all staged hexes (placements first, then deletes).
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._staged_grunges or self._staged_fills:
                self.commit_staged_all()
                return
            if self._staged_deletes:
                self.commit_staged_deletes()
                return
        # [ / ]: shrink / grow the fill radius.
        if key not in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
            return
        delta = -1 if key == Qt.Key.Key_BracketLeft else 1
        new_radius = max(0, min(10, self.fill_radius + delta))
        if new_radius == self.fill_radius:
            return
        self.fill_radius = new_radius
        if self._radius_changed_cb is not None:
            self._radius_changed_cb(new_radius)

    def _fill_hex(self, layer: FillLayer, hex_coord: Hex) -> None:
        if hex_coord in self._filled_hexes_in_drag:
            return
        self._filled_hexes_in_drag.add(hex_coord)

        if self.paint_mode == "hex_edge":
            edge = HexEdgeFill(
                color=self.current_color.name(),
                width=self.edge_width,
                outline=self.edge_outline,
                outline_color=self.edge_outline_color.name(),
                outline_width=self.edge_outline_width,
                line_type=self.edge_line_type,
                dash_length=self.edge_dash_length,
                gap_length=self.edge_gap_length,
                element_count=self.edge_element_count,
                include_corners=self.edge_include_corners,
                opacity=self.edge_opacity,
            )
            cmd = SetHexEdgeCommand(layer, hex_coord, edge)
        elif self.paint_mode == "texture":
            if self.current_texture_id is None:
                return
            tex = HexTexture(
                texture_id=self.current_texture_id,
                zoom=self.texture_zoom,
                offset_x=self.texture_offset_x,
                offset_y=self.texture_offset_y,
                rotation=self.texture_rotation,
            )
            # Hex staging path (placement_mode == 'performance').
            if self._hex_staging_active():
                self._stage_fill(hex_coord, {
                    "kind": "texture",
                    "texture": tex,
                    "opacity": self.fill_opacity,
                    "hardness": self.fill_hardness,
                    "extend_at_edge": self.fill_extend_at_edge,
                })
                return
            cmd = SetHexTextureCommand(
                layer, hex_coord, tex,
                opacity=self.fill_opacity,
                hardness=self.fill_hardness,
                extend_at_edge=self.fill_extend_at_edge,
            )
        elif self.paint_mode == "stipple":
            stipple = HexStipple(
                color=self.stipple_color.name(),
                spread=self.stipple_spread,
                falloff=self.stipple_falloff,
                jitter=self.stipple_jitter,
                priority=self.stipple_priority,
                inset=self.stipple_inset,
                inset_falloff=self.stipple_inset_falloff,
                texture_id=self.stipple_texture_id,
                texture_zoom=self.stipple_texture_zoom,
                texture_rotation=self.stipple_texture_rotation,
            )
            cmd = SetHexStippleCommand(layer, hex_coord, stipple)
        elif self.paint_mode == "dot_color":
            cmd = SetDotColorCommand(layer, hex_coord, self.current_color)
        elif self.paint_mode == "coord_color":
            cmd = SetCoordColorCommand(layer, hex_coord, self.current_color)
        elif self.paint_mode == "grunge":
            # Build via shared helper so hover preview + staging + direct
            # commit all see the exact same GrungeFill payload.
            grunge = self._build_grunge_for_hex(hex_coord)
            if grunge is None:
                return
            # Grunge staging path (placement_mode == 'grunge' or
            # 'performance').  No rendering work happens until the user
            # clicks the floating Commit bar or hits Enter.
            if self._grunge_staging_active():
                self._staged_grunges[hex_coord] = grunge
                self._notify_staged_changed()
                # Rotate the salt so the NEXT hover gets a fresh random
                # shape — also here on the staging path.
                self._rotate_grunge_session_salt()
                return
            cmd = SetHexGrungeCommand(layer, hex_coord, grunge)
            # Rotate salt AFTER capturing the seed in the grunge — so the
            # placed object keeps the seed the user previewed, but the
            # next hover rolls a fresh shape.
            self._rotate_grunge_session_salt()
        elif self.paint_mode == "hide_hex":
            if self.hide_target == "coord":
                cmd = SetHexCoordHiddenCommand(layer, hex_coord)
            else:
                cmd = SetHexHiddenCommand(layer, hex_coord)
        else:
            # Hex colour-fill staging path (performance mode).
            if self._hex_staging_active():
                self._stage_fill(hex_coord, {
                    "kind": "color",
                    "color": QColor(self.current_color),
                    "opacity": self.fill_opacity,
                    "hardness": self.fill_hardness,
                    "extend_at_edge": self.fill_extend_at_edge,
                })
                return
            cmd = SetHexFillCommand(
                layer, hex_coord, self.current_color,
                opacity=self.fill_opacity,
                hardness=self.fill_hardness,
                extend_at_edge=self.fill_extend_at_edge,
            )
        cmd.execute()
        if self._drag_command:
            self._drag_command._commands.append(cmd)

    def _pickup_from_hex(self, layer: FillLayer, hex_coord: Hex) -> None:
        """Select-mode pickup: copy the clicked hex's style onto the
        tool.  Target is controlled by ``self.select_target`` ('hex'
        for the hex Color/Texture fill, 'grunge' for the per-hex
        GrungeFill).  After pickup, ``paint_mode`` is flipped back to
        the matching paint mode (hex_fill/texture/grunge) so the user
        can immediately continue drawing with the picked-up settings.
        Fires the UI-refresh callback so the tool-options panel syncs
        every slider / combo / colour button."""
        tgt = self.select_target
        if tgt == "grunge":
            gf = layer.get_grunge(hex_coord)
            if gf is None:
                return
            # Mirror every GrungeFill field onto the tool.
            self.grunge_paint_mode = gf.paint_mode
            if gf.paint_mode == "color":
                try:
                    self.current_color = QColor(gf.color)
                except Exception:
                    pass
            else:
                self.current_texture_id = gf.texture_id or None
                self.texture_zoom = gf.texture_zoom
                self.texture_rotation = gf.texture_rotation
            self.grunge_distance = gf.distance
            self.grunge_in_shift = gf.in_shift
            self.grunge_out_shift = gf.out_shift
            self.grunge_points = int(gf.points)
            self.grunge_jitter = gf.jitter
            self.grunge_hardness = gf.hardness
            self.grunge_erode = gf.erode
            self.grunge_opacity = gf.opacity
            self.grunge_extend_at_edge = bool(gf.extend_at_edge)
            self.grunge_outline = bool(gf.outline)
            self.grunge_outline_paint_mode = gf.outline_paint_mode
            try:
                self.grunge_outline_color = QColor(gf.outline_color)
            except Exception:
                pass
            self.grunge_outline_texture_id = gf.outline_texture_id or None
            self.grunge_outline_width = gf.outline_width
            self.grunge_outline_tex_scale = gf.outline_tex_scale
            self.grunge_outline_tex_rotation = gf.outline_tex_rotation
            self.grunge_outline_opacity = gf.outline_opacity
            self.paint_mode = "grunge"
        else:
            # "hex" target — pick up color OR texture fill of the hex.
            tex = layer.get_texture(hex_coord)
            if tex is not None:
                self.current_texture_id = tex.texture_id or None
                self.texture_zoom = tex.zoom
                self.texture_offset_x = tex.offset_x
                self.texture_offset_y = tex.offset_y
                self.texture_rotation = tex.rotation
                self.paint_mode = "texture"
            else:
                color = layer.get_fill(hex_coord)
                if color is None:
                    return
                self.current_color = QColor(color)
                self.paint_mode = "hex_fill"
            # Shared per-hex overlay state (opacity / hardness / extend)
            self.fill_opacity = layer.get_hex_opacity(hex_coord)
            self.fill_hardness = layer.get_hex_hardness(hex_coord)
            self.fill_extend_at_edge = layer.get_hex_extend_at_edge(hex_coord)
        # Notify the tool-options panel so every widget refreshes to
        # show the picked-up style.
        if self._selection_pickup_cb is not None:
            try:
                self._selection_pickup_cb()
            except Exception:
                pass

    def _grunge_seed_for_hex(self, hex_coord: Hex) -> int:
        """Return a deterministic seed for Grunge rendering at this hex.

        Derived from the hex coords + a session salt.  The salt ONLY
        changes after a successful placement, so:

        * Hover preview at hex X uses seed H(X, salt_n).
        * Mouse-press at hex X uses the SAME seed → the placed grunge
          looks EXACTLY like the preview the user saw.
        * After placement, salt rotates → a second click on the same hex
          (or hover on a neighbour) gets a fresh random shape.

        Making the seed deterministic per-session keeps the stored
        ``GrungeFill.seed`` identical to what the hover showed — true
        WYSIWYG.  The seed is still stored in the model so loaded
        projects keep their original shapes.
        """
        if not hasattr(self, "_grunge_session_salt"):
            self._grunge_session_salt = random.randint(0, 0xFFFFFFFF)
        # Combine with coords via Python's built-in hash, masked to 32 bits
        # so the downstream numpy / Python RNGs accept it.
        return hash((hex_coord.q, hex_coord.r, self._grunge_session_salt)) & 0xFFFFFFFF

    def _rotate_grunge_session_salt(self) -> None:
        """Pick a new salt so the next hover/click gets a fresh shape."""
        self._grunge_session_salt = random.randint(0, 0xFFFFFFFF)

    # ---- Placement Performance mode staging ---------------------------

    def _notify_staged_changed(self) -> None:
        """Fire the staged-count callback with the combined total of
        grunge + fill staging."""
        if self._staged_changed_cb is None:
            return
        try:
            self._staged_changed_cb(
                len(self._staged_grunges) + len(self._staged_fills)
            )
        except Exception:
            pass

    def _stage_fill(self, hex_coord: Hex, payload: dict) -> None:
        self._staged_fills[hex_coord] = payload
        self._notify_staged_changed()

    def has_staged_grunges(self) -> bool:
        return bool(self._staged_grunges)

    def has_staged_fills(self) -> bool:
        return bool(self._staged_fills)

    def has_staged(self) -> bool:
        return bool(self._staged_grunges or self._staged_fills)

    def staged_grunge_count(self) -> int:
        return len(self._staged_grunges)

    def staged_fill_count(self) -> int:
        return len(self._staged_fills)

    def staged_total_count(self) -> int:
        return len(self._staged_grunges) + len(self._staged_fills)

    def discard_staged_fills(self) -> None:
        if not self._staged_fills:
            return
        self._staged_fills.clear()
        self._notify_staged_changed()

    def discard_staged_grunges(self) -> None:
        """Throw away any hexes staged but not yet committed."""
        if not self._staged_grunges:
            return
        self._staged_grunges.clear()
        self._notify_staged_changed()

    def commit_staged_grunges(self) -> None:
        """Legacy wrapper — commits grunges only.  New callers use
        ``commit_staged_all`` to commit both Hex and Grunge staging."""
        self.commit_staged_all(include_fills=False)

    def commit_staged_all(self, include_fills: bool = True) -> None:
        """Flush every staged (grunge + fill) hex into real commands
        packed into ONE CompoundCommand (single undo step)."""
        has_g = bool(self._staged_grunges)
        has_f = bool(self._staged_fills) and include_fills
        if not has_g and not has_f:
            return
        layer = self._get_active_fill_layer()
        if layer is None:
            self._staged_grunges.clear()
            if include_fills:
                self._staged_fills.clear()
            self._notify_staged_changed()
            return
        from app.commands.command import CompoundCommand
        staged_g = dict(self._staged_grunges) if has_g else {}
        staged_f = dict(self._staged_fills) if has_f else {}
        self._staged_grunges.clear()
        if include_fills:
            self._staged_fills.clear()
        count = len(staged_g) + len(staged_f)
        compound = CompoundCommand(f"Commit {count} staged hex(es)")
        for hex_coord, grunge in staged_g.items():
            cmd = SetHexGrungeCommand(layer, hex_coord, grunge)
            cmd.execute()
            compound._commands.append(cmd)
        for hex_coord, data in staged_f.items():
            if data["kind"] == "color":
                cmd = SetHexFillCommand(
                    layer, hex_coord, data["color"],
                    opacity=data["opacity"],
                    hardness=data["hardness"],
                    extend_at_edge=data["extend_at_edge"],
                )
            else:  # texture
                cmd = SetHexTextureCommand(
                    layer, hex_coord, data["texture"],
                    opacity=data["opacity"],
                    hardness=data["hardness"],
                    extend_at_edge=data["extend_at_edge"],
                )
            cmd.execute()
            compound._commands.append(cmd)
        if compound._commands:
            self._command_stack.push_compound(compound)
        self._notify_staged_changed()

    # ---- Committed Delete (Ctrl+RMB) staging --------------------------

    def _notify_staged_deletes_changed(self) -> None:
        if self._staged_deletes_changed_cb is None:
            return
        try:
            self._staged_deletes_changed_cb(len(self._staged_deletes))
        except Exception:
            pass

    def has_staged_deletes(self) -> bool:
        return bool(self._staged_deletes)

    def staged_deletes_count(self) -> int:
        return len(self._staged_deletes)

    def discard_staged_deletes(self) -> None:
        if not self._staged_deletes:
            return
        self._staged_deletes.clear()
        self._notify_staged_deletes_changed()

    def commit_staged_deletes(self) -> None:
        """Flush every staged Ctrl+RMB deletion into real Clear commands
        packed into ONE CompoundCommand (single undo step).  Honours the
        paint_mode recorded at stage-time so a batch can contain mixed
        Hex-fill, Hex-texture and Grunge deletions."""
        if not self._staged_deletes:
            return
        layer = self._get_active_fill_layer()
        if layer is None:
            self._staged_deletes.clear()
            self._notify_staged_deletes_changed()
            return
        from app.commands.command import CompoundCommand
        staged = dict(self._staged_deletes)
        self._staged_deletes.clear()
        count = len(staged)
        compound = CompoundCommand(f"Commit {count} deletion(s)")
        for h, mode in staged.items():
            if mode == "texture":
                cmd = ClearHexTextureCommand(layer, h)
            elif mode == "grunge":
                cmd = ClearHexGrungeCommand(layer, h)
            else:  # hex_fill (default)
                cmd = ClearHexFillCommand(layer, h)
            cmd.execute()
            compound._commands.append(cmd)
        if compound._commands:
            self._command_stack.push_compound(compound)
        self._notify_staged_deletes_changed()

    def _paint_staged_delete_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
    ) -> None:
        """Draw every Ctrl+RMB-staged deletion as a semi-opaque RED patch
        with a red outline.  Clear visual distinction from the cyan
        placement overlay."""
        if not self._staged_deletes:
            return
        margin = layout.size_x
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(220, 40, 40, 220), 1.8))
        painter.setBrush(QBrush(QColor(220, 40, 40, 90)))
        for h in self._staged_deletes:
            cx, cy = hex_to_pixel(layout, h)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            corners = hex_corners(layout, h)
            poly = QPolygonF([QPointF(x, y) for x, y in corners])
            painter.drawPolygon(poly)
        painter.restore()

    def _paint_staged_grunge_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
    ) -> None:
        """Draw every STAGED hex (grunge + fill) as a semi-opaque
        colour patch with a cyan outline so the user sees what will
        be committed.  Cheap polygon fill — no grunge contour / outline
        work until commit."""
        if not self._staged_grunges and not self._staged_fills:
            return
        margin = layout.size_x
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(0, 170, 255, 200), 1.5))
        for h, grunge in self._staged_grunges.items():
            cx, cy = hex_to_pixel(layout, h)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            corners = hex_corners(layout, h)
            polygon = QPolygonF([QPointF(x, y) for x, y in corners])
            if grunge.paint_mode == "color":
                c = QColor(grunge.color)
            else:
                c = QColor("#808080")
            c.setAlpha(140)
            painter.setBrush(c)
            painter.drawPolygon(polygon)
        for h, data in self._staged_fills.items():
            cx, cy = hex_to_pixel(layout, h)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            corners = hex_corners(layout, h)
            polygon = QPolygonF([QPointF(x, y) for x, y in corners])
            if data["kind"] == "color":
                c = QColor(data["color"])
            else:
                c = QColor("#999966")  # beige-ish placeholder for texture
            c.setAlpha(140)
            painter.setBrush(c)
            painter.drawPolygon(polygon)
        painter.restore()

    def _build_grunge_for_hex(self, hex_coord: Hex) -> GrungeFill | None:
        """Construct a GrungeFill from the current tool state for a given
        hex.  Returns None if the required paint source (colour / texture)
        is missing.  Shared by paint-click, staging and hover preview so
        all three see exactly the same payload."""
        if self.grunge_paint_mode == "texture":
            if not self.current_texture_id:
                return None
            return GrungeFill(
                paint_mode="texture",
                texture_id=self.current_texture_id,
                texture_zoom=self.texture_zoom,
                texture_rotation=self.texture_rotation,
                distance=self.grunge_distance,
                in_shift=self.grunge_in_shift,
                out_shift=self.grunge_out_shift,
                points=self.grunge_points,
                jitter=self.grunge_jitter,
                seed=self._grunge_seed_for_hex(hex_coord),
                outline=self.grunge_outline,
                outline_paint_mode=self.grunge_outline_paint_mode,
                outline_color=self.grunge_outline_color.name(),
                outline_texture_id=self.grunge_outline_texture_id or "",
                outline_width=self.grunge_outline_width,
                outline_tex_scale=self.grunge_outline_tex_scale,
                outline_tex_rotation=self.grunge_outline_tex_rotation,
                outline_opacity=self.grunge_outline_opacity,
                extend_at_edge=self.grunge_extend_at_edge,
                hardness=self.grunge_hardness,
                erode=self.grunge_erode,
                opacity=self.grunge_opacity,
            )
        return GrungeFill(
            paint_mode="color",
            color=self.current_color.name(),
            distance=self.grunge_distance,
            in_shift=self.grunge_in_shift,
            out_shift=self.grunge_out_shift,
            points=self.grunge_points,
            jitter=self.grunge_jitter,
            seed=self._grunge_seed_for_hex(hex_coord),
            outline=self.grunge_outline,
            outline_paint_mode=self.grunge_outline_paint_mode,
            outline_color=self.grunge_outline_color.name(),
            outline_texture_id=self.grunge_outline_texture_id or "",
            outline_width=self.grunge_outline_width,
            outline_tex_scale=self.grunge_outline_tex_scale,
            outline_tex_rotation=self.grunge_outline_tex_rotation,
            outline_opacity=self.grunge_outline_opacity,
            extend_at_edge=self.grunge_extend_at_edge,
            hardness=self.grunge_hardness,
            erode=self.grunge_erode,
            opacity=self.grunge_opacity,
        )

    def _paint_fill_layer_swap(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        *,
        fills: dict | None = None,
        textures: dict | None = None,
        stipples: dict | None = None,
        edge_fills: dict | None = None,
        opacities: dict | None = None,
        hardnesses: dict | None = None,
        extend_at_edges: dict | None = None,
        paint_method_name: str,
    ) -> None:
        """Swap-in-place helper: temporarily replace the active fill-
        layer's content dicts with the given hover previews, call the
        named paint method at 50 % opacity, then restore.  Returns None
        when no active fill layer is present.

        CRITICAL: also save/restore the layer's buffered-render state
        (_color_buffer + _color_buffer_bounds + _dirty_color_hexes AND
        the equivalent texture-buffer + grunge-cache fields).  Without
        this, _paint_colors would hit the fast "blit cached buffer"
        path and draw the REAL fills instead of the hover preview —
        which caused the hover highlight to stick to the old hex while
        the outline (drawn directly outside the swap) correctly followed
        the mouse."""
        layer = self._get_active_fill_layer()
        if layer is None:
            return
        real_fills = layer.fills
        real_textures = layer.textures
        real_stipples = layer.stipples
        real_edge_fills = layer.edge_fills
        real_opacities = layer.opacities
        real_hardnesses = layer.hardnesses
        real_extend = layer.extend_at_edges
        # Snapshot cache state so the preview rebuild doesn't pollute
        # the real-paint cache.
        real_color_buffer = getattr(layer, "_color_buffer", None)
        real_color_buffer_bounds = getattr(layer, "_color_buffer_bounds", None)
        real_dirty_color_hexes = getattr(layer, "_dirty_color_hexes", None)
        real_tex_buffer = getattr(layer, "_tex_buffer", None)
        real_tex_buffer_bounds = getattr(layer, "_tex_buffer_bounds", None)
        real_dirty_hexes = getattr(layer, "_dirty_hexes", None)
        real_grunge_body_cache = getattr(layer, "_grunge_body_cache", None)
        real_grunge_cache_stale = getattr(layer, "_grunge_cache_stale", False)
        real_edge_buffer = getattr(layer, "_edge_buffer", None)
        real_edge_buffer_bounds = getattr(layer, "_edge_buffer_bounds", None)
        real_edge_buffer_scale = getattr(layer, "_edge_buffer_scale", None)
        if fills is not None:
            layer.fills = fills
            # Force _paint_colors into the full-rebuild branch so it
            # paints the preview dict, not the cached real-fills buffer.
            layer._color_buffer = None
            layer._color_buffer_bounds = None
            layer._dirty_color_hexes = None
        if textures is not None:
            layer.textures = textures
            layer._tex_buffer = None
            layer._tex_buffer_bounds = None
            layer._dirty_hexes = None
        if stipples is not None:
            layer.stipples = stipples
        if edge_fills is not None:
            layer.edge_fills = edge_fills
            # Force _paint_edges into the full-rebuild branch so it
            # paints the preview dict, not the stale buffered real
            # edge_fills from the previous frame.
            layer._edge_buffer = None
            layer._edge_buffer_bounds = None
            layer._edge_buffer_scale = None
        if opacities is not None:
            layer.opacities = opacities
        if hardnesses is not None:
            layer.hardnesses = hardnesses
        if extend_at_edges is not None:
            layer.extend_at_edges = extend_at_edges
        painter.save()
        painter.setOpacity(0.5)
        try:
            getattr(layer, paint_method_name)(painter, viewport_rect, layout)
        finally:
            layer.fills = real_fills
            layer.textures = real_textures
            layer.stipples = real_stipples
            layer.edge_fills = real_edge_fills
            layer.opacities = real_opacities
            layer.hardnesses = real_hardnesses
            layer.extend_at_edges = real_extend
            # Restore original cache state.  Any transient buffer the
            # preview rebuilt is thrown away.
            layer._color_buffer = real_color_buffer
            layer._color_buffer_bounds = real_color_buffer_bounds
            layer._dirty_color_hexes = real_dirty_color_hexes
            layer._tex_buffer = real_tex_buffer
            layer._tex_buffer_bounds = real_tex_buffer_bounds
            layer._dirty_hexes = real_dirty_hexes
            layer._grunge_body_cache = real_grunge_body_cache
            layer._grunge_cache_stale = real_grunge_cache_stale
            layer._edge_buffer = real_edge_buffer
            layer._edge_buffer_bounds = real_edge_buffer_bounds
            layer._edge_buffer_scale = real_edge_buffer_scale
            painter.restore()

    def _paint_grunge_hover_preview(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hexes: list[Hex],
    ) -> None:
        """Render a full-fidelity grunge hover preview at 50 % opacity by
        temporarily swapping the active FillLayer's grunges dict with
        just the hover hex(es) and calling _paint_grunges.  Reuses the
        full layer rendering (shape, outline, texture, opacity,
        hardness, erode) with zero duplicated code."""
        layer = self._get_active_fill_layer()
        if layer is None:
            return
        preview: dict[Hex, GrungeFill] = {}
        for h in hexes:
            g = self._build_grunge_for_hex(h)
            if g is not None:
                preview[h] = g
        if not preview:
            return
        # Swap-in-place trick + invalidate the merged-blob cache so the
        # layer recomputes contours purely from `preview` (otherwise
        # cached contours of real grunges could leak into the preview).
        real_grunges = layer.grunges
        real_cache = layer._grunge_body_cache
        layer.grunges = preview
        layer._grunge_body_cache = None
        painter.save()
        painter.setOpacity(0.5)
        try:
            layer._paint_grunges(painter, viewport_rect, layout)
        finally:
            layer.grunges = real_grunges
            layer._grunge_body_cache = real_cache
            painter.restore()

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        # Staged grunges + fills always draw (regardless of hover).
        self._paint_staged_grunge_overlay(painter, viewport_rect, layout)
        # Staged Ctrl+RMB deletions overlay (red).
        self._paint_staged_delete_overlay(painter, viewport_rect, layout)

        if hover_hex is None:
            return

        hexes = self._get_hexes_in_radius(hover_hex, self.fill_radius)
        if not hexes:
            return

        if self.paint_mode == "hex_edge":
            # Full-WYSIWYG hover preview: build a HexEdgeFill per hex
            # that MIRRORS every tool setting (line_type, dash / gap,
            # fixed-count, include-corners, outline + outline width)
            # and render it through the real FillLayer path via
            # ``_paint_fill_layer_swap``.  Stipple mode uses the same
            # approach — keeping hover and commit pixel-identical even
            # as new fields get added to HexEdgeFill.
            preview_edges: dict[Hex, HexEdgeFill] = {}
            for h in hexes:
                preview_edges[h] = HexEdgeFill(
                    color=QColor(self.current_color).name(),
                    width=float(self.edge_width),
                    outline=bool(self.edge_outline),
                    outline_color=QColor(self.edge_outline_color).name(),
                    outline_width=float(self.edge_outline_width),
                    line_type=str(self.edge_line_type),
                    dash_length=float(self.edge_dash_length),
                    gap_length=float(self.edge_gap_length),
                    element_count=int(self.edge_element_count),
                    include_corners=bool(self.edge_include_corners),
                    opacity=float(self.edge_opacity),
                )
            # _paint_fill_layer_swap handles the 50 % opacity itself.
            self._paint_fill_layer_swap(
                painter, viewport_rect, layout,
                edge_fills=preview_edges,
                paint_method_name="_paint_edges",
            )
        elif self.paint_mode == "stipple":
            # Full WYSIWYG stipple preview: build a HexStipple per hover hex
            # mirroring EVERY tool slider and render it through the real
            # layer path.  Spread, falloff, jitter, priority, inset, inset
            # falloff and texture zoom/rotation all become visible.
            preview_stipples: dict[Hex, HexStipple] = {}
            tex_id = self.stipple_texture_id or None
            for h in hexes:
                preview_stipples[h] = HexStipple(
                    color=QColor(self.stipple_color).name(),
                    spread=self.stipple_spread,
                    falloff=self.stipple_falloff,
                    jitter=self.stipple_jitter,
                    priority=int(self.stipple_priority),
                    inset=self.stipple_inset,
                    inset_falloff=self.stipple_inset_falloff,
                    texture_id=tex_id,
                    texture_zoom=self.stipple_texture_zoom,
                    texture_rotation=self.stipple_texture_rotation,
                )
            self._paint_fill_layer_swap(
                painter, viewport_rect, layout,
                stipples=preview_stipples,
                paint_method_name="_paint_stipples",
            )
        elif self.paint_mode == "dot_color":
            # Show colored dots at hex centers
            dot_size = self._project.grid_config.center_dot_size + 2
            pen = QPen(self.current_color, dot_size)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            for h in hexes:
                cx, cy = hex_to_pixel(layout, h)
                painter.drawPoint(QPointF(cx, cy))
        elif self.paint_mode == "coord_color":
            # Show colored coordinate text at hex centers
            config = self._project.grid_config
            font = QFont("Arial", 8)
            font.setPixelSize(max(6, int(config.hex_size * config.coord_font_scale / 100.0)))
            painter.setFont(font)
            painter.setPen(QPen(self.current_color))
            y_offset = config.coord_offset_y * config.hex_size
            for h in hexes:
                cx, cy = hex_to_pixel(layout, h)
                col, row = axial_to_offset(h, config.first_row_offset, config.orientation)
                label = config.format_coordinate(col, row)
                if config.coord_position == "bottom":
                    text_y = cy + config.hex_size * 0.30 + y_offset
                    alignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom
                else:
                    text_y = cy - config.hex_size * 0.55 + y_offset
                    alignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                text_rect = QRectF(
                    cx - config.hex_size * 0.5, text_y,
                    config.hex_size, config.hex_size * 0.3,
                )
                painter.drawText(text_rect, int(alignment), label)
        elif self.paint_mode == "texture" and self.current_texture_id:
            # Full WYSIWYG texture preview: construct a HexTexture mirror-
            # ing every tool slider (zoom/rotation/offset) and render via
            # the layer path at the current fill_opacity + fill_hardness +
            # extend_at_edge settings.
            preview_textures: dict[Hex, HexTexture] = {}
            preview_opacities: dict[Hex, float] = dict(
                self._get_active_fill_layer().opacities,
            ) if self._get_active_fill_layer() else {}
            preview_hardnesses: dict[Hex, float] = dict(
                self._get_active_fill_layer().hardnesses,
            ) if self._get_active_fill_layer() else {}
            preview_extends: dict[Hex, bool] = dict(
                self._get_active_fill_layer().extend_at_edges,
            ) if self._get_active_fill_layer() else {}
            for h in hexes:
                preview_textures[h] = HexTexture(
                    texture_id=self.current_texture_id,
                    zoom=self.texture_zoom,
                    offset_x=self.texture_offset_x,
                    offset_y=self.texture_offset_y,
                    rotation=self.texture_rotation,
                )
                if self.fill_opacity != 1.0:
                    preview_opacities[h] = self.fill_opacity
                if self.fill_hardness != 1.0:
                    preview_hardnesses[h] = self.fill_hardness
                if self.fill_extend_at_edge:
                    preview_extends[h] = True
            self._paint_fill_layer_swap(
                painter, viewport_rect, layout,
                textures=preview_textures,
                opacities=preview_opacities,
                hardnesses=preview_hardnesses,
                extend_at_edges=preview_extends,
                paint_method_name="_paint_textures",
            )
        elif self.paint_mode == "grunge":
            # Full WYSIWYG grunge preview via the swap-in-place trick.
            self._paint_grunge_hover_preview(
                painter, viewport_rect, layout, hexes,
            )
        elif self.paint_mode == "hide_hex":
            # Preview: grey wash + diagonal cross so it reads as "will hide".
            painter.save()
            painter.setBrush(QColor(80, 80, 80, 90))
            pen = QPen(QColor(220, 60, 60), 2)
            pen.setCosmetic(True)
            painter.setPen(pen)
            for h in hexes:
                corners = hex_corners(layout, h)
                polygon = QPolygonF([QPointF(x, y) for x, y in corners])
                painter.drawPolygon(polygon)
                cx, cy = hex_to_pixel(layout, h)
                r = self._project.grid_config.hex_size * 0.45
                painter.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
                painter.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
            painter.restore()
        else:
            # Hex-fill (color) default path: full WYSIWYG preview honouring
            # fill_opacity + fill_hardness + extend_at_edge via the same
            # swap-trick.  Falls back to the plain polygon highlight when
            # there is no active fill layer yet.
            layer = self._get_active_fill_layer()
            if layer is None:
                highlight_color = QColor(self.current_color)
                highlight_color.setAlpha(80)
                painter.setBrush(highlight_color)
                pen = QPen(self.current_color, 2)
                pen.setCosmetic(True)
                painter.setPen(pen)
                for h in hexes:
                    corners = hex_corners(layout, h)
                    polygon = QPolygonF([QPointF(x, y) for x, y in corners])
                    painter.drawPolygon(polygon)
            else:
                preview_fills: dict[Hex, QColor] = {h: QColor(self.current_color) for h in hexes}
                preview_opacities = dict(layer.opacities)
                preview_hardnesses = dict(layer.hardnesses)
                preview_extends = dict(layer.extend_at_edges)
                for h in hexes:
                    if self.fill_opacity != 1.0:
                        preview_opacities[h] = self.fill_opacity
                    if self.fill_hardness != 1.0:
                        preview_hardnesses[h] = self.fill_hardness
                    if self.fill_extend_at_edge:
                        preview_extends[h] = True
                self._paint_fill_layer_swap(
                    painter, viewport_rect, layout,
                    fills=preview_fills,
                    opacities=preview_opacities,
                    hardnesses=preview_hardnesses,
                    extend_at_edges=preview_extends,
                    paint_method_name="_paint_colors",
                )
                # Keep the thin outline so the user clearly sees the hover
                # hex outlines even when fill_opacity is near zero.
                pen = QPen(self.current_color, 2)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for h in hexes:
                    corners = hex_corners(layout, h)
                    polygon = QPolygonF([QPointF(x, y) for x, y in corners])
                    painter.drawPolygon(polygon)
