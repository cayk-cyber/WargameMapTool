"""Draw tool - channel-mask based freeform painting on a draw layer."""

from __future__ import annotations

import math
import random as _random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QPainterPath,
    QPen, QPolygonF,
)

from app.hex.hex_math import Hex, hex_corners, hex_to_pixel

try:
    import numpy as np
    _HAS_NP = True
except ImportError:
    _HAS_NP = False

from app.commands.command_stack import CommandStack
from app.commands.draw_commands import DrawAddChannelCommand, DrawMaskCommand
from app.layers.draw_layer import DrawLayer
from app.models.draw_object import DrawChannel
from app.models.project import Project
from app.tools.base_tool import Tool

# Brush stamp spacing as a fraction of brush size.
# 0.1 = stamps every 10% of brush radius → smooth accumulation, no visible gaps.
_SPACING_FRACTION = 0.1
_MIN_SPACING = 1.0  # world-px

# Minimum screen-pixel drag distance before Shift+drag activates flow-adjust.
# Below this threshold a Shift+click draws a straight line instead.
_SHIFT_DRAG_THRESHOLD = 4.0  # screen-px

# Mid-stroke Bend arc sampling — the arc is turned into stamps along
# its length so the real brush blend/flow apply pixel-by-pixel like a
# freehand stroke.
_BEND_ARC_SAMPLES = 24

# World-pixel dead-zone before the along-baseline apex shift kicks in.
# Keeps pure vertical drags from picking up tiny horizontal jitter.
_BEND_ALONG_SHIFT_DEADZONE = 25.0
# Upper clamp for the along-baseline apex shift as a fraction of the
# baseline length.  Keeps the arc bow-shaped at extreme drags.
_BEND_ALONG_SHIFT_MAX_FRAC = 0.40


def _compute_bend_arc_points_qp(
    anchor,  # QPointF
    endpoint,  # QPointF
    cursor,  # QPointF
    samples: int = _BEND_ARC_SAMPLES,
) -> list:
    """Return a list of QPointF samples along a quadratic Bezier arc
    from ``anchor`` to ``endpoint``.

    The apex has two degrees of freedom:
      * perpendicular to the baseline (Y drag → bend depth)
      * along the baseline (X drag → shifts the apex toward anchor or
        endpoint, making the arc asymmetric so one side tightens and
        the other opens)
    A dead-zone on the along-baseline axis guards pure vertical drags
    from picking up tiny horizontal jitter.  The shift is clamped to
    ±``_BEND_ALONG_SHIFT_MAX_FRAC`` × baseline length so the arc stays
    bow-shaped.  Degenerate anchor==endpoint returns [anchor, endpoint].
    """
    from PySide6.QtCore import QPointF as _QP
    ax, ay = anchor.x(), anchor.y()
    ex, ey = endpoint.x(), endpoint.y()
    cx, cy = cursor.x(), cursor.y()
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
    # Dead-zone: tiny horizontal drags do nothing.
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
    qx = 2.0 * apex_x - mx
    qy = 2.0 * apex_y - my
    out = []
    for i in range(samples + 1):
        t = i / samples
        omt = 1.0 - t
        bx = omt * omt * ax + 2.0 * omt * t * qx + t * t * ex
        by = omt * omt * ay + 2.0 * omt * t * qy + t * t * ey
        out.append(_QP(bx, by))
    return out


