"""Background tool - load, position, and edit background images."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QImage, QMouseEvent, QPainter, QPainterPath, QPen, QPolygonF,
)
from PySide6.QtWidgets import QMessageBox, QWidget

from app.commands.background_commands import EditImageCommand, PaintBrushCommand
from app.commands.command_stack import CommandStack
from app.hex.hex_math import Hex, Layout, hex_corners
from app.layers.background_layer import BackgroundImageLayer
from app.models.project import Project
from app.tools.base_tool import Tool

try:
    import numpy as np
    _HAS_NUMPY = True
except ImportError:
    _HAS_NUMPY = False


# ---------------------------------------------------------------------------
# Pixel helpers
# ---------------------------------------------------------------------------

def _qimage_to_numpy(img: QImage):
    """Convert ARGB32 QImage to numpy uint8 array (H, W, 4) with BGRA channels."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    h, w = img.height(), img.width()
    bpl = img.bytesPerLine()
    raw = np.frombuffer(img.constBits().tobytes(), dtype=np.uint8)
    if bpl == w * 4:
        return raw.reshape(h, w, 4).copy()
    # Padded rows
    return raw.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4).copy()


def _numpy_to_qimage(arr) -> QImage:
    """Convert BGRA numpy array (H, W, 4) back to ARGB32 QImage."""
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    img = QImage(arr.data, w, h, w * 4, QImage.Format.Format_ARGB32)
    return img.copy()


def _apply_posterize_np(arr, levels: int) -> None:
    """Apply posterize in-place (numpy, BGRA channels)."""
    step = 255.0 / max(1, levels - 1)
    alpha_mask = arr[:, :, 3] > 0
    for c in range(3):
        ch = arr[:, :, c].astype(np.float32)
        ch = np.clip(np.round(ch / step) * step, 0, 255).astype(np.uint8)
        arr[:, :, c] = np.where(alpha_mask, ch, arr[:, :, c])


def _apply_posterize_slow(img: QImage, levels: int) -> QImage:
    """Posterize without numpy (slow fallback)."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32).copy()
    step = 255.0 / max(1, levels - 1)
    w, h = img.width(), img.height()
    for y in range(h):
        for x in range(w):
            c = QColor(img.pixel(x, y))
            if c.alpha() == 0:
                continue
            r = int(round(c.red() / step) * step)
            g = int(round(c.green() / step) * step)
            b = int(round(c.blue() / step) * step)
            img.setPixel(x, y, QColor(
                min(255, r), min(255, g), min(255, b), c.alpha()
            ).rgba())
    return img


def _build_selection_np(img: QImage, img_x: int, img_y: int):
    """Return bool mask (H, W) of pixels matching color at (img_x, img_y)."""
    arr = _qimage_to_numpy(img)
    target = arr[img_y, img_x, :3].copy()
    matches = np.all(arr[:, :, :3] == target, axis=2)
    matches = matches & (arr[:, :, 3] > 0)
    return matches


def _build_selection_slow(img: QImage, img_x: int, img_y: int) -> QImage:
    """Return selection mask QImage without numpy (slow fallback)."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    target = QColor(img.pixel(img_x, img_y)).rgb()
    w, h = img.width(), img.height()
    sel = QImage(w, h, QImage.Format.Format_ARGB32)
    sel.fill(Qt.GlobalColor.transparent)
    sel_color = QColor(0, 100, 255, 120).rgba()
    for y in range(h):
        for x in range(w):
            c = QColor(img.pixel(x, y))
            if c.alpha() > 0 and c.rgb() == target:
                sel.setPixel(x, y, sel_color)
    return sel


def _apply_outline_np(arr, width: int) -> None:
    """Add black outline expanding outward by `width` pixels (in-place, numpy)."""
    non_transparent = arr[:, :, 3] > 0
    expanded = non_transparent.copy()
    for _ in range(width):
        shifted = (
            np.roll(expanded, 1, axis=0)
            | np.roll(expanded, -1, axis=0)
            | np.roll(expanded, 1, axis=1)
            | np.roll(expanded, -1, axis=1)
            | expanded
        )
        # Prevent wrap-around artifacts at image borders
        shifted[0, :] = expanded[0, :]
        shifted[-1, :] = expanded[-1, :]
        shifted[:, 0] = expanded[:, 0]
        shifted[:, -1] = expanded[:, -1]
        expanded = shifted
    outline = expanded & ~non_transparent
    arr[outline] = [0, 0, 0, 255]


