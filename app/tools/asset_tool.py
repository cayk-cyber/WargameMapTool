"""Asset tool - place, move, rotate, scale assets."""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QPainterPath,
    QPen, QPixmap, QTransform,
)
from PySide6.QtGui import QPolygonF

from app.commands.asset_commands import (
    MoveAssetCommand,
    PaintMaskCommand,
    PlaceAssetCommand,
    RemoveAssetCommand,
    TransformAssetCommand,
)
from app.commands.command import CompoundCommand
from app.commands.command_stack import CommandStack
from app.hex.hex_math import (
    Hex,
    Layout,
    hex_corner_offset,
    hex_corners,
    hex_distance,
    hex_to_pixel,
    pixel_to_hex,
)
from app.layers.asset_layer import AssetLayer
from app.models.asset_object import AssetObject
from app.models.project import Project
from app.tools.base_tool import Tool

# Handle size in screen pixels (constant regardless of zoom)
_HANDLE_SCREEN_PX = 6.0
# Distance of rotation handle above asset (in screen pixels)
_ROT_HANDLE_OFFSET_PX = 25.0
# Hit radius for handle detection (screen pixels)
_HANDLE_HIT_RADIUS_PX = 10.0


class AssetTool(Tool):
    # Clipboard shared by all AssetTool instances (persists across tool switches)
    _clipboard: AssetObject | None = None

    def __init__(self, project: Project, command_stack: CommandStack):
        self._project = project
        self._command_stack = command_stack
        self.snap_to_hex: bool = True
        self.draw_over_grid: bool = False
        self.mode: str = "place"  # "place", "select", "erase", or "scatter"
        self.placement_radius: int = 0
        self.placement_scale: float = 1.0
        self.random_size: bool = False
        self.random_size_min: float = 0.5
        self.random_size_max: float = 1.5
        self.placement_rotation: float = 0.0
        self.random_rotation: bool = False
        self.rasterize: bool = False
        self.rasterize_mode: str = "edge"  # "edge" or "corner"
        self.rasterize_fixed: bool = False
        self.rasterize_fixed_pct: int = 50  # 0-100%
        self.randomize_assets: bool = False
        self._random_pool: list[str] = []
        # Per-asset weight used when randomize_assets picks from the pool.
        # Missing paths default to 1.0 (equal weight).  Edited via the
        # "Abundance" dialog in the Asset options panel.
        self.asset_abundance: dict[str, float] = {}

        # ---- Scatter mode state ----------------------------------------
        # Scatter lets the user define a region (freehand lasso OR hex
        # selection) and place MANY assets in one undoable batch.  UI/UX
        # mirrors the Draw-layer's Scatter mode; only the per-stamp
        # payload differs (an AssetObject instead of a mask stamp).
        self.scatter_region_mode: str = "lasso"   # "lasso" | "hex" | "path"
        self.scatter_count_mode: str = "count"    # "count" | "density"
        self.scatter_count: int = 50
        self.scatter_density: float = 1.0
        self.scatter_regularity: float = 0.0
        self.scatter_distribution: float = 0.0
        # When True, scatter rejects any candidate whose VISIBLE pixels
        # (alpha > 0) would overlap a previously placed asset in the
        # same batch.  Transparent outer regions may still overlap.
        # Expensive: each candidate triggers an alpha-mask overlap test.
        self.scatter_prevent_pixel_overlap: bool = False
        # Path region: freehand line; stamps placed along the centreline
        # with optional perpendicular jitter.  Same sampling as the
        # Draw-layer path region but produces AssetObject placements.
        self.scatter_path_width: float = 10.0
        self.scatter_path_smoothness: float = 0.5
        self.scatter_path_density: float = 5.0
        # Along-centreline jitter: fraction of the per-slice length by
        # which each asset is offset forward/backward along the path.
        # 0 = exact arc-length sample points, 1 = assets can shift up
        # to half a slice in either direction — matches Draw-tool.
        self.scatter_path_along_jitter: float = 0.0
        self._scatter_path_raw: list[QPointF] = []
        self._scatter_path_qpath: QPainterPath | None = None

        # ---- Hex Mode state ------------------------------------------
        # Separate top-level mode (self.mode == "hex").  The user picks
        # one or more hexes, defines how many assets land per hex (plus
        # an optional "chance-of-variance" tweak), and commits — placing
        # all assets as ONE undoable batch.  Visually and interaction-
        # wise identical to Scatter's hex-select sub-mode; reuses
        # ``_scatter_hexes`` / ``_scatter_preview`` /
        # ``_scatter_preview_meta`` / ``scatter_commit`` / the floating
        # Apply/Abort bar — modes are mutually exclusive so sharing is
        # safe.  Position sampling is per-hex and respects the asset's
        # visible-pixel alpha footprint vs the hex polygon (transparent
        # borders may overlap the edge; opaque pixels must stay inside).
        self.hex_assets_per_hex: int = 1
        # Max ADDITION on top of the base count (0 = no variance).  Delta
        # is positive-only — the user controls how many "+N" slots exist
        # and the per-slot chance below decides which one (if any) fires.
        self.hex_count_delta: int = 0
        # Per-step addition chances in 0..100 %.  Length == hex_count_delta.
        # Mutually exclusive outcomes: chance[0] = chance for +1,
        # chance[1] = chance for +2, …  Sum must be ≤ 100 (excess is
        # silently clipped at sampling time).  "Nothing happens" (base
        # count only) takes the remaining probability.
        self.hex_count_step_chances: list[float] = []
        # path -> (base_scale, variance_minus_pct, variance_plus_pct)
        # where each variance is 0..100 % OF the base.  Takes precedence
        # over the Place-group's placement_scale + random_size range
        # when the placed asset's path matches.  Asymmetric +/− variance
        # lets the user bias the roll toward shrinking or growing.
        self.hex_per_asset_sizes: dict[str, tuple[float, float, float]] = {}
        # path -> "base" | "addition" | "both" (default when missing).
        # Controls which "slot" of the per-hex count an asset is eligible
        # for.  Base = only the fixed "Assets per Hex" count.  Addition
        # = only the +N variance extras.  Both = both slots.  Empty role
        # pools produce fewer assets (strict — no cross-role fallback).
        self.hex_per_asset_roles: dict[str, str] = {}
        # When True, Hex-Mode rejects any candidate whose VISIBLE pixels
        # (alpha > 0) would overlap a previously placed asset INSIDE the
        # same hex.  Transparent outer regions may still overlap, same
        # semantics as Scatter's Prevent Pixel Overlap.  Occupancy is
        # per-hex (resets at the start of each hex).
        self.hex_prevent_pixel_overlap: bool = False
        # Lasso in-progress: points accumulated while LMB is held.
        self._lasso_points: list[QPointF] = []
        self._lasso_path: QPainterPath | None = None
        # Hex selection set (world coord-independent) for "hex" sub-mode.
        self._scatter_hexes: set = set()
        # Preview stamp positions (world coords) — populated after region
        # change / slider change, drawn as dots in paint_overlay.
        self._scatter_preview: list[QPointF] = []
        # Cached layout from paint_overlay (hex sub-mode needs it to
        # convert hex coords to polygons for the region path).
        self._layout = None
        # Callback invoked when the preview stamp set changes — Options
        # panel uses it to enable/disable its Apply button.
        self._scatter_changed_cb = None
        # Callback invoked when ANY region data is added or fully cleared
        # — MainWindow uses it to toggle the floating Apply/Abort bar.
        self._scatter_region_changed_cb = None
        self._selected_asset: AssetObject | None = None
        self._pending_image_path: str | None = None
        self._pending_pixmap: QPixmap | None = None
        # Pre-rolled random samples so hover preview and actual click
        # use the SAME values (true WYSIWYG for random_size /
        # random_rotation).  None = fresh sample needed.  Consumed on
        # mouse_press, re-rolled for the next placement.
        self._pending_scale_sample: float | None = None
        self._pending_rotation_sample: float | None = None
        self._last_world_pos: QPointF = QPointF(0, 0)
        # Mode toggles (E = erase, V = select).  Remembering the non-toggled
        # mode lets a second press of the same key go back where we came from.
        self._pre_erase_mode: str = "place"
        self._pre_select_mode: str = "place"
        self._mode_changed_cb = None  # type: ignore[assignment]

        # Drag state
        self._interaction: str | None = None  # "move", "scale", "rotate"
        self._drag_start_x = 0.0
        self._drag_start_y = 0.0
        self._drag_asset_start_x = 0.0
        self._drag_asset_start_y = 0.0

        # Scale drag state
        self._scale_initial: float = 1.0
        self._scale_initial_dist: float = 1.0

        # Rotate drag state
        self._rotate_initial: float = 0.0
        self._rotate_initial_angle: float = 0.0

        # Modifier+drag adjustment state (place mode)
        # "scale" = Ctrl+drag vertical, "rotation" = Alt+drag horizontal
        self._adjust_dragging: bool = False
        self._adjust_type: str = ""  # "scale" or "rotation"
        self._adjust_screen_start_x: float = 0.0
        self._adjust_screen_start_y: float = 0.0
        self._adjust_initial_scale: float = 1.0
        self._adjust_initial_rotation: float = 0.0
        self._adjust_preview_pos: tuple[float, float] | None = None

        # Callback for UI sync after modifier+drag adjustment
        self._on_placement_changed: callable | None = None

        # Selection change callback
        self.on_selection_changed = None

        # Auto-Text: after placing a single asset, fire this callback with (x, y)
        # so the options panel can prompt for a label and place it in a TextLayer.
        self.auto_text_enabled: bool = False
        # When True (default), the auto-placed text follows the cursor
        # and the user confirms its position with a left click — the
        # Y-offset is only used as the INITIAL anchor.  When False, the
        # text snaps straight to (asset_x, asset_y + y_offset) without
        # a cursor-follow step — a single click places both asset and
        # text at once.
        self.auto_text_free_placement: bool = True
        self.on_auto_text_place = None  # Callable[[float, float], None] | None

        # Auto-Text cursor-follow state: after the label dialog accepts,
        # the freshly-placed TextObject tracks the cursor until the user
        # left-clicks (confirm new position) or right-clicks / Esc
        # (cancel = leave at default asset-anchor position).  No new
        # asset is placed while follow-mode is active — the next click
        # just confirms / cancels the text position.
        self._auto_text_follow_obj = None  # TextObject | None
        self._auto_text_follow_layer = None  # TextLayer | None
        self._auto_text_follow_anchor: tuple[float, float] | None = None

        # Cached inverse zoom scale (updated each paint_overlay call)
        self._cached_inv_scale: float = 1.0

        # Erase mode state
        self.erase_brush_size: float = 20.0
        self.erase_hardness: float = 1.0  # 1.0 = hard circle, 0.0 = soft radial fade
        self._erase_stroke_active: bool = False
        self._erase_pre_snapshot = None  # QImage snapshot before stroke
        self._last_erase_pos: QPointF | None = None

        # Erase size drag state (Alt+drag vertical)
        self._erase_size_dragging: bool = False
        self._erase_size_start_y: float = 0.0
        self._erase_size_initial: float = 20.0
        self._on_erase_size_changed = None  # Callable[[float], None] | None

        # Restore stroke state (Ctrl+drag in erase mode)
        self._restore_stroke_active: bool = False
        self._restore_pre_snapshot = None  # QImage snapshot before restore
        self._last_restore_pos: QPointF | None = None
        self._shift_held_in_erase: bool = False

        # Mask visualization overlay cache
        self._mask_overlay_image: QImage | None = None
        self._mask_overlay_version: int = -1  # mismatch forces first build

    def reset_to_defaults(self) -> None:
        """Reset all user-facing settings to constructor defaults."""
        self.snap_to_hex = True
        self.draw_over_grid = False
        self.mode = "place"
        self.placement_radius = 0
        self.placement_scale = 1.0
        self.random_size = False
        self.random_size_min = 0.5
        self.random_size_max = 1.5
        self.placement_rotation = 0.0
        self.random_rotation = False
        self.rasterize = False
        self.rasterize_mode = "edge"
        self.rasterize_fixed = False
        self.rasterize_fixed_pct = 50
        self.randomize_assets = False
        self._random_pool = []
        self.asset_abundance = {}
        self.scatter_region_mode = "lasso"
        self.scatter_count_mode = "count"
        self.scatter_count = 50
        self.scatter_density = 1.0
        self.scatter_regularity = 0.0
        self.scatter_distribution = 0.0
        self.scatter_prevent_pixel_overlap = False
        self.scatter_path_width = 10.0
        self.scatter_path_smoothness = 0.5
        self.scatter_path_density = 5.0
        self.scatter_path_along_jitter = 0.0
        self._scatter_path_raw = []
        self._scatter_path_qpath = None
        self.hex_assets_per_hex = 1
        self.hex_count_delta = 0
        self.hex_count_step_chances = []
        self.hex_per_asset_sizes = {}
        self.hex_per_asset_roles = {}
        self.hex_prevent_pixel_overlap = False
        self._lasso_points = []
        self._lasso_path = None
        self._scatter_hexes = set()
        self._scatter_preview = []
        self.auto_text_enabled = False
        self.auto_text_free_placement = True
        self._selected_asset = None
        self._interaction = None
        self._adjust_dragging = False
        self._adjust_type = ""
        self._adjust_preview_pos = None
        self._restore_stroke_active = False
        self._restore_pre_snapshot = None
        self._last_restore_pos = None
        self._shift_held_in_erase = False
        self._mask_overlay_image = None
        self._mask_overlay_version = -1

    @property
    def name(self) -> str:
        return "Asset"

    @property
    def cursor(self) -> Qt.CursorShape:
        if self.mode == "erase":
            return Qt.CursorShape.CrossCursor
        # Scatter + Hex Mode both use click-to-select hexes / draw
        # lassos — a crosshair matches the Draw-tool scatter UX and
        # makes the hit point pixel-exact.
        if self.mode in ("scatter", "hex"):
            return Qt.CursorShape.CrossCursor
        if self._pending_image_path:
            return Qt.CursorShape.CrossCursor
        return Qt.CursorShape.ArrowCursor

    @property
    def selected_asset(self) -> AssetObject | None:
        return self._selected_asset

    def _get_active_asset_layer(self) -> AssetLayer | None:
        layer = self._project.layer_stack.active_layer
        if isinstance(layer, AssetLayer):
            return layer
        return None

    def _notify_selection(self) -> None:
        """Notify listener that the selected asset changed."""
        if self.on_selection_changed:
            self.on_selection_changed(self._selected_asset)

    def set_pending_image(self, path: str) -> None:
        self._pending_image_path = path
        self._pending_pixmap = QPixmap(path) if path else None
        self._selected_asset = None

    def set_random_pool(self, paths: list[str]) -> None:
        """Set the random asset pool and pick first random image."""
        self._random_pool = list(paths)
        if self._random_pool:
            self._pick_random_image()
        else:
            self._pending_image_path = None
            self._pending_pixmap = None

    def _ensure_pending_random_samples(self) -> None:
        """Make sure pre-rolled random samples exist for the NEXT
        placement.  Called from paint_overlay so the hover preview
        matches exactly what mouse_press will emit."""
        if self.random_size and self._pending_scale_sample is None:
            lo = min(self.random_size_min, self.random_size_max)
            hi = max(self.random_size_min, self.random_size_max)
            self._pending_scale_sample = random.uniform(lo, hi)
        if not self.random_size:
            self._pending_scale_sample = None
        if self.random_rotation and self._pending_rotation_sample is None:
            self._pending_rotation_sample = random.uniform(0.0, 360.0)
        if not self.random_rotation:
            self._pending_rotation_sample = None

    def _consume_pending_random_samples(self) -> tuple[float, float]:
        """Return (scale, rotation) for the current placement.  Pulls
        pre-rolled samples when the respective random flag is ON, else
        the fixed slider values.  Resets the pre-rolls so the NEXT
        placement gets a fresh random."""
        if self.random_size:
            self._ensure_pending_random_samples()
            scale = float(self._pending_scale_sample)
            self._pending_scale_sample = None
        else:
            scale = self.placement_scale
        if self.random_rotation:
            self._ensure_pending_random_samples()
            rotation = float(self._pending_rotation_sample)
            self._pending_rotation_sample = None
        else:
            rotation = self.placement_rotation
        return scale, rotation

    def _pick_random_image(self) -> None:
        """Pick a random image from the pool and set as pending.

        Honours per-asset ``self.asset_abundance`` weights (default 1.0
        per entry).  When all weights are equal this reduces to a plain
        uniform choice."""
        if not self._random_pool:
            return
        path = self._weighted_random_pick()
        self._pending_image_path = path
        self._pending_pixmap = QPixmap(path) if path else None

    def _weighted_random_pick(self) -> str:
        """Return one random pool entry using ``asset_abundance`` weights.
        Falls back to uniform choice when weights sum to 0 / are missing."""
        if not self._random_pool:
            return ""
        weights = [
            max(0.0, float(self.asset_abundance.get(p, 1.0)))
            for p in self._random_pool
        ]
        total = sum(weights)
        if total <= 0.0:
            return random.choice(self._random_pool)
        r = random.random() * total
        acc = 0.0
        for path, w in zip(self._random_pool, weights):
            acc += w
            if r <= acc:
                return path
        return self._random_pool[-1]

    # ------------------------------------------------------------------
    # Scatter mode
    # ------------------------------------------------------------------
    #
    # Scatter mirrors the Draw-layer's Scatter workflow 1:1: define a
    # region (lasso OR hex selection), tune Count / Density / Regularity
    # / Distribution sliders, then Apply to place one AssetObject per
    # computed preview point in a single undoable batch.  Place-mode
    # settings (scale, rotation, opacity via AssetObject default, random
    # size, random rotation, randomize_assets with asset_abundance
    # weights) are honoured.  Ignored on purpose: snap_to_hex, rasterize,
    # placement_radius, auto_text.

    def scatter_has_region(self) -> bool:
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
        """Discard the current region + preview."""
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
        self._scatter_preview_meta = []
        if changed:
            self._scatter_notify_changed()

    def _scatter_region_polygon(self) -> QPainterPath | None:
        """Return the current region as a QPainterPath, or None."""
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

    # ---- Path region helpers (identical sampling to draw_tool) ---------

    @staticmethod
    def _dp_point_line_dist(
        px: float, py: float, ax: float, ay: float, bx: float, by: float,
    ) -> float:
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        if ll == 0.0:
            return math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
        return math.hypot(px - (ax + t * dx), py - (ay + t * dy))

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
            d = AssetTool._dp_point_line_dist(
                points[i][0], points[i][1], ax, ay, bx, by,
            )
            if d > dmax:
                dmax = d
                index = i
        if dmax > epsilon:
            left = AssetTool._douglas_peucker(points[: index + 1], epsilon)
            right = AssetTool._douglas_peucker(points[index:], epsilon)
            return left[:-1] + right
        return [points[0], points[-1]]

    @staticmethod
    def _build_smoothed_path(
        points: list[tuple[float, float]], smoothness: float,
    ) -> QPainterPath:
        path = QPainterPath()
        if len(points) < 2:
            return path
        if smoothness <= 0.01:
            path.moveTo(QPointF(points[0][0], points[0][1]))
            for x, y in points[1:]:
                path.lineTo(QPointF(x, y))
            return path
        pts = [points[0], *points, points[-1]]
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
        if len(self._scatter_path_raw) < 2:
            self._scatter_path_qpath = None
            return
        raw = [(p.x(), p.y()) for p in self._scatter_path_raw]
        epsilon = max(0.0, min(1.0, self.scatter_path_smoothness)) * 15.0
        simplified = self._douglas_peucker(raw, epsilon)
        self._scatter_path_qpath = self._build_smoothed_path(
            simplified, self.scatter_path_smoothness,
        )

    def _scatter_recompute_path_preview(self) -> None:
        """Sample stamp positions along the smoothed path with optional
        perpendicular jitter.  Also populates ``_scatter_preview_meta``
        with per-stamp (scale, rotation, image_path) so Apply places
        exactly what the preview showed."""
        self._scatter_preview_meta = []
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

        rng = random.Random()
        half_w = max(0.0, float(self.scatter_path_width)) * 0.5
        regularity = max(0.0, min(1.0, float(self.scatter_regularity)))
        along = max(0.0, min(1.0, float(self.scatter_path_along_jitter)))
        slice_t = 1.0 / n_target
        along_half_t = 0.5 * slice_t * along
        ideal_r = length / max(1, n_target)
        min_dist = regularity * ideal_r
        min_dist_sq = min_dist * min_dist

        use_random_pool = bool(self.randomize_assets and self._random_pool)

        def _sample_for_candidate() -> tuple[str, float, float]:
            if use_random_pool:
                path = self._weighted_random_pick()
            else:
                path = self._pending_image_path or ""
            scale = (
                rng.uniform(self.random_size_min, self.random_size_max)
                if self.random_size else self.placement_scale
            )
            rotation = (
                rng.uniform(0.0, 360.0) if self.random_rotation
                else self.placement_rotation
            )
            return path, scale, rotation

        accepted: list[tuple[float, float, float, float, str]] = []
        for i in range(n_target):
            t_center = (i + 0.5) / n_target
            if along_half_t > 0.0:
                t = max(0.0, min(1.0, t_center + rng.uniform(
                    -along_half_t, along_half_t,
                )))
            else:
                t = t_center
            pt = qp.pointAtPercent(t)
            ang = math.radians(qp.angleAtPercent(t))
            nx = -math.sin(ang)
            ny = -math.cos(ang)
            jitter = rng.uniform(-half_w, half_w) if half_w > 0.0 else 0.0
            x = pt.x() + nx * jitter
            y = pt.y() + ny * jitter
            if min_dist_sq > 0.0:
                too_close = False
                for ax, ay, _s, _r, _p in accepted:
                    ddx = ax - x
                    ddy = ay - y
                    if ddx * ddx + ddy * ddy < min_dist_sq:
                        too_close = True
                        break
                if too_close:
                    continue
            path, scale, rotation = _sample_for_candidate()
            accepted.append((x, y, scale, rotation, path))

        self._scatter_preview = [QPointF(x, y) for (x, y, _s, _r, _p) in accepted]
        self._scatter_preview_meta = [
            (s, r, p) for (_x, _y, s, r, p) in accepted
        ]
        self._scatter_notify_changed()

    def _scatter_recompute_preview(self) -> None:
        """Re-sample preview stamp positions from the current region +
        sliders.  Fires the changed callback on every outcome (including
        empty)."""
        self._scatter_preview = []

        # Path region uses arc-length sampling instead of area rejection.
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
        n_target = min(n_target, 5000)

        bb = region.boundingRect()
        rng = random.Random()
        regularity = max(0.0, min(1.0, float(self.scatter_regularity)))
        distribution = max(0.0, min(1.0, float(self.scatter_distribution)))
        ideal_r = math.sqrt(area / max(1, n_target))
        min_dist = regularity * ideal_r
        min_dist_sq = min_dist * min_dist

        cx = bb.center().x()
        cy = bb.center().y()
        r_max = max(1e-6, math.hypot(bb.width() * 0.5, bb.height() * 0.5))

        # Pixel-overlap guard state.  When the checkbox is on we build a
        # rolling boolean "occupancy" mask covering the region bounding
        # box; each accepted stamp OR-s its alpha footprint into this
        # mask.  A candidate is rejected if its own footprint intersects
        # the occupancy anywhere — "visible pixels (alpha > 0) must not
        # touch".  Transparent asset borders may still overlap.
        prevent_overlap = bool(self.scatter_prevent_pixel_overlap)
        try:
            import numpy as _np  # local — the rest of Scatter has no numpy dep.
        except Exception:
            _np = None
            prevent_overlap = False
        use_random_pool = bool(self.randomize_assets and self._random_pool)
        occ = None
        occ_shape = (0, 0)
        if prevent_overlap:
            occ_w = max(1, int(math.ceil(bb.width())))
            occ_h = max(1, int(math.ceil(bb.height())))
            occ_shape = (occ_h, occ_w)
            occ = _np.zeros(occ_shape, dtype=_np.bool_)

        # Cache per-image base alpha-mask so repeated picks of the same
        # asset don't reopen the file.  Keyed by image_path only;
        # rotation/scale are applied per-candidate via QImage.scaled.
        base_alpha_cache: dict[str, _np.ndarray | None] = {} if _np else {}

        def _base_alpha_mask(path: str):
            if not path:
                return None
            if path in base_alpha_cache:
                return base_alpha_cache[path]
            pm = QPixmap(path)
            if pm.isNull():
                base_alpha_cache[path] = None
                return None
            img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            w, h = img.width(), img.height()
            ptr = img.constBits()
            raw = _np.frombuffer(ptr, dtype=_np.uint8, count=h * img.bytesPerLine())
            # ARGB32 in Qt is actually 0xAARRGGBB, little-endian in memory
            # as [B, G, R, A].  Alpha channel is index 3.
            alpha = raw.reshape(h, img.bytesPerLine())[:, : w * 4].reshape(h, w, 4)[:, :, 3]
            mask = alpha > 0
            base_alpha_cache[path] = mask
            return mask

        def _candidate_mask_and_rect(
            path: str, cx_w: float, cy_w: float, scale: float, rotation: float,
        ):
            """Return (bool_mask, (x0, y0, w, h)) of the asset placed at
            (cx_w, cy_w) in occupancy pixel coords, OR (None, None).
            Rotation is applied via QTransform; scale via post-rotate
            scaling of the alpha footprint."""
            base = _base_alpha_mask(path)
            if base is None:
                return None, None
            h0, w0 = base.shape
            # Build a transformed QImage of just the alpha so we can
            # reuse QImage's smooth/fast rotate+scale, then read alpha
            # back into numpy.
            src = QImage(w0, h0, QImage.Format.Format_ARGB32_Premultiplied)
            src.fill(Qt.GlobalColor.transparent)
            # Fill white + alpha=mask so the transform preserves alpha.
            # Fastest path: just write a uint32 buffer from the bool mask.
            rgba = _np.zeros((h0, w0, 4), dtype=_np.uint8)
            rgba[..., :3] = 255  # white (doesn't matter — only alpha used)
            rgba[..., 3] = _np.where(base, 255, 0)
            src = QImage(
                rgba.tobytes(), w0, h0, w0 * 4,
                QImage.Format.Format_ARGB32,
            ).copy()  # copy because tobytes() is temporary
            xf = QTransform()
            xf.scale(scale, scale)
            xf.rotate(rotation)
            warped = src.transformed(
                xf, Qt.TransformationMode.FastTransformation,
            )
            if warped.isNull() or warped.width() == 0 or warped.height() == 0:
                return None, None
            ww, wh = warped.width(), warped.height()
            wptr = warped.constBits()
            wraw = _np.frombuffer(wptr, dtype=_np.uint8, count=wh * warped.bytesPerLine())
            walpha = wraw.reshape(wh, warped.bytesPerLine())[:, : ww * 4].reshape(wh, ww, 4)[:, :, 3]
            wmask = walpha > 0
            # Position: centre the warped mask at (cx_w, cy_w) in world,
            # then shift into occupancy coords (origin = bb.topLeft()).
            px0 = int(round(cx_w - ww * 0.5 - bb.left()))
            py0 = int(round(cy_w - wh * 0.5 - bb.top()))
            return wmask, (px0, py0, ww, wh)

        def _overlaps_and_blit(wmask, rect) -> bool:
            """True = overlap found, caller rejects.  False = no overlap,
            blits the mask into occupancy as a side-effect."""
            if occ is None or wmask is None or rect is None:
                return False
            px0, py0, ww, wh = rect
            oh, ow = occ_shape
            # Intersect [px0..px0+ww, py0..py0+wh] with occupancy bounds.
            x0 = max(0, px0)
            y0 = max(0, py0)
            x1 = min(ow, px0 + ww)
            y1 = min(oh, py0 + wh)
            if x0 >= x1 or y0 >= y1:
                return False  # entirely outside — no risk
            sx0 = x0 - px0
            sy0 = y0 - py0
            sub = wmask[sy0: sy0 + (y1 - y0), sx0: sx0 + (x1 - x0)]
            region_slice = occ[y0:y1, x0:x1]
            if bool((sub & region_slice).any()):
                return True
            region_slice |= sub
            return False

        def _sample_for_candidate() -> tuple[str, float, float]:
            if use_random_pool:
                path = self._weighted_random_pick()
            else:
                path = self._pending_image_path or ""
            scale = (
                rng.uniform(self.random_size_min, self.random_size_max)
                if self.random_size else self.placement_scale
            )
            rotation = (
                rng.uniform(0.0, 360.0) if self.random_rotation
                else self.placement_rotation
            )
            return path, scale, rotation

        accepted: list[tuple[float, float, float, float, str]] = []
        # (x, y, scale, rotation, image_path)
        attempts = 0
        max_attempts = int(n_target * 50 * (1.0 + 3.0 * distribution))
        if prevent_overlap:
            max_attempts *= 2  # overlap rejection eats candidates fast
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
                for ax, ay, _s, _r, _p in accepted:
                    dx = ax - x
                    dy = ay - y
                    if dx * dx + dy * dy < min_dist_sq:
                        too_close = True
                        break
                if too_close:
                    continue
            path, scale, rotation = _sample_for_candidate()
            if prevent_overlap:
                wmask, rect = _candidate_mask_and_rect(
                    path, x, y, scale, rotation,
                )
                if _overlaps_and_blit(wmask, rect):
                    continue
            accepted.append((x, y, scale, rotation, path))

        self._scatter_preview = [QPointF(x, y) for (x, y, _s, _r, _p) in accepted]
        # Keep the per-stamp samples around so scatter_commit uses the
        # EXACT same scale / rotation / image_path the overlap check +
        # preview saw — true WYSIWYG for the Scatter batch.
        self._scatter_preview_meta: list[tuple[float, float, str]] = [
            (s, r, p) for (_x, _y, s, r, p) in accepted
        ]
        self._scatter_notify_changed()

    def scatter_commit(self) -> None:
        """Place one AssetObject per preview point in a single undoable
        CompoundCommand.  Each stamp picks:
          * image path: active single asset OR weighted-random pick from
            the randomize pool
          * scale: ``placement_scale`` or random in [min, max] if
            ``random_size``
          * rotation: ``placement_rotation`` or uniform random if
            ``random_rotation``
        Snap, raster, radius and auto-text are deliberately ignored in
        Scatter mode."""
        if not self._scatter_preview:
            return
        layer = self._get_active_asset_layer()
        if layer is None:
            return
        # Need SOME asset source — either a single pending asset or a
        # non-empty randomize pool.
        use_random_pool = bool(self.randomize_assets and self._random_pool)
        if not use_random_pool and not self._pending_image_path:
            return

        cmds: list = []
        # Use the per-stamp meta captured during preview so what the
        # user saw is what gets placed — scale / rotation / image_path
        # are NOT re-sampled here.  Falls back to the live sampling path
        # when meta is missing (e.g. older code path still populates
        # only _scatter_preview).
        meta = getattr(self, "_scatter_preview_meta", None) or []
        for i, pt in enumerate(self._scatter_preview):
            if i < len(meta):
                img_path, scale, rotation = meta[i][2], meta[i][0], meta[i][1]
            else:
                if use_random_pool:
                    img_path = self._weighted_random_pick()
                else:
                    img_path = self._pending_image_path
                scale = (
                    random.uniform(self.random_size_min, self.random_size_max)
                    if self.random_size else self.placement_scale
                )
                rotation = (
                    random.uniform(0, 360) if self.random_rotation
                    else self.placement_rotation
                )
            if not img_path:
                continue
            asset = AssetObject(
                image_path=img_path,
                x=pt.x(), y=pt.y(),
                scale=scale, rotation=rotation,
                snap_to_hex=False,
                draw_over_grid=self.draw_over_grid,
            )
            cmds.append(PlaceAssetCommand(layer, asset))

        if not cmds:
            return
        compound = CompoundCommand(description=f"Scatter {len(cmds)} assets")
        for c in cmds:
            compound.add(c)
        self._command_stack.execute(compound)
        # Clear region + preview after a successful commit — mirrors the
        # Draw-layer behaviour the user asked for.
        self.scatter_clear()

    def _scatter_mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        if self.scatter_region_mode == "lasso":
            if event.button() == Qt.MouseButton.LeftButton:
                self._lasso_points = [QPointF(world_pos)]
                self._lasso_path = None
                self._scatter_preview = []
                self._scatter_notify_changed()
            elif event.button() == Qt.MouseButton.RightButton:
                self.scatter_clear()
            return
        if self.scatter_region_mode == "path":
            if event.button() == Qt.MouseButton.LeftButton:
                self._scatter_path_raw = [QPointF(world_pos)]
                self._scatter_path_qpath = None
                self._scatter_preview = []
                self._scatter_preview_meta = []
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

    def _paint_scatter_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout,
        inv_scale: float,
    ) -> None:
        """Render the Scatter-mode region + preview positions.  Visual
        matches the Draw-layer scatter overlay."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Region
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
        elif self.scatter_region_mode == "hex":
            if self._scatter_hexes and layout is not None:
                painter.setPen(QPen(QColor(0, 180, 220, 230), 1.4 * inv_scale))
                painter.setBrush(QColor(0, 180, 220, 55))
                for h in self._scatter_hexes:
                    corners = hex_corners(layout, h)
                    poly = QPolygonF([QPointF(x, y) for x, y in corners])
                    painter.drawPolygon(poly)
        elif self.scatter_region_mode == "path":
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

        # Preview dots
        if self._scatter_preview:
            r = max(2.0, 2.5 * inv_scale)
            painter.setPen(QPen(QColor(0, 0, 0, 200), 1.0 * inv_scale))
            painter.setBrush(QColor(255, 220, 0, 230))
            for pt in self._scatter_preview:
                painter.drawEllipse(pt, r, r)

        painter.restore()

    # -------------------------------------------------------------------------
    # Hex Mode
    # -------------------------------------------------------------------------
    #
    # Hex Mode is a dedicated top-level mode (self.mode == "hex") that lets
    # the user click-select hexes and drop N assets per hex in a single
    # undoable batch.  Visually and interaction-wise it mirrors Scatter's
    # hex-select sub-region; only the sampling differs:
    #
    #   * N = hex_assets_per_hex, optionally jittered by ±hex_count_delta
    #     with probability hex_count_chance per hex
    #   * Each stamp samples a random (x, y) INSIDE the hex polygon and
    #     uses rejection sampling so the asset's visible pixels never
    #     extend past the hex edge (transparent borders are allowed)
    #   * Per-asset base scale + variance (hex_per_asset_sizes) overrides
    #     the Place-group's placement_scale / random_size when the placed
    #     asset's path matches
    #   * random_rotation + randomize_assets + abundance are all honoured
    #     (shared Place-group state)
    #
    # Reuses the Scatter machinery for selection UI + floating bar:
    # _scatter_hexes stores the selected hexes, _scatter_preview /
    # _scatter_preview_meta carry the computed stamps, scatter_commit()
    # applies them.  scatter_has_region() and the Apply/Abort bar both
    # recognise the shared state automatically.

    def _hex_pixel_bounds(
        self, layout: Layout, h: Hex,
    ) -> tuple[float, float, float, float]:
        """Return (minx, miny, maxx, maxy) of the hex polygon in world
        pixels.  Uses hex_corners for exact extents."""
        corners = hex_corners(layout, h)
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        return min(xs), min(ys), max(xs), max(ys)

    def _rasterize_hex_mask(
        self, layout: Layout, h: Hex, np_module,
    ):
        """Rasterize a hex polygon to a bool numpy mask whose shape
        matches the hex's integer pixel bounding box.  Used for the
        pixel-containment check in Hex-Mode position sampling.  Returns
        (mask, (minx, miny)) or (None, None) on failure."""
        try:
            minx, miny, maxx, maxy = self._hex_pixel_bounds(layout, h)
            w = max(1, int(math.ceil(maxx - minx)))
            hh = max(1, int(math.ceil(maxy - miny)))
            img = QImage(w, hh, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 255))
            corners = hex_corners(layout, h)
            poly = QPolygonF([
                QPointF(x - minx, y - miny) for x, y in corners
            ])
            p.drawPolygon(poly)
            p.end()
            ptr = img.constBits()
            raw = np_module.frombuffer(
                ptr, dtype=np_module.uint8,
                count=hh * img.bytesPerLine(),
            )
            alpha = raw.reshape(hh, img.bytesPerLine())[:, : w * 4]
            alpha = alpha.reshape(hh, w, 4)[:, :, 3]
            return (alpha > 0), (minx, miny)
        except Exception:
            return None, None

    def _hex_mode_recompute_preview(self) -> None:
        """Re-sample preview positions for every selected hex using the
        current Hex-Mode settings.  Fires the changed callback on every
        outcome so the floating bar updates."""
        self._scatter_preview = []
        self._scatter_preview_meta = []
        if not self._scatter_hexes or self._layout is None:
            self._scatter_notify_changed()
            return

        # Need at least one asset source (single pending OR random pool).
        use_random_pool = bool(self.randomize_assets and self._random_pool)
        if not use_random_pool and not self._pending_image_path:
            self._scatter_notify_changed()
            return

        try:
            import numpy as _np
        except Exception:
            _np = None

        rng = random.Random()
        base_n = max(0, int(self.hex_assets_per_hex))
        delta = max(0, int(self.hex_count_delta))
        # Per-step chance list: normalise length == delta.
        step_chances = [
            max(0.0, float(c)) for c in self.hex_count_step_chances
        ]
        while len(step_chances) < delta:
            step_chances.append(0.0)
        step_chances = step_chances[:delta]

        # Pre-compute the base / addition pool by role.  Default role is
        # "both".  When Randomize is off we only have ONE asset — role
        # still applies and may yank it from either slot.
        if use_random_pool:
            role_pool = list(self._random_pool)
        else:
            role_pool = [self._pending_image_path]

        def _role_for(path: str) -> str:
            return self.hex_per_asset_roles.get(path, "both")

        base_pool = [p for p in role_pool if _role_for(p) in ("base", "both")]
        add_pool = [
            p for p in role_pool if _role_for(p) in ("addition", "both")
        ]

        def _pick_from(pool: list[str]) -> str:
            """Weighted-random pick using asset_abundance when Randomize
            is on, else just the single asset."""
            if not pool:
                return ""
            if not use_random_pool:
                return pool[0]
            # Honour asset_abundance weights (same as _weighted_random_pick
            # but restricted to the role-filtered subset).
            weights = [
                max(0, int(self.asset_abundance.get(p, 1))) for p in pool
            ]
            total = sum(weights)
            if total <= 0:
                return rng.choice(pool)
            t = rng.random() * total
            acc = 0
            for path, w in zip(pool, weights):
                acc += w
                if t <= acc:
                    return path
            return pool[-1]

        base_alpha_cache: dict[str, object] = {}

        def _base_alpha(path: str):
            if not path or _np is None:
                return None
            if path in base_alpha_cache:
                return base_alpha_cache[path]
            pm = QPixmap(path)
            if pm.isNull():
                base_alpha_cache[path] = None
                return None
            qimg = pm.toImage().convertToFormat(
                QImage.Format.Format_ARGB32,
            )
            ww, hh = qimg.width(), qimg.height()
            ptr = qimg.constBits()
            raw = _np.frombuffer(
                ptr, dtype=_np.uint8,
                count=hh * qimg.bytesPerLine(),
            )
            mask = (
                raw.reshape(hh, qimg.bytesPerLine())[:, : ww * 4]
                .reshape(hh, ww, 4)[:, :, 3] > 0
            )
            base_alpha_cache[path] = mask
            return mask

        def _warp_alpha(
            path: str, cx: float, cy: float,
            scale: float, rotation: float, hex_origin,
        ):
            """Build the warped asset alpha footprint for a candidate.
            Returns (walpha, (px0, py0, ww, wh)) in hex-mask coords,
            or None when warp is empty / numpy missing / base load
            fails."""
            if _np is None or hex_origin is None:
                return None
            base = _base_alpha(path)
            if base is None:
                return None
            h0, w0 = base.shape
            src = QImage(
                w0, h0, QImage.Format.Format_ARGB32_Premultiplied,
            )
            src.fill(Qt.GlobalColor.transparent)
            rgba = _np.zeros((h0, w0, 4), dtype=_np.uint8)
            rgba[..., :3] = 255
            rgba[..., 3] = _np.where(base, 255, 0)
            src = QImage(
                rgba.tobytes(), w0, h0, w0 * 4,
                QImage.Format.Format_ARGB32,
            ).copy()
            xf = QTransform()
            xf.scale(scale, scale)
            xf.rotate(rotation)
            warped = src.transformed(
                xf, Qt.TransformationMode.FastTransformation,
            )
            if warped.isNull() or warped.width() == 0 or warped.height() == 0:
                return None
            ww, wh = warped.width(), warped.height()
            wptr = warped.constBits()
            wraw = _np.frombuffer(
                wptr, dtype=_np.uint8,
                count=wh * warped.bytesPerLine(),
            )
            walpha = (
                wraw.reshape(wh, warped.bytesPerLine())[:, : ww * 4]
                .reshape(wh, ww, 4)[:, :, 3] > 0
            )
            px0 = int(round(cx - ww * 0.5 - hex_origin[0]))
            py0 = int(round(cy - wh * 0.5 - hex_origin[1]))
            return walpha, (px0, py0, ww, wh)

        def _fits_in_hex(walpha, rect, hex_mask) -> bool:
            """Alpha-vs-hex-polygon containment check — True iff no
            opaque pixel of the warped mask sits outside the hex."""
            if walpha is None or hex_mask is None:
                return True
            px0, py0, ww, wh = rect
            mh, mw = hex_mask.shape
            x0 = max(0, px0)
            y0 = max(0, py0)
            x1 = min(mw, px0 + ww)
            y1 = min(mh, py0 + wh)
            if x0 >= x1 or y0 >= y1:
                return False  # entirely outside hex bbox
            sx0 = x0 - px0
            sy0 = y0 - py0
            sub = walpha[sy0: sy0 + (y1 - y0), sx0: sx0 + (x1 - x0)]
            allowed = hex_mask[y0:y1, x0:x1]
            if (sub & ~allowed).any():
                return False
            outside_opaque = int(walpha.sum()) - int(sub.sum())
            if outside_opaque > 0:
                return False
            return True

        def _overlaps_occupancy(walpha, rect, occupancy) -> bool:
            """True iff the warped mask intersects any opaque pixel
            already recorded in the per-hex occupancy mask."""
            if walpha is None or occupancy is None:
                return False
            px0, py0, ww, wh = rect
            oh, ow = occupancy.shape
            x0 = max(0, px0)
            y0 = max(0, py0)
            x1 = min(ow, px0 + ww)
            y1 = min(oh, py0 + wh)
            if x0 >= x1 or y0 >= y1:
                return False
            sx0 = x0 - px0
            sy0 = y0 - py0
            sub = walpha[sy0: sy0 + (y1 - y0), sx0: sx0 + (x1 - x0)]
            region = occupancy[y0:y1, x0:x1]
            return bool((sub & region).any())

        def _blit_to_occupancy(walpha, rect, occupancy) -> None:
            if walpha is None or occupancy is None:
                return
            px0, py0, ww, wh = rect
            oh, ow = occupancy.shape
            x0 = max(0, px0)
            y0 = max(0, py0)
            x1 = min(ow, px0 + ww)
            y1 = min(oh, py0 + wh)
            if x0 >= x1 or y0 >= y1:
                return
            sx0 = x0 - px0
            sy0 = y0 - py0
            sub = walpha[sy0: sy0 + (y1 - y0), sx0: sx0 + (x1 - x0)]
            occupancy[y0:y1, x0:x1] |= sub

        def _pick_scale_for(path: str) -> float:
            # Per-asset base + asymmetric variance dict takes precedence.
            # Dict entry is (base, variance_minus_pct, variance_plus_pct).
            # Legacy 2-tuples (base, var_pct) are treated as symmetric.
            cfg = self.hex_per_asset_sizes.get(path)
            if cfg is not None:
                if len(cfg) >= 3:
                    base, vm_pct, vp_pct = cfg[0], cfg[1], cfg[2]
                else:
                    base, vm_pct = cfg[0], cfg[1]
                    vp_pct = vm_pct
                vm = max(0.0, float(vm_pct)) / 100.0
                vp = max(0.0, float(vp_pct)) / 100.0
                if vm > 0.0 or vp > 0.0:
                    lo = max(0.01, base * (1.0 - vm))
                    hi = base * (1.0 + vp)
                    if hi < lo:
                        hi = lo
                    return rng.uniform(lo, hi)
                return float(base)
            # Fallback: Place-group's placement_scale / random_size.
            if self.random_size:
                lo = min(self.random_size_min, self.random_size_max)
                hi = max(self.random_size_min, self.random_size_max)
                return rng.uniform(lo, hi)
            return float(self.placement_scale)

        MAX_ATTEMPTS_PER_STAMP = 40
        prevent_overlap = bool(self.hex_prevent_pixel_overlap) and _np is not None
        # Per-hex overlap-attempt headroom: overlap rejection burns
        # candidates fast, so give it 2× budget.
        max_attempts_overlap = MAX_ATTEMPTS_PER_STAMP * 2

        def _place_one_in_hex(
            pool: list[str], hex_mask, hex_origin,
            minx, miny, maxx, maxy, occupancy,
        ) -> bool:
            """Try to place ONE stamp drawn from ``pool`` inside the
            given hex; True on success.  Picks path/scale/rotation per
            candidate so Random Size / Rotation / Abundance behave as
            in Scatter.  Honours the pixel-containment rule AND the
            optional per-hex pixel-overlap guard (``occupancy`` is the
            accumulating bool mask or None when disabled)."""
            if not pool:
                return False
            attempts = 0
            limit = max_attempts_overlap if occupancy is not None else MAX_ATTEMPTS_PER_STAMP
            while attempts < limit:
                attempts += 1
                path = _pick_from(pool)
                if not path:
                    return False
                scale = _pick_scale_for(path)
                # Hex Mode ALWAYS uses a fully random rotation — the
                # natural-scatter look requires it and there's no
                # per-asset Rotation control in the Hex Placement
                # group anyway.
                rotation = rng.uniform(0.0, 360.0)
                x = rng.uniform(minx, maxx)
                y = rng.uniform(miny, maxy)
                if hex_mask is not None and hex_origin is not None:
                    mx = int(round(x - hex_origin[0]))
                    my = int(round(y - hex_origin[1]))
                    mh, mw = hex_mask.shape
                    if (0 <= mx < mw and 0 <= my < mh
                            and not hex_mask[my, mx]):
                        continue
                warped = _warp_alpha(
                    path, x, y, scale, rotation, hex_origin,
                )
                if warped is None:
                    # Numpy missing OR degenerate warp — just accept if
                    # the centre is inside and let rendering clip.
                    if occupancy is not None:
                        continue
                    self._scatter_preview.append(QPointF(x, y))
                    self._scatter_preview_meta.append((scale, rotation, path))
                    return True
                walpha, rect = warped
                if not _fits_in_hex(walpha, rect, hex_mask):
                    continue
                if occupancy is not None and _overlaps_occupancy(
                    walpha, rect, occupancy,
                ):
                    continue
                if occupancy is not None:
                    _blit_to_occupancy(walpha, rect, occupancy)
                self._scatter_preview.append(QPointF(x, y))
                self._scatter_preview_meta.append((scale, rotation, path))
                return True
            return False

        for h in self._scatter_hexes:
            # Per-hex ADDITION roll.  Step-chances are mutually
            # exclusive slots: the first one whose cumulative threshold
            # the uniform roll falls into fires; the rest take the
            # remaining probability for "no addition".  Excess sum
            # (> 100) is silently clipped by the cumulative compare.
            addition = 0
            if delta > 0 and step_chances:
                r = rng.uniform(0.0, 100.0)
                cum = 0.0
                for i, c in enumerate(step_chances):
                    cum += c
                    if r < cum:
                        addition = i + 1
                        break

            n_base = max(0, min(50, base_n))
            n_add = max(0, min(50 - n_base, addition))
            if n_base + n_add <= 0:
                continue

            hex_mask, hex_origin = (None, None)
            if _np is not None:
                hex_mask, hex_origin = self._rasterize_hex_mask(
                    self._layout, h, _np,
                )
            minx, miny, maxx, maxy = self._hex_pixel_bounds(self._layout, h)

            # Pixel-overlap guard: one occupancy mask per hex, same
            # shape as hex_mask (resets at the start of each hex so
            # overlap rejection is strictly INTRA-hex).
            occupancy = None
            if prevent_overlap and hex_mask is not None:
                occupancy = _np.zeros(hex_mask.shape, dtype=_np.bool_)

            # Place base-slot assets (role in {"base", "both"}).
            for _ in range(n_base):
                if not _place_one_in_hex(
                    base_pool, hex_mask, hex_origin,
                    minx, miny, maxx, maxy, occupancy,
                ):
                    break
            # Place addition-slot assets (role in {"addition", "both"}).
            for _ in range(n_add):
                if not _place_one_in_hex(
                    add_pool, hex_mask, hex_origin,
                    minx, miny, maxx, maxy, occupancy,
                ):
                    break

        self._scatter_notify_changed()

    def _hex_mode_mouse_press(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        """Click-select hexes.  LMB adds, RMB removes.  Preview
        recomputes on every change via Hex-Mode's sampler."""
        if hex_coord is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if hex_coord not in self._scatter_hexes:
                self._scatter_hexes.add(hex_coord)
                self._hex_mode_recompute_preview()
        elif event.button() == Qt.MouseButton.RightButton:
            if hex_coord in self._scatter_hexes:
                self._scatter_hexes.discard(hex_coord)
                self._hex_mode_recompute_preview()

    def _hex_mode_mouse_move(
        self, event: QMouseEvent, world_pos: QPointF, hex_coord,
    ) -> None:
        if hex_coord is None:
            return
        buttons = event.buttons()
        if buttons & Qt.MouseButton.LeftButton:
            if hex_coord not in self._scatter_hexes:
                self._scatter_hexes.add(hex_coord)
                self._hex_mode_recompute_preview()
        elif buttons & Qt.MouseButton.RightButton:
            if hex_coord in self._scatter_hexes:
                self._scatter_hexes.discard(hex_coord)
                self._hex_mode_recompute_preview()

    def _paint_hex_mode_overlay(
        self, painter: QPainter, viewport_rect: QRectF, layout,
        inv_scale: float,
    ) -> None:
        """Reuse the scatter-hex visual (cyan hex outlines + yellow
        preview dots)."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._scatter_hexes and layout is not None:
            painter.setPen(QPen(QColor(0, 180, 220, 230), 1.4 * inv_scale))
            painter.setBrush(QColor(0, 180, 220, 55))
            for h in self._scatter_hexes:
                corners = hex_corners(layout, h)
                poly = QPolygonF([QPointF(x, y) for x, y in corners])
                painter.drawPolygon(poly)
        if self._scatter_preview:
            r = max(2.0, 2.5 * inv_scale)
            painter.setPen(QPen(QColor(0, 0, 0, 200), 1.0 * inv_scale))
            painter.setBrush(QColor(255, 220, 0, 230))
            for pt in self._scatter_preview:
                painter.drawEllipse(pt, r, r)
        painter.restore()

    # --- Radius helpers ---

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

    # --- Rasterize snap ---

    def _get_raster_directions(self, layout: Layout) -> list[tuple[float, float]]:
        """Return 6 radial direction vectors from hex center.

        Edge mode: directions to edge midpoints (average of adjacent corners).
        Corner mode: directions to hex corners.
        """
        if self.rasterize_mode == "corner":
            return [hex_corner_offset(layout, i) for i in range(6)]
        # Edge midpoints = average of corner i and corner (i+1)%6
        dirs = []
        for i in range(6):
            ox1, oy1 = hex_corner_offset(layout, i)
            ox2, oy2 = hex_corner_offset(layout, (i + 1) % 6)
            dirs.append(((ox1 + ox2) / 2, (oy1 + oy2) / 2))
        return dirs

    def _snap_to_raster(
        self, layout: Layout, wx: float, wy: float
    ) -> tuple[float, float]:
        """Snap world position to the nearest radial line from hex center.

        Returns the projected (x, y) on the nearest direction line.
        Parameter t ranges from 0 (center) to 1 (edge midpoint or corner).
        """
        h = pixel_to_hex(layout, wx, wy)
        cx, cy = hex_to_pixel(layout, h)
        dirs = self._get_raster_directions(layout)

        # Vector from center to mouse
        mx, my = wx - cx, wy - cy

        # Find nearest radial line by angle
        mouse_angle = math.atan2(my, mx)
        best_idx = 0
        best_diff = float("inf")
        for i, (dx, dy) in enumerate(dirs):
            dir_angle = math.atan2(dy, dx)
            diff = abs(
                math.atan2(
                    math.sin(mouse_angle - dir_angle),
                    math.cos(mouse_angle - dir_angle),
                )
            )
            if diff < best_diff:
                best_diff = diff
                best_idx = i

        # Project onto the nearest direction line
        dx, dy = dirs[best_idx]
        dot_dd = dx * dx + dy * dy
        if dot_dd < 1e-9:
            return cx, cy
        if self.rasterize_fixed:
            t = self.rasterize_fixed_pct / 100.0
        else:
            t = max(0.0, min(1.0, (mx * dx + my * dy) / dot_dd))
        return cx + dx * t, cy + dy * t

    # --- Handle geometry ---

    def _get_asset_corners(self, asset: AssetObject) -> list[tuple[float, float]]:
        """Get the 4 rotated corners of the asset in world coordinates."""
        pm = asset.get_pixmap()
        if pm.isNull():
            hw, hh = 16.0, 16.0
        else:
            hw = pm.width() * asset.scale / 2
            hh = pm.height() * asset.scale / 2

        # Local corners (before rotation)
        local = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]

        angle_rad = math.radians(asset.rotation)
        cos_a = math.cos(angle_rad)
        sin_a = math.sin(angle_rad)

        return [
            (lx * cos_a - ly * sin_a + asset.x,
             lx * sin_a + ly * cos_a + asset.y)
            for lx, ly in local
        ]

    def _get_rotation_handle_pos(self, asset: AssetObject, inv_scale: float) -> tuple[float, float]:
        """Get the rotation handle position (above top center in rotated space)."""
        pm = asset.get_pixmap()
        if pm.isNull():
            hh = 16.0
        else:
            hh = pm.height() * asset.scale / 2

        offset = hh + _ROT_HANDLE_OFFSET_PX * inv_scale
        angle_rad = math.radians(asset.rotation)
        cos_a = math.cos(angle_rad)
        sin_a = math.sin(angle_rad)

        # Local position: (0, -offset) rotated
        rx = -(-offset) * sin_a + asset.x
        ry = (-offset) * cos_a + asset.y
        return (rx, ry)

    def _hit_handle(
        self, world_x: float, world_y: float, hx: float, hy: float, inv_scale: float,
    ) -> bool:
        """Check if a point hits a handle (in world coordinates)."""
        hit_r = _HANDLE_HIT_RADIUS_PX * inv_scale
        return (world_x - hx) ** 2 + (world_y - hy) ** 2 <= hit_r ** 2

    # --- Handle interaction helper ---

    def _try_handle_interaction(self, wx: float, wy: float) -> bool:
        """Try to start a handle interaction with the selected asset.

        Returns True if a handle or asset body was hit.
        """
        if not self._selected_asset:
            return False

        inv_scale = self._cached_inv_scale

        # Check rotation handle
        rot_pos = self._get_rotation_handle_pos(self._selected_asset, inv_scale)
        if self._hit_handle(wx, wy, rot_pos[0], rot_pos[1], inv_scale):
            self._interaction = "rotate"
            self._rotate_initial = self._selected_asset.rotation
            self._rotate_initial_angle = math.degrees(
                math.atan2(wx - self._selected_asset.x,
                           -(wy - self._selected_asset.y))
            )
            return True

        # Check corner handles (scale)
        corners = self._get_asset_corners(self._selected_asset)
        for cx, cy in corners:
            if self._hit_handle(wx, wy, cx, cy, inv_scale):
                self._interaction = "scale"
                self._scale_initial = self._selected_asset.scale
                self._scale_initial_dist = math.hypot(
                    wx - self._selected_asset.x,
                    wy - self._selected_asset.y,
                )
                if self._scale_initial_dist < 1.0:
                    self._scale_initial_dist = 1.0
                return True

        # Check asset body (move)
        if self._selected_asset.contains_point(wx, wy):
            self._interaction = "move"
            self._drag_start_x = wx
            self._drag_start_y = wy
            self._drag_asset_start_x = self._selected_asset.x
            self._drag_asset_start_y = self._selected_asset.y
            return True

        return False

    # --- Mouse handling ---

    def mouse_press(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        # Auto-Text cursor-follow intercepts EVERY click:
        #   left  → confirm text position (push MoveTextCommand), exit
        #   right → cancel (text stays at asset-anchor), exit
        # No asset placement happens on this click; the next click
        # resumes normal AssetTool behaviour.
        if self._auto_text_follow_obj is not None:
            if event.button() == Qt.MouseButton.LeftButton:
                self._auto_text_confirm(world_pos.x(), world_pos.y())
            elif event.button() == Qt.MouseButton.RightButton:
                self._auto_text_cancel()
            return

        layer = self._get_active_asset_layer()
        if layer is None:
            return

        # Scatter mode fully bypasses place/select/erase handling.
        if self.mode == "scatter":
            self._scatter_mouse_press(event, world_pos, hex_coord)
            return
        # Hex Mode: click-select hexes, commit via floating bar.
        if self.mode == "hex":
            self._hex_mode_mouse_press(event, world_pos, hex_coord)
            return

        wx, wy = world_pos.x(), world_pos.y()

        if self.mode == "erase":
            if event.button() != Qt.MouseButton.LeftButton:
                return
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            # Ctrl+click: start brush size drag (no erasing)
            if ctrl and not shift:
                self._erase_size_dragging = True
                self._erase_size_start_y = event.position().y()
                self._erase_size_initial = self.erase_brush_size
                return
            # Shift+drag: restore stroke (paint opaque white back)
            if shift and not ctrl:
                map_bounds = self._project.grid_config.get_map_pixel_bounds()
                layer.ensure_mask(map_bounds)
                self._restore_pre_snapshot = layer.get_mask_snapshot()
                self._restore_stroke_active = True
                layer.begin_restore_stroke()
                self._last_restore_pos = world_pos
                layer.restore_at(wx, wy, self.erase_brush_size)
                return
            # Normal erase stroke
            map_bounds = self._project.grid_config.get_map_pixel_bounds()
            layer.ensure_mask(map_bounds)
            self._erase_pre_snapshot = layer.get_mask_snapshot()
            self._erase_stroke_active = True
            layer.begin_erase_stroke()
            self._last_erase_pos = world_pos
            layer.erase_at(wx, wy, self.erase_brush_size, self.erase_hardness)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            if event.button() != Qt.MouseButton.RightButton:
                return

        if self.mode == "place":
            # --- Place mode ---
            if event.button() == Qt.MouseButton.RightButton:
                # Delete asset under cursor
                hit = layer.hit_test(wx, wy)
                if hit:
                    cmd = RemoveAssetCommand(layer, hit)
                    self._command_stack.execute(cmd)
                return

            # Ctrl+left-click: start scale drag, Alt+left-click: start rotation drag
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
            if ctrl or alt:
                pos = event.position()
                self._adjust_dragging = True
                self._adjust_type = "scale" if ctrl else "rotation"
                self._adjust_screen_start_x = pos.x()
                self._adjust_screen_start_y = pos.y()
                self._adjust_initial_scale = self.placement_scale
                self._adjust_initial_rotation = self.placement_rotation
                # Freeze preview position at current spot
                if self.snap_to_hex:
                    grid_layout = self._project.grid_config.create_layout()
                    fx, fy = hex_to_pixel(grid_layout, hex_coord)
                    self._adjust_preview_pos = (fx, fy)
                elif self.rasterize:
                    grid_layout = self._project.grid_config.create_layout()
                    fx, fy = self._snap_to_raster(
                        grid_layout,
                        self._last_world_pos.x(),
                        self._last_world_pos.y(),
                    )
                    self._adjust_preview_pos = (fx, fy)
                else:
                    self._adjust_preview_pos = (
                        self._last_world_pos.x(),
                        self._last_world_pos.y(),
                    )
                return

            # Left-click: place pending image
            if self._pending_image_path:
                # Reject placement outside the valid area
                if not self._project.grid_config.is_within_placement_area(
                    world_pos, hex_coord, allow_border_zone=True
                ):
                    return

                # Radius placement (snap_to_hex required)
                if self.snap_to_hex and self.placement_radius > 0:
                    hexes = self._get_hexes_in_radius(
                        hex_coord, self.placement_radius
                    )
                    if not hexes:
                        return
                    grid_layout = self._project.grid_config.create_layout()
                    compound = CompoundCommand("Place assets")
                    for h in hexes:
                        hx, hy = hex_to_pixel(grid_layout, h)
                        if layer.has_asset_at(self._pending_image_path, hx, hy):
                            continue
                        scale = (
                            random.uniform(self.random_size_min, self.random_size_max)
                            if self.random_size else self.placement_scale
                        )
                        rotation = (
                            random.uniform(0, 360) if self.random_rotation
                            else self.placement_rotation
                        )
                        asset = AssetObject(
                            image_path=self._pending_image_path,
                            x=hx, y=hy,
                            scale=scale, rotation=rotation,
                            snap_to_hex=True,
                            draw_over_grid=self.draw_over_grid,
                        )
                        cmd = PlaceAssetCommand(layer, asset)
                        cmd.execute()
                        compound.add(cmd)
                    self._command_stack.push_compound(compound)
                else:
                    # Single asset placement
                    x, y = wx, wy
                    if self.snap_to_hex:
                        grid_layout = self._project.grid_config.create_layout()
                        x, y = hex_to_pixel(grid_layout, hex_coord)
                    elif self.rasterize:
                        grid_layout = self._project.grid_config.create_layout()
                        x, y = self._snap_to_raster(grid_layout, wx, wy)

                    # Skip if same asset already at exact position
                    if layer.has_asset_at(self._pending_image_path, x, y):
                        return

                    scale, rotation = self._consume_pending_random_samples()

                    asset = AssetObject(
                        image_path=self._pending_image_path,
                        x=x, y=y,
                        scale=scale, rotation=rotation,
                        snap_to_hex=self.snap_to_hex,
                        draw_over_grid=self.draw_over_grid,
                    )
                    cmd = PlaceAssetCommand(layer, asset)
                    self._command_stack.execute(cmd)

                    # Auto-Text: prompt for a label immediately after placement
                    if self.auto_text_enabled and callable(self.on_auto_text_place):
                        self.on_auto_text_place(x, y)

                # Pick next random image for next placement
                if self.randomize_assets and self._random_pool:
                    self._pick_random_image()

        else:
            # --- Select mode: right-click deletes asset under cursor ---
            if event.button() == Qt.MouseButton.RightButton:
                hit = layer.hit_test(wx, wy)
                if hit:
                    cmd = RemoveAssetCommand(layer, hit)
                    self._command_stack.execute(cmd)
                    if self._selected_asset and self._selected_asset.id == hit.id:
                        self._selected_asset = None
                        self._notify_selection()
                return
            # --- Select mode: interact with handles or select asset ---
            if self._try_handle_interaction(wx, wy):
                return

            # No handle hit - try selecting a new asset
            hit = layer.hit_test(wx, wy)
            if hit:
                self._selected_asset = hit
                self._interaction = "move"
                self._drag_start_x = wx
                self._drag_start_y = wy
                self._drag_asset_start_x = hit.x
                self._drag_asset_start_y = hit.y
                self._notify_selection()
            else:
                self._selected_asset = None
                self._notify_selection()

    def mouse_move(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        # Auto-Text cursor-follow: snap the pending TextObject to the
        # cursor live so the user can SEE where it will land before
        # confirming.  Keep the Y-offset configured in the options
        # panel applied (the offset is baked into the anchor position,
        # so just shifting x/y to the cursor is sufficient).
        if self._auto_text_follow_obj is not None:
            self._auto_text_follow_obj.x = world_pos.x()
            self._auto_text_follow_obj.y = world_pos.y()
            if self._auto_text_follow_layer is not None:
                self._auto_text_follow_layer.mark_dirty()
            return

        # Scatter: lasso drag appends points; hex-select drag adds hexes.
        if self.mode == "scatter":
            self._last_world_pos = world_pos
            self._scatter_mouse_move(event, world_pos, hex_coord)
            return
        if self.mode == "hex":
            self._last_world_pos = world_pos
            self._hex_mode_mouse_move(event, world_pos, hex_coord)
            return

        ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        alt_held = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)

        # Always track mouse position (needed for erase cursor preview too)
        # In erase mode always update (Ctrl/Alt are used for restore/size)
        if self.mode == "erase":
            self._last_world_pos = world_pos
        elif not ctrl_held and not alt_held:
            self._last_world_pos = world_pos

        # Erase drag
        if self.mode == "erase":
            shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._shift_held_in_erase = shift_held
            if self._erase_size_dragging:
                # Ctrl+drag: adjust brush size (drag up = larger, drag down = smaller)
                dy = event.position().y() - self._erase_size_start_y
                new_size = max(1.0, min(300.0, self._erase_size_initial - dy * 0.5))
                self.erase_brush_size = new_size
                if self._on_erase_size_changed:
                    self._on_erase_size_changed(new_size)
                return
            if self._restore_stroke_active and (
                event.buttons() & Qt.MouseButton.LeftButton
            ):
                layer = self._get_active_asset_layer()
                if layer:
                    min_dist = max(2.0, self.erase_brush_size * 0.15)
                    if self._last_restore_pos is not None:
                        dx = world_pos.x() - self._last_restore_pos.x()
                        dy = world_pos.y() - self._last_restore_pos.y()
                        if dx * dx + dy * dy < min_dist * min_dist:
                            return
                    layer.restore_at(world_pos.x(), world_pos.y(), self.erase_brush_size)
                    self._last_restore_pos = world_pos
                return
            if self._erase_stroke_active and (
                event.buttons() & Qt.MouseButton.LeftButton
            ):
                layer = self._get_active_asset_layer()
                if layer:
                    min_dist = max(2.0, self.erase_brush_size * 0.15)
                    if self._last_erase_pos is not None:
                        dx = world_pos.x() - self._last_erase_pos.x()
                        dy = world_pos.y() - self._last_erase_pos.y()
                        if dx * dx + dy * dy < min_dist * min_dist:
                            return
                    layer.erase_at(world_pos.x(), world_pos.y(), self.erase_brush_size, self.erase_hardness)
                    self._last_erase_pos = world_pos
            return

        # Modifier+drag adjustment in place mode
        if self._adjust_dragging:
            # Check if the required modifier is still held
            modifier_held = (
                ctrl_held if self._adjust_type == "scale" else alt_held
            )
            if not modifier_held:
                self._adjust_dragging = False
                if self._on_placement_changed:
                    self._on_placement_changed()
                return
            pos = event.position()
            if self._adjust_type == "rotation":
                dx = pos.x() - self._adjust_screen_start_x
                self.placement_rotation = (self._adjust_initial_rotation + dx) % 360
            else:  # scale
                dy = pos.y() - self._adjust_screen_start_y
                self.placement_scale = max(0.1, self._adjust_initial_scale - dy * 0.01)
            return

        if not self._selected_asset or not self._interaction:
            return

        wx, wy = world_pos.x(), world_pos.y()

        if self._interaction == "move":
            dx = wx - self._drag_start_x
            dy = wy - self._drag_start_y
            self._selected_asset.x = self._drag_asset_start_x + dx
            self._selected_asset.y = self._drag_asset_start_y + dy

        elif self._interaction == "scale":
            dist = math.hypot(
                wx - self._selected_asset.x,
                wy - self._selected_asset.y,
            )
            ratio = dist / self._scale_initial_dist
            new_scale = max(0.05, self._scale_initial * ratio)
            self._selected_asset.scale = new_scale

        elif self._interaction == "rotate":
            current_angle = math.degrees(
                math.atan2(wx - self._selected_asset.x,
                           -(wy - self._selected_asset.y))
            )
            delta = current_angle - self._rotate_initial_angle
            self._selected_asset.rotation = self._rotate_initial + delta

    def mouse_release(self, event: QMouseEvent, world_pos: QPointF, hex_coord: Hex) -> None:
        if self.mode == "scatter":
            self._scatter_mouse_release(event, world_pos, hex_coord)
            return
        if self.mode == "hex":
            # Hex Mode has no release-specific action — selection
            # changes already happened in press / move.
            return

        # Erase / restore stroke end: push undo command
        if self.mode == "erase" and event.button() == Qt.MouseButton.LeftButton:
            if self._erase_size_dragging:
                self._erase_size_dragging = False
                return
            if self._restore_stroke_active:
                self._restore_stroke_active = False
                layer = self._get_active_asset_layer()
                if layer and self._restore_pre_snapshot is not None:
                    layer.end_erase_stroke()
                    post_snapshot = layer.get_mask_snapshot()
                    cmd = PaintMaskCommand(layer, self._restore_pre_snapshot, post_snapshot)
                    self._command_stack.push_compound(cmd)
                self._restore_pre_snapshot = None
                self._last_restore_pos = None
                return
            if self._erase_stroke_active:
                self._erase_stroke_active = False
                layer = self._get_active_asset_layer()
                if layer and self._erase_pre_snapshot is not None:
                    layer.end_erase_stroke()
                    post_snapshot = layer.get_mask_snapshot()
                    cmd = PaintMaskCommand(layer, self._erase_pre_snapshot, post_snapshot)
                    self._command_stack.push_compound(cmd)
                self._erase_pre_snapshot = None
                self._last_erase_pos = None
            return

        # End modifier+drag adjustment
        if self._adjust_dragging and event.button() == Qt.MouseButton.LeftButton:
            self._adjust_dragging = False
            if self._on_placement_changed:
                self._on_placement_changed()
            return

        # Right-click release: nothing to do (delete handled in mouse_press)
        if event.button() != Qt.MouseButton.LeftButton or not self._interaction:
            return

        if not self._selected_asset:
            self._interaction = None
            return

        if self._interaction == "move":
            new_x = self._selected_asset.x
            new_y = self._selected_asset.y

            if self.snap_to_hex:
                layout = self._project.grid_config.create_layout()
                snap_hex = Hex(hex_coord.q, hex_coord.r)
                new_x, new_y = hex_to_pixel(layout, snap_hex)
            elif self.rasterize:
                layout = self._project.grid_config.create_layout()
                new_x, new_y = self._snap_to_raster(layout, new_x, new_y)

            # Reset to start position then use command for undo support
            self._selected_asset.x = self._drag_asset_start_x
            self._selected_asset.y = self._drag_asset_start_y

            if (new_x != self._drag_asset_start_x or
                    new_y != self._drag_asset_start_y):
                layer = self._get_active_asset_layer()
                if layer:
                    cmd = MoveAssetCommand(layer, self._selected_asset, new_x, new_y)
                    self._command_stack.execute(cmd)

        elif self._interaction == "scale":
            new_scale = self._selected_asset.scale
            # Reset to initial then use command
            self._selected_asset.scale = self._scale_initial
            if new_scale != self._scale_initial:
                layer = self._get_active_asset_layer()
                if layer:
                    cmd = TransformAssetCommand(
                        layer, self._selected_asset, new_scale=new_scale
                    )
                    self._command_stack.execute(cmd)
            self._notify_selection()

        elif self._interaction == "rotate":
            new_rotation = self._selected_asset.rotation
            # Reset to initial then use command
            self._selected_asset.rotation = self._rotate_initial
            if new_rotation != self._rotate_initial:
                layer = self._get_active_asset_layer()
                if layer:
                    cmd = TransformAssetCommand(
                        layer, self._selected_asset, new_rotation=new_rotation
                    )
                    self._command_stack.execute(cmd)
            self._notify_selection()

        self._interaction = None

    def key_press(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        # Auto-Text cursor-follow key handling: Enter = confirm at
        # current cursor position (uses last known follow position),
        # Esc = cancel (leaves text at asset-anchor).
        if self._auto_text_follow_obj is not None:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                obj = self._auto_text_follow_obj
                self._auto_text_confirm(obj.x, obj.y)
                return
            if key == Qt.Key.Key_Escape:
                self._auto_text_cancel()
                return

        # --- Scatter: Enter = Apply, Esc = Clear region ---
        if self.mode in ("scatter", "hex"):
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.scatter_commit()
                return
            if key == Qt.Key.Key_Escape:
                self.scatter_clear()
                return

        # --- [ / ] adjust erase brush size (erase mode only) ---
        if self.mode == "erase" and key in (
            Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight,
        ):
            step = 10.0 if shift else 2.0
            if key == Qt.Key.Key_BracketLeft:
                self.erase_brush_size = max(1.0, self.erase_brush_size - step)
            else:
                self.erase_brush_size = min(500.0, self.erase_brush_size + step)
            if self._on_placement_changed:
                self._on_placement_changed()
            return

        # --- E = toggle erase mode ---
        if key == Qt.Key.Key_E and not ctrl and not shift:
            if self.mode == "erase":
                self.mode = self._pre_erase_mode
            else:
                self._pre_erase_mode = self.mode
                self.mode = "erase"
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

        # --- V = toggle select mode ---
        if key == Qt.Key.Key_V and not ctrl and not shift:
            if self.mode == "select":
                self.mode = self._pre_select_mode
            else:
                self._pre_select_mode = self.mode
                self.mode = "select"
            if self._mode_changed_cb is not None:
                self._mode_changed_cb()
            return

        # --- Ctrl+C / Ctrl+V (clipboard) ---
        if ctrl and key == Qt.Key.Key_C and self._selected_asset:
            import copy as _copy
            cb = _copy.copy(self._selected_asset)
            import uuid as _uuid
            cb.id = str(_uuid.uuid4())
            cb._cached_br = None
            cb._br_key = None
            AssetTool._clipboard = cb
            return
        if ctrl and key == Qt.Key.Key_V and AssetTool._clipboard is not None:
            layer = self._get_active_asset_layer()
            if layer is not None:
                import copy as _copy
                import uuid as _uuid
                pasted = _copy.copy(AssetTool._clipboard)
                pasted.id = str(_uuid.uuid4())
                pasted.x = AssetTool._clipboard.x + 15.0
                pasted.y = AssetTool._clipboard.y + 15.0
                pasted._cached_br = None
                pasted._br_key = None
                cmd = PlaceAssetCommand(layer, pasted)
                self._command_stack.execute(cmd)
                self._selected_asset = pasted
                self._notify_selection()
                # Future pastes anchor to the newly pasted object so repeated
                # Ctrl+V keeps stepping instead of stacking on the original.
                AssetTool._clipboard = pasted
            return

        # --- Arrow keys nudge selected asset (Shift = 10× step) ---
        if self._selected_asset and self.mode == "select" and key in (
            Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
        ):
            step = 10.0 if shift else 1.0
            dx = (-step if key == Qt.Key.Key_Left else
                  step if key == Qt.Key.Key_Right else 0.0)
            dy = (-step if key == Qt.Key.Key_Up else
                  step if key == Qt.Key.Key_Down else 0.0)
            layer = self._get_active_asset_layer()
            if layer is not None:
                nx = self._selected_asset.x + dx
                ny = self._selected_asset.y + dy
                cmd = MoveAssetCommand(layer, self._selected_asset, nx, ny)
                self._command_stack.execute(cmd)
            return

        if key == Qt.Key.Key_Delete and self._selected_asset:
            layer = self._get_active_asset_layer()
            if layer:
                cmd = RemoveAssetCommand(layer, self._selected_asset)
                self._command_stack.execute(cmd)
                self._selected_asset = None
                self._notify_selection()
        elif key == Qt.Key.Key_Escape:
            self._pending_image_path = None
            self._selected_asset = None
            self._notify_selection()

    def begin_auto_text_follow(
        self, text_obj, text_layer, anchor_x: float, anchor_y: float,
    ) -> None:
        """Enter cursor-follow mode for a just-placed Auto-Text label.

        The next left-click confirms its position (pushes a
        MoveTextCommand so the drag is undoable), right-click or Esc
        restores the default anchor position.  Mouse-move snaps the
        label to the cursor live.
        """
        self._auto_text_follow_obj = text_obj
        self._auto_text_follow_layer = text_layer
        self._auto_text_follow_anchor = (anchor_x, anchor_y)

    def _auto_text_confirm(self, x: float, y: float) -> None:
        """Commit the cursor-follow position as an undoable move, then
        exit follow-mode so subsequent clicks resume asset placement."""
        from app.commands.text_commands import MoveTextCommand
        obj = self._auto_text_follow_obj
        layer = self._auto_text_follow_layer
        anchor = self._auto_text_follow_anchor
        self._auto_text_follow_obj = None
        self._auto_text_follow_layer = None
        self._auto_text_follow_anchor = None
        if obj is None or layer is None or anchor is None:
            return
        # Reset to anchor so the Move command's undo-from snapshot
        # matches the original placement position; then push the real
        # move via the command stack.
        obj.x, obj.y = anchor
        layer.mark_dirty()
        cmd = MoveTextCommand(layer, obj, x, y)
        self._command_stack.execute(cmd)

    def _auto_text_cancel(self) -> None:
        """Abort cursor-follow: snap the label back to the asset anchor
        and exit follow-mode without touching the undo stack."""
        obj = self._auto_text_follow_obj
        layer = self._auto_text_follow_layer
        anchor = self._auto_text_follow_anchor
        self._auto_text_follow_obj = None
        self._auto_text_follow_layer = None
        self._auto_text_follow_anchor = None
        if obj is not None and anchor is not None:
            obj.x, obj.y = anchor
            if layer is not None:
                layer.mark_dirty()

    def key_release(self, event: QKeyEvent) -> None:
        # Erase mode: stop brush size drag when Ctrl is released
        if self._erase_size_dragging and event.key() == Qt.Key.Key_Control:
            self._erase_size_dragging = False
            return
        if not self._adjust_dragging:
            return
        # Stop scale drag when Ctrl is released
        if event.key() == Qt.Key.Key_Control and self._adjust_type == "scale":
            self._adjust_dragging = False
            if self._on_placement_changed:
                self._on_placement_changed()
        # Stop rotation drag when Alt is released
        elif event.key() == Qt.Key.Key_Alt and self._adjust_type == "rotation":
            self._adjust_dragging = False
            if self._on_placement_changed:
                self._on_placement_changed()

    def _build_mask_overlay(self, mask_image: QImage) -> QImage:
        """Build a semi-transparent red overlay showing erased regions."""
        w, h = mask_image.width(), mask_image.height()
        overlay = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        overlay.fill(QColor(255, 0, 0, 80))
        p = QPainter(overlay)
        p.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.drawImage(0, 0, mask_image)
        p.end()
        return overlay

    def paint_overlay(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        hover_hex: Hex | None,
    ) -> None:
        # Get inverse scale from painter's current transform and cache it
        transform = painter.worldTransform()
        zoom_scale = transform.m11() if transform.m11() > 0 else 1.0
        inv_scale = 1.0 / zoom_scale
        self._cached_inv_scale = inv_scale
        # Cache layout for the hex-sub-mode scatter region polygon.
        self._layout = layout

        # Scatter mode: lasso / hex overlay + yellow preview dots.
        if self.mode == "scatter":
            self._paint_scatter_overlay(painter, viewport_rect, layout, inv_scale)
            return
        # Hex Mode: cyan hex selection + yellow preview dots (identical
        # look to Scatter-hex; separate renderer so it doesn't depend on
        # scatter_region_mode).
        if self.mode == "hex":
            self._paint_hex_mode_overlay(painter, viewport_rect, layout, inv_scale)
            return

        # Erase mode: show mask overlay + brush circle cursor
        if self.mode == "erase":
            layer = self._get_active_asset_layer()

            # Draw mask visualization overlay (red tint on erased areas)
            if layer is not None and layer.mask_image is not None:
                if (self._mask_overlay_image is None
                        or self._mask_overlay_version != layer._mask_version):
                    self._mask_overlay_image = self._build_mask_overlay(
                        layer.mask_image)
                    self._mask_overlay_version = layer._mask_version
                ox, oy = layer._mask_world_offset
                mw = layer.mask_image.width() / layer._mask_world_scale
                mh = layer.mask_image.height() / layer._mask_world_scale
                painter.save()
                painter.setRenderHint(
                    QPainter.RenderHint.SmoothPixmapTransform, False)
                painter.drawImage(QRectF(ox, oy, mw, mh),
                                  self._mask_overlay_image)
                painter.restore()

            # Brush cursor: green when restoring (Ctrl held), red when erasing
            px, py = self._last_world_pos.x(), self._last_world_pos.y()
            r = self.erase_brush_size
            if self._shift_held_in_erase or self._restore_stroke_active:
                pen_color = QColor(0, 200, 80)
            else:
                pen_color = QColor(255, 80, 80)
            pen = QPen(pen_color, 1.5)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.save()
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(px, py), r, r)
            painter.restore()
            return

        # Draw selection handles on the selected asset
        if self._selected_asset:
            asset = self._selected_asset
            corners = self._get_asset_corners(asset)

            # Draw selection rectangle (connecting the 4 corners)
            pen = QPen(QColor(0, 120, 255), 2)
            pen.setCosmetic(True)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(QColor(0, 0, 0, 0))

            poly = QPolygonF([QPointF(x, y) for x, y in corners])
            painter.drawPolygon(poly)

            # Draw corner scale handles (filled white squares with blue border)
            handle_size = _HANDLE_SCREEN_PX * inv_scale
            pen_solid = QPen(QColor(0, 120, 255), 1.5)
            pen_solid.setCosmetic(True)
            painter.setPen(pen_solid)
            painter.setBrush(QColor(255, 255, 255))

            for cx, cy in corners:
                painter.drawRect(QRectF(
                    cx - handle_size, cy - handle_size,
                    handle_size * 2, handle_size * 2,
                ))

            # Draw rotation handle (circle above top center)
            rot_pos = self._get_rotation_handle_pos(asset, inv_scale)
            rot_x, rot_y = rot_pos

            # Line from top center to rotation handle
            top_mid_x = (corners[0][0] + corners[1][0]) / 2
            top_mid_y = (corners[0][1] + corners[1][1]) / 2

            pen_line = QPen(QColor(0, 120, 255), 1)
            pen_line.setCosmetic(True)
            painter.setPen(pen_line)
            painter.drawLine(QPointF(top_mid_x, top_mid_y), QPointF(rot_x, rot_y))

            # Rotation handle circle
            painter.setPen(pen_solid)
            painter.setBrush(QColor(0, 200, 0))
            rot_radius = _HANDLE_SCREEN_PX * inv_scale
            painter.drawEllipse(QPointF(rot_x, rot_y), rot_radius, rot_radius)

        # Preview placement with actual image.
        # Suppress the preview while an Auto-Text free-placement is in
        # progress — the user is positioning the LABEL at that moment,
        # so a hovering half-transparent asset under the cursor is
        # visually distracting and misleading (the asset itself has
        # already been placed by the previous click).
        if (self._pending_pixmap and self.mode == "place"
                and self._auto_text_follow_obj is None):
            pm = self._pending_pixmap
            if pm.isNull():
                return

            # Pre-roll random samples so the preview below matches EXACTLY
            # what mouse_press will produce.  _consume_pending_random_samples
            # in mouse_press pops these; we re-roll for the next hover.
            self._ensure_pending_random_samples()
            preview_scale = (
                self._pending_scale_sample
                if self.random_size and self._pending_scale_sample is not None
                else self.placement_scale
            )
            preview_rotation = (
                self._pending_rotation_sample
                if self.random_rotation and self._pending_rotation_sample is not None
                else self.placement_rotation
            )

            # Radius preview: show hex outlines + image on each hex
            if self.snap_to_hex and self.placement_radius > 0 and hover_hex:
                hexes = self._get_hexes_in_radius(
                    hover_hex, self.placement_radius
                )
                # Draw hex outlines
                highlight = QColor(0, 170, 255, 60)
                painter.setBrush(highlight)
                pen = QPen(QColor(0, 170, 255), 2)
                pen.setCosmetic(True)
                painter.setPen(pen)
                for h in hexes:
                    corners = hex_corners(layout, h)
                    polygon = QPolygonF([QPointF(cx, cy) for cx, cy in corners])
                    painter.drawPolygon(polygon)
                # Draw image preview on each hex
                for h in hexes:
                    hx, hy = hex_to_pixel(layout, h)
                    painter.save()
                    painter.setOpacity(0.4)
                    painter.translate(hx, hy)
                    painter.rotate(preview_rotation)
                    painter.scale(preview_scale, preview_scale)
                    painter.drawPixmap(
                        int(-pm.width() / 2), int(-pm.height() / 2), pm
                    )
                    painter.restore()
            else:
                # Rasterize guide lines
                if self.rasterize:
                    h = pixel_to_hex(
                        layout,
                        self._last_world_pos.x(),
                        self._last_world_pos.y(),
                    )
                    cx, cy = hex_to_pixel(layout, h)
                    dirs = self._get_raster_directions(layout)
                    guide_pen = QPen(QColor(255, 165, 0, 100), 1.5)
                    guide_pen.setCosmetic(True)
                    guide_pen.setStyle(Qt.PenStyle.DotLine)
                    painter.setPen(guide_pen)
                    for dx, dy in dirs:
                        painter.drawLine(
                            QPointF(cx, cy),
                            QPointF(cx + dx, cy + dy),
                        )

                # Single preview
                if self._adjust_dragging and self._adjust_preview_pos:
                    px, py = self._adjust_preview_pos
                elif self.snap_to_hex and hover_hex:
                    px, py = hex_to_pixel(layout, hover_hex)
                elif self.rasterize:
                    px, py = self._snap_to_raster(
                        layout,
                        self._last_world_pos.x(),
                        self._last_world_pos.y(),
                    )
                else:
                    px, py = self._last_world_pos.x(), self._last_world_pos.y()
                painter.save()
                painter.setOpacity(0.5)
                painter.translate(px, py)
                painter.rotate(preview_rotation)
                painter.scale(preview_scale, preview_scale)
                painter.drawPixmap(
                    int(-pm.width() / 2), int(-pm.height() / 2), pm
                )
                painter.restore()