class DrawTool(Tool):
    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack

        # Active channel ID (shared across all draw layers; reset if not found)
        self.active_channel_id: str | None = None

        # Mode: "draw", "fill", or "erase"
        self.mode: str = "draw"
        self._pre_erase_mode: str = "draw"

        # Fill mode: expand the filled region outward by this many pixels so it
        # overlaps the painted walls and leaves no gap at the boundary.
        self.fill_expand_px: int = 2

        # Brush settings
        self.brush_id: str = "round_hard"
        self.brush_size: float = 20.0
        self.hardness: float = 1.0
        # Separate hardness used ONLY by the erase mode so the standalone
        # Eraser group can expose its own control without changing the
        # draw-brush hardness the user set in the Brush group.
        self.erase_hardness: float = 1.0

        # Random brush size
        self.random_brush_size: bool = False
        self.random_brush_min: float = 1.0
        self.random_brush_max: float = 50.0

        # Random rotation: when True, every STAMP along a stroke is
        # rotated by a fresh random angle in [0, 360).  Natural look for
        # scratch / grunge brushes so successive dabs don't line up
        # identically.  Independent of random_brush_size.
        self.random_brush_rotation: bool = False
        # Manual brush rotation — fixed angle (degrees) applied to EVERY
        # stamp when ``random_brush_rotation`` is OFF.  Set by Alt + LMB
        # drag (horizontal).  Ignored when random rotation is on, since
        # random already overrides the orientation.
        self.brush_rotation: float = 0.0

        # Random brush SHAPE: every new stroke generates a fresh irregular
        # blob-shaped stamp (procedural organic silhouette) and uses it for
        # all stamps in that stroke.  Great for vegetation like trees or
        # shrubs where every blob should look a bit different.
        # Independent of ``random_brush_size`` — both can be combined.
        # ``_organic_seed`` is refreshed at every stroke-start and keyed
        # into brush_cache.get_organic_blob so the stamp stays stable
        # throughout a single stroke but varies between strokes.
        self.random_brush_shape: bool = False
        # Number of harmonics in the organic radial-noise function:
        # 2 → nearly circular with gentle bulges, 25 → very jagged / spiky.
        # Default 5 → a few distinct lobes, tree-crown look.
        self.random_brush_shape_points: int = 5
        # Morph the base shape from circle (0.0) to axis-aligned square (1.0)
        # before the radial noise is applied.
        self.random_brush_shape_squareness: float = 0.0
        # Per-stroke aspect-ratio randomness.  0.0 keeps the base shape
        # 1:1; 1.0 draws a log-uniform ratio in [1/2 .. 2] per stroke
        # (so up to 2:1 in either orientation).  When >0 the stretched
        # shape is also rotated by a random (seed-driven) angle.
        self.random_brush_shape_aspect: float = 0.0
        # Depth of the radial-noise lobes: 0 = perfect base shape,
        # ~0.8 = deep concave valleys and tall bulges.  0.35 = original.
        self.random_brush_shape_depth: float = 0.35
        # Erode: 0 = pristine blob; higher values punch irregular holes
        # out of the alpha mask, stronger near the silhouette boundary
        # but with some holes inside too.  Seeded from _organic_seed so
        # the pattern is stable within one stroke but changes with each
        # new stroke.
        self.random_brush_shape_erode: float = 0.0
        self._organic_seed: int = 0
        # Pre-rolled random samples for random_brush_size / random_brush_shape
        # so the hover preview and the actual stamp share the same geometry.
        # None = sample on next ensure, consumed by mouse_press_start_stroke.
        self._pending_random_brush_size: float | None = None
        self._pending_random_shape_seed: int | None = None
        # Pre-rolled rotation angle (degrees) for Random Rotation mode so
        # the hover preview and the first stamp of the NEXT stroke share
        # the same orientation.  Subsequent stamps along the stroke still
        # get fresh random angles.  Consumed by _paint_stamps_along_path.
        self._pending_random_rotation: float | None = None

        # Flow: how much alpha is added to the mask per stamp.
        # 0.01 = very soft/slow build-up, 1.0 = immediate full opacity.
        self.flow: float = 1.0

        # Drawing state
        self._is_drawing: bool = False
        self._last_paint_world: QPointF | None = None
        self._mask_snapshot: object = None  # QImage snapshot before current stroke
        self._last_mouse_world: QPointF | None = None
        # Mid-stroke Shift: when the user presses Shift while a freehand
        # paint stroke is already in progress, stamping pauses and the
        # overlay shows a preview straight-line from this anchor to the
        # cursor.  Releasing Shift commits brush stamps interpolated
        # along that straight line, and the stroke continues freehand.
        self._mid_stroke_shift_anchor: QPointF | None = None
        # Mid-stroke Bend endpoint: snapshotted when the user presses B
        # while the Shift preview is active.  While set, the cursor
        # controls the apex of a quadratic-Bezier arc between
        # ``_mid_stroke_shift_anchor`` and this endpoint instead of the
        # live straight-line preview.  Released by stamping stamps
        # along the arc and moving the Shift anchor to the arc end.
        self._mid_stroke_bend_endpoint: QPointF | None = None

        # Drag-to-adjust state (Ctrl/Alt/Shift + left drag)
        # "size" | "hardness" | "flow" | None
        self._drag_param: str | None = None
        self._drag_start_y: float = 0.0
        self._drag_start_x: float = 0.0
        self._drag_start_value: float = 0.0
        # Alt + LMB drag has TWO axes:
        #   * vertical (Y)   → hardness   (classic behaviour)
        #   * horizontal (X) → rotation   (new)
        # A short dead-zone picks the dominant axis on the first motion;
        # once locked the other axis is ignored for the rest of the drag
        # so the user gets predictable single-parameter control.
        self._drag_alt_axis: str | None = None
        self._drag_start_value_rotation: float = 0.0
        # Callback invoked when brush params change via drag.
        # Set by the tool options panel to keep sliders in sync.
        self._params_changed_cb = None
        # Callback invoked when mode changes via E key.
        self._mode_changed_cb = None

        # Shift+click straight-line state (Photoshop-style).
        # _last_stroke_end: world position of the last painted point.
        # _shift_was_drag: True once Shift+drag exceeded the threshold.
        # _shift_held: mirrors whether Shift is currently held (for overlay).
        self._last_stroke_end: QPointF | None = None
        self._shift_was_drag: bool = False
        self._shift_held: bool = False

        # Cached layout for map bounds (updated from paint_overlay)
        self._layout = None

        # Last known viewport rect (updated from paint_overlay).
        # Passed to build_full_cache() so it can limit the cache to the
        # visible area, avoiding the 100M-pixel cap that causes blur.
        self._last_viewport_rect: QRectF | None = None
        # Main-canvas zoom captured in paint_overlay().  Passed to
        # build_full_cache() so the managed pixmap is sized for the
        # MAIN canvas — NOT contaminated by Minimap / Tool-Preview
        # paints which also call layer.paint() at their own tiny zoom
        # and would otherwise write _last_paint_zoom to a 40× too-small
        # value, producing a blurry 31×24 managed_pm.
        self._last_main_zoom: tuple[float, float] = (1.0, 1.0)

        # Set to False by the options panel when Texture mode is active but no
        # texture has been selected yet. Prevents painting without content.
        self._can_paint: bool = True

        # ---- Scatter mode state --------------------------------------
        # Scatter lets the user define a region (freehand lasso OR hex
        # selection) and place MANY brush stamps in one undoable batch,
        # instead of clicking each stamp by hand.  Per-stamp
        # randomisation re-samples ``random_brush_size`` and
        # ``random_brush_shape`` (seed) for every stamp so a group looks
        # organically varied without extra sliders.
        self.scatter_region_mode: str = "lasso"   # "lasso" | "hex" | "path"
        self.scatter_count_mode: str = "count"    # "count" | "density"
        self.scatter_count: int = 50              # absolute stamp count
        self.scatter_density: float = 1.0         # stamps per 1000 world²
        self.scatter_regularity: float = 0.0      # 0..1: 0=fully random
        # 0..1 radial density gradient: 0 = uniform (no effect),
        # 1 = stamps concentrate at centroid, acceptance probability
        # drops linearly to 0 at the region's bounding-box boundary.
        self.scatter_distribution: float = 0.0
        # Path region: freehand line drawn by the user; stamps are placed
        # along the centreline with optional perpendicular jitter.
        self.scatter_path_width: float = 10.0      # perpendicular jitter
        self.scatter_path_smoothness: float = 0.5  # 0..1 DP epsilon mult
        self.scatter_path_density: float = 5.0     # stamps per 100 wu length
        # Along-centreline jitter: fraction of the per-slice length by
        # which each stamp is offset forward/backward along the path.
        # 0 = exact arc-length sample points, 1 = stamps can shift up to
        # half a slice in either direction (± slice/2) — effectively
        # covers the full slice width.  Independent of Width.
        self.scatter_path_along_jitter: float = 0.0
        self._scatter_path_raw: list[QPointF] = []
        self._scatter_path_qpath: QPainterPath | None = None
        # Lasso in-progress: points accumulated while LMB is held.
        self._lasso_points: list[QPointF] = []
        self._lasso_path: QPainterPath | None = None  # closed after release
        # Hex selection set (world coord-independent) for "hex" sub-mode.
        self._scatter_hexes: set = set()
        # Preview stamp positions (world coords) — populated after region
        # change / slider change, drawn as dots in paint_overlay.
        self._scatter_preview: list[QPointF] = []
        # Callback to notify the Options panel that the stage changed
        # (region set / cleared) so it can show/hide the Apply button.
        self._scatter_changed_cb = None
        # Callback to notify a host (MainWindow) that the region state
        # changed — fires with True while the user is defining / has
        # defined any lasso or hex selection, False once fully cleared.
        # Used to show a floating red "Abort" bar over the canvas.
        self._scatter_region_changed_cb = None

    def reset_to_defaults(self) -> None:
        """Reset all user-facing settings to constructor defaults."""
        self.active_channel_id = None
        self.mode = "draw"
        self.fill_expand_px = 2
        self.brush_id = "round_hard"
        self.brush_size = 20.0
        self.hardness = 1.0
        self.random_brush_size = False
        self.random_brush_min = 1.0
        self.random_brush_max = 50.0
        self.random_brush_shape = False
        self.random_brush_shape_points = 5
        self.random_brush_shape_squareness = 0.0
        self.random_brush_shape_aspect = 0.0
        self.random_brush_shape_depth = 0.35
        self.random_brush_shape_erode = 0.0
        self._organic_seed = 0
        self._pending_random_brush_size = None
        self._pending_random_shape_seed = None
        self._pending_random_rotation = None
        self.flow = 1.0
        self._is_drawing = False
        self._last_paint_world = None
        self._mask_snapshot = None
        self._last_mouse_world = None
        self._last_stroke_end = None
        self._shift_was_drag = False
        self._shift_held = False
        self._mid_stroke_shift_anchor = None
        self._mid_stroke_bend_endpoint = None
        self.scatter_region_mode = "lasso"
        self.scatter_count_mode = "count"
        self.scatter_count = 50
        self.scatter_density = 1.0
        self.scatter_regularity = 0.0
        self.scatter_distribution = 0.0
        self.scatter_path_width = 10.0
        self.scatter_path_smoothness = 0.5
        self.scatter_path_density = 5.0
        self.scatter_path_along_jitter = 0.0
        self._scatter_path_raw = []
        self._scatter_path_qpath = None
        self._lasso_points = []
        self._lasso_path = None
        self._scatter_hexes = set()
        self._scatter_preview = []

    @property
    def name(self) -> str:
        return "Draw"

    @property
    def cursor(self) -> Qt.CursorShape:
        return Qt.CursorShape.CrossCursor

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _get_active_layer(self) -> DrawLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, DrawLayer):
            return layer
        return None

    def _get_active_channel(self, layer: DrawLayer) -> DrawChannel | None:
        """Return the currently active channel, or None if not found."""
        if self.active_channel_id:
            ch = layer.find_channel(self.active_channel_id)
            if ch is not None:
                return ch
        if layer.channels:
            self.active_channel_id = layer.channels[0].id
            return layer.channels[0]
        return None

    def _get_or_create_active_channel(self, layer: DrawLayer) -> DrawChannel:
        """Return the active channel, auto-creating a default one if needed."""
        ch = self._get_active_channel(layer)
        if ch is not None:
            return ch
        # No channels yet — create a default one without a command (silent init)
        new_ch = DrawChannel(name="Channel 1", color="#000000")
        layer.add_channel(new_ch)
        self.active_channel_id = new_ch.id
        return new_ch

    def _get_map_bounds(self) -> QRectF:
        """Return world-space bounding rect of the full hex map."""
        return self._project.grid_config.get_map_pixel_bounds()

    def _paint_stamp(self, channel: DrawChannel, wx: float, wy: float) -> QRectF:
        """Paint one brush stamp at world position (wx, wy).

        Returns the world-space bounding rect of the stamp drawn.
        """
        return self._paint_stamps_along_path(
            channel, QPointF(wx, wy), QPointF(wx, wy), 1
        )

    def _paint_stamps_along_path(
        self,
        channel: DrawChannel,
        from_pos: QPointF,
        to_pos: QPointF,
        num_stamps: int,
    ) -> QRectF:
        """Paint num_stamps evenly spaced stamps from from_pos to to_pos.

        All stamps are drawn within a single QPainter session for efficiency.

        Draw mode: SourceOver + flow opacity → accumulating brush.
        Erase mode: DestinationOut + flow opacity → accumulating eraser.

        Returns the world-space bounding rect of all stamps drawn, or an empty
        QRectF if nothing was painted.  Used by mouse_move() to trigger an
        incremental composite update rather than a full rebuild.
        """
        from app.io.brush_cache import (
            get_brush_stamp,
            get_organic_blob,
            get_stamp_draw_size,
        )

        if channel.mask is None:
            return QRectF()

        size_px = max(1, round(self.brush_size * channel._mask_world_scale))
        # Hardness source: draw mode uses the main brush slider; erase
        # mode uses its own dedicated slider in the Eraser group so the
        # two settings don't bleed into each other.
        stamp_hardness = (
            self.erase_hardness if self.mode == "erase" else self.hardness
        )
        # Erase mode: always use the plain round hard-edged brush.  Organic
        # shapes are a draw-mode per-channel setting, and in Erase they'd
        # produce an irregular footprint that doesn't match the circular
        # cursor the user sees.  Draw AND Scatter honour the organic flag
        # — Scatter re-rolls ``_organic_seed`` per stamp in scatter_commit
        # so a committed batch shows organic variation.
        use_organic = (self.mode != "erase" and self.random_brush_shape)
        if use_organic:
            # Procedural irregular blob — one fixed shape per stroke (seed
            # is set in mouse_press_start_stroke).  Size == brush_size,
            # no built-in fringe.
            stamp = get_organic_blob(
                size_px, self._organic_seed, stamp_hardness,
                points=int(self.random_brush_shape_points),
                squareness=float(self.random_brush_shape_squareness),
                aspect=float(self.random_brush_shape_aspect),
                depth=float(self.random_brush_shape_depth),
                erode=float(self.random_brush_shape_erode),
            )
            draw_size_override = float(self.brush_size)
        else:
            stamp = get_brush_stamp(self.brush_id, size_px, stamp_hardness)
            draw_size_override = None
        if stamp is None:
            return QRectF()

        if draw_size_override is not None:
            draw_size = draw_size_override
        else:
            draw_size = get_stamp_draw_size(self.brush_id, self.brush_size)
        draw_px = draw_size * channel._mask_world_scale
        # get_organic_blob returns an image padded for the Gaussian falloff
        # (image.width() > size_px at low hardness).  Scale the draw-rect by
        # the same ratio so the padded falloff is drawn OUTSIDE the nominal
        # brush footprint; otherwise the fringe gets squished and the padded
        # square edge becomes visible again.
        img_w = stamp.width()
        if img_w > size_px:
            scale_factor = img_w / float(size_px)
            draw_px = draw_px * scale_factor
            draw_size = draw_size * scale_factor
        half = draw_px / 2.0
        off_x, off_y = channel._mask_world_offset
        mscale = channel._mask_world_scale

        fx, fy = from_pos.x(), from_pos.y()
        tx, ty = to_pos.x(), to_pos.y()

        # World-space bounding rect covering all stamp positions.
        half_world = draw_size / 2.0
        dirty_rect = QRectF(
            min(fx, tx) - half_world,
            min(fy, ty) - half_world,
            abs(tx - fx) + draw_size,
            abs(ty - fy) + draw_size,
        )

        # Paint directly into the TiledMask — this only touches tiles that
        # the brush stamps actually overlap, so a single dot on a 10000×10000
        # map allocates one 256×256 tile instead of a 400 MB buffer.
        hard_brush = self.hardness >= 1.0
        comp_mode = (
            QPainter.CompositionMode.CompositionMode_DestinationOut
            if self.mode == "erase"
            else QPainter.CompositionMode.CompositionMode_SourceOver
        )

        # Compute stamp rects in mask-pixel space.  Both POSITION and
        # SIZE must be integer-aligned 1:1 with the stamp QImage so
        # Qt's drawImage takes the plain blit fast-path and uses NO
        # sub-pixel interpolation on the per-tile painter — otherwise
        # SmoothPixmapTransform routes the op through a group buffer
        # whose clip geometry differs per tile, producing the visible
        # TILE_SIZE-aligned seam at the brush edges (even at hardness
        # < 1, the soft falloff gradient is in the stamp alpha and
        # needs the same seam-free blit).
        sw_px = stamp.width()
        sh_px = stamp.height()
        stamp_rects: list[QRectF] = []
        half_sw = sw_px * 0.5
        half_sh = sh_px * 0.5
        for i in range(1, num_stamps + 1):
            t = i / num_stamps
            wx = fx + t * (tx - fx)
            wy = fy + t * (ty - fy)
            mx = (wx - off_x) * mscale
            my = (wy - off_y) * mscale
            ix = int(round(mx - half_sw))
            iy = int(round(my - half_sh))
            stamp_rects.append(QRectF(ix, iy, sw_px, sh_px))

        if not stamp_rects:
            return dirty_rect

        union_mx0 = min(r.x() for r in stamp_rects)
        union_my0 = min(r.y() for r in stamp_rects)
        union_mx1 = max(r.x() + r.width() for r in stamp_rects)
        union_my1 = max(r.y() + r.height() for r in stamp_rects)
        union_mask_rect = QRectF(
            union_mx0, union_my0,
            union_mx1 - union_mx0, union_my1 - union_my0,
        )

        # --- Flow-bake: pre-dim the stamp alpha by `flow` ONCE, then
        # blit with opacity=1.0.  Reason: TiledMask.paint opens a
        # separate QPainter per tile.  When opacity != 1 is applied on
        # a per-tile painter AND the source brush image is drawn with
        # SmoothPixmapTransform (soft brush), Qt's raster engine routes
        # the drawImage through an intermediate group buffer whose clip
        # geometry differs per tile.  The group's edge sampling at the
        # tile boundary ends up producing slightly different alpha on
        # each side, which accumulates over many low-flow passes into
        # the visible TILE_SIZE-aligned seam the user reported.  Baking
        # flow into the stamp means every tile painter now sees opacity
        # == 1.0, Qt takes the no-group fast path, and the two sides of
        # the tile boundary get mathematically identical pixel values.
        bake_flow = (
            self.mode == "draw" and 0.0 < self.flow < 1.0
            and stamp is not None
        )
        stamp_to_blit = stamp
        blit_opacity = float(self.flow)
        if bake_flow:
            try:
                import numpy as _np
                src = stamp
                if src.format() != QImage.Format.Format_ARGB32_Premultiplied:
                    src = src.convertToFormat(
                        QImage.Format.Format_ARGB32_Premultiplied,
                    )
                sw, sh = src.width(), src.height()
                bpl = src.bytesPerLine()
                ptr = src.constBits()
                raw = _np.frombuffer(
                    ptr, dtype=_np.uint8, count=bpl * sh,
                ).reshape((sh, bpl))
                rgba = raw[:, : sw * 4].reshape((sh, sw, 4)).copy()
                flow_f = float(self.flow)
                # Premultiplied format: scaling the premultiplied RGB
                # along with the alpha keeps the colour consistent.
                rgba[:, :, 0] = (rgba[:, :, 0].astype(_np.float32)
                                  * flow_f).clip(0, 255).astype(_np.uint8)
                rgba[:, :, 1] = (rgba[:, :, 1].astype(_np.float32)
                                  * flow_f).clip(0, 255).astype(_np.uint8)
                rgba[:, :, 2] = (rgba[:, :, 2].astype(_np.float32)
                                  * flow_f).clip(0, 255).astype(_np.uint8)
                rgba[:, :, 3] = (rgba[:, :, 3].astype(_np.float32)
                                  * flow_f).clip(0, 255).astype(_np.uint8)
                baked = QImage(
                    rgba.tobytes(), sw, sh, sw * 4,
                    QImage.Format.Format_ARGB32_Premultiplied,
                ).copy()
                stamp_to_blit = baked
                blit_opacity = 1.0
            except Exception:
                # Numpy missing or any failure → fall back to painter
                # opacity, accepting the seam risk.
                stamp_to_blit = stamp
                blit_opacity = float(self.flow)

        # Per-stamp rotation:
        #   * Random Rotation ON  → fresh random angle per stamp
        #   * Random Rotation OFF → fixed ``brush_rotation`` angle (0 = no rotation)
        # Erase mode ignores both so the eraser footprint always matches
        # the circular cursor.
        if self.mode == "erase":
            stamp_angles = None
        elif bool(self.random_brush_rotation):
            # Pre-roll angles so the per-tile painter sees a stable list
            # regardless of iteration order.  The FIRST stamp of a new
            # stroke consumes the pending rotation (pre-rolled by the
            # hover preview) so the committed stamp matches what the
            # cursor showed; the rest get fresh random angles.
            if self._pending_random_rotation is not None and stamp_rects:
                first_ang = self._consume_pending_random_rotation()
                stamp_angles = [first_ang] + [
                    _random.uniform(0.0, 360.0)
                    for _ in range(len(stamp_rects) - 1)
                ]
            else:
                stamp_angles = [
                    _random.uniform(0.0, 360.0) for _ in stamp_rects
                ]
        elif float(self.brush_rotation) != 0.0:
            ang = float(self.brush_rotation) % 360.0
            stamp_angles = [ang for _ in stamp_rects]
        else:
            stamp_angles = None

        def _paint_all(p: QPainter) -> None:
            if stamp_angles is None:
                for r in stamp_rects:
                    p.drawImage(r, stamp_to_blit)
                return
            # Rotated path: save/translate/rotate per stamp.  Rotation
            # is around the stamp CENTRE so the position on the canvas
            # stays the same, only the orientation varies.
            for r, ang in zip(stamp_rects, stamp_angles):
                cx = r.x() + r.width() * 0.5
                cy = r.y() + r.height() * 0.5
                p.save()
                p.translate(cx, cy)
                p.rotate(ang)
                p.translate(-cx, -cy)
                p.drawImage(r, stamp_to_blit)
                p.restore()

        # Integer-aligned rects + 1:1 size match + flow baked into the
        # stamp alpha → each per-tile painter evaluates SourceOver on
        # IDENTICAL inputs on both sides of every tile boundary.  No
        # SmoothPixmapTransform needed (would re-introduce the group
        # buffer seam).
        channel.mask.paint(
            _paint_all,
            dirty_mask_rect=union_mask_rect,
            composition_mode=comp_mode,
            opacity=blit_opacity,
            smooth=False,
        )
        return dirty_rect

    def _draw_shift_line(self, world_pos: QPointF) -> None:
        """Draw a straight brushed line from _last_stroke_end to world_pos."""
        if self._last_stroke_end is None:
            return
        layer = self._get_active_layer()
        if layer is None:
            return
        channel = self._get_active_channel(layer)
        if channel is None:
            return
        if self.mode == "draw" and not self._can_paint:
            return

        start = self._last_stroke_end
        end = world_pos
        dist = math.hypot(end.x() - start.x(), end.y() - start.y())
        if dist < 0.5:
            return

        channel.ensure_mask(self._get_map_bounds())
        snapshot = channel.get_mask_snapshot()

        min_dist = max(_MIN_SPACING, self.brush_size * _SPACING_FRACTION)
        num_stamps = max(1, int(dist / min_dist))
        self._paint_stamps_along_path(channel, start, end, num_stamps)
        layer.mark_channel_dirty(channel.id)

        after = channel.get_mask_snapshot()
        cmd = DrawMaskCommand(layer, channel.id, snapshot, after)
        self._command_stack.execute(cmd)
        layer.build_full_cache(self._last_viewport_rect, main_zoom=self._last_main_zoom)

        self._last_stroke_end = end

    def _flood_fill_at(self, channel, world_x: float, world_y: float) -> bool:
        """Flood-fill the channel mask from a world position.

        Uses a scanline BFS so large fills finish without excessive recursion.
        Returns True if any pixels were changed.
        """
        if not _HAS_NP:
            return False

        mask = channel.mask_image
        if mask is None:
            return False

        w, h = mask.width(), mask.height()
        off_x, off_y = channel._mask_world_offset
        mscale = channel._mask_world_scale
        px = int((world_x - off_x) * mscale)
        py = int((world_y - off_y) * mscale)

        if not (0 <= px < w and 0 <= py < h):
            return False

        # Read mask as writable numpy array (ARGB32_Premultiplied = BGRA bytes)
        bpl = mask.bytesPerLine()
        arr = np.frombuffer(mask.constBits(), dtype=np.uint8, count=h * bpl)
        arr = arr.reshape(h, bpl)[:, : w * 4].reshape(h, w, 4).copy()
        alpha = arr[:, :, 3]

        # Pixels with alpha > WALL_THRESHOLD are "painted" and act as walls.
        # At 100 % hardness every painted pixel is fully opaque (alpha = 255),
        # so threshold = 0 works; we use 16 to tolerate 1-px AA edges.
        WALL = 16

        if alpha[py, px] > WALL:
            return False  # Clicked on existing paint — nothing to fill

        # Scanline BFS: each stack entry is a single (row, col) seed.
        # For each seed we scan the whole run left/right, mark it filled,
        # then push one seed per unfilled run above/below.
        filled = np.zeros((h, w), dtype=np.bool_)
        stack = [(py, px)]
        while stack:
            cy, cx = stack.pop()
            if filled[cy, cx] or alpha[cy, cx] > WALL:
                continue
            # Extend left
            x1 = cx
            while x1 > 0 and not filled[cy, x1 - 1] and alpha[cy, x1 - 1] <= WALL:
                x1 -= 1
            # Extend right
            x2 = cx
            while x2 < w - 1 and not filled[cy, x2 + 1] and alpha[cy, x2 + 1] <= WALL:
                x2 += 1
            # Mark entire scanline
            filled[cy, x1 : x2 + 1] = True
            # Seed neighbours above and below (one seed per contiguous empty run)
            for row in (cy - 1, cy + 1):
                if not (0 <= row < h):
                    continue
                nx = x1
                while nx <= x2:
                    if not filled[row, nx] and alpha[row, nx] <= WALL:
                        stack.append((row, nx))
                        # Skip to end of this run so we don't push duplicates
                        while nx <= x2 and not filled[row, nx] and alpha[row, nx] <= WALL:
                            nx += 1
                    else:
                        nx += 1

        if not filled.any():
            return False

        # Expand the filled region outward so it overlaps the painted wall
        # pixels and leaves no hairline gap at the boundary.
        if self.fill_expand_px > 0:
            for _ in range(self.fill_expand_px):
                prev = filled.copy()
                filled[1:, :]  |= prev[:-1, :]
                filled[:-1, :] |= prev[1:, :]
                filled[:, 1:]  |= prev[:, :-1]
                filled[:, :-1] |= prev[:, 1:]

        # ARGB32_Premultiplied: bytes are [B, G, R, A] = [255, 255, 255, 255] for white
        arr[filled] = [255, 255, 255, 255]
        channel.mask_image = QImage(
            arr.data, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied
        ).copy()
        return True

    # -------------------------------------------------------------------------
    # Scatter mode
    # -------------------------------------------------------------------------
    #
    # Scatter mode lets the user define a REGION (freehand lasso OR hex
    # selection) and place MANY brush stamps at once in a single undoable
    # batch — perfect for seeding a forest, scattering debris, etc.
    #
    # Interaction:
    #   Lasso sub-mode:
    #     LMB press → start lasso polygon
    #     LMB drag  → append points
    #     LMB release → close polygon, compute preview stamp positions
    #     RMB      → cancel (clear region)
    #   Hex-Select sub-mode:
    #     LMB on hex → add hex to selection (drag OK)
    #     RMB on hex → remove from selection
    #   Enter / Apply button → commit (batch-paint all stamps, one undo)
    #   Esc                   → discard region + preview
    #
    # Stamp count is driven by ``scatter_count`` (absolute N) or
    # ``scatter_density`` (stamps per 1000 world²), toggled by
    # ``scatter_count_mode``.  ``scatter_regularity`` ∈ [0, 1] controls
    # minimum inter-stamp distance via rejection sampling: 0 = fully
    # random (any overlap OK), 1 = Poisson-disk-like spacing (= sqrt of
    # area/N).  Stamps are allowed to overflow the region boundary at
    # their silhouette — only the STAMP POSITION needs to sit inside.
    # -------------------------------------------------------------------------

    def scatter_has_region(self) -> bool:
        """True iff any lasso / hex-selection / path / preview data is
        currently set — used by MainWindow to toggle the floating Abort bar."""
        return bool(
            self._lasso_points
            or self._lasso_path is not None
            or self._scatter_hexes
            or self._scatter_path_raw
            or self._scatter_path_qpath is not None
            or self._scatter_preview
        )

    def _scatter_notify_changed(self) -> None:
        if self._scatter_changed_cb is not None:
            try:
                self._scatter_changed_cb(len(self._scatter_preview))
            except Exception:
                pass
        if self._scatter_region_changed_cb is not None:
            try:
                self._scatter_region_changed_cb(self.scatter_has_region())
            except Exception:
                pass

    def scatter_clear(self) -> None:
        """Discard the current lasso / hex-selection / path and the
        computed preview.  Fires the changed callback so the Options
        panel can hide the Apply button."""
        changed = bool(
            self._lasso_points or self._lasso_path
            or self._scatter_hexes or self._scatter_preview
            or self._scatter_path_raw or self._scatter_path_qpath is not None
        )
        self._lasso_points = []
        self._lasso_path = None
        self._scatter_hexes = set()
        self._scatter_path_raw = []
        self._scatter_path_qpath = None
        self._scatter_preview = []
        if changed:
            self._scatter_notify_changed()

    def _scatter_region_polygon(self) -> QPainterPath | None:
        """Return the current region as a QPainterPath (closed polygon),
        or None if no region defined yet."""
        if self.scatter_region_mode == "lasso":
            return self._lasso_path
        if not self._scatter_hexes or self._layout is None:
            return None
        unified = QPainterPath()
        unified.setFillRule(Qt.FillRule.WindingFill)
        for h in self._scatter_hexes:
            corners = hex_corners(self._layout, h)
            poly = QPolygonF([QPointF(x, y) for x, y in corners])
            sub = QPainterPath()
            sub.addPolygon(poly)
            sub.closeSubpath()
            unified = unified.united(sub)
        return unified

    @staticmethod
    def _polygon_area(path: QPainterPath) -> float:
        """Approximate the signed area of a QPainterPath via its
        polygons.  Positive for CCW.  Used to size the stamp count when
        ``scatter_count_mode == 'density'``."""
        total = 0.0
        for poly in path.toSubpathPolygons():
            n = len(poly)
            if n < 3:
                continue
            for i in range(n):
                p0 = poly[i]
                p1 = poly[(i + 1) % n]
                total += p0.x() * p1.y() - p1.x() * p0.y()
        return abs(total) * 0.5

    def _scatter_recompute_preview(self) -> None:
        """Rebuild the stamp preview from the current region + sliders.
        Fires the changed callback so the Options panel updates."""
        self._scatter_preview = []

        # Path region takes a completely different sampling strategy
        # (arc-length-based with perpendicular jitter) so it short-circuits
        # the shared lasso/hex area-sampling code below.
        if self.scatter_region_mode == "path":
            self._scatter_recompute_path_preview()
            return

        region = self._scatter_region_polygon()
        if region is None or region.isEmpty():
            self._scatter_notify_changed()
            return
        area = self._polygon_area(region)
        if area <= 0:
            self._scatter_notify_changed()
            return

        if self.scatter_count_mode == "density":
            n_target = max(1, int(round(self.scatter_density * area / 1000.0)))
        else:
            n_target = max(1, int(self.scatter_count))
        # Cap to avoid insane stamp counts freezing the UI.
        n_target = min(n_target, 5000)

        bb = region.boundingRect()
        rng = _random.Random()
        regularity = max(0.0, min(1.0, float(self.scatter_regularity)))
        distribution = max(0.0, min(1.0, float(self.scatter_distribution)))
        # Ideal grid spacing if N points covered the whole area uniformly.
        ideal_r = math.sqrt(area / max(1, n_target))
        min_dist = regularity * ideal_r
        min_dist_sq = min_dist * min_dist

        # Radial-density gradient: when distribution > 0, each candidate
        # is accepted with probability (1 - distribution * d/R_max),
        # where d is the distance from the region's bounding-box centre
        # and R_max is the half-diagonal of the bounding box.  At the
        # centre: always accepted.  At the farthest corner: accepted
        # with probability (1 - distribution).  distribution = 0
        # short-circuits the extra rejection step entirely.
        cx = bb.center().x()
        cy = bb.center().y()
        r_max = max(1e-6, math.hypot(bb.width() * 0.5, bb.height() * 0.5))

        accepted: list[tuple[float, float]] = []
        attempts = 0
        # More headroom for attempts when distribution culls heavily.
        max_attempts = int(n_target * 50 * (1.0 + 3.0 * distribution))
        while len(accepted) < n_target and attempts < max_attempts:
            attempts += 1
            x = rng.uniform(bb.left(), bb.right())
            y = rng.uniform(bb.top(), bb.bottom())
            if not region.contains(QPointF(x, y)):
                continue
            if distribution > 0.0:
                d = math.hypot(x - cx, y - cy)
                p_accept = 1.0 - distribution * min(1.0, d / r_max)
                if rng.random() >= p_accept:
                    continue
            if min_dist_sq > 0.0:
                too_close = False
                for ax, ay in accepted:
                    dx = ax - x
                    dy = ay - y
                    if dx * dx + dy * dy < min_dist_sq:
                        too_close = True
                        break
                if too_close:
                    continue
            accepted.append((x, y))

        self._scatter_preview = [QPointF(x, y) for (x, y) in accepted]
        self._scatter_notify_changed()

    # ---- Path region helpers --------------------------------------------

    @staticmethod
    def _dp_point_line_dist(
        px: float, py: float, ax: float, ay: float, bx: float, by: float,
    ) -> float:
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        if ll == 0.0:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
        proj_x = ax + t * dx
        proj_y = ay + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    @staticmethod
    def _douglas_peucker(
        points: list[tuple[float, float]], epsilon: float,
    ) -> list[tuple[float, float]]:
        if len(points) <= 2 or epsilon <= 0.0:
            return list(points)
        dmax = 0.0
        index = 0
        ax, ay = points[0]
        bx, by = points[-1]
        for i in range(1, len(points) - 1):
            d = DrawTool._dp_point_line_dist(
                points[i][0], points[i][1], ax, ay, bx, by,
            )
            if d > dmax:
                dmax = d
                index = i
        if dmax > epsilon:
            left = DrawTool._douglas_peucker(points[: index + 1], epsilon)
            right = DrawTool._douglas_peucker(points[index:], epsilon)
            return left[:-1] + right
        return [points[0], points[-1]]

    @staticmethod
    def _build_smoothed_path(
        points: list[tuple[float, float]], smoothness: float,
    ) -> QPainterPath:
        """Catmull-Rom-smoothed open path through the given points.  When
        smoothness is very low the raw polyline is returned instead."""
        path = QPainterPath()
        if len(points) < 2:
            return path
        if smoothness <= 0.01:
            path.moveTo(QPointF(points[0][0], points[0][1]))
            for x, y in points[1:]:
                path.lineTo(QPointF(x, y))
            return path
        # Catmull-Rom → Bezier conversion (tension 0.5).
        pts = [points[0], *points, points[-1]]  # duplicate endpoints
        path.moveTo(QPointF(pts[1][0], pts[1][1]))
        for i in range(1, len(pts) - 2):
            p0 = pts[i - 1]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2]
            c1x = p1[0] + (p2[0] - p0[0]) / 6.0
            c1y = p1[1] + (p2[1] - p0[1]) / 6.0
            c2x = p2[0] - (p3[0] - p1[0]) / 6.0
            c2y = p2[1] - (p3[1] - p1[1]) / 6.0
            path.cubicTo(
                QPointF(c1x, c1y), QPointF(c2x, c2y),
                QPointF(p2[0], p2[1]),
            )
        return path

    def _finalize_scatter_path(self) -> None:
        """Convert the raw drag points into a smoothed QPainterPath.
        Called on mouse release in path-region mode."""
        if len(self._scatter_path_raw) < 2:
            self._scatter_path_qpath = None
            return
        raw = [(p.x(), p.y()) for p in self._scatter_path_raw]
        # Smoothness drives BOTH the DP simplification epsilon and the
        # Catmull-Rom tension decision.  0 = raw polyline, 1 = heavy
        # simplification + max curvature.
        epsilon = max(0.0, min(1.0, self.scatter_path_smoothness)) * 15.0
        simplified = self._douglas_peucker(raw, epsilon)
        self._scatter_path_qpath = self._build_smoothed_path(
            simplified, self.scatter_path_smoothness,
        )

    def _scatter_recompute_path_preview(self) -> None:
        """Sample stamp positions along the smoothed path with optional
        perpendicular jitter.  Uses the 'per length' density: N = density
        * length / 100.  Regularity keeps a minimum spacing; distribution
        is ignored (not meaningful for a linear region)."""
        qp = self._scatter_path_qpath
        if qp is None or qp.isEmpty():
            self._scatter_notify_changed()
            return
        length = qp.length()
        if length <= 0.0:
            self._scatter_notify_changed()
            return

        n_target = max(1, int(round(
            self.scatter_path_density * length / 100.0,
        )))
        n_target = min(n_target, 5000)

        rng = _random.Random()
        half_w = max(0.0, float(self.scatter_path_width)) * 0.5
        regularity = max(0.0, min(1.0, float(self.scatter_regularity)))
        along = max(0.0, min(1.0, float(self.scatter_path_along_jitter)))
        slice_t = 1.0 / n_target
        # At along=1 each stamp may shift up to half a slice so neighbouring
        # slices can swap positions; in t-units that's ± slice_t / 2.
        along_half_t = 0.5 * slice_t * along
        # Use expected arc-length spacing as the min-distance basis so
        # Regularity behaves similarly to area mode.
        ideal_r = length / max(1, n_target)
        min_dist = regularity * ideal_r
        min_dist_sq = min_dist * min_dist

        accepted: list[tuple[float, float]] = []
        for i in range(n_target):
            # Centre each sample in its slice so the first/last stamps
            # sit inside the path, not on the exact endpoints.
            t_center = (i + 0.5) / n_target
            if along_half_t > 0.0:
                t = max(0.0, min(1.0, t_center + rng.uniform(
                    -along_half_t, along_half_t,
                )))
            else:
                t = t_center
            pt = qp.pointAtPercent(t)
            # Perpendicular to the tangent at t.  Qt reports angle in
            # degrees, counter-clockwise from +x; perpendicular is +90°.
            ang_deg = qp.angleAtPercent(t)
            # Qt's angleAtPercent follows the SVG convention: angle is
            # measured counter-clockwise from +x in a y-DOWN coordinate
            # system, so sin() already accounts for Qt's y-flip here.
            ang = math.radians(ang_deg)
            nx = -math.sin(ang)
            ny = -math.cos(ang)
            jitter = rng.uniform(-half_w, half_w) if half_w > 0.0 else 0.0
            x = pt.x() + nx * jitter
            y = pt.y() + ny * jitter
            if min_dist_sq > 0.0:
                too_close = False
                for ax, ay in accepted:
                    ddx = ax - x
                    ddy = ay - y
                    if ddx * ddx + ddy * ddy < min_dist_sq:
                        too_close = True
                        break
                if too_close:
                    continue
            accepted.append((x, y))

        self._scatter_preview = [QPointF(x, y) for (x, y) in accepted]
        self._scatter_notify_changed()

    def scatter_commit(self) -> None:
        """Paint every preview stamp into the ACTIVE channel's mask as
        ONE undoable batch.  Re-samples ``random_brush_size`` and
        ``random_brush_shape`` seed per stamp so a committed group looks
        organically varied even though all stamps share the same brush.
        """
        if not self._scatter_preview:
            return
        layer = self._get_active_layer()
        if layer is None:
            return
        channel = self._get_active_channel(layer)
        if channel is None or not self._can_paint:
            return
        channel.ensure_mask(self._get_map_bounds())

        snapshot = channel.get_mask_snapshot()
        # Save the current brush size/seed so per-stamp randomisation
        # doesn't leak into the next regular stroke.
        saved_size = self.brush_size
        saved_seed = self._organic_seed
        try:
            for pt in self._scatter_preview:
                if self.random_brush_size:
                    lo = min(self.random_brush_min, self.random_brush_max)
                    hi = max(self.random_brush_min, self.random_brush_max)
                    self.brush_size = _random.uniform(lo, hi)
                if self.random_brush_shape:
                    self._organic_seed = _random.randint(0, 2_000_000_000)
                self._paint_stamp(channel, pt.x(), pt.y())
        finally:
            self.brush_size = saved_size
            self._organic_seed = saved_seed
            self._notify_params_changed()

        layer.mark_channel_dirty(channel.id)
        after = channel.get_mask_snapshot()
        cmd = DrawMaskCommand(layer, channel.id, snapshot, after)
        self._command_stack.execute(cmd)
        layer.build_full_cache(
            self._last_viewport_rect, main_zoom=self._last_main_zoom,
        )
        # Fully clear the visual region (lasso / hex selection / preview)
        # after a successful commit — the user asked to see no leftover
        # outline after Apply.  The floating Abort bar also hides on this
        # callback.
        self.scatter_clear()

    def _scatter_mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        if self.scatter_region_mode == "lasso":
            if event.button() == Qt.MouseButton.LeftButton:
                # Start a fresh lasso (discards any prior region).
                self._lasso_points = [QPointF(world_pos)]
                self._lasso_path = None
                self._scatter_preview = []
                self._scatter_notify_changed()
            elif event.button() == Qt.MouseButton.RightButton:
                # Right-click cancels the lasso + preview.
                self.scatter_clear()
            return
        if self.scatter_region_mode == "path":
            if event.button() == Qt.MouseButton.LeftButton:
                # Start a fresh path drag (discards any prior region).
                self._scatter_path_raw = [QPointF(world_pos)]
                self._scatter_path_qpath = None
                self._scatter_preview = []
                self._scatter_notify_changed()
            elif event.button() == Qt.MouseButton.RightButton:
                self.scatter_clear()
            return
        # Hex-select sub-mode
        if hex_coord is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if hex_coord not in self._scatter_hexes:
                self._scatter_hexes.add(hex_coord)
                self._scatter_recompute_preview()
        elif event.button() == Qt.MouseButton.RightButton:
            if hex_coord in self._scatter_hexes:
                self._scatter_hexes.discard(hex_coord)
                self._scatter_recompute_preview()

    def _scatter_mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        buttons = event.buttons()
        if self.scatter_region_mode == "lasso":
            if (buttons & Qt.MouseButton.LeftButton) and self._lasso_points:
                last = self._lasso_points[-1]
                # Skip near-duplicate points to keep the polygon simple.
                if (abs(world_pos.x() - last.x()) > 1.0
                        or abs(world_pos.y() - last.y()) > 1.0):
                    self._lasso_points.append(QPointF(world_pos))
            return
        if self.scatter_region_mode == "path":
            if (buttons & Qt.MouseButton.LeftButton) and self._scatter_path_raw:
                last = self._scatter_path_raw[-1]
                if (abs(world_pos.x() - last.x()) > 1.0
                        or abs(world_pos.y() - last.y()) > 1.0):
                    self._scatter_path_raw.append(QPointF(world_pos))
            return
        # Hex-select drag: LMB = add, RMB = remove
        if hex_coord is None:
            return
        if buttons & Qt.MouseButton.LeftButton:
            if hex_coord not in self._scatter_hexes:
                self._scatter_hexes.add(hex_coord)
                self._scatter_recompute_preview()
        elif buttons & Qt.MouseButton.RightButton:
            if hex_coord in self._scatter_hexes:
                self._scatter_hexes.discard(hex_coord)
                self._scatter_recompute_preview()

    def _scatter_mouse_release(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        if (self.scatter_region_mode == "lasso"
                and event.button() == Qt.MouseButton.LeftButton
                and len(self._lasso_points) >= 3):
            poly = QPolygonF(self._lasso_points)
            path = QPainterPath()
            path.addPolygon(poly)
            path.closeSubpath()
            self._lasso_path = path
            self._scatter_recompute_preview()
            return
        if (self.scatter_region_mode == "path"
                and event.button() == Qt.MouseButton.LeftButton
                and len(self._scatter_path_raw) >= 2):
            self._finalize_scatter_path()
            self._scatter_recompute_preview()
            return
        # Hex-select sub-mode has no release-specific action — selection
        # changes already happened in press / move.

    # -------------------------------------------------------------------------
    # Mouse events
    # -------------------------------------------------------------------------

    def _notify_params_changed(self) -> None:
        if self._params_changed_cb is not None:
            self._params_changed_cb()

    def mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        # --- Scatter mode handles its own LMB + RMB separately from
        # paint / erase / fill so it can also consume RMB (hex un-select
        # / lasso cancel).  Falls through to the normal paint flow only
        # when mode != "scatter".
        if self.mode == "scatter":
            self._scatter_mouse_press(event, world_pos, hex_coord)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        # Modifier + drag to adjust brush parameters interactively:
        #   * Ctrl        → brush size   (vertical drag)
        #   * Alt         → brush rotation (horizontal drag)
        #   * Ctrl + Alt  → brush hardness (vertical drag)
        #   * Shift       → flow (or Shift+line-preview when a channel is paintable)
        mods = event.modifiers()
        self._shift_held = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        if ctrl and alt:
            # Ctrl+Alt+LMB drag → hardness (was Alt alone before Random
            # Rotation reclaimed Alt for the rotation gesture).
            self._drag_param = "hardness"
            self._drag_start_y = event.position().y()
            self._drag_start_value = self.hardness
            return
        if ctrl:
            self._drag_param = "size"
            self._drag_start_y = event.position().y()
            self._drag_start_value = self.brush_size
            return
        if alt:
            # Alt + LMB drag → brush rotation.  Horizontal motion
            # changes the fixed per-stamp rotation angle (degrees).
            # Ignored visually when ``random_brush_rotation`` is on,
            # since random overrides the orientation anyway.
            self._drag_param = "rotation"
            self._drag_start_x = event.position().x()
            self._drag_start_value = float(self.brush_rotation)
            return
        if mods & Qt.KeyboardModifier.ShiftModifier:
            # Shift+LMB start: open a stroke that is ALREADY in the
            # straight-line-preview state.  The anchor is the previous
            # stroke end when one exists, otherwise this very press
            # (then the first move produces a straight line from the
            # press point to the cursor).  Alt during the preview
            # enters Bend mode and bakes the arc on Alt release.
            # The straight line itself is committed by the normal
            # mouse-release Shift path when the user lets go.
            layer_s = self._get_active_layer()
            channel_s = (
                self._get_active_channel(layer_s)
                if layer_s is not None else None
            )
            if (layer_s is not None and channel_s is not None
                    and self._can_paint):
                channel_s.ensure_mask(self._get_map_bounds())
                self._mask_snapshot = channel_s.get_mask_snapshot()
                self._is_drawing = True
                if self._last_stroke_end is not None:
                    anchor_pt = QPointF(self._last_stroke_end)
                else:
                    anchor_pt = QPointF(world_pos)
                self._mid_stroke_shift_anchor = anchor_pt
                self._last_paint_world = QPointF(anchor_pt)
                return
            # Fallback (no paintable channel): keep the old flow-drag
            # gesture so the slider adjustment still works.
            self._drag_param = "flow"
            self._drag_start_y = event.position().y()
            self._drag_start_value = self.flow
            self._shift_was_drag = False
            return

        layer = self._get_active_layer()
        if layer is None:
            return

        # Require an active channel before painting.
        channel = self._get_active_channel(layer)
        if channel is None:
            return  # No channel selected — user must create one first

        # Require a color or texture to be selected before painting.
        if self.mode in ("draw", "fill") and not self._can_paint:
            return

        channel.ensure_mask(self._get_map_bounds())

        # --- Fill mode: flood-fill from click position, no drag ---
        if self.mode == "fill":
            wx, wy = world_pos.x(), world_pos.y()
            snapshot = channel.get_mask_snapshot()
            changed = self._flood_fill_at(channel, wx, wy)
            if changed:
                layer.mark_channel_dirty(channel.id)
                after = channel.get_mask_snapshot()
                cmd = DrawMaskCommand(layer, channel.id, snapshot, after)
                self._command_stack.execute(cmd)
                layer.build_full_cache(self._last_viewport_rect, main_zoom=self._last_main_zoom)
            return

        # Randomize brush size for this stroke — DRAW mode only.  Consume
        # the pre-rolled sample (shared with the hover preview) so the
        # stamp the user committed matches exactly what the cursor
        # showed.  Clears the pending so the NEXT hover re-samples.
        if self.mode == "draw" and self.random_brush_size:
            self.brush_size = self._consume_pending_random_brush_size()
            self._notify_params_changed()

        # Randomize brush SHAPE: consume the pre-rolled organic seed so
        # the committed stroke uses the exact silhouette the hover
        # showed.  Draw mode only — Erase always uses the plain round
        # hard-edged brush.
        if self.mode == "draw" and self.random_brush_shape:
            self._organic_seed = self._consume_pending_random_shape_seed()

        # Save mask snapshot for undo
        self._mask_snapshot = channel.get_mask_snapshot()
        self._is_drawing = True
        self._last_paint_world = world_pos

        wx, wy = world_pos.x(), world_pos.y()
        self._paint_stamp(channel, wx, wy)
        layer.mark_channel_dirty(channel.id)

    def mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> bool:
        self._last_mouse_world = world_pos

        self._shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        # Scatter: lasso drag appends points; hex-select drag adds hexes.
        if self.mode == "scatter":
            self._scatter_mouse_move(event, world_pos, hex_coord)
            return True

        # Handle drag-to-adjust brush parameters.
        if self._drag_param is not None:
            # Dragging up = positive delta = larger/harder/more flow.
            delta = self._drag_start_y - event.position().y()
            if self._drag_param == "size":
                self.brush_size = max(0.1, self._drag_start_value + delta * 0.5)
                self._notify_params_changed()
            elif self._drag_param == "hardness":
                self.hardness = max(0.0, min(1.0, self._drag_start_value + delta * 0.005))
                self._notify_params_changed()
            elif self._drag_param == "rotation":
                # Horizontal drag = rotation.  1° per pixel feels right;
                # result wraps into [0, 360).  Kept independent of the
                # Random Rotation toggle — this is the manual offset.
                dx = event.position().x() - self._drag_start_x
                new_rot = (self._drag_start_value + dx) % 360.0
                self.brush_rotation = float(new_rot)
                self._notify_params_changed()
            elif self._drag_param == "flow":
                # Only activate flow-drag once the pointer moved past the threshold.
                # Below that we keep the option open for a straight-line click.
                if abs(delta) >= _SHIFT_DRAG_THRESHOLD:
                    self._shift_was_drag = True
                if self._shift_was_drag:
                    self.flow = max(0.01, min(1.0, self._drag_start_value + delta * 0.005))
                    self._notify_params_changed()
            return True  # brush cursor overlay follows mouse

        if not self._is_drawing:
            return True  # brush cursor overlay follows mouse

        # Mid-stroke Shift: while the anchor is set, stamping is paused —
        # the overlay just tracks the cursor so the preview line can be
        # drawn.  Stamps along the straight line commit on Shift release.
        if self._mid_stroke_shift_anchor is not None:
            return True

        layer = self._get_active_layer()
        if layer is None:
            return True

        channel = self._get_active_channel(layer)
        if channel is None or channel.mask is None:
            return True

        wx, wy = world_pos.x(), world_pos.y()

        if self._last_paint_world is None:
            return True

        lx = self._last_paint_world.x()
        ly = self._last_paint_world.y()
        dist = math.hypot(wx - lx, wy - ly)
        min_dist = max(_MIN_SPACING, self.brush_size * _SPACING_FRACTION)
        if dist < min_dist:
            return True

        # Interpolate stamps along the path so fast mouse movements
        # produce smooth lines instead of isolated dots.
        num_stamps = max(1, int(dist / min_dist))
        dirty_rect = self._paint_stamps_along_path(
            channel, self._last_paint_world, world_pos, num_stamps
        )
        self._last_paint_world = world_pos
        # Incremental update: only re-render the brush-stamp-sized dirty region
        # instead of rebuilding the entire viewport composite from scratch.
        layer.update_composite_dirty_rect(channel.id, dirty_rect)
        return True

    def mouse_release(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        # Scatter handles its own release (lasso close + preview recompute).
        if self.mode == "scatter":
            self._scatter_mouse_release(event, world_pos, hex_coord)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        # End drag-to-adjust if active.
        if self._drag_param is not None:
            is_shift_click = (self._drag_param == "flow" and not self._shift_was_drag)
            self._drag_param = None
            self._shift_was_drag = False
            if is_shift_click:
                self._draw_shift_line(world_pos)
            return

        if not self._is_drawing:
            return

        # Mid-stroke Shift still held when the mouse is released:
        # commit the straight-line tail segment before finalising.  If
        # B is ALSO held, commit the arc instead.
        if (self._mid_stroke_shift_anchor is not None
                and self._last_mouse_world is not None):
            anchor = self._mid_stroke_shift_anchor
            bend_end = self._mid_stroke_bend_endpoint
            self._mid_stroke_shift_anchor = None
            self._mid_stroke_bend_endpoint = None
            end = self._last_mouse_world
            layer_s = self._get_active_layer()
            channel_s = (
                self._get_active_channel(layer_s)
                if layer_s is not None else None
            )
            if (layer_s is not None and channel_s is not None
                    and channel_s.mask is not None):
                min_dist = max(_MIN_SPACING, self.brush_size * _SPACING_FRACTION)
                if bend_end is not None:
                    arc_pts = _compute_bend_arc_points_qp(anchor, bend_end, end)
                    for i in range(len(arc_pts) - 1):
                        a = arc_pts[i]
                        b = arc_pts[i + 1]
                        seg_dist = math.hypot(b.x() - a.x(), b.y() - a.y())
                        if seg_dist < min_dist:
                            continue
                        num_stamps = max(1, int(seg_dist / min_dist))
                        dirty_rect = self._paint_stamps_along_path(
                            channel_s, a, b, num_stamps,
                        )
                        layer_s.update_composite_dirty_rect(
                            channel_s.id, dirty_rect,
                        )
                    layer_s.mark_channel_dirty(channel_s.id)
                    self._last_paint_world = bend_end
                else:
                    dist = math.hypot(end.x() - anchor.x(), end.y() - anchor.y())
                    if dist >= _MIN_SPACING:
                        num_stamps = max(1, int(dist / min_dist))
                        dirty_rect = self._paint_stamps_along_path(
                            channel_s, anchor, end, num_stamps,
                        )
                        layer_s.mark_channel_dirty(channel_s.id)
                        layer_s.update_composite_dirty_rect(
                            channel_s.id, dirty_rect,
                        )
                        self._last_paint_world = end

        self._is_drawing = False
        layer = self._get_active_layer()
        if layer is None:
            self._mask_snapshot = None
            return

        channel = self._get_active_channel(layer)
        if channel is None:
            self._mask_snapshot = None
            return

        after = channel.get_mask_snapshot()
        cmd = DrawMaskCommand(layer, channel.id, self._mask_snapshot, after)
        self._command_stack.execute(cmd)
        self._mask_snapshot = None
        # Remember the endpoint for the next Shift+click straight line.
        self._last_stroke_end = self._last_paint_world
        # Build viewport-scoped QPixmap cache for fast pan/zoom until next stroke.
        layer.build_full_cache(self._last_viewport_rect, main_zoom=self._last_main_zoom)

    # -------------------------------------------------------------------------
    # Keyboard
    # -------------------------------------------------------------------------

    def key_press(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # Mid-stroke Shift: Shift pressed while a freehand stroke is in
        # progress anchors the straight-line preview at the most recently
        # stamped point.  mouse_move stops stamping until Shift is
        # released, at which point brush stamps are interpolated along
        # the anchor → cursor line in one commit.
        if (key == Qt.Key.Key_Shift
                and self._is_drawing
                and self._drag_param is None
                and self._mid_stroke_shift_anchor is None
                and self._last_paint_world is not None):
            self._mid_stroke_shift_anchor = QPointF(self._last_paint_world)
            return

        # Mid-stroke / Shift-start Bend (Shift+Alt): activates while a
        # straight-line Shift preview is visible — both the mid-stroke
        # Shift case AND the Shift+LMB start case (see below for how
        # the latter arms `_mid_stroke_shift_anchor` at press).  The
        # cursor at Alt-press becomes the fixed endpoint; subsequent
        # moves control the arc apex.
        if (key == Qt.Key.Key_Alt
                and self._is_drawing
                and self._mid_stroke_shift_anchor is not None
                and self._mid_stroke_bend_endpoint is None
                and self._last_mouse_world is not None):
            self._mid_stroke_bend_endpoint = QPointF(self._last_mouse_world)
            return

        # Scatter: Esc discards region, Enter commits the staged stamps.
        if self.mode == "scatter":
            if key == Qt.Key.Key_Escape:
                self.scatter_clear()
                return
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.scatter_commit()
                return

        if key == Qt.Key.Key_E:
            if self.mode == "erase":
                self.mode = self._pre_erase_mode
            else:
                self._pre_erase_mode = self.mode
                self.mode = "erase"
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

        # [ / ]: shrink / grow brush size (geometric step).
        if key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
            step = 5.0 if shift else 2.0
            if key == Qt.Key.Key_BracketLeft:
                self.brush_size = max(1.0, self.brush_size - step)
            else:
                self.brush_size = min(500.0, self.brush_size + step)
            self._notify_params_changed()
            return

    def key_release(self, event: QKeyEvent) -> None:
        # Mid-stroke Bend (Alt): releasing Alt bakes the current arc
        # into brush stamps and moves the Shift anchor to the arc end
        # so a subsequent Shift-move continues from the arc's tail.
        if (event.key() == Qt.Key.Key_Alt
                and self._is_drawing
                and self._mid_stroke_shift_anchor is not None
                and self._mid_stroke_bend_endpoint is not None):
            anchor = self._mid_stroke_shift_anchor
            endpoint = self._mid_stroke_bend_endpoint
            cursor = self._last_mouse_world
            self._mid_stroke_bend_endpoint = None
            if cursor is None:
                return
            layer = self._get_active_layer()
            if layer is None:
                return
            channel = self._get_active_channel(layer)
            if channel is None or channel.mask is None:
                return
            arc_pts = _compute_bend_arc_points_qp(anchor, endpoint, cursor)
            if len(arc_pts) < 2:
                return
            min_dist = max(_MIN_SPACING, self.brush_size * _SPACING_FRACTION)
            # Stamp each inter-sample segment of the arc so the brush
            # smooths out the curve just like a continuous freehand stroke.
            for i in range(len(arc_pts) - 1):
                a = arc_pts[i]
                b = arc_pts[i + 1]
                seg_dist = math.hypot(b.x() - a.x(), b.y() - a.y())
                if seg_dist < min_dist:
                    continue
                num_stamps = max(1, int(seg_dist / min_dist))
                dirty_rect = self._paint_stamps_along_path(
                    channel, a, b, num_stamps,
                )
                layer.update_composite_dirty_rect(channel.id, dirty_rect)
            layer.mark_channel_dirty(channel.id)
            # Keep the straight-line mode armed from the arc's endpoint
            # so the user can continue with another Shift segment.
            self._last_paint_world = endpoint
            self._mid_stroke_shift_anchor = QPointF(endpoint)
            return

        # Mid-stroke Shift: releasing Shift while a stroke is in progress
        # commits brush stamps along the straight line from the anchor
        # to the current cursor, updates _last_paint_world, and clears
        # the anchor so normal freehand painting resumes.  When B is
        # still held, bake the arc first.
        if (event.key() == Qt.Key.Key_Shift
                and self._is_drawing
                and self._mid_stroke_shift_anchor is not None):
            anchor = self._mid_stroke_shift_anchor
            bend_end = self._mid_stroke_bend_endpoint
            self._mid_stroke_shift_anchor = None
            self._mid_stroke_bend_endpoint = None
            end = self._last_mouse_world
            if end is None:
                return
            layer = self._get_active_layer()
            if layer is None:
                return
            channel = self._get_active_channel(layer)
            if channel is None or channel.mask is None:
                return
            min_dist = max(_MIN_SPACING, self.brush_size * _SPACING_FRACTION)
            if bend_end is not None:
                arc_pts = _compute_bend_arc_points_qp(anchor, bend_end, end)
                if len(arc_pts) < 2:
                    return
                for i in range(len(arc_pts) - 1):
                    a = arc_pts[i]
                    b = arc_pts[i + 1]
                    seg_dist = math.hypot(b.x() - a.x(), b.y() - a.y())
                    if seg_dist < min_dist:
                        continue
                    num_stamps = max(1, int(seg_dist / min_dist))
                    dirty_rect = self._paint_stamps_along_path(
                        channel, a, b, num_stamps,
                    )
                    layer.update_composite_dirty_rect(channel.id, dirty_rect)
                layer.mark_channel_dirty(channel.id)
                self._last_paint_world = bend_end
                return
            dx = end.x() - anchor.x()
            dy = end.y() - anchor.y()
            dist = math.hypot(dx, dy)
            if dist < _MIN_SPACING:
                return
            num_stamps = max(1, int(dist / min_dist))
            dirty_rect = self._paint_stamps_along_path(
                channel, anchor, end, num_stamps,
            )
            layer.mark_channel_dirty(channel.id)
            layer.update_composite_dirty_rect(channel.id, dirty_rect)
            self._last_paint_world = end
            return

    # -------------------------------------------------------------------------
    # Overlay
    # -------------------------------------------------------------------------

    def _ensure_pending_random_brush_size(self) -> float:
        """Pre-roll a random brush_size if needed.  Called from the
        hover-preview path so the preview uses the SAME size the next
        click will commit."""
        if self._pending_random_brush_size is None:
            lo = min(self.random_brush_min, self.random_brush_max)
            hi = max(self.random_brush_min, self.random_brush_max)
            self._pending_random_brush_size = _random.uniform(lo, hi)
        return self._pending_random_brush_size

    def _consume_pending_random_brush_size(self) -> float:
        val = self._ensure_pending_random_brush_size()
        self._pending_random_brush_size = None
        return val

    def _ensure_pending_random_shape_seed(self) -> int:
        """Pre-roll an organic-blob seed so hover preview and next click
        produce the SAME silhouette."""
        if self._pending_random_shape_seed is None:
            self._pending_random_shape_seed = _random.randint(0, 2_000_000_000)
        return self._pending_random_shape_seed

    def _consume_pending_random_shape_seed(self) -> int:
        seed = self._ensure_pending_random_shape_seed()
        self._pending_random_shape_seed = None
        return seed

    def _ensure_pending_random_rotation(self) -> float:
        """Pre-roll a random rotation angle (deg) so the hover preview
        and the FIRST stamp of the next stroke share the same orientation."""
        if self._pending_random_rotation is None:
            self._pending_random_rotation = _random.uniform(0.0, 360.0)
        return self._pending_random_rotation

    def _consume_pending_random_rotation(self) -> float:
        val = self._ensure_pending_random_rotation()
        self._pending_random_rotation = None
        return val

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout,
        hover_hex,
    ) -> None:
        # Cache layout and viewport for mask initialization / build_full_cache.
        self._layout = layout
        self._last_viewport_rect = viewport_rect
        xf0 = painter.worldTransform()
        self._last_main_zoom = (
            max(0.01, abs(xf0.m11())), max(0.01, abs(xf0.m22())),
        )

        xf = painter.worldTransform()
        inv_scale = 1.0 / xf.m11() if xf.m11() != 0 else 1.0

        # Mid-stroke Shift preview: draw a thin cosmetic line from the
        # anchor to the current cursor so the user can see where the
        # straight-line segment will land before releasing Shift.
        # When B is ALSO held, draw the live arc instead so the user
        # can judge the curvature before releasing.
        if (self._mid_stroke_shift_anchor is not None
                and self._last_mouse_world is not None):
            from PySide6.QtGui import (
                QPen as _QPen, QColor as _QColor,
                QPainterPath as _QPainterPath,
            )
            a = self._mid_stroke_shift_anchor
            painter.save()
            pen = _QPen(_QColor(0, 180, 255, 200), 1.5)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            if self._mid_stroke_bend_endpoint is not None:
                arc = _compute_bend_arc_points_qp(
                    a, self._mid_stroke_bend_endpoint, self._last_mouse_world,
                )
                if len(arc) >= 2:
                    pp = _QPainterPath()
                    pp.moveTo(arc[0])
                    for p in arc[1:]:
                        pp.lineTo(p)
                    painter.drawPath(pp)
            else:
                painter.drawLine(a, self._last_mouse_world)
            painter.restore()

        # Scatter mode overlay: lasso outline / hex selection / stamp preview.
        if self.mode == "scatter":
            self._paint_scatter_overlay(painter, viewport_rect, layout, inv_scale)

        # Brush cursor at last mouse position
        # (only in draw/erase mode — fill uses the default cross cursor)
        if (self._last_mouse_world is not None
                and self.mode in ("draw", "erase")):
            mx, my = self._last_mouse_world.x(), self._last_mouse_world.y()
            # Preview size: use pre-rolled random_brush_size sample in
            # draw mode when random is ON so the hover matches the next
            # click; otherwise use the current fixed brush_size.
            preview_brush_size = (
                self._ensure_pending_random_brush_size()
                if (self.mode == "draw" and self.random_brush_size)
                else self.brush_size
            )
            radius = preview_brush_size / 2.0

            # Build the ACTUAL stamp image used by _paint_stamp_segment so
            # the hover preview mirrors brush_id / hardness / random_shape.
            use_organic = (self.mode == "draw" and self.random_brush_shape)
            # Pre-rolled organic seed → preview silhouette matches the
            # one mouse_press will stamp.
            preview_shape_seed = (
                self._ensure_pending_random_shape_seed()
                if use_organic else self._organic_seed
            )
            # Resolve a channel-space size so get_brush_stamp returns a
            # stamp with the right pixel density.  When no channel is
            # active yet, fall back to brush_size as mask-px directly.
            layer = self._get_active_layer()
            ch = self._get_active_channel(layer) if layer else None
            mscale = ch._mask_world_scale if ch is not None else 1.0
            size_px = max(1, int(round(preview_brush_size * mscale)))
            try:
                from app.io.brush_cache import (
                    get_brush_stamp,
                    get_organic_blob,
                    get_stamp_draw_size,
                )
                if use_organic:
                    stamp = get_organic_blob(
                        size_px, preview_shape_seed, self.hardness,
                        points=int(self.random_brush_shape_points),
                        squareness=float(self.random_brush_shape_squareness),
                        aspect=float(self.random_brush_shape_aspect),
                        depth=float(self.random_brush_shape_depth),
                        erode=float(self.random_brush_shape_erode),
                    )
                    draw_size = float(preview_brush_size)
                else:
                    stamp = get_brush_stamp(
                        self.brush_id, size_px, self.hardness,
                    )
                    draw_size = get_stamp_draw_size(
                        self.brush_id, preview_brush_size,
                    )
            except Exception:
                stamp = None
                draw_size = preview_brush_size
            # Account for stamp-image padding (soft-brush fringe).
            if stamp is not None and stamp.width() > size_px:
                draw_size = draw_size * (stamp.width() / float(size_px))
            half_world = draw_size / 2.0
            stamp_rect = QRectF(
                mx - half_world, my - half_world, draw_size, draw_size,
            )

            # Resolve the preview rotation angle (degrees).  Erase mode
            # never rotates (the eraser footprint must match the round
            # cursor).  When Random Rotation is on in Draw mode the
            # preview shows the PRE-ROLLED angle the next click will
            # commit; otherwise fall back to the manual Alt+drag angle.
            if self.mode == "erase":
                preview_angle = 0.0
            elif self.mode == "draw" and self.random_brush_rotation:
                preview_angle = self._ensure_pending_random_rotation() % 360.0
            else:
                preview_angle = float(self.brush_rotation) % 360.0

            if self.mode == "erase":
                # Red tint ghost of the stamp mask — shape + hardness all
                # exactly match what the DestinationOut blit will do on
                # click.  Fall back to the plain dashed circle if the
                # stamp cache didn't return anything.
                painter.save()
                painter.setOpacity(0.45)
                if stamp is not None:
                    tint = QImage(stamp.size(), QImage.Format.Format_ARGB32_Premultiplied)
                    tint.fill(Qt.GlobalColor.transparent)
                    tp = QPainter(tint)
                    tp.setCompositionMode(
                        QPainter.CompositionMode.CompositionMode_Source,
                    )
                    tp.drawImage(0, 0, stamp)
                    tp.setCompositionMode(
                        QPainter.CompositionMode.CompositionMode_SourceIn,
                    )
                    tp.fillRect(tint.rect(), QColor(255, 60, 60))
                    tp.end()
                    painter.drawImage(stamp_rect, tint)
                else:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(255, 60, 60, 115))
                    painter.drawEllipse(QPointF(mx, my), radius, radius)
                painter.restore()
                # Dashed red outline keeps the cursor visible when the
                # channel is empty (stamp invisible against transparent).
                pen = QPen(QColor(255, 80, 80), 1.5)
                pen.setCosmetic(True)
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.save()
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(mx, my), radius, radius)
                painter.restore()
            else:
                # Draw mode: tint the stamp with the active channel's
                # colour (or white when no channel yet) and draw at ~45 %
                # so the cursor is clearly a preview rather than a real
                # mark.  Hardness → soft brush → feathered edge.  Random
                # brush shape → organic blob silhouette.
                tint_color = (
                    QColor(ch.color) if ch is not None and ch.color
                    else QColor(255, 255, 255)
                )
                painter.save()
                painter.setOpacity(0.45)
                if stamp is not None:
                    tint = QImage(stamp.size(), QImage.Format.Format_ARGB32_Premultiplied)
                    tint.fill(Qt.GlobalColor.transparent)
                    tp = QPainter(tint)
                    tp.setCompositionMode(
                        QPainter.CompositionMode.CompositionMode_Source,
                    )
                    tp.drawImage(0, 0, stamp)
                    tp.setCompositionMode(
                        QPainter.CompositionMode.CompositionMode_SourceIn,
                    )
                    tp.fillRect(tint.rect(), tint_color)
                    tp.end()
                    # Rotate around the cursor so the preview matches
                    # what a click will deposit (Alt + LMB drag sets the
                    # manual rotation).
                    if preview_angle != 0.0:
                        painter.translate(mx, my)
                        painter.rotate(preview_angle)
                        painter.translate(-mx, -my)
                    painter.drawImage(stamp_rect, tint)
                painter.restore()

                # Thin outline keeps cursor readable against the canvas.
                painter.setBrush(Qt.BrushStyle.NoBrush)
                pen_outer = QPen(QColor(0, 0, 0, 160), 1.5 * inv_scale)
                painter.setPen(pen_outer)
                painter.drawEllipse(QPointF(mx, my), radius, radius)
                pen_inner = QPen(QColor(255, 255, 255, 180), 0.8 * inv_scale)
                painter.setPen(pen_inner)
                painter.drawEllipse(QPointF(mx, my), radius, radius)

        # Shift+click preview: dashed line from last stroke end to cursor.
        if (
            self._shift_held
            and self._last_stroke_end is not None
            and self._last_mouse_world is not None
            and not self._is_drawing
            and self._drag_param is None
        ):
            sx, sy = self._last_stroke_end.x(), self._last_stroke_end.y()
            mx2, my2 = self._last_mouse_world.x(), self._last_mouse_world.y()

            # Outer shadow line for readability.
            pen_shadow = QPen(QColor(0, 0, 0, 160), 3.0 * inv_scale)
            pen_shadow.setStyle(Qt.PenStyle.DashLine)
            pen_shadow.setCosmetic(True)
            painter.setPen(pen_shadow)
            painter.drawLine(QPointF(sx, sy), QPointF(mx2, my2))

            # White dashed line on top.
            pen_line = QPen(QColor(255, 255, 255, 220), 1.5 * inv_scale)
            pen_line.setStyle(Qt.PenStyle.DashLine)
            pen_line.setCosmetic(True)
            painter.setPen(pen_line)
            painter.drawLine(QPointF(sx, sy), QPointF(mx2, my2))

            # Small dot at the start point.
            r = 3.5 * inv_scale
            painter.setBrush(QColor(255, 255, 255, 220))
            pen_dot = QPen(QColor(0, 0, 0, 160), 1.5 * inv_scale)
            painter.setPen(pen_dot)
            painter.drawEllipse(QPointF(sx, sy), r, r)

    def _paint_scatter_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout,
        inv_scale: float,
    ) -> None:
        """Render the Scatter-mode region + preview stamp positions:
          * Lasso sub-mode: dashed cyan polyline / closed polygon.
          * Hex-select sub-mode: cyan semi-opaque fill per selected hex.
          * Preview stamp positions: small cyan dots at every computed
            scatter point so the user sees exactly what Apply will paint.
        """
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1. Lasso polyline (in progress) or closed polygon (after release).
        if self.scatter_region_mode == "lasso":
            if self._lasso_points and self._lasso_path is None:
                pen = QPen(QColor(0, 180, 220, 230), 1.6 * inv_scale)
                pen.setStyle(Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for i in range(len(self._lasso_points) - 1):
                    painter.drawLine(
                        self._lasso_points[i], self._lasso_points[i + 1],
                    )
            elif self._lasso_path is not None:
                pen = QPen(QColor(0, 180, 220, 230), 1.8 * inv_scale)
                pen.setStyle(Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(QColor(0, 180, 220, 35))
                painter.drawPath(self._lasso_path)

        # 2. Hex selection overlay.
        elif self.scatter_region_mode == "hex":
            if self._scatter_hexes and layout is not None:
                painter.setPen(QPen(QColor(0, 180, 220, 230), 1.4 * inv_scale))
                painter.setBrush(QColor(0, 180, 220, 55))
                for h in self._scatter_hexes:
                    corners = hex_corners(layout, h)
                    poly = QPolygonF([QPointF(x, y) for x, y in corners])
                    painter.drawPolygon(poly)

        # 2b. Path region overlay.
        elif self.scatter_region_mode == "path":
            # While dragging: raw polyline (no smoothing yet).
            if self._scatter_path_raw and self._scatter_path_qpath is None:
                pen = QPen(QColor(0, 180, 220, 230), 1.6 * inv_scale)
                pen.setStyle(Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for i in range(len(self._scatter_path_raw) - 1):
                    painter.drawLine(
                        self._scatter_path_raw[i],
                        self._scatter_path_raw[i + 1],
                    )
            elif self._scatter_path_qpath is not None:
                # Committed path: show both the smooth centreline AND a
                # translucent width band so the user sees the jitter range.
                w = max(0.0, float(self.scatter_path_width))
                if w > 0.0:
                    band_pen = QPen(QColor(0, 180, 220, 55), w)
                    band_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    band_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(band_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(self._scatter_path_qpath)
                line_pen = QPen(QColor(0, 180, 220, 230), 1.8 * inv_scale)
                line_pen.setStyle(Qt.PenStyle.DashLine)
                line_pen.setCosmetic(True)
                painter.setPen(line_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(self._scatter_path_qpath)

        # 3. Preview stamp positions.
        if self._scatter_preview:
            r = max(2.0, 2.5 * inv_scale)
            painter.setPen(QPen(QColor(0, 0, 0, 200), 1.0 * inv_scale))
            painter.setBrush(QColor(255, 220, 0, 230))
            for pt in self._scatter_preview:
                painter.drawEllipse(pt, r, r)

        painter.restore()