def _apply_outline_slow(img: QImage, width: int) -> QImage:
    """Add black outline without numpy (slow fallback)."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32).copy()
    w, h = img.width(), img.height()
    # Collect border pixels (non-transparent with at least one transparent neighbor)
    outline: list[tuple[int, int]] = []
    for y in range(h):
        for x in range(w):
            if QColor(img.pixel(x, y)).alpha() == 0:
                continue
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h:
                    if QColor(img.pixel(nx, ny)).alpha() == 0:
                        outline.append((x, y))
                        break
    black = QColor(0, 0, 0, 255).rgba()
    for (x, y) in outline:
        img.setPixel(x, y, black)
    return img


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------

class BackgroundTool(Tool):
    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack

        # Move state
        self._is_dragging = False
        self._drag_start_world: QPointF | None = None
        self._drag_start_offset_x: float = 0.0
        self._drag_start_offset_y: float = 0.0
        # Snapshot of morph_corners at drag start, so a Move drag can
        # translate a persisted warp alongside offset_x/y.  None when no
        # custom warp was active at press time.
        self._drag_start_morph_corners: list[tuple[float, float]] | None = None
        self.locked = False

        # Edit state
        self.edit_mode: str = "move"       # "move" | "paint" | "color_select" | "morph"
        # Remember the pre-erase mode so a second press of E returns us there.
        self._pre_erase_mode: str = "move"
        self._mode_changed_cb = None  # type: ignore[assignment]
        # Morph (corner-warp) drag state.
        # ``_morph_drag_kind`` is "edge" (axis-aligned stretch) or "corner"
        # (free 2-D drag of one single corner — produces a true projective
        # warp).  ``_morph_drag_idx`` indexes the matching handle set
        # (0..3 for both edges and corners).
        self._morph_drag_kind: str = ""
        self._morph_drag_idx: int = -1
        self._morph_drag_start_world: QPointF | None = None
        self._morph_drag_start_corners: list[tuple[float, float]] | None = None
        # Hover-driven cursor feedback in morph mode.
        self._morph_hover_kind: str = ""   # "edge" | "corner" | ""
        self._morph_hover_idx: int = -1
        # Main-window wires this to ``tool_manager.notify_cursor_changed``
        # so the canvas re-queries ``cursor`` after a hover-handle change.
        self.on_cursor_hint_changed = None  # type: ignore[assignment]
        self.paint_color: QColor = QColor(Qt.GlobalColor.white)
        self.paint_brush_size: int = 15    # radius in image pixels

        # Selection (pixel-space mask, same size as image)
        # Stored as numpy bool array (H, W) when numpy is available,
        # or as QImage otherwise.
        self._selection_np = None          # numpy bool array | None
        self._selection_qimg: QImage | None = None   # fallback or overlay cache
        self._selection_overlay_dirty = True

        # Paint command in progress (open during a drag stroke)
        self._painting = False
        self._paint_command: PaintBrushCommand | None = None
        self._last_paint_pos: QPointF | None = None

        # Erase mode state
        self.erase_brush_size: float = 20.0   # world units
        # Eraser hardness 0..1 — 1.0 = sharp circular edge, 0.0 = full
        # radial soft-falloff.  Honoured by the world-mask erase path
        # (tile mode + any new stroke).  Legacy image-pixel erase always
        # behaves as 1.0.
        self.erase_hardness: float = 1.0
        self._erasing: bool = False
        self._erase_command: PaintBrushCommand | None = None
        self._last_erase_pos: QPointF | None = None
        self._last_erase_world_pos: QPointF = QPointF(0, 0)  # for cursor overlay

        # Erase overlay (red tint showing full brush strokes)
        self._erase_backup: QImage | None = None       # snapshot on first erase-mode entry
        self._erase_overlay: QImage | None = None       # red mask (updated per stroke)
        self._erase_last_img: QImage | None = None      # for undo/redo detection

        # Shift+drag restore state
        self._shift_held_in_erase: bool = False
        self._restore_stroke_active: bool = False
        self._restore_command: PaintBrushCommand | None = None
        self._last_restore_pos: QPointF | None = None

        # Ctrl+drag brush size adjustment
        self._erase_size_dragging: bool = False
        self._erase_size_start_y: float = 0.0
        self._erase_size_initial: float = 20.0

        # Callbacks for UI sync
        self._on_offset_changed: callable | None = None
        self._on_selection_changed: callable | None = None
        self._on_erase_size_changed: callable | None = None

        # Define-hexgrid picker state
        self.defining_hexgrid: bool = False
        self._hex_points: list[QPointF] = []  # world coords of clicked corners
        # Callback: (center_world, radius_world, orientation) -> None
        self.on_hexgrid_defined: callable | None = None
        # Callback: () -> None, fired when picker is cancelled (Escape or
        # programmatic cancel) so UI can un-check the toggle button.
        self.on_hexgrid_cancelled: callable | None = None

        # Snap image translation so a chosen image-hex-center lands on the
        # nearest app-hex center after each drag.  Requires the image scale
        # to have been fitted first (via Define Hexgrid).
        self.snap_image_to_hex: bool = False

    def reset_to_defaults(self) -> None:
        """Reset all user-facing settings to constructor defaults."""
        self.locked = False

    # ------------------------------------------------------------------
    # Tool interface
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "Background"

    @property
    def cursor(self) -> Qt.CursorShape:
        if self.defining_hexgrid:
            return Qt.CursorShape.CrossCursor
        if self.edit_mode == "move":
            if self.locked:
                return Qt.CursorShape.ArrowCursor
            return Qt.CursorShape.OpenHandCursor
        if self.edit_mode == "morph":
            # Hover-driven cursor feedback.
            if self._morph_hover_kind == "corner":
                # Corners 0 (TL) and 2 (BR) resize along the ↘ ↖ diagonal;
                # 1 (TR) and 3 (BL) along the ↗ ↙ diagonal.
                if self._morph_hover_idx in (0, 2):
                    return Qt.CursorShape.SizeFDiagCursor
                if self._morph_hover_idx in (1, 3):
                    return Qt.CursorShape.SizeBDiagCursor
            if self._morph_hover_kind == "edge":
                # Edges 0 / 2 are top / bottom (vertical stretch); 1 / 3 are
                # right / left (horizontal stretch).
                if self._morph_hover_idx in (0, 2):
                    return Qt.CursorShape.SizeVerCursor
                if self._morph_hover_idx in (1, 3):
                    return Qt.CursorShape.SizeHorCursor
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.CrossCursor

    # ------------------------------------------------------------------
    # Define-Hexgrid picker
    # ------------------------------------------------------------------

    def start_define_hexgrid(self) -> None:
        """Enter hex-corner picking mode.  User clicks 3 corners of a hex on the image."""
        self.defining_hexgrid = True
        self._hex_points = []

    def cancel_define_hexgrid(self) -> None:
        """Exit picking mode without applying. Notifies the UI callback."""
        was_defining = self.defining_hexgrid
        self.defining_hexgrid = False
        self._hex_points = []
        if was_defining and self.on_hexgrid_cancelled is not None:
            self.on_hexgrid_cancelled()

    @staticmethod
    def _circumcircle(p0: QPointF, p1: QPointF, p2: QPointF) -> tuple[QPointF, float] | None:
        """Return (center, radius) of the circle through 3 non-collinear points."""
        ax, ay = p0.x(), p0.y()
        bx, by = p1.x(), p1.y()
        cx, cy = p2.x(), p2.y()
        d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
        if abs(d) < 1e-9:
            return None  # collinear
        ux = ((ax * ax + ay * ay) * (by - cy)
              + (bx * bx + by * by) * (cy - ay)
              + (cx * cx + cy * cy) * (ay - by)) / d
        uy = ((ax * ax + ay * ay) * (cx - bx)
              + (bx * bx + by * by) * (ax - cx)
              + (cx * cx + cy * cy) * (bx - ax)) / d
        center = QPointF(ux, uy)
        r = ((ax - ux) ** 2 + (ay - uy) ** 2) ** 0.5
        return center, r

    def _snap_image_offset(self) -> bool:
        """Snap the image so its hex-anchor pixel lands on the nearest map
        hex center.

        Requires ``bg_layer.hex_anchor_px`` (set by Define Hexgrid).  Returns
        True when a snap was applied, False when there is no anchor or the
        image is already aligned.
        """
        bg_layer = self.find_background_layer()
        if bg_layer is None or not bg_layer.has_image():
            return False
        anchor = bg_layer.hex_anchor_px
        if anchor is None:
            return False
        from app.hex.hex_math import hex_to_pixel, pixel_to_hex
        cfg = self._project.grid_config
        layout = cfg.create_layout()
        # World position of the image's hex-anchor pixel at the current
        # scale + offset.
        ox, oy = float(bg_layer.offset_x), float(bg_layer.offset_y)
        scale = float(bg_layer.scale)
        ax, ay = float(anchor[0]), float(anchor[1])
        world_ax = ox + ax * scale
        world_ay = oy + ay * scale
        # Nearest map hex center to the anchor's current world position.
        nearest = pixel_to_hex(layout, world_ax, world_ay)
        tcx, tcy = hex_to_pixel(layout, nearest)
        # Shift offset so anchor lands on tcx, tcy.
        new_ox = tcx - ax * scale
        new_oy = tcy - ay * scale
        if abs(new_ox - ox) < 1e-6 and abs(new_oy - oy) < 1e-6:
            return False
        bg_layer.offset_x = new_ox
        bg_layer.offset_y = new_oy
        bg_layer.mark_dirty()
        self._project.layer_stack.layers_changed.emit()
        if self._on_offset_changed:
            self._on_offset_changed()
        return True

    @staticmethod
    def _detect_hex_orientation(
        center: QPointF, points: list[QPointF],
    ) -> str:
        """Return "flat" or "pointy" based on the angles from center to the
        clicked corner points.

        Flat-top hex corners lie at 0/60/120/180/240/300°; pointy-top at
        30/90/150/210/270/330°.  We average |angle mod 60| across all points
        and decide by whether the average is closer to 0 or 30.
        """
        import math
        residuals: list[float] = []
        for p in points:
            dx = p.x() - center.x()
            dy = p.y() - center.y()
            if dx * dx + dy * dy < 1e-12:
                continue
            ang = math.degrees(math.atan2(dy, dx)) % 60.0
            # distance to nearest of {0, 60}
            residuals.append(min(ang, 60.0 - ang))
        if not residuals:
            return "flat"
        avg = sum(residuals) / len(residuals)
        # avg near 0 → flat-top; avg near 30 → pointy-top
        return "flat" if avg < 15.0 else "pointy"

    def _finalize_hexgrid_pick(self) -> None:
        result = self._circumcircle(*self._hex_points)
        points_copy = list(self._hex_points)
        self.defining_hexgrid = False
        self._hex_points = []
        if result is None or self.on_hexgrid_defined is None:
            return
        center, radius = result
        orientation = self._detect_hex_orientation(center, points_copy)
        self.on_hexgrid_defined(center, radius, orientation)

    # ------------------------------------------------------------------
    # Mouse events
    # ------------------------------------------------------------------

    def mouse_press(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self.defining_hexgrid:
            self._hex_points.append(QPointF(world_pos))
            if len(self._hex_points) >= 3:
                self._finalize_hexgrid_pick()
            return

        if self.edit_mode == "move":
            if self.locked:
                return
            bg_layer = self.find_background_layer()
            if bg_layer and bg_layer.has_image():
                self._is_dragging = True
                self._drag_start_world = world_pos
                self._drag_start_offset_x = bg_layer.offset_x
                self._drag_start_offset_y = bg_layer.offset_y
                # Snapshot morph corners so Move-drag translates them along
                # with the image when a custom warp is active.  Without
                # this the image would paint fixed at the morph corners
                # while offset_x/y drifted, visually detaching from the
                # drag gesture.
                if bg_layer.morph_corners is not None:
                    self._drag_start_morph_corners = [
                        (float(x), float(y))
                        for (x, y) in bg_layer.morph_corners
                    ]
                else:
                    self._drag_start_morph_corners = None

        elif self.edit_mode == "morph":
            if self.locked:
                return
            bg_layer = self.find_background_layer()
            if bg_layer is None or not bg_layer.has_image():
                return
            kind, idx = self._hit_test_morph_handle(bg_layer, world_pos)
            if idx >= 0:
                self._morph_drag_kind = kind
                self._morph_drag_idx = idx
                self._morph_drag_start_world = QPointF(world_pos)
                corners = bg_layer.get_morph_corners() or []
                self._morph_drag_start_corners = [
                    (float(x), float(y)) for (x, y) in corners
                ]

        elif self.edit_mode == "paint":
            bg_layer = self.find_background_layer()
            if bg_layer and bg_layer.has_image():
                cmd = PaintBrushCommand(bg_layer)
                cmd.begin()
                self._paint_command = cmd
                self._painting = True
                self._last_paint_pos = world_pos
                self._paint_at(bg_layer, world_pos)

        elif self.edit_mode == "color_select":
            self._do_color_select(world_pos)

        elif self.edit_mode == "erase":
            bg_layer = self.find_background_layer()
            # NOTE: explicitly ALLOW erase while locked — erase only mutates
            # alpha pixels, never position / scale / rotation, so the lock
            # (which protects against accidental re-positioning) still holds.
            if not bg_layer or not bg_layer.has_image():
                return
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if ctrl:
                # Ctrl+click: begin brush size drag
                self._erase_size_dragging = True
                self._erase_size_start_y = event.position().y()
                self._erase_size_initial = self.erase_brush_size
                return
            if shift and self._erase_backup is not None:
                # Shift+click: begin restore stroke
                cmd = PaintBrushCommand(bg_layer)
                cmd.begin()
                self._restore_command = cmd
                self._restore_stroke_active = True
                self._last_restore_pos = world_pos
                self._restore_at(bg_layer, world_pos)
                return
            # Normal erase stroke
            cmd = PaintBrushCommand(bg_layer)
            cmd.begin()
            self._erase_command = cmd
            self._erasing = True
            self._last_erase_pos = world_pos
            self._erase_at(bg_layer, world_pos)

    def mouse_move(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        if self.edit_mode == "erase":
            self._last_erase_world_pos = world_pos  # always track for cursor
            self._shift_held_in_erase = bool(
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            )
            if self._erase_size_dragging:
                dy = event.position().y() - self._erase_size_start_y
                new_size = max(1.0, min(300.0, self._erase_size_initial - dy * 0.5))
                self.erase_brush_size = new_size
                if self._on_erase_size_changed:
                    self._on_erase_size_changed(new_size)
                return
            if self._restore_stroke_active:
                bg_layer = self.find_background_layer()
                if not bg_layer or not bg_layer.has_image():
                    return
                if self._last_restore_pos is not None:
                    dx = world_pos.x() - self._last_restore_pos.x()
                    dy2 = world_pos.y() - self._last_restore_pos.y()
                    spacing = max(1.0, self.erase_brush_size * 0.3)
                    if dx * dx + dy2 * dy2 < spacing * spacing:
                        return
                self._last_restore_pos = world_pos
                self._restore_at(bg_layer, world_pos)
                return
            if self._erasing:
                bg_layer = self.find_background_layer()
                if not bg_layer or not bg_layer.has_image():
                    return
                if self._last_erase_pos is not None:
                    dx = world_pos.x() - self._last_erase_pos.x()
                    dy2 = world_pos.y() - self._last_erase_pos.y()
                    spacing = max(1.0, self.erase_brush_size * 0.3)
                    if dx * dx + dy2 * dy2 < spacing * spacing:
                        return
                self._last_erase_pos = world_pos
                self._erase_at(bg_layer, world_pos)
            return

        if self.edit_mode == "move":
            if not self._is_dragging or not self._drag_start_world:
                return
            bg_layer = self.find_background_layer()
            if not bg_layer:
                return
            dx = world_pos.x() - self._drag_start_world.x()
            dy = world_pos.y() - self._drag_start_world.y()
            bg_layer.offset_x = self._drag_start_offset_x + dx
            bg_layer.offset_y = self._drag_start_offset_y + dy
            # Translate a persisted morph warp so it follows the drag.
            if self._drag_start_morph_corners is not None:
                bg_layer.morph_corners = [
                    (x + dx, y + dy)
                    for (x, y) in self._drag_start_morph_corners
                ]
            bg_layer.mark_dirty()
            self._project.layer_stack.layers_changed.emit()
            if self._on_offset_changed:
                self._on_offset_changed()

        elif self.edit_mode == "morph":
            # Hover-cursor feedback (no drag in progress): re-hit-test and
            # update the hover state so the `cursor` property returns the
            # right shape on the next `cursor_changed` emission.
            if self._morph_drag_idx < 0:
                bg_layer_h = self.find_background_layer()
                if bg_layer_h is not None and bg_layer_h.has_image():
                    kind, idx = self._hit_test_morph_handle(bg_layer_h, world_pos)
                else:
                    kind, idx = "", -1
                if (kind != self._morph_hover_kind
                        or idx != self._morph_hover_idx):
                    self._morph_hover_kind = kind
                    self._morph_hover_idx = idx
                    if self.on_cursor_hint_changed is not None:
                        self.on_cursor_hint_changed()
                return

            if (self._morph_drag_start_world is None or
                    self._morph_drag_start_corners is None):
                return
            bg_layer = self.find_background_layer()
            if bg_layer is None:
                return
            dx = world_pos.x() - self._morph_drag_start_world.x()
            dy = world_pos.y() - self._morph_drag_start_world.y()
            new_corners = list(self._morph_drag_start_corners)
            if self._morph_drag_kind == "corner":
                # Corner drag: change width AND height simultaneously, but
                # NEVER distort the image — the rectangle stays axis-
                # aligned.  The diagonally opposite corner acts as a fixed
                # pivot; the two adjacent corners snap so the four corners
                # continue to describe a rectangle.
                #
                # Lookup table: for each dragged corner, which of the
                # remaining two shares its Y (horizontal-adjacent) and
                # which shares its X (vertical-adjacent).
                #   TL(0) neighbours: TR(1)=h-adj, BL(3)=v-adj
                #   TR(1) neighbours: TL(0)=h-adj, BR(2)=v-adj
                #   BR(2) neighbours: BL(3)=h-adj, TR(1)=v-adj
                #   BL(3) neighbours: BR(2)=h-adj, TL(0)=v-adj
                _ADJ = ((1, 3), (0, 2), (3, 1), (2, 0))
                ci = self._morph_drag_idx
                opp = (ci + 2) % 4
                h_adj, v_adj = _ADJ[ci]
                cx, cy = new_corners[ci]
                new_corners[ci] = (cx + dx, cy + dy)
                px, py = new_corners[opp]
                # h_adj shares the dragged corner's Y and opp's X
                new_corners[h_adj] = (px, new_corners[ci][1])
                # v_adj shares the dragged corner's X and opp's Y
                new_corners[v_adj] = (new_corners[ci][0], py)
            else:
                edge_idx = self._morph_drag_idx
                a, b = self._MORPH_EDGE_PAIRS[edge_idx]
                if edge_idx in (0, 2):
                    # Top / Bottom edge: vertical move only, both corners share dy.
                    ax, ay = new_corners[a]; bx, by = new_corners[b]
                    new_corners[a] = (ax, ay + dy)
                    new_corners[b] = (bx, by + dy)
                else:
                    # Left / Right edge: horizontal move only, both corners share dx.
                    ax, ay = new_corners[a]; bx, by = new_corners[b]
                    new_corners[a] = (ax + dx, ay)
                    new_corners[b] = (bx + dx, by)
            bg_layer.morph_corners = new_corners
            bg_layer.mark_dirty()
            self._project.layer_stack.layers_changed.emit()

        elif self.edit_mode == "paint" and self._painting:
            bg_layer = self.find_background_layer()
            if not bg_layer or not bg_layer.has_image():
                return
            # Spacing: paint every (brush_size * 0.3) world units
            if self._last_paint_pos is not None:
                dx = world_pos.x() - self._last_paint_pos.x()
                dy = world_pos.y() - self._last_paint_pos.y()
                spacing = max(1.0, self.paint_brush_size * bg_layer.scale * 0.3)
                if dx * dx + dy * dy < spacing * spacing:
                    return
            self._last_paint_pos = world_pos
            self._paint_at(bg_layer, world_pos)

    def mouse_release(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self.edit_mode == "move":
                if self._is_dragging and self.snap_image_to_hex:
                    self._snap_image_offset()
                self._is_dragging = False
                self._drag_start_world = None
            elif self.edit_mode == "morph":
                if (self._morph_drag_idx >= 0 and
                        self._morph_drag_start_corners is not None):
                    bg_layer = self.find_background_layer()
                    if bg_layer is not None and bg_layer.morph_corners is not None:
                        # Only commit an undo step if the corner actually moved.
                        old = self._morph_drag_start_corners
                        new = list(bg_layer.morph_corners)
                        if old != new:
                            # Revert to old, then push the delta through the
                            # command stack so Undo works.
                            bg_layer.morph_corners = list(old)
                            from app.commands.background_commands import (
                                SetMorphCornersCommand,
                            )
                            cmd = SetMorphCornersCommand(bg_layer, new)
                            self._command_stack.execute(cmd)
                self._morph_drag_kind = ""
                self._morph_drag_idx = -1
                self._morph_drag_start_world = None
                self._morph_drag_start_corners = None
            elif self.edit_mode == "paint" and self._painting:
                bg_layer = self.find_background_layer()
                if self._paint_command and bg_layer:
                    self._paint_command.commit()
                    self._command_stack.execute(self._paint_command)
                self._paint_command = None
                self._painting = False
                self._last_paint_pos = None
            elif self.edit_mode == "erase":
                if self._erase_size_dragging:
                    self._erase_size_dragging = False
                    return
                if self._restore_stroke_active:
                    bg_layer = self.find_background_layer()
                    if self._restore_command and bg_layer:
                        self._restore_command.commit()
                        self._command_stack.execute(self._restore_command)
                    self._restore_command = None
                    self._restore_stroke_active = False
                    self._last_restore_pos = None
                    return
                if self._erasing:
                    bg_layer = self.find_background_layer()
                    if self._erase_command and bg_layer:
                        self._erase_command.commit()
                        self._command_stack.execute(self._erase_command)
                    self._erase_command = None
                    self._erasing = False
                    self._last_erase_pos = None

    # ------------------------------------------------------------------
    # Key events
    # ------------------------------------------------------------------

    def key_press(self, event) -> None:
        if self.defining_hexgrid and event.key() == Qt.Key.Key_Escape:
            self.cancel_define_hexgrid()
            return

        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # E = toggle erase mode
        if key == Qt.Key.Key_E and not ctrl and not shift:
            if self.edit_mode == "erase":
                self.set_edit_mode(self._pre_erase_mode)
            else:
                self._pre_erase_mode = self.edit_mode
                self.set_edit_mode("erase")
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

        # [ / ] adjust erase brush size (erase mode only)
        if self.edit_mode == "erase" and key in (
            Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight,
        ):
            step = 10.0 if shift else 2.0
            if key == Qt.Key.Key_BracketLeft:
                self.erase_brush_size = max(1.0, self.erase_brush_size - step)
            else:
                self.erase_brush_size = min(500.0, self.erase_brush_size + step)
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

    def key_release(self, event) -> None:
        # Stop size drag if Ctrl is released mid-drag
        if self._erase_size_dragging and event.key() == Qt.Key.Key_Control:
            self._erase_size_dragging = False

    # ------------------------------------------------------------------
    # Overlay
    # ------------------------------------------------------------------

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        # Define-hexgrid mode: draw clicked corner points + circle preview
        if self.defining_hexgrid:
            painter.save()
            pen = QPen(QColor(0, 200, 255), 2.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(QColor(0, 200, 255, 120))
            r_marker = 6.0
            for i, p in enumerate(self._hex_points):
                painter.drawEllipse(p, r_marker, r_marker)
                # Number label next to the marker
                label_pen = QPen(QColor(0, 0, 0))
                label_pen.setCosmetic(True)
                painter.setPen(label_pen)
                painter.drawText(p + QPointF(8, -8), str(i + 1))
                painter.setPen(pen)
            # Preview circle after 3 points collected (before finalize)
            if len(self._hex_points) == 3:
                result = self._circumcircle(*self._hex_points)
                if result is not None:
                    center, radius = result
                    preview_pen = QPen(QColor(0, 200, 255), 2.0, Qt.PenStyle.DashLine)
                    preview_pen.setCosmetic(True)
                    painter.setPen(preview_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(center, radius, radius)
            painter.restore()
            return  # skip other overlays while picking

        # Morph mode: draw the bounding rectangle + 4 edge-midpoint handles.
        # Only edge midpoints — dragging an edge stretches the image along
        # that axis, so the image stays rectangular (no skew / perspective).
        if self.edit_mode == "morph":
            bg_layer_m = self.find_background_layer()
            if bg_layer_m and bg_layer_m.has_image():
                corners = bg_layer_m.get_morph_corners() or []
                if len(corners) == 4:
                    painter.save()
                    outline_pen = QPen(QColor(0, 200, 255, 200), 1.5)
                    outline_pen.setCosmetic(True)
                    outline_pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(outline_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    poly = QPolygonF([QPointF(x, y) for (x, y) in corners])
                    painter.drawPolygon(poly)
                    # Edge-midpoint handles (round, cyan) — axis-stretch.
                    r = 7.0
                    for mx, my in self._morph_edge_midpoints(corners):
                        handle_pen = QPen(QColor(255, 255, 255), 2.0)
                        handle_pen.setCosmetic(True)
                        painter.setPen(handle_pen)
                        painter.setBrush(QColor(0, 200, 255, 220))
                        painter.drawEllipse(QPointF(mx, my), r, r)
                    # Corner handles (square, orange) — free 2-D drag.
                    # Drawn ON TOP of edge handles so the user always sees
                    # them; the hit-tester also picks corners first.
                    cr = 7.0
                    for (cx, cy) in corners:
                        handle_pen = QPen(QColor(255, 255, 255), 2.0)
                        handle_pen.setCosmetic(True)
                        painter.setPen(handle_pen)
                        painter.setBrush(QColor(255, 140, 20, 230))
                        painter.drawRect(
                            QRectF(cx - cr, cy - cr, cr * 2, cr * 2),
                        )
                    painter.restore()

        # In move mode: show hex hover highlight
        if self.edit_mode == "move" and hover_hex is not None:
            corners = hex_corners(layout, hover_hex)
            polygon = QPolygonF([QPointF(x, y) for x, y in corners])
            painter.setBrush(QColor(255, 255, 255, 30))
            pen = QPen(QColor(255, 255, 255, 120), 2)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPolygon(polygon)

        # Erase mode: draw red overlay on erased pixels + brush cursor
        if self.edit_mode == "erase":
            # Red overlay showing erased brush strokes
            if self._erase_backup is not None:
                bg_layer_e = self.find_background_layer()
                if bg_layer_e and bg_layer_e.has_image():
                    current_img = bg_layer_e.get_qimage()
                    # Detect undo/redo: image object replaced → rebuild
                    if current_img is not self._erase_last_img:
                        self._erase_overlay = self._build_erase_overlay(
                            self._erase_backup, current_img,
                        )
                        self._erase_last_img = current_img
                    if self._erase_overlay is not None:
                        painter.save()
                        painter.setRenderHint(
                            QPainter.RenderHint.SmoothPixmapTransform,
                        )
                        painter.translate(
                            bg_layer_e.offset_x, bg_layer_e.offset_y,
                        )
                        painter.scale(bg_layer_e.scale, bg_layer_e.scale)
                        painter.drawImage(QPointF(0, 0), self._erase_overlay)
                        painter.restore()

            # Brush cursor circle (green when Shift/restore, red otherwise)
            r = self.erase_brush_size
            if self._shift_held_in_erase or self._restore_stroke_active:
                pen = QPen(QColor(80, 200, 80), 1.5)
            else:
                pen = QPen(QColor(255, 80, 80), 1.5)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.save()
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(self._last_erase_world_pos, r, r)
            painter.restore()

        # Selection overlay
        bg_layer = self.find_background_layer()
        if bg_layer and bg_layer.has_image() and self._has_selection():
            overlay = self._get_selection_overlay()
            if overlay and not overlay.isNull():
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.translate(bg_layer.offset_x, bg_layer.offset_y)
                painter.scale(bg_layer.scale, bg_layer.scale)
                painter.drawImage(QPointF(0, 0), overlay)
                painter.restore()

    # ------------------------------------------------------------------
    # Paint brush helper
    # ------------------------------------------------------------------

    def _paint_at(self, bg_layer: BackgroundImageLayer, world_pos: QPointF) -> None:
        """Paint a filled circle onto the layer's QImage at the given world position."""
        img_x, img_y = bg_layer.world_to_pixel(world_pos.x(), world_pos.y())
        img = bg_layer.get_qimage()
        if img is None:
            return

        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.paint_color)
        r = self.paint_brush_size
        p.drawEllipse(QPointF(img_x, img_y), r, r)
        p.end()

        bg_layer._pixmap = None  # invalidate render cache
        self._project.layer_stack.layers_changed.emit()

    # ------------------------------------------------------------------
    # Erase overlay
    # ------------------------------------------------------------------

    def _build_erase_overlay(self, backup: QImage, current: QImage) -> QImage | None:
        """Build red overlay showing only pixels erased by the user.

        Compares *backup* (snapshot at erase-mode entry) with *current* image.
        Red is painted only where backup had opaque content AND current is now
        fully transparent — i.e. pixels the user actually erased.
        """
        if backup is None or current is None:
            return None
        w, h = backup.width(), backup.height()
        if w != current.width() or h != current.height():
            return None

        if _HAS_NUMPY:
            backup_arr = _qimage_to_numpy(backup)
            current_arr = _qimage_to_numpy(current)
            erased_mask = (backup_arr[:, :, 3] > 0) & (current_arr[:, :, 3] == 0)
            if not erased_mask.any():
                return None
            overlay_arr = np.zeros((h, w, 4), dtype=np.uint8)
            # BGRA in memory: Red overlay = B=0, G=0, R=255, A=80
            overlay_arr[erased_mask] = [0, 0, 255, 80]
            return _numpy_to_qimage(overlay_arr)

        # Slow fallback without numpy
        overlay = QImage(w, h, QImage.Format.Format_ARGB32)
        overlay.fill(Qt.GlobalColor.transparent)
        red = QColor(255, 0, 0, 80).rgba()
        has_any = False
        for y in range(h):
            for x in range(w):
                ba = QColor(backup.pixel(x, y)).alpha()
                ca = QColor(current.pixel(x, y)).alpha()
                if ba > 0 and ca == 0:
                    overlay.setPixel(x, y, red)
                    has_any = True
        return overlay if has_any else None

    # ------------------------------------------------------------------
    # Erase helper
    # ------------------------------------------------------------------

    def _erase_at(self, bg_layer: BackgroundImageLayer, world_pos: QPointF) -> None:
        """Erase (set transparent) a circular region at world_pos.

        When Tile mode is active, the erase is applied to the layer's
        world-space erase mask instead of the raw image pixels — so
        erasing at world coord (x, y) affects THAT location on the map
        rather than the matching pixel on every tile instance.
        """
        # World-space erase path (tile mode).  Allocates the mask on
        # first use, then just carves a soft circle into it.  Radius
        # stays in world units because the mask uses 1 px = 1 world
        # unit.
        if bg_layer.tile_enabled:
            map_bounds = self._project.grid_config.get_map_pixel_bounds()
            bg_layer.ensure_world_erase_mask(map_bounds)
            bg_layer.erase_at_world(
                world_pos.x(), world_pos.y(),
                float(self.erase_brush_size),
                float(self.erase_hardness),
            )
            self._project.layer_stack.layers_changed.emit()
            return

        # Legacy image-pixel path (non-tile mode) — keeps erase glued
        # to the image, so dragging the image drags the erased hole.
        img = bg_layer.get_qimage()
        if img is None:
            return

        # Incremental patch path: carves the circle into _qimage,
        # _pixmap, AND _clipped_pixmap in-place.  No cache invalidation
        # → no full pixmap rebuild on the next paint (was 100–400 ms per
        # stamp for a large reference image).  `patch_erased_region_world`
        # also leaves _qimage_edit_version alone so the grid-clip cache
        # survives the whole stroke.
        bg_layer.patch_erased_region_world(
            world_pos.x(), world_pos.y(),
            float(self.erase_brush_size),
            float(self.erase_hardness),
        )

        # Red-circle overlay preview (the stroke-visualisation image
        # shown over the eraser cursor).  Kept exactly as before — it's
        # a separate small QImage, no perf concern.
        img_x, img_y = bg_layer.world_to_pixel(world_pos.x(), world_pos.y())
        r = self.erase_brush_size / bg_layer.scale if bg_layer.scale > 0 else self.erase_brush_size
        if self._erase_overlay is None:
            self._erase_overlay = QImage(
                img.width(), img.height(), QImage.Format.Format_ARGB32,
            )
            self._erase_overlay.fill(Qt.GlobalColor.transparent)
        p2 = QPainter(self._erase_overlay)
        p2.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p2.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p2.setPen(Qt.PenStyle.NoPen)
        p2.setBrush(QColor(255, 0, 0, 80))
        p2.drawEllipse(QPointF(img_x, img_y), r, r)
        p2.end()

        self._project.layer_stack.layers_changed.emit()

    def _restore_at(self, bg_layer: BackgroundImageLayer, world_pos: QPointF) -> None:
        """Restore backup pixels in a circular region at *world_pos*."""
        if self._erase_backup is None:
            return
        img = bg_layer.get_qimage()
        if img is None:
            return
        img_x, img_y = bg_layer.world_to_pixel(world_pos.x(), world_pos.y())
        r = self.erase_brush_size / bg_layer.scale if bg_layer.scale > 0 else self.erase_brush_size

        # Clip to a bounding rect around the brush
        ix, iy, ir = int(img_x), int(img_y), int(r + 1)
        x0 = max(0, ix - ir)
        y0 = max(0, iy - ir)
        x1 = min(img.width(), ix + ir + 1)
        y1 = min(img.height(), iy + ir + 1)
        if x0 >= x1 or y0 >= y1:
            return

        # Copy circular region from backup into current image
        src_rect = QRectF(x0, y0, x1 - x0, y1 - y0)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        # Clip to circle
        clip_path = QPainterPath()
        clip_path.addEllipse(QPointF(img_x, img_y), r, r)
        p.setClipPath(clip_path)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.drawImage(src_rect, self._erase_backup, src_rect)
        p.end()

        bg_layer._pixmap = None

        # Clear restored area from overlay
        if self._erase_overlay is not None:
            p2 = QPainter(self._erase_overlay)
            p2.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p2.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p2.setPen(Qt.PenStyle.NoPen)
            p2.setBrush(QColor(0, 0, 0, 0))
            p2.drawEllipse(QPointF(img_x, img_y), r, r)
            p2.end()

        self._project.layer_stack.layers_changed.emit()

    def restore_from_disk(self) -> bool:
        """Reload the original image from disk, discarding all edits."""
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.image_path:
            return False
        success = bg_layer.load_image(bg_layer.image_path)
        if success:
            # Reset erase state — new backup from restored image
            self._erase_backup = bg_layer.get_qimage().copy()
            self._erase_last_img = bg_layer.get_qimage()
            self._erase_overlay = None
            self._project.layer_stack.layers_changed.emit()
        return success

    # ------------------------------------------------------------------
    # Color select
    # ------------------------------------------------------------------

    def _do_color_select(self, world_pos: QPointF) -> None:
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return
        img_x, img_y = bg_layer.world_to_pixel(world_pos.x(), world_pos.y())
        img_x, img_y = int(img_x), int(img_y)  # numpy requires integer indices
        if not bg_layer.pixel_in_bounds(img_x, img_y):
            return
        img = bg_layer.get_qimage()

        if _HAS_NUMPY:
            self._selection_np = _build_selection_np(img, img_x, img_y)
            self._selection_qimg = None
        else:
            self._selection_qimg = _build_selection_slow(img, img_x, img_y)
            self._selection_np = None

        self._selection_overlay_dirty = True
        self._project.layer_stack.layers_changed.emit()

        if self._on_selection_changed:
            self._on_selection_changed()

    # ------------------------------------------------------------------
    # Selection operations
    # ------------------------------------------------------------------

    def _has_selection(self) -> bool:
        if _HAS_NUMPY:
            return self._selection_np is not None
        return self._selection_qimg is not None

    def _selection_count(self) -> int:
        if _HAS_NUMPY and self._selection_np is not None:
            return int(self._selection_np.sum())
        if self._selection_qimg is not None:
            return 1  # non-zero means selection exists
        return 0

    def invert_selection(self) -> None:
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return
        img = bg_layer.get_qimage()
        h, w = img.height(), img.width()

        if _HAS_NUMPY:
            if self._selection_np is None:
                # No selection → select all non-transparent
                arr = _qimage_to_numpy(img)
                self._selection_np = arr[:, :, 3] > 0
            else:
                arr = _qimage_to_numpy(img)
                non_transparent = arr[:, :, 3] > 0
                self._selection_np = (~self._selection_np) & non_transparent
        else:
            if self._selection_qimg is None:
                # No selection → select all non-transparent pixels
                self._selection_qimg = QImage(w, h, QImage.Format.Format_ARGB32)
                sel_color = QColor(0, 100, 255, 120).rgba()
                for y in range(h):
                    for x in range(w):
                        c = QColor(img.pixel(x, y))
                        if c.alpha() > 0:
                            self._selection_qimg.setPixel(x, y, sel_color)
                        else:
                            self._selection_qimg.setPixel(x, y, 0)
            else:
                new_sel = QImage(w, h, QImage.Format.Format_ARGB32)
                new_sel.fill(Qt.GlobalColor.transparent)
                sel_color = QColor(0, 100, 255, 120).rgba()
                for y in range(h):
                    for x in range(w):
                        was_selected = QColor(self._selection_qimg.pixel(x, y)).alpha() > 0
                        orig_alpha = QColor(img.pixel(x, y)).alpha() > 0
                        if orig_alpha and not was_selected:
                            new_sel.setPixel(x, y, sel_color)
                self._selection_qimg = new_sel

        self._selection_overlay_dirty = True
        self._project.layer_stack.layers_changed.emit()
        if self._on_selection_changed:
            self._on_selection_changed()

    def delete_selection(self) -> None:
        """Delete selected pixels (set to transparent). Creates an undo command."""
        if not self._has_selection():
            return
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return
        img = bg_layer.get_qimage()

        if _HAS_NUMPY and self._selection_np is not None:
            arr = _qimage_to_numpy(img)
            arr[self._selection_np, :] = 0  # set to fully transparent black
            new_img = _numpy_to_qimage(arr)
        else:
            new_img = img.convertToFormat(QImage.Format.Format_ARGB32).copy()
            h, w = new_img.height(), new_img.width()
            for y in range(h):
                for x in range(w):
                    if QColor(self._selection_qimg.pixel(x, y)).alpha() > 0:
                        new_img.setPixel(x, y, 0)

        cmd = EditImageCommand(bg_layer, new_img, "Delete Selection")
        self._command_stack.execute(cmd)
        self.clear_selection()
        self._project.layer_stack.layers_changed.emit()

    def clear_selection(self) -> None:
        self._selection_np = None
        self._selection_qimg = None
        self._selection_overlay_dirty = True
        self._project.layer_stack.layers_changed.emit()
        if self._on_selection_changed:
            self._on_selection_changed()

    # ------------------------------------------------------------------
    # Posterize
    # ------------------------------------------------------------------

    def apply_posterize(self, levels: int) -> None:
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return
        img = bg_layer.get_qimage()

        if _HAS_NUMPY:
            arr = _qimage_to_numpy(img)
            _apply_posterize_np(arr, levels)
            new_img = _numpy_to_qimage(arr)
        else:
            new_img = _apply_posterize_slow(img, levels)

        cmd = EditImageCommand(bg_layer, new_img, f"Posterize ({levels} levels)")
        self._command_stack.execute(cmd)
        # Clear selection since pixel colors changed
        self.clear_selection()
        self._project.layer_stack.layers_changed.emit()

    # ------------------------------------------------------------------
    # Outline
    # ------------------------------------------------------------------

    def apply_outline(self, width: int) -> None:
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return
        img = bg_layer.get_qimage()

        if _HAS_NUMPY:
            arr = _qimage_to_numpy(img)
            _apply_outline_np(arr, width)
            new_img = _numpy_to_qimage(arr)
        else:
            new_img = _apply_outline_slow(img, width)

        cmd = EditImageCommand(bg_layer, new_img, f"Add Outline ({width}px)")
        self._command_stack.execute(cmd)
        self._project.layer_stack.layers_changed.emit()

    # ------------------------------------------------------------------
    # Selection overlay cache
    # ------------------------------------------------------------------

    def _get_selection_overlay(self) -> QImage | None:
        """Return a QImage with the selection visualized as a blue overlay."""
        bg_layer = self.find_background_layer()
        if not bg_layer or not bg_layer.has_image():
            return None

        if not self._selection_overlay_dirty:
            return self._selection_qimg

        img = bg_layer.get_qimage()
        w, h = img.width(), img.height()
        sel_color = QColor(0, 100, 255, 120).rgba()

        if _HAS_NUMPY and self._selection_np is not None:
            overlay = QImage(w, h, QImage.Format.Format_ARGB32)
            overlay.fill(Qt.GlobalColor.transparent)
            # Build using numpy for speed
            # QImage Format_ARGB32 on little-endian = BGRA in memory
            # QColor(R=0, G=100, B=255, A=120) → BGRA = [255, 100, 0, 120]
            sel_arr = np.zeros((h, w, 4), dtype=np.uint8)
            sel_arr[self._selection_np] = [255, 100, 0, 120]  # BGRA: blue overlay
            img_tmp = QImage(sel_arr.data, w, h, w * 4, QImage.Format.Format_ARGB32)
            self._selection_qimg = img_tmp.copy()
        elif self._selection_qimg is None:
            return None

        self._selection_overlay_dirty = False
        return self._selection_qimg

    # ------------------------------------------------------------------
    # Edit mode
    # ------------------------------------------------------------------

    def set_edit_mode(self, mode: str) -> None:
        if mode not in ("move", "paint", "color_select", "erase"):
            return
        self.edit_mode = mode
        self._is_dragging = False
        # Cancel any in-progress erase / restore stroke
        self._erasing = False
        self._erase_command = None
        self._last_erase_pos = None
        self._erase_size_dragging = False
        self._restore_stroke_active = False
        self._restore_command = None
        self._last_restore_pos = None
        self._shift_held_in_erase = False

        if mode == "erase" and self._erase_backup is None:
            # Save backup on first entry (kept alive across mode switches)
            bg_layer = self.find_background_layer()
            if bg_layer and bg_layer.has_image():
                self._erase_backup = bg_layer.get_qimage().copy()
                self._erase_last_img = bg_layer.get_qimage()

    # ------------------------------------------------------------------
    # Image loading
    # ------------------------------------------------------------------

    def load_image(self, path: str) -> bool:
        """Load a background image into the active background layer."""
        bg_layer = self.find_background_layer()

        if bg_layer is None:
            bg_layer = BackgroundImageLayer("Background")
            active_idx = self._project.layer_stack.active_index
            insert_idx = active_idx + 1 if active_idx >= 0 else 0
            self._project.layer_stack.add_layer(bg_layer, insert_idx)

        if bg_layer.load_image(path):
            self.clear_selection()
            # Clear erase state for new image
            self._erase_backup = None
            self._erase_overlay = None
            self._erase_last_img = None
            self._project.layer_stack.layers_changed.emit()
            return True
        return False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def find_background_layer(self) -> BackgroundImageLayer | None:
        """Return the active layer if it's a BackgroundImageLayer, else first match."""
        active = self._project.layer_stack.active_layer
        if isinstance(active, BackgroundImageLayer):
            return active
        for layer in self._project.layer_stack:
            if isinstance(layer, BackgroundImageLayer):
                return layer
        return None

    # ------------------------------------------------------------------
    # Morph helpers
    # ------------------------------------------------------------------

    # Edge index convention (matches _morph_edge_midpoints order):
    #   0 = TOP    (between corners 0=TL and 1=TR)   — vertical drag
    #   1 = RIGHT  (between corners 1=TR and 2=BR)   — horizontal drag
    #   2 = BOTTOM (between corners 2=BR and 3=BL)   — vertical drag
    #   3 = LEFT   (between corners 3=BL and 0=TL)   — horizontal drag
    _MORPH_EDGE_PAIRS = ((0, 1), (1, 2), (2, 3), (3, 0))

    @staticmethod
    def _morph_edge_midpoints(
        corners: list[tuple[float, float]],
    ) -> list[tuple[float, float]]:
        pairs = BackgroundTool._MORPH_EDGE_PAIRS
        return [
            ((corners[a][0] + corners[b][0]) * 0.5,
             (corners[a][1] + corners[b][1]) * 0.5)
            for (a, b) in pairs
        ]

    def _hit_test_morph_corner(
        self, bg_layer: BackgroundImageLayer, world_pos: QPointF,
        tol: float = 10.0,
    ) -> int:
        """Return the index of the morph EDGE-midpoint handle within *tol*
        world units of *world_pos*, or -1 if none matches.  Kept for
        backwards compatibility; new code uses ``_hit_test_morph_handle``
        which also returns the CORNER handles.  Picks the closest edge
        handle if multiple are within the tolerance."""
        corners = bg_layer.get_morph_corners() or []
        if len(corners) != 4:
            return -1
        best_idx = -1
        best_d2 = tol * tol
        for i, (mx, my) in enumerate(self._morph_edge_midpoints(corners)):
            dx = world_pos.x() - mx
            dy = world_pos.y() - my
            d2 = dx * dx + dy * dy
            if d2 <= best_d2:
                best_d2 = d2
                best_idx = i
        return best_idx

    def _hit_test_morph_handle(
        self, bg_layer: BackgroundImageLayer, world_pos: QPointF,
        tol: float = 10.0,
    ) -> tuple[str, int]:
        """Return ``(kind, index)`` for the closest morph handle within
        *tol* world units of *world_pos*.  CORNER handles are preferred
        over EDGE handles when their hit circles overlap, because corner
        handles are drawn ON TOP of edges in the overlay.
        Returns ``("", -1)`` when no handle is in range.
        """
        corners = bg_layer.get_morph_corners() or []
        if len(corners) != 4:
            return "", -1
        tol2 = tol * tol
        # Corners first (on-top in the overlay).
        best_corner = -1
        best_corner_d2 = tol2
        for i, (cx, cy) in enumerate(corners):
            dx = world_pos.x() - cx
            dy = world_pos.y() - cy
            d2 = dx * dx + dy * dy
            if d2 <= best_corner_d2:
                best_corner_d2 = d2
                best_corner = i
        if best_corner >= 0:
            return "corner", best_corner
        # Then edges.
        best_edge = -1
        best_edge_d2 = tol2
        for i, (mx, my) in enumerate(self._morph_edge_midpoints(corners)):
            dx = world_pos.x() - mx
            dy = world_pos.y() - my
            d2 = dx * dx + dy * dy
            if d2 <= best_edge_d2:
                best_edge_d2 = d2
                best_edge = i
        if best_edge >= 0:
            return "edge", best_edge
        return "", -1

    def _require_numpy_dialog(self, parent: QWidget | None = None) -> None:
        """Show a dialog if numpy is not installed."""
        QMessageBox.warning(
            parent,
            "numpy required",
            "This operation requires numpy.\n\nInstall it with:\n  pip install numpy",
        )
