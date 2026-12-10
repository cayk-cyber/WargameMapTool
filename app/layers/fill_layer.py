"""Fill layer - colors or textures individual hexes."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF, QRadialGradient, QTransform,
)

import math
import random as _random

import numpy as np

from app.hex.hex_math import (
    Hex,
    Layout,
    axial_to_offset,
    hex_corners,
    hex_edge_key,
    hex_edge_vertices,
    hex_neighbor,
    hex_to_pixel,
    pixel_to_hex,
)
from app.layers.base_layer import Layer

# Module-level render quality flag.
# False (default) = Performance: world-resolution cache (current behavior).
# True            = Quality: screen-resolution cache (sharp at zoom).
_quality_mode: bool = False


def set_fill_quality_mode(enabled: bool) -> None:
    """Set the fill layer render quality mode (affects all FillLayer instances)."""
    global _quality_mode
    _quality_mode = enabled


@dataclass
class HexTexture:
    """Per-hex texture fill data."""

    texture_id: str
    zoom: float = 1.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    rotation: float = 0.0

    def serialize(self) -> dict:
        return {
            "texture_id": self.texture_id,
            "zoom": self.zoom,
            "offset_x": self.offset_x,
            "offset_y": self.offset_y,
            "rotation": self.rotation,
        }

    @classmethod
    def deserialize(cls, data: dict) -> HexTexture:
        return cls(
            texture_id=data["texture_id"],
            zoom=data.get("zoom", 1.0),
            offset_x=data.get("offset_x", 0.0),
            offset_y=data.get("offset_y", 0.0),
            rotation=data.get("rotation", 0.0),
        )


@dataclass
class HexEdgeFill:
    """Per-hex edge fill data (inner border with optional outline)."""

    color: str  # Hex color string like "#ff0000"
    width: float = 2.0  # Width in world units (mm)
    outline: bool = False  # Whether to draw inner outline
    outline_color: str = "#000000"  # Outline color
    outline_width: float = 0.5  # Outline width in world units (mm)
    # Line type for the inner border itself (NOT the outline).
    #  "solid"  — default, continuous band
    #  "dashed" — short dashes separated by gaps
    #  "dotted" — round dots separated by gaps
    line_type: str = "solid"
    # Dash + gap length in world units (mm).  Both are measured ALONG
    # the hex edge.  Only used when line_type != "solid".
    dash_length: float = 4.0
    gap_length: float = 2.0
    # Fixed-count mode (mirrors BorderLayer):
    #  0 = classic behaviour — dash/gap pattern repeats along the whole
    #      hex perimeter until it runs out.
    # >0 = render EXACTLY ``element_count`` evenly-distributed elements
    #      PER EDGE (6 edges × count elements total), overriding the
    #      dash_length / gap_length derivation so the look stays
    #      consistent regardless of hex size.
    element_count: int = 0
    # When fixed-count is active (element_count > 0): if True, the
    # first and last element on each edge sit ON the hex corners; if
    # False, the elements fit INSIDE the edge with equal visible gaps
    # at both ends (corners stay empty).
    include_corners: bool = True
    # Per-hex overall opacity multiplier for the whole edge-fill
    # (main band + outline).  1.0 = fully opaque (default).
    opacity: float = 1.0

    def serialize(self) -> dict:
        data = {"color": self.color, "width": self.width}
        # Always save outline fields so settings survive round-trip
        data["outline"] = self.outline
        data["outline_color"] = self.outline_color
        data["outline_width"] = self.outline_width
        # Only write the line_type block when it diverges from the
        # default so legacy .hexmap files stay byte-identical.
        if self.line_type != "solid":
            data["line_type"] = self.line_type
            data["dash_length"] = self.dash_length
            data["gap_length"] = self.gap_length
            # Fixed-count only meaningful for dashed / dotted.
            if self.element_count > 0:
                data["element_count"] = int(self.element_count)
                data["include_corners"] = bool(self.include_corners)
        # Only write opacity when it differs from the default.
        if self.opacity < 1.0:
            data["opacity"] = float(self.opacity)
        return data

    @classmethod
    def deserialize(cls, data: dict) -> HexEdgeFill:
        return cls(
            color=data["color"],
            width=data.get("width", 2.0),
            outline=data.get("outline", False),
            outline_color=data.get("outline_color", "#000000"),
            outline_width=data.get("outline_width", 0.5),
            line_type=data.get("line_type", "solid"),
            dash_length=float(data.get("dash_length", 4.0)),
            gap_length=float(data.get("gap_length", 2.0)),
            element_count=int(data.get("element_count", 0)),
            include_corners=bool(data.get("include_corners", True)),
            opacity=float(data.get("opacity", 1.0)),
        )


@dataclass
class HexStipple:
    """Per-hex stipple (edge gradient) data.

    Renders a gradient band along the outer edges of a stipple region,
    fading from full color/texture at the edge to transparent.  The outer
    boundary is noise-modulated for an organic, terrain-like transition.

    When *texture_id* is set, the gradient bands are filled with a tiled
    texture instead of a flat color, using mask-based compositing.

    The *priority* field enables nested zones: a higher-priority stipple
    extends its gradient into lower-priority neighbors, but not vice versa.
    Two zones at the same priority never bleed into each other.
    """

    color: str = "#6b8c42"
    spread: float = 6.0         # Gradient width in world units (mm)
    falloff: float = 1.0        # Fraction of spread with alpha fade (0-1)
    jitter: float = 0.4         # Noise amplitude (0-1, fraction of spread)
    priority: int = 0           # Nesting level (higher = inner zone)
    inset: float = 0.0          # How far gradient extends inward into hex (mm)
    inset_falloff: float = 1.0  # Fraction of inset with alpha fade (0-1)
    texture_id: str | None = None   # None = color mode, str = texture mode
    texture_zoom: float = 1.0
    texture_rotation: float = 0.0

    def visual_key(self) -> str | tuple:
        """Hashable key for grouping and same-zone detection."""
        if self.texture_id:
            return ("tex", self.texture_id, self.texture_zoom, self.texture_rotation)
        return self.color

    def serialize(self) -> dict:
        d = {
            "color": self.color,
            "spread": self.spread,
            "falloff": self.falloff,
            "jitter": self.jitter,
            "priority": self.priority,
            "inset": self.inset,
            "inset_falloff": self.inset_falloff,
        }
        if self.texture_id is not None:
            d["texture_id"] = self.texture_id
            d["texture_zoom"] = self.texture_zoom
            d["texture_rotation"] = self.texture_rotation
        return d

    @classmethod
    def deserialize(cls, data: dict) -> HexStipple:
        return cls(
            color=data.get("color", "#6b8c42"),
            spread=data.get("spread", 6.0),
            falloff=min(1.0, max(0.0, data.get("falloff", 1.0))),
            jitter=data.get("jitter", 0.4),
            priority=data.get("priority", 0),
            inset=data.get("inset", 0.0),
            inset_falloff=min(1.0, max(0.0, data.get("inset_falloff", 1.0))),
            texture_id=data.get("texture_id"),
            texture_zoom=data.get("texture_zoom", 1.0),
            texture_rotation=data.get("texture_rotation", 0.0),
        )


def _compute_inset_polygon(
    cx: float, cy: float, corners: list[tuple[float, float]], inset: float
) -> QPolygonF | None:
    """Compute a polygon inset from hex corners toward center by *inset* distance.

    Uses the apothem (center-to-edge-midpoint distance) to derive the
    uniform scale factor that shrinks the hex by the requested amount.
    Returns None if the inset is larger than the apothem.
    """
    # Apothem = distance from center to midpoint of first edge
    mx = (corners[0][0] + corners[1][0]) * 0.5
    my = (corners[0][1] + corners[1][1]) * 0.5
    dx, dy = mx - cx, my - cy
    apothem = (dx * dx + dy * dy) ** 0.5
    if apothem <= inset:
        return None
    scale = 1.0 - inset / apothem
    return QPolygonF(
        [QPointF(cx + (x - cx) * scale, cy + (y - cy) * scale) for x, y in corners]
    )


@dataclass
class GrungeFill:
    """Per-hex grunge fill — an inset irregular blob with optional outline.

    Rendered *on top of* a regular hex fill (so the underlying hex color can
    remain visible around the grunge shape).  Adjacent hexes with an identical
    grunge (same paint-mode + exact RGBA color or same texture_id) are merged
    at their shared edge (no inset on that edge) so their shapes connect.
    """

    paint_mode: str = "color"           # "color" or "texture"
    color: str = "#808080"              # hex string "#RRGGBB" / "#AARRGGBB"
    texture_id: str = ""                # when paint_mode == "texture"
    texture_zoom: float = 1.0           # body texture pattern scale
    texture_rotation: float = 0.0       # body texture pattern rotation (deg)

    # Shape controls — HexDraw "Automatic Boundaries" semantics.
    # All sliders at their defaults (distance=0, shifts=1.0) produce a plain
    # hex polygon, so a freshly-placed grunge with zero params fills the hex.
    distance:  float = 0.2    # -0.3..0.5 inset of exposed edges (fraction of R);
                              # negative = bleed OUT past the hex edges into neighbours
    in_shift:  float = 1.0    # 0..2 (<1 = pull 2-of-3 junction corner inward)
    out_shift: float = 1.2    # 0..2 (>1 = push 1-of-3 junction corner outward)
    points:    int   = 7      # intermediate control points per edge
    jitter:    float = 0.4    # 0..1 stable-seeded point perturbation
    seed:      int   = 0      # per-hex RNG seed → reproducible shape

    # Outline
    outline: bool = False
    outline_paint_mode: str = "color"   # "color" or "texture"
    outline_color: str = "#000000"
    outline_texture_id: str = ""
    outline_width: float = 3.0          # width in world units (mm)
    outline_tex_scale: float = 1.0      # outline texture pattern scale
    outline_tex_rotation: float = 0.0   # outline texture rotation (degrees)
    outline_opacity: float = 1.0        # outline only, independent of body opacity

    # When True, edges whose neighbour hex lies OUTSIDE the map (invalid hex)
    # are treated like merged edges: the grunge shape sits flush against the
    # raw hex edge and the outline is suppressed there, so after the map's
    # grid clip the grunge reads as "continuing beyond the map boundary"
    # instead of being visibly rounded off at the edge.
    extend_at_edge: bool = False

    # Soft-edge hardness (1.0 = hard edge, < 1.0 = feathered halo around
    # the blob that fades into transparency).  Only applied in colour paint
    # mode; texture mode keeps its hard edge.
    hardness: float = 1.0

    # Erode: 0 = pristine blob, 1 = maximum erosion.  Punches irregular
    # holes out of the alpha mask of the grunge body — stronger near the
    # silhouette boundary but with some baseline holes inside too.  Seeded
    # from ``seed`` so the pattern is reproducible per hex.  Only applies
    # in colour paint mode (texture mode keeps its full silhouette).
    erode: float = 0.0

    # Body opacity — 1.0 = fully opaque grunge, < 1.0 = translucent.
    # Independent of outline_opacity (outline has its own slider).
    opacity: float = 1.0

    # ---- Caches (lazy, not serialised) ----
    # Chaikin-smoothed path cache — _grunge_path previously ran full
    # Chaikin smoothing (3 passes × N points) on every frame per
    # outlined hex (200+ Chaikin runs/frame on big grunge fields).
    # Keyed by (geometry params, merged_edges, layout.size).
    _path_cache: object | None = field(default=None, repr=False, compare=False)
    _path_cache_key: tuple | None = field(default=None, repr=False, compare=False)
    # Outline subpaths cache — _grunge_outline_subpaths runs Chaikin
    # per visible run per hex per frame; also cached per key.
    _outline_subpaths_cache: object | None = field(default=None, repr=False, compare=False)
    _outline_subpaths_cache_key: tuple | None = field(default=None, repr=False, compare=False)

    def serialize(self) -> dict:
        d: dict = {
            "paint_mode": self.paint_mode,
            "distance": round(self.distance, 4),
            "in_shift": round(self.in_shift, 4),
            "out_shift": round(self.out_shift, 4),
            "points": int(self.points),
            "jitter": round(self.jitter, 4),
            "seed": int(self.seed),
        }
        if self.paint_mode == "texture":
            d["texture_id"] = self.texture_id
            if self.texture_zoom != 1.0:
                d["texture_zoom"] = round(self.texture_zoom, 3)
            if self.texture_rotation != 0.0:
                d["texture_rotation"] = round(self.texture_rotation, 2)
        else:
            d["color"] = self.color
        if self.outline:
            d["outline"] = True
            d["outline_paint_mode"] = self.outline_paint_mode
            d["outline_width"] = round(self.outline_width, 3)
            if self.outline_paint_mode == "texture":
                d["outline_texture_id"] = self.outline_texture_id
                d["outline_tex_scale"] = round(self.outline_tex_scale, 3)
                d["outline_tex_rotation"] = round(self.outline_tex_rotation, 2)
            else:
                d["outline_color"] = self.outline_color
            if self.outline_opacity != 1.0:
                d["outline_opacity"] = round(self.outline_opacity, 3)
        if self.extend_at_edge:
            d["extend_at_edge"] = True
        if self.hardness != 1.0:
            d["hardness"] = self.hardness
        if self.erode != 0.0:
            d["erode"] = round(self.erode, 4)
        if self.opacity != 1.0:
            d["opacity"] = round(self.opacity, 4)
        return d

    @classmethod
    def deserialize(cls, data: dict) -> GrungeFill:
        return cls(
            paint_mode=data.get("paint_mode", "color"),
            color=data.get("color", "#808080"),
            texture_id=data.get("texture_id", ""),
            texture_zoom=float(data.get("texture_zoom", 1.0)),
            texture_rotation=float(data.get("texture_rotation", 0.0)),
            distance=float(data.get("distance", 0.25)),
            in_shift=float(data.get("in_shift", 1.0)),
            out_shift=float(data.get("out_shift", 1.0)),
            points=int(data.get("points", 4)),
            jitter=float(data.get("jitter", 0.0)),
            seed=int(data.get("seed", 0)),
            outline=bool(data.get("outline", False)),
            outline_paint_mode=data.get("outline_paint_mode", "color"),
            outline_color=data.get("outline_color", "#000000"),
            outline_texture_id=data.get("outline_texture_id", ""),
            outline_width=float(data.get("outline_width", 3.0)),
            outline_tex_scale=float(data.get("outline_tex_scale", 1.0)),
            outline_tex_rotation=float(data.get("outline_tex_rotation", 0.0)),
            outline_opacity=float(data.get("outline_opacity", 1.0)),
            extend_at_edge=bool(data.get("extend_at_edge", False)),
            hardness=float(data.get("hardness", 1.0)),
            erode=float(data.get("erode", 0.0)),
            opacity=float(data.get("opacity", 1.0)),
        )

    def merge_key(self) -> tuple:
        """Return the key used for 'same fill' comparison when deciding whether
        to merge with an adjacent hex at their shared edge.

        Rule (user spec): exact RGBA match for colours, texture_id match for
        textures.  Shape parameters (distance/shift/points/jitter) and outline
        settings are intentionally NOT compared — they can differ per hex and
        the merge is purely about the painted body.

        Body opacity IS part of the key — two grunges with the same colour
        but different opacities cannot visually merge into a single blob
        (one opacity would have to win, breaking the intent of the slider).
        """
        op = round(float(self.opacity), 3)
        if self.paint_mode == "texture":
            return ("texture", self.texture_id, op)
        return ("color", self.color.lower(), op)


class FillLayer(Layer):
    clip_to_grid = True

    @property
    def cacheable(self) -> bool:
        """Quality mode: screen-res cache (sharp). Performance mode: world-res cache."""
        return not _quality_mode

    def __init__(self, name: str = "Fill"):
        super().__init__(name)
        self.fills: dict[Hex, QColor] = {}
        self.dot_colors: dict[Hex, QColor] = {}
        self.coord_colors: dict[Hex, QColor] = {}
        self.textures: dict[Hex, HexTexture] = {}
        self.edge_fills: dict[Hex, HexEdgeFill] = {}
        self.stipples: dict[Hex, HexStipple] = {}
        self.grunges: dict[Hex, GrungeFill] = {}
        # Per-hex overrides for the Hex paint mode (Color + Texture both).
        # Default 1.0 (= full opacity, hard edges = original crisp polygon).
        # Only stored for hexes that differ from the default so the dicts
        # stay empty for projects that never touched the new sliders.
        self.opacities: dict[Hex, float] = {}
        self.hardnesses: dict[Hex, float] = {}
        # Per-hex "Extend past map edge" flag — when True AND hardness<1
        # AND the hex sits at the map boundary, the hex sides facing
        # out-of-map stay HARD (no soft fringe), identical to the
        # Grunge-mode mechanism.  Default False.
        self.extend_at_edges: dict[Hex, bool] = {}
        # "Hide Hex" marks: center-dot, coordinate label and all hexsides
        # touching one of these hexes are suppressed at render time.
        self.hidden_hexes: set[Hex] = set()
        # "Hide Coordinates" marks: only the coordinate label is suppressed
        # (center dot + hexsides + grid line stay visible).  Independent
        # of hidden_hexes — if a hex is in both, the full-hide wins.
        self.hidden_coord_hexes: set[Hex] = set()
        # Bumped whenever dot_colors / coord_colors / hidden_hexes mutate.
        # Canvas reads this to invalidate the grid cache without triggering
        # a full FillLayer repaint (those dicts are rendered by the grid
        # renderer, not by FillLayer.paint()).
        self._overrides_version: int = 0
        # Cache of merged grunge body silhouettes keyed by (merge_key, comp_idx).
        # Each entry: {"rep": GrungeFill, "path": QPainterPath,
        #              "hexes": frozenset[Hex], "soft_img": QImage | None,
        #              "soft_img_key": tuple | None, "soft_img_rect": QRectF}
        # Invalidated (set to None) whenever grunges / layout change outside
        # the defer window — rebuilt lazily on the next paint.
        # ``_grunge_cache_stale`` is a defer-safe invalidation flag: during
        # the defer window set_grunge marks stale INSTEAD of nulling the
        # cache so the drag loop can keep reusing the old silhouettes and
        # render newly placed hexes as a cheap hard-edge overlay on top.
        # The next paint outside defer promotes stale → full rebuild.
        self._grunge_body_cache: dict[tuple, dict] | None = None
        self._grunge_body_cache_size: float = 0.0
        self._grunge_cache_stale: bool = False
        # Colour off-screen buffer with dirty-region tracking (mirrors _tex_buffer).
        # Stores all colour-filled hexes pre-rendered into a pixmap so that only
        # the changed hex needs to be repainted on each edit.
        self._color_buffer: QPixmap | None = None
        self._color_buffer_bounds: QRectF | None = None
        self._dirty_color_hexes: set[Hex] | None = None  # None = full repaint

        # Texture off-screen buffer with dirty-region tracking
        self._tex_buffer: QPixmap | None = None
        self._tex_buffer_bounds: QRectF | None = None
        self._dirty_hexes: set[Hex] | None = None  # None = full repaint
        self._texture_pixmap_cache: dict[str, QPixmap] = {}

        # Overlay unified-polygon cache: per overlay-group (same colour,
        # opacity, hardness, extend) we previously built the unified
        # polygon via N-1 QPainterPath.united() calls on EVERY paint
        # (even when buffer was valid and nothing had changed).  Cached
        # by frozenset of hexes + layout.size so pan/zoom reuses it;
        # invalidated by _invalidate_overlay_cache and layout changes.
        self._overlay_union_cache: dict[tuple, "QPainterPath"] = {}

        # Stipple band-point cache (perf-audit Phase 3.2).  Per-edge
        # noise-modulated outer+inner point lists are the expensive part
        # of _paint_stipples — they do 16 trig ops + 16 seeded RNG calls
        # per edge per hex per frame.  Key includes everything that
        # affects the point positions; the random seed is derived from
        # the edge coords alone so cached values are reproducible.
        # Invalidated by mark_dirty (stipple mutation) and layout change.
        self._stipple_band_cache: dict[tuple, tuple[list, list]] = {}
        self._stipple_band_cache_layout: tuple | None = None

        # Edge-fill off-screen buffer (perf-audit Phase 3.3).  The
        # per-hex ``setClipPath + drawPolygon`` loop runs for every
        # edge fill on every paint call — at 500 edge-fill hexes
        # that's 500 clip-path setups + 500 drawPolygons per frame.
        # Cache the finished render into a QPixmap keyed by
        # (viewport_bounds, device_scale) and blit on subsequent
        # repaints until an edge-fill mutates or layout changes.
        self._edge_buffer: QPixmap | None = None
        self._edge_buffer_bounds: QRectF | None = None
        self._edge_buffer_scale: tuple[float, float] | None = None

        # ----- Grunge layer-level effects -----
        # Applied as a single combined pass to all grunge contours (merged
        # multi-hex blobs share one shadow / bevel).  Mirrors the HexsideLayer
        # shadow/bevel model; names match so the base-class helpers in
        # base_layer.py can be reused directly.
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"            # "outer" | "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0
        # Bevel / emboss
        self.bevel_enabled: bool = False
        self.bevel_type: str = "inner"             # "inner" | "outer"
        self.bevel_angle: float = 120.0
        self.bevel_size: float = 3.0
        self.bevel_depth: float = 0.5
        self.bevel_highlight_color: str = "#ffffff"
        self.bevel_highlight_opacity: float = 0.75
        self.bevel_shadow_color: str = "#000000"
        self.bevel_shadow_opacity: float = 0.75
        # Structure (texture bump-map applied inside the Grunge composite).
        # Uses base_layer._apply_structure_to_composite() and bevel_angle for
        # the emboss lighting direction.
        self.structure_enabled: bool = False
        self.structure_pattern_id: str | None = None
        self.structure_scale: float = 1.0
        self.structure_depth: float = 50.0
        self.structure_invert: bool = False

        # When True, the Grunge OUTLINE pass is skipped inside the Shadow /
        # Bevel / Structure composite and redrawn separately on TOP of the
        # finished composite instead — so the outline stays crisp and is
        # not darkened or embossed by the effects.
        self.grunge_outline_above_effects: bool = False
        self._skip_grunge_outline_in_content: bool = False

        # Optional predicate used by Grunge rendering to detect edges that
        # face OUT of the map (invalid hex neighbours), so grunge blobs
        # with ``extend_at_edge`` enabled can bleed past the map boundary
        # instead of rounding inward.  Set from canvas / export.
        self._valid_hex_pred = None   # type: ignore[assignment]

    def set_valid_hex_predicate(self, pred) -> None:
        """Supply a callable ``pred(Hex) -> bool`` that returns True when the
        hex is part of the current map.  Needed by Grunge's extend-at-edge
        option.  Pass ``None`` to disable the check (default).
        """
        self._valid_hex_pred = pred

    # --- Dirty tracking ---

    def mark_dirty(self) -> None:
        """Full invalidation — discard both off-screen buffers."""
        super().mark_dirty()
        self._dirty_hexes = None
        self._dirty_color_hexes = None
        self._tex_buffer = None
        self._color_buffer = None
        self._overlay_union_cache.clear()
        self._stipple_band_cache.clear()
        self._stipple_band_cache_layout = None
        self._edge_buffer = None
        self._edge_buffer_bounds = None
        self._edge_buffer_scale = None

    def unload_render_caches(self) -> None:
        """Drop the batched colour / texture buffers 5 s after hide.

        Keeps the ``colors`` / ``textures`` / ``grunges`` model dicts —
        those are the user's actual fills, not caches.  Next paint
        rebuilds the batched QPixmaps lazily from the models.
        """
        self._tex_buffer = None
        self._tex_buffer_bounds = None
        self._color_buffer = None
        self._color_buffer_bounds = None
        self._dirty_hexes = None
        self._dirty_color_hexes = None
        self._overlay_union_cache.clear()
        self._stipple_band_cache.clear()
        self._stipple_band_cache_layout = None
        self._edge_buffer = None
        self._edge_buffer_bounds = None
        self._edge_buffer_scale = None
        super().unload_render_caches()

    def _mark_hex_dirty(self, hex_coord: Hex) -> None:
        """Mark a single hex as needing repaint (incremental)."""
        if self._dirty_hexes is not None:
            self._dirty_hexes.add(hex_coord)
        if self._dirty_color_hexes is not None:
            self._dirty_color_hexes.add(hex_coord)
        # Edge-fill buffer has no per-hex dirty tracking (minor compared
        # to colour/texture buffers), so any hex mutation invalidates it
        # fully.  Rebuild amortises across subsequent pan/zoom frames.
        self._edge_buffer = None
        self._edge_buffer_bounds = None
        self._edge_buffer_scale = None
        # Invalidate canvas-level cache so paintEvent re-calls paint().
        # NOTE: do NOT null `_cache_pixmap` here.  `_cache_dirty = True`
        # alone is enough to force the canvas to rebuild on the next
        # paint — the canvas's cache_valid check is
        # `(not _cache_dirty) and _cache_pixmap is not None`, so the
        # cached pixmap stays available as a stale fallback while the
        # deferred-rebuild timer is still running.  Nulling the pixmap
        # made the whole map flash through a transparent intermediate
        # frame when the direct-render path got invoked between the
        # mouse event and the cache rebuild (right-click delete flicker).
        self._cache_dirty = True

    # --- Mutation methods (use _mark_hex_dirty for incremental updates) ---

    def get_hex_opacity(self, h: Hex) -> float:
        """Return the per-hex opacity (1.0 when not explicitly set)."""
        return float(self.opacities.get(h, 1.0))

    def get_hex_hardness(self, h: Hex) -> float:
        """Return the per-hex edge hardness (1.0 when not explicitly set
        — crisp polygon edges).  Values < 1.0 feather the hex edges that
        face a different / empty neighbour."""
        return float(self.hardnesses.get(h, 1.0))

    def set_hex_opacity(self, h: Hex, value: float) -> None:
        v = max(0.0, min(1.0, float(value)))
        if abs(v - 1.0) < 1e-4:
            self.opacities.pop(h, None)
        else:
            self.opacities[h] = v
        self._invalidate_overlay_cache_for(h)

    def set_hex_hardness(self, h: Hex, value: float) -> None:
        v = max(0.0, min(1.0, float(value)))
        if abs(v - 1.0) < 1e-4:
            self.hardnesses.pop(h, None)
        else:
            self.hardnesses[h] = v
        self._invalidate_overlay_cache_for(h)

    def get_hex_extend_at_edge(self, h: Hex) -> bool:
        return bool(self.extend_at_edges.get(h, False))

    def set_hex_extend_at_edge(self, h: Hex, value: bool) -> None:
        if value:
            self.extend_at_edges[h] = True
        else:
            self.extend_at_edges.pop(h, None)
        self._invalidate_overlay_cache_for(h)

    def _invalidate_overlay_cache_for(self, h: Hex) -> None:
        """Soft/opacity changes bypass the color/texture buffers — mark
        the layer dirty so the next paint recomputes.  Neighbour hexes
        may also need a redraw (their soft-edge pattern depends on this
        hex), so we flag a full repaint."""
        self._dirty_color_hexes = None
        self._dirty_hexes = None
        # Any overlay-set change invalidates the unified-polygon cache
        # (the frozenset of hexes per group may change).
        self._overlay_union_cache.clear()
        self.mark_dirty()

    def set_fill(self, hex_coord: Hex, color: QColor) -> None:
        self.fills[hex_coord] = QColor(color)
        # A hex has either color or texture, not both
        self.textures.pop(hex_coord, None)
        self._mark_hex_dirty(hex_coord)

    def clear_fill(self, hex_coord: Hex) -> QColor | None:
        result = self.fills.pop(hex_coord, None)
        # When the hex loses its fill, drop per-hex overlay settings too
        # so they do not haunt a future repaint.
        self.opacities.pop(hex_coord, None)
        self.hardnesses.pop(hex_coord, None)
        self.extend_at_edges.pop(hex_coord, None)
        self._mark_hex_dirty(hex_coord)
        return result

    def get_fill(self, hex_coord: Hex) -> QColor | None:
        return self.fills.get(hex_coord)

    def set_dot_color(self, hex_coord: Hex, color: QColor) -> None:
        self.dot_colors[hex_coord] = QColor(color)
        self._overrides_version += 1

    def clear_dot_color(self, hex_coord: Hex) -> QColor | None:
        result = self.dot_colors.pop(hex_coord, None)
        if result is not None:
            self._overrides_version += 1
        return result

    def get_dot_color(self, hex_coord: Hex) -> QColor | None:
        return self.dot_colors.get(hex_coord)

    def set_coord_color(self, hex_coord: Hex, color: QColor) -> None:
        self.coord_colors[hex_coord] = QColor(color)
        self._overrides_version += 1

    def clear_coord_color(self, hex_coord: Hex) -> QColor | None:
        result = self.coord_colors.pop(hex_coord, None)
        if result is not None:
            self._overrides_version += 1
        return result

    def get_coord_color(self, hex_coord: Hex) -> QColor | None:
        return self.coord_colors.get(hex_coord)

    def set_texture(self, hex_coord: Hex, texture: HexTexture) -> None:
        self.textures[hex_coord] = texture
        # A hex has either texture or color, not both
        self.fills.pop(hex_coord, None)
        self._mark_hex_dirty(hex_coord)

    def clear_texture(self, hex_coord: Hex) -> HexTexture | None:
        result = self.textures.pop(hex_coord, None)
        # When the hex loses its texture, drop per-hex overlay settings
        # too so they do not haunt a future repaint.
        self.opacities.pop(hex_coord, None)
        self.hardnesses.pop(hex_coord, None)
        self.extend_at_edges.pop(hex_coord, None)
        self._mark_hex_dirty(hex_coord)
        return result

    def get_texture(self, hex_coord: Hex) -> HexTexture | None:
        return self.textures.get(hex_coord)

    def set_edge_fill(self, hex_coord: Hex, edge_fill: HexEdgeFill) -> None:
        self.edge_fills[hex_coord] = edge_fill
        self._mark_hex_dirty(hex_coord)

    def clear_edge_fill(self, hex_coord: Hex) -> HexEdgeFill | None:
        result = self.edge_fills.pop(hex_coord, None)
        self._mark_hex_dirty(hex_coord)
        return result

    def get_edge_fill(self, hex_coord: Hex) -> HexEdgeFill | None:
        return self.edge_fills.get(hex_coord)

    def set_stipple(self, hex_coord: Hex, stipple: HexStipple) -> None:
        self.stipples[hex_coord] = stipple
        # Only invalidate the layer cache — stipple rendering is done
        # directly in _paint_stipples() and NOT through the color/texture
        # off-screen buffers.  Using _mark_hex_dirty() would add hexes to
        # _dirty_color_hexes, triggering an incremental color-buffer update
        # that creates visible artifacts at hex boundaries (because
        # non-dirty neighbors' expanded fill polygons overlap the cleared
        # dirty area but aren't redrawn).
        self._cache_dirty = True
        self._cache_pixmap = None

    def clear_stipple(self, hex_coord: Hex) -> HexStipple | None:
        result = self.stipples.pop(hex_coord, None)
        if result is not None:
            # Invalidate the canvas cache so the stipple pass re-runs,
            # but DO NOT touch the colour / texture off-screen buffers
            # (mark_dirty() would — and that's what caused the full-map
            # colourless flash after a right-click stipple delete).
            self._cache_dirty = True
            self._cache_pixmap = None
        return result

    def get_stipple(self, hex_coord: Hex) -> HexStipple | None:
        return self.stipples.get(hex_coord)

    # --- Grunge fills -----------------------------------------------------

    def set_grunge(self, hex_coord: Hex, grunge: GrungeFill) -> None:
        """Place or replace a grunge fill on a hex.

        During the defer window (active drag or zoom) we only mark the
        body cache STALE for ISOLATED new hexes — the paint loop reuses
        the existing silhouettes and overlays the newly placed hex with
        a cheap hard-edge fill.  Outside the defer window we invalidate
        properly so the next paint triggers a full rebuild that reflects
        the new merge topology.

        IMPORTANT: when the new hex (a) replaces an existing grunge with
        a different merge_key, or (b) touches any neighbour grunge that
        shares the NEW merge_key, we MUST invalidate the cache even
        during defer — otherwise the overlay draws a hard-edged square
        over a region that the cached unified path still thinks is its
        feathered outer edge, producing visible seams right at the hex
        boundary (and stale ``_last_seg_visible`` flags on the old
        neighbour make its outline cut straight across the shared
        edge).
        """
        old_grunge = self.grunges.get(hex_coord)
        self.grunges[hex_coord] = grunge
        new_key = grunge.merge_key()
        # Case (a): replacing an existing grunge with a different merge
        # key changes the connected-component topology and the old
        # neighbour outlines need to re-evaluate their shared edges.
        key_changed = (
            old_grunge is not None
            and old_grunge.merge_key() != new_key
        )
        # Case (b): any same-key neighbour means the new hex will merge
        # into an existing blob — can't be a disposable hard overlay.
        touches_same_blob = False
        if not key_changed:
            for d in range(6):
                nb = hex_neighbor(hex_coord, d)
                ng = self.grunges.get(nb)
                if ng is not None and nb != hex_coord and ng.merge_key() == new_key:
                    touches_same_blob = True
                    break

        # The overlay path (see _paint_grunge_content line ~2212) renders
        # newly-placed hexes with a HARD-EDGED painter.drawPath — it does
        # NOT apply erode holes, hardness feathering, or outline carving.
        # That's fine for simple solid grunges during a drag, but for
        # grunges with non-trivial rendering (erode > 0, hardness < 1,
        # outline enabled) the overlay would visibly differ from the
        # committed render → "the first hex has no erode until I place a
        # second hex" bug.  Force a full rebuild in those cases so the
        # user sees the real appearance on the very first paint.
        needs_full_render = (
            float(getattr(grunge, "erode", 0.0)) > 1e-4
            or float(getattr(grunge, "hardness", 1.0)) < 0.99
            or bool(getattr(grunge, "outline", False))
        )
        if (Layer._cache_defer_active
                and self._grunge_body_cache is not None
                and not key_changed
                and not touches_same_blob
                and not needs_full_render):
            # Isolated simple new hex → cheap overlay path is safe.
            self._grunge_cache_stale = True
        else:
            self._grunge_body_cache = None
            self._grunge_cache_stale = False
        self.mark_dirty()

    def clear_grunge(self, hex_coord: Hex) -> GrungeFill | None:
        result = self.grunges.pop(hex_coord, None)
        if result is not None:
            # Removal changes which neighbour edges are "exposed" and the
            # removed hex must disappear immediately.  Null the grunge
            # merged-body cache + the canvas-level cache so the grunge
            # pass re-runs — but DO NOT call the layer-wide
            # ``mark_dirty()``.  mark_dirty() also nukes the colour /
            # texture off-screen buffers, which are completely unrelated
            # to grunges.  That's what was making the whole map briefly
            # go colourless after a right-click grunge delete (buffers
            # rebuilt from scratch during the next paint).
            self._grunge_body_cache = None
            self._grunge_cache_stale = False
            self._cache_dirty = True
            self._cache_pixmap = None
        return result

    def get_grunge(self, hex_coord: Hex) -> GrungeFill | None:
        return self.grunges.get(hex_coord)

    # --- Hide Hex ---------------------------------------------------------

    def set_hex_hidden(self, hex_coord: Hex) -> None:
        """Mark a hex as hidden: its center dot, coord label and any hexside
        touching it will be suppressed on render.

        Only bumps ``_overrides_version`` so the grid-cache rebuilds. The
        FillLayer pixmap cache is NOT invalidated — hidden_hexes is read by
        the grid renderer and by HexsideLayer via set_hidden_hexes(), not by
        FillLayer.paint().
        """
        if hex_coord not in self.hidden_hexes:
            self.hidden_hexes.add(hex_coord)
            self._overrides_version += 1

    def clear_hex_hidden(self, hex_coord: Hex) -> bool:
        """Un-hide a hex.  Returns True when a change was made."""
        if hex_coord in self.hidden_hexes:
            self.hidden_hexes.discard(hex_coord)
            self._overrides_version += 1
            return True
        return False

    def is_hex_hidden(self, hex_coord: Hex) -> bool:
        return hex_coord in self.hidden_hexes

    def set_hex_coord_hidden(self, hex_coord: Hex) -> None:
        """Mark a hex so its coordinate label is suppressed on render.
        Dot, hexsides and grid line remain visible."""
        if hex_coord not in self.hidden_coord_hexes:
            self.hidden_coord_hexes.add(hex_coord)
            self._overrides_version += 1

    def clear_hex_coord_hidden(self, hex_coord: Hex) -> bool:
        """Un-hide a hex's coordinate label.  Returns True on change."""
        if hex_coord in self.hidden_coord_hexes:
            self.hidden_coord_hexes.discard(hex_coord)
            self._overrides_version += 1
            return True
        return False

    def is_hex_coord_hidden(self, hex_coord: Hex) -> bool:
        return hex_coord in self.hidden_coord_hexes

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        # Expand viewport by hex_size to catch hexes at edges (used by edge_fills)
        margin = layout.size_x
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        # Draw colour fills via off-screen buffer (incremental updates)
        if self.fills:
            self._paint_colors(painter, viewport_rect, layout)

        # Draw texture fills via off-screen buffer
        if self.textures:
            self._paint_textures(painter, viewport_rect, layout)

        # Draw stipple (edge scatter) dots - below Hex Edge.
        if self.stipples:
            self._paint_stipples(painter, viewport_rect, layout)

        # Draw grunge fills - below Hex Edge so the inner border always
        # stays visible on top of a grunge body.
        if self.grunges:
            self._paint_grunges(painter, expanded, layout)

        # Draw edge fills (Hex Edge inner borders) ON TOP of grunge and
        # stipple so the border reads as a hard boundary that is never
        # obscured by softer in-hex decoration.
        if self.edge_fills:
            self._paint_edges(painter, viewport_rect, layout)

    def _paint_edges(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Render Hex-Edge inner-border fills via an off-screen QPixmap.

        Perf-audit Phase 3.3: the previous implementation iterated every
        ``edge_fill`` entry on every paint call (setClipPath +
        drawPolygon per hex, plus an optional outline).  With 500 edge
        fills that's 500+ painter ops per frame of pan/zoom.  This
        method pre-renders the whole lot into a cached QPixmap keyed by
        (viewport + device_scale) — subsequent repaints at the same
        zoom/pan reuse the pixmap for a single drawPixmap call.
        Invalidated by _mark_hex_dirty on any edge-fill mutation and by
        mark_dirty on layout change.
        """
        if not self.edge_fills:
            return

        # Build / reuse the off-screen buffer.
        xform = painter.transform()
        sx = float(xform.m11()) or 1.0
        sy = float(xform.m22()) or 1.0

        margin = layout.size_x
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        # Buffer dimensions in device pixels.
        dev_w = int(math.ceil(expanded.width() * abs(sx))) + 2
        dev_h = int(math.ceil(expanded.height() * abs(sy))) + 2

        # Skip caching for degenerate / huge buffers — fall back to
        # direct paint (same as the pre-optimisation behaviour).
        _MAX_PIX = 25_000_000
        use_buffer = dev_w > 0 and dev_h > 0 and dev_w * dev_h <= _MAX_PIX

        if use_buffer:
            buf_key_bounds = (
                round(expanded.left(), 2), round(expanded.top(), 2),
                round(expanded.width(), 2), round(expanded.height(), 2),
            )
            buf_key_scale = (round(sx, 4), round(sy, 4))
            # Pixmap covers dev_w x dev_h DEVICE pixels; its world-space
            # footprint is dev_w / sx wide (slightly larger than
            # `expanded` because of the +2 AA padding).  Drawing it into
            # `expanded` directly would compress it by (dev_w-2)/dev_w,
            # shifting every edge-fill a sub-pixel toward the top-left —
            # highly visible in the small tool-preview widget.
            world_w = dev_w / abs(sx)
            world_h = dev_h / abs(sy)
            dst_rect = QRectF(expanded.left(), expanded.top(), world_w, world_h)

            if (self._edge_buffer is not None
                    and not self._edge_buffer.isNull()
                    and self._edge_buffer_bounds == buf_key_bounds
                    and self._edge_buffer_scale == buf_key_scale):
                # Cache hit — blit at the world-rect that matches the
                # pixmap's actual device-pixel footprint (not `expanded`
                # — see dst_rect comment above).
                painter.drawPixmap(
                    dst_rect,
                    self._edge_buffer,
                    QRectF(self._edge_buffer.rect()),
                )
                return

            # Cache miss — allocate a fresh pixmap and paint into it.
            pixmap = QPixmap(dev_w, dev_h)
            pixmap.fill(Qt.GlobalColor.transparent)
            bp = QPainter(pixmap)
            try:
                bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                # Map world coords → buffer coords.
                bp.translate(-expanded.left() * abs(sx), -expanded.top() * abs(sy))
                bp.scale(abs(sx), abs(sy))
                self._paint_edges_into(bp, expanded, layout)
            finally:
                bp.end()
            self._edge_buffer = pixmap
            self._edge_buffer_bounds = buf_key_bounds
            self._edge_buffer_scale = buf_key_scale
            painter.drawPixmap(
                dst_rect, pixmap, QRectF(pixmap.rect()),
            )
            return

        # Fallback: direct render (buffer too large).
        self._paint_edges_into(painter, expanded, layout)

    def _paint_edges_into(
        self, painter: QPainter, expanded: QRectF, layout: Layout,
    ) -> None:
        """Actual edge-fill paint body — extracted so the buffered path
        and the fallback direct-paint path share the same renderer."""
        base_opacity = painter.opacity()
        for hex_coord, edge_fill in self.edge_fills.items():
            cx, cy = hex_to_pixel(layout, hex_coord)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            corners = hex_corners(layout, hex_coord)
            polygon = QPolygonF([QPointF(x, y) for x, y in corners])

            clip_path = QPainterPath()
            clip_path.addPolygon(polygon)
            clip_path.closeSubpath()

            # Per-hex opacity multiplies into the painter's current
            # opacity (so layer opacity still composes on top).
            hex_opacity = float(getattr(edge_fill, "opacity", 1.0))
            painter.setOpacity(base_opacity * max(0.0, min(1.0, hex_opacity)))

            lt = getattr(edge_fill, "line_type", "solid")
            fc_count = int(getattr(edge_fill, "element_count", 0))
            fc_mode = (lt in ("dashed", "dotted") and fc_count > 0)

            # Fixed-count override: draw exactly N discrete elements
            # per hex edge.  Delegated to a dedicated helper so the
            # per-edge geometry + corner-dedup logic stays isolated
            # from the continuous-dash path below.
            if fc_mode:
                self._paint_hex_edge_fixed_count(
                    painter, clip_path, corners, edge_fill, lt, fc_count,
                )
                continue

            # When dashed / dotted + outline is enabled, we use the
            # "wider pen first + narrower pen on top" idiom along the
            # SAME hex polygon so each dash / dot visibly wraps in the
            # outline colour.  Drawing the outline on a separate inset
            # polygon would shift the dash phase (different perimeter
            # length) and the outline band would not align per-dash.
            # For solid lines we keep the inset-polygon approach since
            # there's no per-dash concern and the inset gives a clean
            # continuous inner ring.
            use_wider_outline = (
                edge_fill.outline
                and lt in ("dashed", "dotted")
                and float(edge_fill.outline_width) > 0.0
            )

            # Clip to hex for both passes so the pen is halved (inner
            # half visible, outer half clipped).
            painter.save()
            painter.setClipPath(clip_path)

            # Pass 1: outline — wider pen, tangentially extended dash.
            # Only run when we're using the wider-pen idiom.
            if use_wider_outline:
                ol_w_inner = max(0.1, float(edge_fill.outline_width))
                total_pen_w = (edge_fill.width + ol_w_inner) * 2
                ol_pen = QPen(QColor(edge_fill.outline_color), total_pen_w)
                ol_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                dash = max(0.1, float(getattr(edge_fill, "dash_length", 4.0)))
                gap = max(0.1, float(getattr(edge_fill, "gap_length", 2.0)))
                if lt == "dotted":
                    ol_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    ol_pen.setDashPattern([0.01, (gap + dash) / total_pen_w])
                else:
                    # Extend outline dash by ol_w on each tangential end
                    # so the outline wraps the full dash rectangle (not
                    # just the inner long side).  Shrink the gap by the
                    # same amount so the period (= dash + gap) and the
                    # dash centres stay aligned with the main pass.
                    # setDashOffset(+D) SKIPS D pen-width units into the
                    # pattern, so at path pos 0 we're D units into the
                    # dash — i.e. the dash effectively began D units
                    # BEFORE 0.  We want a -ol_w pixel start, so D =
                    # ol_w / total_pen_w (positive).
                    ol_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    ol_dash_px = dash + 2.0 * ol_w_inner
                    ol_gap_px = max(0.01, gap - 2.0 * ol_w_inner)
                    ol_pen.setDashPattern(
                        [ol_dash_px / total_pen_w, ol_gap_px / total_pen_w],
                    )
                    ol_pen.setDashOffset(ol_w_inner / total_pen_w)
                painter.setPen(ol_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(polygon)

            # Pass 2: main edge — 2x width so inner half = desired width.
            pen_w = edge_fill.width * 2
            pen = QPen(QColor(edge_fill.color), pen_w)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            if lt in ("dashed", "dotted") and pen_w > 0:
                dash = max(0.1, float(getattr(edge_fill, "dash_length", 4.0)))
                gap = max(0.1, float(getattr(edge_fill, "gap_length", 2.0)))
                if lt == "dotted":
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    pen.setDashPattern([0.01, (gap + dash) / pen_w])
                else:
                    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    pen.setDashPattern([dash / pen_w, gap / pen_w])
            else:
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolygon(polygon)
            painter.restore()

            # Solid-line outline: use the inset-polygon approach (clean
            # continuous inner ring).  Skipped for dashed / dotted —
            # those are handled by the wider-pen pass 1 above.
            if edge_fill.outline and lt == "solid":
                inset = _compute_inset_polygon(cx, cy, corners, edge_fill.width)
                if inset is not None:
                    painter.save()
                    painter.setClipPath(clip_path)
                    ol_pen = QPen(
                        QColor(edge_fill.outline_color),
                        edge_fill.outline_width,
                    )
                    ol_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                    ol_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    painter.setPen(ol_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPolygon(inset)
                    painter.restore()

        # Restore the painter's original opacity after the per-hex loop
        # so downstream render passes aren't affected.
        painter.setOpacity(base_opacity)

    @staticmethod
    def _hex_edge_fixed_positions(
        count: int, include_corners: bool, edge_len: float, element_size: float,
    ) -> list[float]:
        """Return t-positions (0..1 along the edge) for N fixed-count
        elements per hex edge.  Mirrors BorderLayer's placement so the
        look is consistent across layers.

        * include_corners=True  → first+last element sit ON the corners.
        * include_corners=False → elements inside the edge, equal visible
          gaps at both ends (corners empty).
        """
        n = max(1, int(count))
        if include_corners:
            if n == 1:
                return [0.5]
            return [i / (n - 1) for i in range(n)]
        if edge_len > 0 and element_size > 0:
            gap = (edge_len - n * element_size) / (n + 1)
            if gap > 0:
                return [
                    (gap + element_size / 2.0 + i * (element_size + gap)) / edge_len
                    for i in range(n)
                ]
        return [(i + 1) / (n + 1) for i in range(n)]

    def _paint_hex_edge_fixed_count(
        self,
        painter: QPainter,
        clip_path: QPainterPath,
        corners: list[tuple[float, float]],
        edge_fill: "HexEdgeFill",
        line_type: str,
        count: int,
    ) -> None:
        """Fixed-count dashed / dotted hex edge: draw exactly
        ``element_count`` evenly-distributed elements per hex edge,
        optionally with an outline wrap per element.

        When ``include_corners`` is True, the SHARED corner element
        between two adjacent edges is drawn only once (by the edge
        that "owns" it) so we don't stack a V-shape of two mis-angled
        segments at every vertex.  Deterministic owner rule: the edge
        whose index is smaller owns the shared START corner.
        """
        import math as _m
        include_corners = bool(getattr(edge_fill, "include_corners", True))
        es = max(0.5, float(edge_fill.dash_length))
        pen_w = max(0.1, float(edge_fill.width)) * 2
        has_outline = (
            edge_fill.outline and float(edge_fill.outline_width) > 0.0
        )
        ol_total_pen_w = (
            (float(edge_fill.width) + float(edge_fill.outline_width)) * 2
            if has_outline else 0.0
        )
        # Clip to hex so pen_w*2 trick keeps inner half only.
        painter.save()
        painter.setClipPath(clip_path)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # Pre-build pens — reused per element so we don't reallocate.
        if line_type == "dotted":
            pen_cap = Qt.PenCapStyle.RoundCap
        else:
            pen_cap = Qt.PenCapStyle.FlatCap
        main_pen = QPen(QColor(edge_fill.color), pen_w)
        main_pen.setCapStyle(pen_cap)
        main_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        ol_pen = None
        if has_outline:
            ol_pen = QPen(QColor(edge_fill.outline_color), ol_total_pen_w)
            ol_pen.setCapStyle(pen_cap)
            ol_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)

        n_edges = len(corners)
        ol_w = float(edge_fill.outline_width) if has_outline else 0.0
        # Dot radii (pre-computed, used only for dotted mode).
        main_radius = pen_w / 2.0
        ol_radius = ol_total_pen_w / 2.0 if has_outline else 0.0
        main_dot_brush = QColor(edge_fill.color) if line_type == "dotted" else None
        ol_dot_brush = (QColor(edge_fill.outline_color)
                        if line_type == "dotted" and has_outline else None)
        for i in range(n_edges):
            x1, y1 = corners[i]
            x2, y2 = corners[(i + 1) % n_edges]
            ex, ey = x2 - x1, y2 - y1
            edge_len = _m.hypot(ex, ey)
            if edge_len < 1e-6:
                continue
            tx, ty = ex / edge_len, ey / edge_len
            positions = self._hex_edge_fixed_positions(
                count, include_corners, edge_len, es,
            )
            for t in positions:
                # Dedup shared corner (t == 1 end-corner is drawn as
                # t == 0 on the next edge).  Only applies to
                # include_corners mode.
                if include_corners and t >= 0.9999:
                    continue
                cx = x1 + t * ex
                cy = y1 + t * ey
                if line_type == "dotted":
                    # Filled ellipse — guaranteed pixel-precise centred
                    # disc.  drawLine(centre, centre) + RoundCap
                    # renders 0 pixels in PySide6's raster backend, and
                    # drawPoint() rounds to integer coords (sub-pixel
                    # positions appeared "schief" to the user).
                    centre = QPointF(cx, cy)
                    painter.setPen(Qt.PenStyle.NoPen)
                    if has_outline and ol_radius > 0.0 and ol_dot_brush is not None:
                        painter.setBrush(ol_dot_brush)
                        painter.drawEllipse(centre, ol_radius, ol_radius)
                    if main_dot_brush is not None:
                        painter.setBrush(main_dot_brush)
                        painter.drawEllipse(centre, main_radius, main_radius)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                else:
                    # Dashed: short stroke of length `es` along the
                    # edge tangent, centred on the position.
                    # Main dash: length == es.
                    half = es / 2.0
                    dx = tx * half
                    dy = ty * half
                    p1 = QPointF(cx - dx, cy - dy)
                    p2 = QPointF(cx + dx, cy + dy)
                    # Outline dash: extended tangentially by
                    # outline_width on each side so the outline
                    # BAND wraps the FULL main-dash rectangle
                    # (not just the inner long side).  Combined
                    # with the wider perpendicular pen_w this gives
                    # outline visible on both ends AND the inner
                    # side — only the clipped-away outer side
                    # stays uncovered.
                    if has_outline and ol_pen is not None:
                        half_ol = half + ol_w
                        dx_ol = tx * half_ol
                        dy_ol = ty * half_ol
                        ol_p1 = QPointF(cx - dx_ol, cy - dy_ol)
                        ol_p2 = QPointF(cx + dx_ol, cy + dy_ol)
                        painter.setPen(ol_pen)
                        painter.drawLine(ol_p1, ol_p2)
                    painter.setPen(main_pen)
                    painter.drawLine(p1, p2)
        painter.restore()

    def _paint_stipples(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Render stipple gradient bands along outer edges.

        For each stipple hex, find outer edges (where the neighbor has no
        stipple or a different visual identity), then draw a gradient band
        that fades from full color/texture at the edge to transparent.  The
        outer boundary is noise-modulated for an organic, terrain-like
        transition.

        Color stipples render colored gradients directly.  Texture stipples
        use a two-pass mask approach: white+alpha gradients into an alpha
        mask buffer, then composite with tiled texture via DestinationIn.

        Rendering uses a per-group temporary buffer with Lighten composition
        to prevent alpha accumulation at inner corners where bands from
        adjacent hexes overlap.  Corner fans fill the gap at outer vertices
        where two adjacent bands meet.
        """
        if not self.stipples:
            return

        from PySide6.QtGui import QImage
        from app.io.texture_cache import get_texture_image

        # Invalidate band-point cache if layout changed.
        layout_key = (
            round(layout.size_x, 4), round(layout.size_y, 4),
            getattr(layout, "flat", None),
        )
        if self._stipple_band_cache_layout != layout_key:
            self._stipple_band_cache.clear()
            self._stipple_band_cache_layout = layout_key

        max_spread = max(s.spread for s in self.stipples.values())
        margin = layout.size_x + max_spread
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        _N_SEG = 16          # segments along each edge for noise resolution
        _N_GRAD_STOPS = 8    # gradient color stops for falloff curve
        _N_CORNER_ARC = 8    # arc segments for corner fan

        # --- Determine temp buffer size from painter's transform ---
        xform = painter.transform()
        sx, sy = xform.m11(), xform.m22()
        # If no scale (identity), use 1.0
        if abs(sx) < 0.001:
            sx = 1.0
        if abs(sy) < 0.001:
            sy = 1.0

        dev_l = expanded.left() * sx + xform.dx()
        dev_t = expanded.top() * sy + xform.dy()
        dev_r = expanded.right() * sx + xform.dx()
        dev_b = expanded.bottom() * sy + xform.dy()
        buf_x = int(min(dev_l, dev_r)) - 1
        buf_y = int(min(dev_t, dev_b)) - 1
        buf_w = int(abs(dev_r - dev_l)) + 3
        buf_h = int(abs(dev_b - dev_t)) + 3

        # Cap to prevent huge allocations; fall back to direct render
        _MAX_PIX = 25_000_000
        use_buffer = (buf_w > 0 and buf_h > 0 and buf_w * buf_h <= _MAX_PIX)

        # Group stipples by visual identity for batch rendering
        by_key: dict[str | tuple, list[tuple[Hex, HexStipple]]] = {}
        for hc, st in self.stipples.items():
            cx, cy = hex_to_pixel(layout, hc)
            if expanded.contains(QPointF(cx, cy)):
                by_key.setdefault(st.visual_key(), []).append((hc, st))

        # Cache for hex polygon clip paths (shared across all groups)
        hex_clip_cache: dict = {}

        def _get_hex_clip(hc: Hex) -> QPainterPath:
            if hc not in hex_clip_cache:
                hcx, hcy = hex_to_pixel(layout, hc)
                crn = hex_corners(layout, hc)
                clip = QPainterPath()
                exp = 1.01  # ~1% outward to cover shared edges
                clip.moveTo(QPointF(
                    hcx + (crn[0][0] - hcx) * exp,
                    hcy + (crn[0][1] - hcy) * exp))
                for cxx, cyy in crn[1:]:
                    clip.lineTo(QPointF(
                        hcx + (cxx - hcx) * exp,
                        hcy + (cyy - hcy) * exp))
                clip.closeSubpath()
                hex_clip_cache[hc] = clip
            return hex_clip_cache[hc]

        for vis_key, entries in by_key.items():
            is_texture = isinstance(vis_key, tuple)
            # For color mode: use the actual color; for texture: white mask
            base_color = QColor(255, 255, 255) if is_texture else QColor(vis_key)

            # numpy-max compositing: each primitive drawn into band_img,
            # accumulated via np.maximum to prevent alpha overlap
            # darkening (same proven technique as hexside falloff).
            if use_buffer:
                combined = np.zeros((buf_h, buf_w, 4), dtype=np.uint8)
                band_img = QImage(
                    buf_w, buf_h,
                    QImage.Format.Format_ARGB32_Premultiplied)
            else:
                tp = painter
                tp.save()
                tp.setRenderHint(QPainter.RenderHint.Antialiasing)
                tp.setPen(Qt.PenStyle.NoPen)

            def _draw_prim(
                path: QPainterPath, brush: QBrush,
                antialias: bool = True,
            ) -> None:
                """Draw a clipped primitive; numpy-max or direct.

                Uses bounding-rect optimisation: only allocates a small
                QImage covering the path's screen-space bounding box
                instead of the full buffer, reducing memory throughput
                by ~500-1000x for typical band sizes.

                ``antialias`` can be disabled for primitives that
                SHARE a polygon edge with a neighbouring primitive
                (e.g. the two halves of a corner fan and the adjacent
                edge bands) — Qt's AA writes partial-alpha pixels on
                both sides of the shared edge, and the np.maximum
                compositing only retains the max of those partials,
                producing a visible seam line even when both gradients
                evaluate to the same alpha at the boundary.  Disabling
                AA for the fan writes full-alpha pixels right up to
                the polygon edge, so max against the band's AA
                partial still wins the full value — no seam.  The
                fan's outer arc edge ends up jagged at sub-pixel
                scale, but is invisible because the alpha there is
                already 0 (end of gradient).
                """
                if path.isEmpty():
                    return
                if use_buffer:
                    # Compute screen-pixel bounding rect of the path
                    br = path.boundingRect()
                    bx1 = int(br.left() * sx + xform.dx() - buf_x) - 1
                    by1 = int(br.top() * sy + xform.dy() - buf_y) - 1
                    bx2 = int(br.right() * sx + xform.dx() - buf_x) + 2
                    by2 = int(br.bottom() * sy + xform.dy() - buf_y) + 2
                    # Clamp to buffer bounds
                    bx1 = max(0, bx1)
                    by1 = max(0, by1)
                    bx2 = min(buf_w, bx2)
                    by2 = min(buf_h, by2)
                    bw = bx2 - bx1
                    bh = by2 - by1
                    if bw <= 0 or bh <= 0:
                        return
                    # Small QImage covering only this band
                    band_img = QImage(
                        bw, bh,
                        QImage.Format.Format_ARGB32_Premultiplied)
                    band_img.fill(0)
                    bp = QPainter(band_img)
                    bp.setRenderHint(
                        QPainter.RenderHint.Antialiasing, antialias)
                    bp.setPen(Qt.PenStyle.NoPen)
                    bp.translate(
                        xform.dx() - buf_x - bx1,
                        xform.dy() - buf_y - by1)
                    bp.scale(sx, sy)
                    bp.setBrush(brush)
                    bp.drawPath(path)
                    bp.end()
                    stride = band_img.bytesPerLine()
                    raw = np.frombuffer(
                        band_img.constBits(), dtype=np.uint8)
                    if stride == bw * 4:
                        arr = raw.reshape(bh, bw, 4)
                    else:
                        arr = raw.reshape(
                            bh, stride
                        )[:, :bw * 4].reshape(bh, bw, 4)
                    region = combined[by1:by2, bx1:bx2]
                    np.maximum(region, arr, out=region)
                else:
                    tp.setBrush(brush)
                    tp.drawPath(path)

            # Collect vertex normals across all hexes for corner fans
            vertex_normals: dict[tuple[float, float], list] = {}

            for hex_coord, stipple in entries:
                spread = stipple.spread
                jitter = stipple.jitter
                falloff_frac = max(0.0, min(1.0, stipple.falloff))
                inset_falloff_frac = max(0.0, min(1.0, stipple.inset_falloff))

                # Determine which directions are outer edges.
                priority = stipple.priority
                vis = stipple.visual_key()
                outer_dirs: set[int] = set()
                edge_normals: dict[int, tuple[float, float]] = {}
                for direction in range(6):
                    neighbor = hex_neighbor(hex_coord, direction)
                    nb_stipple = self.stipples.get(neighbor)
                    if nb_stipple is not None:
                        if nb_stipple.visual_key() == vis:
                            continue  # same zone
                        if nb_stipple.priority >= priority:
                            continue  # peer or inner zone
                    outer_dirs.add(direction)

                    v_a, v_b = hex_edge_vertices(layout, hex_coord, direction)
                    ax, ay = v_a
                    bx, by = v_b
                    elen = math.hypot(bx - ax, by - ay)
                    if elen < 0.001:
                        continue
                    nx_r, ny_r = -(by - ay) / elen, (bx - ax) / elen
                    ncx, ncy = hex_to_pixel(layout, neighbor)
                    mid_x = (ax + bx) * 0.5
                    mid_y = (ay + by) * 0.5
                    if (ncx - mid_x) * nx_r + (ncy - mid_y) * ny_r < 0:
                        nx_r, ny_r = -nx_r, -ny_r
                    edge_normals[direction] = (nx_r, ny_r)

                # --- Draw gradient bands along outer edges ---
                inset = stipple.inset
                inner_offset = inset if inset > 0 else 0.3
                total_dist = inner_offset + spread
                t_edge = inner_offset / total_dist if total_dist > 0.001 else 0.0

                # Pre-compute gradient stop positions (even + critical)
                stop_ts: set[float] = set()
                for si in range(_N_GRAD_STOPS + 1):
                    stop_ts.add(si / _N_GRAD_STOPS)
                if inset > 0:
                    stop_ts.add(t_edge)
                    if 0 < inset_falloff_frac < 1:
                        stop_ts.add(t_edge * inset_falloff_frac)
                if 0 < falloff_frac < 1:
                    if inset > 0:
                        stop_ts.add(
                            t_edge + (1.0 - t_edge) * (1.0 - falloff_frac)
                        )
                    else:
                        stop_ts.add(1.0 - falloff_frac)
                sorted_stops = sorted(stop_ts)

                for direction in outer_dirs:
                    if direction not in edge_normals:
                        continue
                    v_a, v_b = hex_edge_vertices(layout, hex_coord, direction)
                    ax, ay = v_a
                    bx, by = v_b
                    ex, ey = bx - ax, by - ay
                    edge_len = math.hypot(ex, ey)
                    if edge_len < 0.001:
                        continue

                    nx_raw, ny_raw = edge_normals[direction]
                    mid_x = (ax + bx) * 0.5
                    mid_y = (ay + by) * 0.5

                    neighbor = hex_neighbor(hex_coord, direction)
                    edge_k = hex_edge_key(hex_coord, neighbor)

                    # Band-point cache lookup (perf-audit Phase 3.2).
                    # The seeded noise walk is reproducible so the
                    # point lists are a pure function of (edge_key,
                    # spread, jitter, inner_offset, inset).  Results
                    # are reused across all pan/zoom frames until the
                    # stipple mutates or the layout changes.
                    band_key = (
                        edge_k,
                        round(float(spread), 4),
                        round(float(jitter), 4),
                        round(float(inner_offset), 4),
                        round(float(inset), 4),
                        round(float(nx_raw), 6),
                        round(float(ny_raw), 6),
                        round(float(ax), 3), round(float(ay), 3),
                        round(float(ex), 3), round(float(ey), 3),
                    )
                    cached_band = self._stipple_band_cache.get(band_key)
                    if cached_band is not None:
                        inner_pts, outer_pts = cached_band
                    else:
                        seed_val = hash(edge_k) & 0x7FFFFFFF
                        rng = _random.Random(seed_val)
                        rng_inner = _random.Random(seed_val ^ 0x1F2E3D4C)
                        inner_pts = []
                        outer_pts = []
                        for i in range(_N_SEG + 1):
                            t = i / _N_SEG
                            px = ax + t * ex
                            py = ay + t * ey
                            # Outer edge with jitter — ZERO jitter at
                            # the endpoints so the band's outer corner
                            # matches the corner fan exactly (no seams).
                            is_endpoint = (i == 0 or i == _N_SEG)
                            if is_endpoint:
                                noise = 0.0
                                _ = rng.uniform(-1.0, 1.0)
                            else:
                                noise = rng.uniform(-1.0, 1.0) * spread * jitter
                            outer_dist = max(0.0, spread + noise)
                            outer_pts.append(QPointF(
                                px + nx_raw * outer_dist,
                                py + ny_raw * outer_dist,
                            ))
                            # Inner edge with jitter (when inset > 0).
                            if inset > 0:
                                if is_endpoint:
                                    in_noise = 0.0
                                    _ = rng_inner.uniform(-1.0, 1.0)
                                else:
                                    in_noise = (
                                        rng_inner.uniform(-1.0, 1.0)
                                        * inset * jitter
                                    )
                                inner_dist = max(0.0, inner_offset + in_noise)
                            else:
                                inner_dist = inner_offset
                            inner_pts.append(QPointF(
                                px - nx_raw * inner_dist,
                                py - ny_raw * inner_dist,
                            ))
                        self._stipple_band_cache[band_key] = (inner_pts, outer_pts)

                    poly_points = inner_pts + list(reversed(outer_pts))
                    polygon = QPolygonF(poly_points)

                    # Gradient: percentage-based falloff
                    grad = QLinearGradient(
                        QPointF(mid_x - nx_raw * inner_offset,
                                mid_y - ny_raw * inner_offset),
                        QPointF(mid_x + nx_raw * spread,
                                mid_y + ny_raw * spread),
                    )
                    for t in sorted_stops:
                        if inset > 0 and t <= t_edge:
                            # Inner portion: fade zone then solid
                            lt = t / t_edge if t_edge > 0 else 1.0
                            if inset_falloff_frac > 0 and lt < inset_falloff_frac:
                                alpha = int(255 * lt / inset_falloff_frac)
                            else:
                                alpha = 255
                        else:
                            # Outer portion: solid zone then fade
                            if inset > 0:
                                lt = ((t - t_edge) / (1.0 - t_edge)
                                      if (1.0 - t_edge) > 0 else 1.0)
                            else:
                                lt = t
                            s_end = 1.0 - falloff_frac
                            if lt <= s_end:
                                alpha = 255
                            elif falloff_frac > 0:
                                ft = (lt - s_end) / falloff_frac
                                alpha = int(255 * (1.0 - ft))
                            else:
                                alpha = 255
                        c = QColor(base_color)
                        c.setAlpha(max(0, min(255, alpha)))
                        grad.setColorAt(t, c)

                    # Clip band to the union of (current hex + neighbor hex).
                    # The band straddles the shared edge: its OUTER half
                    # bleeds into the neighbour (spread) and its INNER half
                    # bleeds into the current hex (inset).  Clipping only
                    # against the neighbour — as the code did historically —
                    # cut the entire inner portion away, which is why the
                    # Inset slider appeared to do nothing.  Using the union
                    # of both hex polygons keeps both halves alive while
                    # still preventing diagonal bleed into un-related hexes.
                    band_path = QPainterPath()
                    band_path.addPolygon(polygon)
                    band_path.closeSubpath()
                    band_path = band_path.intersected(
                        _get_hex_clip(neighbor).united(
                            _get_hex_clip(hex_coord)))
                    _draw_prim(band_path, QBrush(grad))

                    # Collect vertex normals for corner fan generation.
                    # Includes edge midpoint (indices 9, 10) so the fan
                    # can reconstruct the band's EXACT linear-gradient
                    # per adjacent band — avoids seam artefacts caused
                    # by gradient profile mismatches at the vertex.
                    va_key = (round(ax, 1), round(ay, 1))
                    vb_key = (round(bx, 1), round(by, 1))
                    info = (nx_raw, ny_raw, spread, inner_offset,
                            falloff_frac, inset_falloff_frac, inset,
                            neighbor, hex_coord, mid_x, mid_y)
                    vertex_normals.setdefault(va_key, []).append(info)
                    vertex_normals.setdefault(vb_key, []).append(info)

            # --- Corner fans at ALL vertices (same-hex + cross-hex) ---
            for (vx, vy), info_list in vertex_normals.items():
                if len(info_list) < 2:
                    continue
                info_list.sort(key=lambda inf: math.atan2(inf[1], inf[0]))
                n_norms = len(info_list)

                for idx in range(n_norms):
                    ni = info_list[idx]
                    nj = info_list[(idx + 1) % n_norms]
                    n1x, n1y = ni[0], ni[1]
                    n2x, n2y = nj[0], nj[1]

                    # Angular gap (CCW from n1 to n2)
                    a1 = math.atan2(n1y, n1x)
                    a2 = math.atan2(n2y, n2x)
                    gap = a2 - a1
                    if gap < 0:
                        gap += 2 * math.pi
                    if gap > math.pi:
                        continue  # back side, skip

                    fan_spread = min(ni[2], nj[2])
                    fan_inner = min(ni[3], nj[3])
                    fan_fo = max(ni[4], nj[4])
                    fan_ifo = max(ni[5], nj[5])
                    fan_inset = min(ni[6], nj[6])

                    # Shared helper for both outer and inner fans:
                    # build the EXACT linear gradient of the adjacent
                    # band (same start/end points, same stops incl.
                    # inset handling) so each fan half matches the
                    # corresponding band with zero seams.
                    def _fan_half_gradient(inf):
                        _nx, _ny = inf[0], inf[1]
                        _spread = inf[2]
                        _inner_offset = inf[3]
                        _falloff = inf[4]
                        _ins_falloff = inf[5]
                        _inset = inf[6]
                        _mx = inf[9] if len(inf) > 9 else vx
                        _my = inf[10] if len(inf) > 10 else vy
                        _total = _inner_offset + _spread
                        g = QLinearGradient(
                            QPointF(_mx - _nx * _inner_offset,
                                    _my - _ny * _inner_offset),
                            QPointF(_mx + _nx * _spread,
                                    _my + _ny * _spread),
                        )
                        _t_edge = (
                            _inner_offset / _total if _total > 0 else 0.0
                        )
                        stops: set[float] = set()
                        for _si in range(_N_GRAD_STOPS + 1):
                            stops.add(_si / _N_GRAD_STOPS)
                        if _inset > 0:
                            stops.add(_t_edge)
                            if 0 < _ins_falloff < 1:
                                stops.add(_t_edge * _ins_falloff)
                        if 0 < _falloff < 1:
                            if _inset > 0:
                                stops.add(
                                    _t_edge
                                    + (1.0 - _t_edge) * (1.0 - _falloff)
                                )
                            else:
                                stops.add(1.0 - _falloff)
                        for _t in sorted(stops):
                            if _inset > 0 and _t <= _t_edge:
                                _lt = _t / _t_edge if _t_edge > 0 else 1.0
                                if (_ins_falloff > 0
                                        and _lt < _ins_falloff):
                                    _a = int(255 * _lt / _ins_falloff)
                                else:
                                    _a = 255
                            else:
                                if _inset > 0:
                                    _lt = (
                                        (_t - _t_edge) / (1.0 - _t_edge)
                                        if (1.0 - _t_edge) > 0 else 1.0
                                    )
                                else:
                                    _lt = _t
                                _s_end = 1.0 - _falloff
                                if _lt <= _s_end:
                                    _a = 255
                                elif _falloff > 0:
                                    _ft = (_lt - _s_end) / _falloff
                                    _a = int(255 * (1.0 - _ft))
                                else:
                                    _a = 255
                            _c = QColor(base_color)
                            _c.setAlpha(max(0, min(255, _a)))
                            g.setColorAt(_t, _c)
                        return g

                    # --- Outer corner fan (split in two, exact band
                    # gradients) ---
                    # Previous approaches (radial-from-vertex, linear-
                    # along-bisector) produced visible seam lines at
                    # the two spokes because the fan's gradient did not
                    # exactly match the adjacent bands' gradient profile
                    # (projection scaling differed, especially for
                    # inset > 0).
                    #
                    # Correct fix: split the fan polygon at the arc
                    # midpoint (bisector direction) into two halves.
                    # Each half uses the EXACT linear gradient of the
                    # adjacent band (same start/end points, same
                    # alpha-vs-t profile, same stops including inset
                    # handling).  Along each spoke the two gradients
                    # are identical → no seam.  Along the shared
                    # bisector between the two halves both gradients
                    # evaluate to the same alpha by symmetry → no
                    # seam there either.
                    fan_pts = [QPointF(vx, vy)]
                    for k in range(_N_CORNER_ARC + 1):
                        ta = k / _N_CORNER_ARC
                        ix = n1x + ta * (n2x - n1x)
                        iy = n1y + ta * (n2y - n1y)
                        il = math.hypot(ix, iy)
                        if il < 0.001:
                            continue
                        ix /= il
                        iy /= il
                        fan_pts.append(QPointF(
                            vx + ix * fan_spread,
                            vy + iy * fan_spread,
                        ))

                    if len(fan_pts) >= 3 and fan_spread > 0.001:
                        clip_shape = (
                            _get_hex_clip(ni[7]).united(
                                _get_hex_clip(nj[7]))
                        )
                        # SPLIT fan with 1-arc-step OVERLAP at the
                        # bisector.  Each half uses only its "home"
                        # band's gradient so pixels in the wedge get
                        # the CORRECT alpha (not the max against the
                        # other band's gradient, which pad-spreads to
                        # solid when projected onto the far-band axis
                        # — that was the dark-wedge artefact of the
                        # previous "un-split, draw twice" attempt).
                        # The 1-step overlap at the bisector means the
                        # two halves share an interior strip rather
                        # than a single rasterised polygon edge, so
                        # Qt's AA does not produce a spoke seam there.
                        mid_arc_idx = (_N_CORNER_ARC // 2) + 1
                        # +1 overlap so halves share the bisector-side
                        # wedge pixels instead of meeting at a seam.
                        half1 = (
                            [fan_pts[0]]
                            + fan_pts[1:min(len(fan_pts),
                                            mid_arc_idx + 2)]
                        )
                        half2 = (
                            [fan_pts[0]]
                            + fan_pts[mid_arc_idx:]
                        )
                        if len(half1) >= 3:
                            g1 = _fan_half_gradient(ni)
                            p1 = QPainterPath()
                            p1.addPolygon(QPolygonF(half1))
                            p1.closeSubpath()
                            p1 = p1.intersected(clip_shape)
                            if not p1.isEmpty():
                                # antialias=False for the fan half: AA on
                                # both the band and the fan at the shared
                                # spoke edge writes ~0.5 alpha on each
                                # side, np.max of two partials ~ 0.5
                                # instead of full 1.0 — visible as the
                                # lighter spoke line the user reported.
                                # Non-AA writes full alpha for interior
                                # pixels right up to the polygon edge,
                                # so max against the band's AA partial
                                # wins full value and the seam closes.
                                # The fan's outer arc edge becomes
                                # 1-pixel jagged at sub-pixel scale, but
                                # alpha there is already ~0 (end of the
                                # gradient) so the jaggedness is
                                # invisible.
                                _draw_prim(p1, QBrush(g1), antialias=False)
                        if len(half2) >= 3:
                            g2 = _fan_half_gradient(nj)
                            p2 = QPainterPath()
                            p2.addPolygon(QPolygonF(half2))
                            p2.closeSubpath()
                            p2 = p2.intersected(clip_shape)
                            if not p2.isEmpty():
                                _draw_prim(p2, QBrush(g2), antialias=False)

                    # --- Inner corner fan (linear, not radial) ---
                    # At each hex vertex two adjacent inner bands meet with
                    # a small triangular gap between them (each band pulled
                    # perpendicular to its own edge, so the inner corners
                    # of the two polygons sit at different positions).  We
                    # fill the gap with a pie-shaped polygon whose vertex
                    # sits on the hex edge and whose base reaches `fan_inner`
                    # units into the current hex along the inward bisector.
                    #
                    # Crucially the gradient is LINEAR along that bisector
                    # (solid at the vertex, fading over `fan_ifo` of the
                    # inset depth), matching the per-edge band gradient.
                    # A radial gradient — the former approach — centred on
                    # the vertex produced visible wedge artefacts because
                    # its iso-alpha lines were concentric circles rather
                    # than parallel to the edges.
                    if fan_inset > 0 and fan_inner > 0.001:
                        # Split inner fan — same reasoning as outer fan
                        # above.  Each half uses the exact gradient of
                        # the adjacent band so the spoke seams vanish.
                        in_fan_pts = [QPointF(vx, vy)]
                        for k in range(_N_CORNER_ARC + 1):
                            ta = k / _N_CORNER_ARC
                            ix = -n1x + ta * (-n2x + n1x)
                            iy = -n1y + ta * (-n2y + n1y)
                            il = math.hypot(ix, iy)
                            if il < 0.001:
                                continue
                            ix /= il
                            iy /= il
                            in_fan_pts.append(QPointF(
                                vx + ix * fan_inner,
                                vy + iy * fan_inner,
                            ))

                        if len(in_fan_pts) >= 3:
                            in_clip = (
                                _get_hex_clip(ni[8]).united(
                                    _get_hex_clip(nj[8]))
                            )
                            # Same split-with-overlap strategy as the
                            # outer fan (see comment above).
                            mid_arc_idx = (_N_CORNER_ARC // 2) + 1
                            in_half1 = (
                                [in_fan_pts[0]]
                                + in_fan_pts[1:min(len(in_fan_pts),
                                                   mid_arc_idx + 2)]
                            )
                            in_half2 = (
                                [in_fan_pts[0]]
                                + in_fan_pts[mid_arc_idx:]
                            )
                            if len(in_half1) >= 3:
                                g1 = _fan_half_gradient(ni)
                                p1 = QPainterPath()
                                p1.addPolygon(QPolygonF(in_half1))
                                p1.closeSubpath()
                                p1 = p1.intersected(in_clip)
                                if not p1.isEmpty():
                                    _draw_prim(p1, QBrush(g1))
                            if len(in_half2) >= 3:
                                g2 = _fan_half_gradient(nj)
                                p2 = QPainterPath()
                                p2.addPolygon(QPolygonF(in_half2))
                                p2.closeSubpath()
                                p2 = p2.intersected(in_clip)
                                if not p2.isEmpty():
                                    _draw_prim(p2, QBrush(g2))

            # Composite accumulated result onto main painter
            if use_buffer:
                if not combined.any():
                    continue
                result_data = combined.tobytes()
                result_img = QImage(
                    result_data, buf_w, buf_h, buf_w * 4,
                    QImage.Format.Format_ARGB32_Premultiplied)
                if is_texture:
                    tex_id = vis_key[1]  # ("tex", id, zoom, rot)
                    tex_zoom = vis_key[2]
                    tex_rot = vis_key[3]
                    tex_img = get_texture_image(tex_id)
                    if tex_img is not None:
                        tex_buf = QImage(
                            buf_w, buf_h,
                            QImage.Format.Format_ARGB32_Premultiplied,
                        )
                        tex_buf.fill(0)
                        tp2 = QPainter(tex_buf)
                        pix = QPixmap.fromImage(tex_img)
                        brush = QBrush(pix)
                        bxf = QTransform()
                        bxf.translate(
                            xform.dx() - buf_x, xform.dy() - buf_y)
                        bxf.scale(sx, sy)
                        if tex_zoom != 1.0:
                            bxf.scale(tex_zoom, tex_zoom)
                        if tex_rot != 0.0:
                            bxf.rotate(tex_rot)
                        brush.setTransform(bxf)
                        tp2.fillRect(tex_buf.rect(), brush)
                        tp2.setCompositionMode(
                            QPainter.CompositionMode.CompositionMode_DestinationIn
                        )
                        tp2.drawImage(0, 0, result_img)
                        tp2.end()
                        painter.save()
                        painter.resetTransform()
                        painter.drawImage(buf_x, buf_y, tex_buf)
                        painter.restore()
                else:
                    painter.save()
                    painter.resetTransform()
                    painter.drawImage(buf_x, buf_y, result_img)
                    painter.restore()
            else:
                tp.restore()

    def _paint_colors(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Render colour fills using an off-screen buffer with dirty-region updates.

        On first call (or after mark_dirty): builds a full pixmap of all fills.
        On subsequent edits: only the hexes in _dirty_color_hexes are cleared
        and redrawn, leaving the rest of the pixmap untouched.

        When the painter's world transform has a scale > 1 (e.g. during export
        at DPI > 96), the buffer is bypassed and fills are drawn directly so
        that Qt's renderer scales the vector geometry — not a low-res bitmap.
        """
        bounds = viewport_rect
        # Check painter scale: at export DPI > 96 the world transform has scale > 1.
        # Drawing a world-resolution pixmap through that transform produces blurry
        # output, so we skip the buffer and let the painter scale vector ops instead.
        paint_scale = abs(painter.worldTransform().m11())
        use_buffer = paint_scale <= 1.01

        w = max(1, int(bounds.width()))
        h = max(1, int(bounds.height()))
        exp_factor = 1.0 + 0.7 / layout.size_x

        buf_valid = (
            use_buffer
            and self._color_buffer is not None
            and self._color_buffer_bounds is not None
            and self._color_buffer_bounds == bounds
            and self._dirty_color_hexes is not None
        )

        if buf_valid and not self._dirty_color_hexes:
            # Buffer current, nothing dirty — blit + re-run overlay pass.
            # Overlay hexes are not persisted in the canvas target between
            # paints, so they MUST be re-drawn on every paint even when
            # the base buffer is unchanged.
            painter.drawPixmap(QPointF(bounds.x(), bounds.y()), self._color_buffer)
            margin = layout.size_x
            expanded = bounds.adjusted(-margin, -margin, margin, margin)
            self._paint_hex_color_overlay(painter, expanded, layout)
            return

        if buf_valid:
            # Incremental update: clear and redraw only the dirty hexes.
            bp = QPainter(self._color_buffer)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing)
            bp.translate(-bounds.x(), -bounds.y())

            for hex_coord in self._dirty_color_hexes:
                cx, cy = hex_to_pixel(layout, hex_coord)
                corners = hex_corners(layout, hex_coord)
                exp_poly = QPolygonF([
                    QPointF(cx + (x - cx) * exp_factor, cy + (y - cy) * exp_factor)
                    for x, y in corners
                ])
                clip_path = QPainterPath()
                clip_path.addPolygon(exp_poly)
                clip_path.closeSubpath()

                # Clear old content (transparent) for this hex region.
                bp.save()
                bp.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_Clear
                )
                bp.setPen(Qt.PenStyle.NoPen)
                bp.setBrush(QBrush(QColor(0, 0, 0, 0)))
                bp.drawPath(clip_path)
                bp.restore()

                # Redraw if the hex still has a colour fill AND is not
                # an overlay hex (soft/opacity hexes are drawn by the
                # overlay pass OUTSIDE the buffer).
                color = self.fills.get(hex_coord)
                if color is not None and not self._hex_has_overlay(hex_coord):
                    bp.setPen(Qt.PenStyle.NoPen)
                    bp.setBrush(color)
                    bp.drawPolygon(exp_poly)

            bp.end()
            self._dirty_color_hexes.clear()
        else:
            # Full repaint: build a fresh buffer from all fills.
            # When paint_scale > 1 (export) or the viewport is very large, draw
            # directly so the painter's transform handles scaling at full quality.
            # When called from a cache-build context (world-res / screen-res in
            # canvas_widget), viewport_rect == map_bounds which can be hundreds of
            # megapixels.  Allocating a QPixmap that large often fails on low-VRAM
            # systems and always wastes memory since the canvas will cache the result
            # itself.  Draw directly into the supplied painter instead and skip
            # storing a buffer so incremental updates remain available at smaller
            # viewport sizes (interactive direct-render path).
            _MAX_BUF_PX = 100_000_000
            if not use_buffer or w * h > _MAX_BUF_PX:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                margin = layout.size_x
                expanded = bounds.adjusted(-margin, -margin, margin, margin)
                for hex_coord, color in self.fills.items():
                    cx, cy = hex_to_pixel(layout, hex_coord)
                    if not expanded.contains(QPointF(cx, cy)):
                        continue
                    if self._hex_has_overlay(hex_coord):
                        continue  # soft/opacity hexes are drawn in the overlay pass below
                    corners = hex_corners(layout, hex_coord)
                    polygon = QPolygonF([
                        QPointF(cx + (x - cx) * exp_factor, cy + (y - cy) * exp_factor)
                        for x, y in corners
                    ])
                    painter.setBrush(color)
                    painter.drawPolygon(polygon)
                # Overlay pass: hexes with custom opacity/hardness
                self._paint_hex_color_overlay(painter, expanded, layout)
                painter.restore()
                return

            buf = QPixmap(w, h)
            buf.fill(Qt.GlobalColor.transparent)
            bp = QPainter(buf)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing)
            bp.translate(-bounds.x(), -bounds.y())
            bp.setPen(Qt.PenStyle.NoPen)

            margin = layout.size_x
            expanded = bounds.adjusted(-margin, -margin, margin, margin)
            for hex_coord, color in self.fills.items():
                cx, cy = hex_to_pixel(layout, hex_coord)
                if not expanded.contains(QPointF(cx, cy)):
                    continue
                if self._hex_has_overlay(hex_coord):
                    continue  # soft/opacity hexes are drawn in the overlay pass below
                corners = hex_corners(layout, hex_coord)
                polygon = QPolygonF([
                    QPointF(cx + (x - cx) * exp_factor, cy + (y - cy) * exp_factor)
                    for x, y in corners
                ])
                bp.setBrush(color)
                bp.drawPolygon(polygon)

            bp.end()
            self._color_buffer = buf
            self._color_buffer_bounds = QRectF(bounds)
            self._dirty_color_hexes = set()

        painter.drawPixmap(QPointF(bounds.x(), bounds.y()), self._color_buffer)
        # Overlay pass: hexes with custom opacity/hardness
        margin = layout.size_x
        expanded = bounds.adjusted(-margin, -margin, margin, margin)
        self._paint_hex_color_overlay(painter, expanded, layout)

    def _paint_hex_color_overlay(
        self, painter: QPainter, expanded: QRectF, layout: Layout,
    ) -> None:
        """Render every colour-fill hex that has a non-default opacity or
        hardness on top of the buffered crisp hexes.

        Hexes with IDENTICAL (colour, opacity, hardness) are grouped and
        rendered as ONE unified polygon so (a) adjacent same-colour hexes
        actually merge into one visual blob (no seam at the shared edge),
        and (b) the soft feather fires only on the outer silhouette of
        the group — exactly matching the user's mental model that
        "neighbours with the same fill always stay hard".
        """
        if (not self.opacities and not self.hardnesses
                and not self.extend_at_edges):
            return

        overlay = (
            set(self.opacities.keys())
            | set(self.hardnesses.keys())
            | set(self.extend_at_edges.keys())
        )
        # Group: key = (colorHex, opacity, hardness, extend) → list of hexes
        groups: dict[tuple[str, float, float, bool], list[Hex]] = {}
        for h in overlay:
            color = self.fills.get(h)
            if color is None:
                continue
            cx, cy = hex_to_pixel(layout, h)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            key = (
                color.name(QColor.NameFormat.HexArgb),
                round(self.get_hex_opacity(h), 4),
                round(self.get_hex_hardness(h), 4),
                self.get_hex_extend_at_edge(h),
            )
            groups.setdefault(key, []).append(h)

        for (color_str, opacity, hardness, extend), hexes in groups.items():
            # Build (or reuse) the unified polygon for this group.  The
            # polygon is purely a function of the hex set + layout, so
            # pan/zoom/style-only changes reuse the cached path.
            ug_key = (
                frozenset(hexes),
                round(layout.size_x, 4),
                round(layout.size_y, 4),
                getattr(layout, "flat", None),
                "color-overlay",
            )
            unified = self._overlay_union_cache.get(ug_key)
            if unified is None:
                unified = QPainterPath()
                unified.setFillRule(Qt.FillRule.WindingFill)
                for h in hexes:
                    corners = hex_corners(layout, h)
                    poly = QPolygonF([QPointF(x, y) for x, y in corners])
                    sub = QPainterPath()
                    sub.addPolygon(poly)
                    sub.closeSubpath()
                    unified = unified.united(sub)
                self._overlay_union_cache[ug_key] = unified
            if unified.isEmpty():
                continue

            painter.save()
            if opacity < 1.0:
                painter.setOpacity(painter.opacity() * opacity)
            brush = QBrush(QColor(color_str))
            if hardness >= 0.999:
                painter.setBrush(brush)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(unified)
            else:
                # Feather distance: (1 - hardness) × hex radius so a
                # hardness near 0 lets the soft fringe reach the hex
                # centre, matching the per-edge gradient from the old
                # single-hex path.
                feather_px = layout.size_x * (1.0 - hardness)
                # Extend-past-map-edge: expand the unified polygon
                # OUTWARD past every out-of-map hex side so the inward
                # alpha carve starts outside the raw edge.  At the raw
                # edge alpha is then full and the grid clip produces a
                # razor-sharp cut at the map boundary — while in-map
                # edges keep their natural soft feather undisturbed.
                paint_poly = unified
                if extend:
                    paint_poly = self._expand_unified_past_oom(
                        hexes, unified, feather_px * 1.5, layout,
                    )
                # Decide whether the unified-polygon soft-fill is going
                # to exceed the offscreen-image budget.  Happens at
                # high-DPI PNG / PDF export where the full-map union
                # scales to tens of millions of pixels — hits the 16 M
                # cap in _build_soft_fill_image, which otherwise falls
                # back to a HARD fill and silently kills the feather in
                # the export.  Per-hex rendering keeps each offscreen
                # well under budget.
                xf = painter.worldTransform()
                sx = max(1e-6, abs(xf.m11()))
                sy = max(1e-6, abs(xf.m22()))
                br_poly = paint_poly.boundingRect()
                margin = max(2.0, feather_px)
                img_w = int(math.ceil((br_poly.width() + 2 * margin) * sx))
                img_h = int(math.ceil((br_poly.height() + 2 * margin) * sy))
                if img_w * img_h > 15_000_000:
                    hexes_set = set(hexes)
                    for h in hexes:
                        self._draw_overlay_hex(
                            painter, h, layout, brush,
                            opacity, hardness, texture_mode=False,
                            same_group_hexes=hexes_set,
                        )
                else:
                    Layer._draw_soft_fill(
                        painter, paint_poly, brush, hardness, feather_px,
                    )
            painter.restore()

    def _expand_unified_past_oom(
        self,
        hexes,
        unified: QPainterPath,
        extend_dist: float,
        layout: Layout,
        is_extend_hex=None,
    ) -> QPainterPath:
        """Return ``unified`` with a thin rectangular strip attached on
        the OUTSIDE of every out-of-map hex side belonging to a hex
        whose ``extend_at_edges`` flag is True.

        Rationale (why expansion beats overpaint): the Qt-level
        ``_draw_soft_fill`` feeds the polygon into a distance-transform
        that produces alpha = min(1, distance_to_boundary / feather_px).
        If the raw hex edge is the polygon boundary, alpha goes to 0
        right at the edge — the grid clip then cuts a transparent
        fringe.  By extruding the polygon OUTWARD past the raw edge by
        ``extend_dist`` (≥ feather_px), the raw edge sits *inside* the
        polygon by at least one feather, so alpha there is 1.0 and the
        grid clip gives a razor-sharp cut at the map boundary.  In-map
        edges are untouched, so their natural inward feather survives
        AND the corner between an OOM edge and an in-map edge produces
        a smooth, non-notched transition (no hard overpaint required).
        """
        pred = self._valid_hex_pred
        if pred is None or extend_dist <= 0.0 or not hexes:
            return unified
        if is_extend_hex is None:
            is_extend_hex = self.get_hex_extend_at_edge
        strips = QPainterPath()
        strips.setFillRule(Qt.FillRule.WindingFill)
        any_strip = False
        for h in hexes:
            if not is_extend_hex(h):
                continue
            # --- Per-edge outward offset polygon ---
            # For a hex with extend_at_edge=True, build an OFFSET
            # polygon where every OOM edge is parallel-translated
            # outward by extend_dist and every in-map edge stays put.
            # New vertices are the INTERSECTION POINTS of consecutive
            # offset edge lines.
            #
            # Why this beats strips+triangles: the strips approach
            # creates a convex outward RECTANGLE per OOM edge, whose
            # SIDE edges (perpendicular to the raw edge, going from
            # the raw hex corner outward) sit at the hex corner.  The
            # soft-fill pen stroking that side edge reaches INWARD by
            # `feather = (1-hardness) * feather_px`.  For low hardness
            # the reach can exceed R/2 (half an edge length), carving
            # alpha from the middle of the raw OOM edge — producing a
            # visible soft fringe INSIDE the hex at the map boundary.
            # The offset polygon has no such side edges: at a mixed
            # OOM/in-map vertex, the new vertex is the intersection
            # of the offset OOM edge line with the (unchanged) in-map
            # edge line.  That intersection geometrically lands in
            # OOM territory (the extrapolation of the in-map edge
            # points outward, into the area the OOM edge is extended
            # into), so after grid-clip the shoulder bleed is cut
            # away cleanly and the raw OOM edge interior is now at
            # extend_dist from the outer boundary — full alpha.
            corners = hex_corners(layout, h)
            hx, hy = hex_to_pixel(layout, h)
            oom_by_dir = [not pred(hex_neighbor(h, d)) for d in range(6)]
            if not any(oom_by_dir):
                continue
            # Map CORNER-indexed edge i (between corners[i] and
            # corners[(i+1)%6]) to its HEX_DIRECTION index.  This is
            # orientation-dependent (see hex_edge_vertices):
            #   flat-top : direction = (-i) % 6
            #   pointy   : direction = (i + 1) % 6
            # Without this mapping we would apply the OOM offset to
            # the WRONG edges of the hex (expansion in the wrong
            # compass direction).
            is_flat = layout.orientation.start_angle == 0.0
            if is_flat:
                dir_for_edge = [(-i) % 6 for i in range(6)]
            else:
                dir_for_edge = [(i + 1) % 6 for i in range(6)]
            oom = [oom_by_dir[dir_for_edge[i]] for i in range(6)]
            edge_norm: list[tuple[float, float]] = []
            for d in range(6):
                c0 = corners[d]
                c1 = corners[(d + 1) % 6]
                mx = 0.5 * (c0[0] + c1[0])
                my = 0.5 * (c0[1] + c1[1])
                dx = mx - hx
                dy = my - hy
                dlen = math.hypot(dx, dy) or 1e-6
                edge_norm.append((dx / dlen, dy / dlen))
            # Per-edge offset amount (0 for in-map, extend_dist for OOM).
            offsets = [extend_dist if oom[d] else 0.0 for d in range(6)]
            # Walk the hex corners and build the offset polygon.
            # Three corner types:
            #   * OOM + OOM : MITER — intersection of both offset lines
            #                 (dilated vertex outward along bisector)
            #   * in-map + in-map : raw corner (both lines coincide)
            #   * MIXED : BEVEL — add TWO points (end of offset OOM
            #                     edge, start of raw in-map edge) with
            #                     a straight connector between them.
            #                     The straight connector sits along the
            #                     OOM outward normal, going from
            #                     raw corner outward to the offset.
            #                     This avoids the self-intersecting
            #                     polygon that a MITER would produce
            #                     (intersection of offset-OOM + raw-in-
            #                     map lines lands behind the raw hex on
            #                     the in-map side → polygon folds back
            #                     into neighbour territory).
            new_corners: list[tuple[float, float]] = []
            for d in range(6):
                d_prev = (d - 1) % 6
                c_prev0 = corners[d_prev]
                c_d = corners[d]
                c_next = corners[(d + 1) % 6]
                nx_prev, ny_prev = edge_norm[d_prev]
                nx_d, ny_d = edge_norm[d]
                off_prev = offsets[d_prev]
                off_d = offsets[d]
                prev_end = (
                    c_d[0] + nx_prev * off_prev,
                    c_d[1] + ny_prev * off_prev,
                )
                this_start = (
                    c_d[0] + nx_d * off_d,
                    c_d[1] + ny_d * off_d,
                )
                if off_prev > 0 and off_d > 0:
                    # OOM-OOM — miter via line intersection.
                    p1x = c_prev0[0] + nx_prev * off_prev
                    p1y = c_prev0[1] + ny_prev * off_prev
                    d1x = c_d[0] - c_prev0[0]
                    d1y = c_d[1] - c_prev0[1]
                    p2x = this_start[0]
                    p2y = this_start[1]
                    d2x = c_next[0] - c_d[0]
                    d2y = c_next[1] - c_d[1]
                    denom = d1x * (-d2y) - d1y * (-d2x)
                    if abs(denom) < 1e-9:
                        new_corners.append(prev_end)
                        continue
                    rhs_x = p2x - p1x
                    rhs_y = p2y - p1y
                    t1 = (rhs_x * (-d2y) - rhs_y * (-d2x)) / denom
                    new_corners.append(
                        (p1x + t1 * d1x, p1y + t1 * d1y)
                    )
                elif off_prev == 0 and off_d == 0:
                    # in-map/in-map — raw corner.
                    new_corners.append(c_d)
                else:
                    # MIXED — bevel with two vertices and a straight
                    # connector along the OOM outward normal.
                    new_corners.append(prev_end)
                    new_corners.append(this_start)
            sub = QPainterPath()
            sub.addPolygon(
                QPolygonF([QPointF(x, y) for x, y in new_corners])
            )
            sub.closeSubpath()
            # Subtract the raw hex from the offset polygon so we only
            # add the EXTENSION areas (outside the raw hex, past the
            # OOM edges).  Without this subtraction the offset polygon
            # would also cover the hex interior on in-map sides with
            # a plain hex shape — overriding the organic grunge
            # contour that is inset+jittered there, making Grunge mode
            # look identical to Hex mode on affected hexes.  The
            # subtracted "extension" is only the outward-dilated area.
            raw_hex_path = QPainterPath()
            raw_hex_path.addPolygon(
                QPolygonF([QPointF(x, y) for x, y in corners])
            )
            raw_hex_path.closeSubpath()
            extension = sub.subtracted(raw_hex_path)
            strips = strips.united(extension)
            any_strip = True
        if not any_strip:
            return unified
        return unified.united(strips)

    # ---- Hex-mode soft / opacity overlay --------------------------------
    #
    # The classic Hex fill is a crisp QColor polygon drawn into the
    # colour buffer (fast, batched).  The user can give any single hex
    # a custom OPACITY (0–1) and/or HARDNESS (0–1):
    #   * opacity < 1  → the whole hex is drawn semi-transparent;
    #   * hardness < 1 → the hex edges that face a neighbour with a
    #                    DIFFERENT fill (or no fill at all) feather
    #                    inward by (1 - hardness) * apothem; edges that
    #                    face an identically-filled neighbour stay hard
    #                    so matching-colour regions remain one blob.
    #
    # Implementation: these "custom" hexes are rendered SEPARATELY on
    # top of (and clipped out of) the batched buffer.  A per-hex
    # offscreen QImage is built so the DestinationOut gradient that
    # carves the soft inward fringe cannot eat into layers below.

    def _hex_has_overlay(self, h: Hex) -> bool:
        """True iff this hex needs the slow per-hex overlay renderer."""
        return (
            h in self.opacities or h in self.hardnesses
        )

    def _hex_edge_is_hard(
        self, h: Hex, edge_idx: int, *, texture_mode: bool,
    ) -> bool:
        """Return True when the given edge of hex ``h`` should stay HARD
        (no inward feather) — i.e. the neighbour has an IDENTICAL fill in
        the same paint mode, so two merged regions should look like one
        continuous shape.

        Color mode: match by exact QColor hex string.  Texture mode:
        match by ``texture_id`` (ignoring per-hex zoom/offset/rotation).
        A neighbour with NO fill, or with a fill in the OTHER mode, is
        considered different → edge is SOFT.
        """
        nb = hex_neighbor(h, edge_idx)
        if texture_mode:
            my = self.textures.get(h)
            their = self.textures.get(nb)
            if my is None or their is None:
                return False
            return my.texture_id == their.texture_id
        my_c = self.fills.get(h)
        their_c = self.fills.get(nb)
        if my_c is None or their_c is None:
            return False
        return my_c.name(QColor.NameFormat.HexArgb) == their_c.name(
            QColor.NameFormat.HexArgb,
        )

    def _draw_overlay_hex(
        self,
        painter: QPainter,
        h: Hex,
        layout: Layout,
        brush: QBrush,
        opacity: float,
        hardness: float,
        texture_mode: bool,
        same_group_hexes: set | None = None,
    ) -> None:
        """Render ONE hex with per-hex opacity + edge-aware feather.

        Uses the SAME multi-pass-pen soft-fill algorithm as
        ``Layer._draw_soft_fill`` (via ``_build_soft_fill_image``) so the
        rendered result is visually identical to the unified-polygon
        path used in live rendering.  ``carve_path`` is set to ONLY the
        SOFT edges of this hex — edges facing a neighbour in the SAME
        overlay group (identical colour/texture AND identical overlay
        params) are excluded, so merged same-key regions render as a
        single continuous silhouette with the feather only on the outer
        boundary.  This matches the unified-polygon path exactly even
        when the per-hex fallback is triggered by the 15M-pixel budget
        in export mode.

        ``same_group_hexes`` (optional): set of neighbour hexes that
        belong to the SAME overlay group (same colour/texture + zoom +
        offset + rotation + opacity + hardness + extend).  Edges facing
        these hexes are treated as HARD because the unified polygon
        would have merged them.  When None, falls back to the simpler
        ``_hex_edge_is_hard`` heuristic (colour/texture-id only).
        """
        from PySide6.QtCore import QRectF, QPointF
        from PySide6.QtGui import QPainterPath, QPolygonF

        corners = hex_corners(layout, h)
        poly = QPolygonF([QPointF(x, y) for x, y in corners])
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()

        painter.save()
        painter.setOpacity(painter.opacity() * opacity)

        # Hard fill — bypass the soft-fill machinery entirely.
        if hardness >= 0.999:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(brush)
            painter.drawPath(path)
            painter.restore()
            return

        # Build carve_path with ONLY the soft edges (identical neighbour
        # colour/texture → hard, skip).  "Extend past map edge" also
        # keeps out-of-map edges hard so the grid clip produces a crisp
        # cut at the map boundary.
        extend = self.get_hex_extend_at_edge(h)
        pred = self._valid_hex_pred
        carve_path = QPainterPath()
        has_soft = False
        # Map direction index (0..5, used by hex_neighbor) to the corner
        # index that STARTS that edge, matching hex_edge_vertices().  The
        # previous code used ``corners[i], corners[(i+1)%6]`` as if the
        # direction index was already a corner index — that's wrong for
        # BOTH orientations and produced the "hexes look rotated in
        # export" glitch: the Hex-mode texture overlay's per-hex fallback
        # (triggered by the 15M-pixel export budget) carved the soft
        # feather on the wrong edge of each hex.  Pointy-top was
        # uniformly rotated by one edge; flat-top had four of six edges
        # wrong.  Fixed by computing the correct ci the same way
        # hex_edge_vertices does.
        _is_flat = layout.orientation.start_angle == 0.0
        for i in range(6):
            nb = hex_neighbor(h, i)
            # Edge is HARD when the neighbour is in the SAME overlay group
            # (unified polygon would merge them → interior edge).  Falls
            # back to colour/texture-id-only match when called without the
            # group set.
            if same_group_hexes is not None:
                if nb in same_group_hexes:
                    continue
            elif self._hex_edge_is_hard(h, i, texture_mode=texture_mode):
                continue
            if extend and pred is not None:
                if not pred(nb):
                    continue
            ci = (-i) % 6 if _is_flat else (i - 1) % 6
            (ex0, ey0) = corners[ci]
            (ex1, ey1) = corners[(ci + 1) % 6]
            carve_path.moveTo(ex0, ey0)
            carve_path.lineTo(ex1, ey1)
            has_soft = True

        feather_px = layout.size_x * (1.0 - hardness)

        if not has_soft:
            # All edges hard (surrounded by identical fill) → skip the
            # carve entirely.  Equivalent to the unified case where the
            # hex is in the interior of a merged region.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(brush)
            painter.drawPath(path)
            painter.restore()
            return

        xf = painter.worldTransform()
        sx = max(1e-6, abs(xf.m11()))
        sy = max(1e-6, abs(xf.m22()))
        img, rect = Layer._build_soft_fill_image(
            path, brush, hardness, feather_px, sx, sy,
            carve_path=carve_path,
            carve_cap=Qt.PenCapStyle.FlatCap,
        )
        if img is None or rect is None:
            # Over-budget or trivial case — fall back to a plain fill.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(brush)
            painter.drawPath(path)
            painter.restore()
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawImage(
            rect, img, QRectF(0, 0, img.width(), img.height()),
        )
        painter.restore()

    def _paint_textures(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Render textures using an off-screen buffer with dirty-region updates.

        When the painter's world transform has a scale > 1 (e.g. during export
        at DPI > 96), the buffer is bypassed and textures are drawn directly so
        that the vector clipping path and brush are rendered at full output quality.
        """
        from app.io.texture_cache import get_texture_image

        bounds = viewport_rect
        # Skip buffer for export (paint_scale > 1): same reasoning as _paint_colors.
        paint_scale = abs(painter.worldTransform().m11())
        use_buffer = paint_scale <= 1.01

        w = max(1, int(bounds.width()))
        h = max(1, int(bounds.height()))

        # Check if we can do an incremental update
        buf_valid = (
            use_buffer
            and self._tex_buffer is not None
            and self._tex_buffer_bounds is not None
            and self._tex_buffer_bounds == bounds
            and self._dirty_hexes is not None
        )

        if buf_valid and not self._dirty_hexes:
            # Buffer valid, no dirty hexes — blit + re-run overlay pass
            # (overlay hexes are not persisted in the canvas target).
            painter.drawPixmap(QPointF(bounds.x(), bounds.y()), self._tex_buffer)
            margin = layout.size_x
            expanded = bounds.adjusted(-margin, -margin, margin, margin)
            self._paint_hex_texture_overlay(painter, expanded, layout)
            return

        if buf_valid:
            # Incremental update — only re-render dirty hexes
            bp = QPainter(self._tex_buffer)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing)
            bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            bp.translate(-bounds.x(), -bounds.y())

            exp_factor = 1.0 + 0.7 / layout.size_x
            for hex_coord in self._dirty_hexes:
                cx, cy = hex_to_pixel(layout, hex_coord)
                corners = hex_corners(layout, hex_coord)
                # Expand polygon to match _render_tex_hex so clear covers entire rendered area
                exp_poly = QPolygonF([
                    QPointF(cx + (x - cx) * exp_factor, cy + (y - cy) * exp_factor)
                    for x, y in corners
                ])
                clip_path = QPainterPath()
                clip_path.addPolygon(exp_poly)
                clip_path.closeSubpath()

                # Clear the hex region (including expanded border)
                bp.save()
                bp.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_Clear
                )
                bp.setPen(Qt.PenStyle.NoPen)
                bp.setBrush(QBrush(QColor(0, 0, 0, 0)))
                bp.drawPath(clip_path)
                bp.restore()

                # Re-render if texture exists at this hex AND is not an
                # overlay hex (soft/opacity hexes go through the overlay
                # pass OUTSIDE the buffer).
                hex_tex = self.textures.get(hex_coord)
                if hex_tex and not self._hex_has_overlay(hex_coord):
                    self._render_tex_hex(bp, hex_coord, hex_tex, layout)

            bp.end()
            self._dirty_hexes.clear()
        else:
            # Full repaint — create new buffer and render all textures.
            # Same large-viewport guard as _paint_colors: draw directly if too big or
            # if paint_scale > 1 (export at DPI > 96).
            _MAX_BUF_PX = 100_000_000
            if not use_buffer or w * h > _MAX_BUF_PX:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                margin = layout.size_x
                expanded = bounds.adjusted(-margin, -margin, margin, margin)
                for hex_coord, hex_tex in self.textures.items():
                    cx, cy = hex_to_pixel(layout, hex_coord)
                    if not expanded.contains(QPointF(cx, cy)):
                        continue
                    if self._hex_has_overlay(hex_coord):
                        continue  # overlay pass renders these
                    self._render_tex_hex(painter, hex_coord, hex_tex, layout)
                self._paint_hex_texture_overlay(painter, expanded, layout)
                painter.restore()
                return

            buf = QPixmap(w, h)
            buf.fill(Qt.GlobalColor.transparent)
            bp = QPainter(buf)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing)
            bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            bp.translate(-bounds.x(), -bounds.y())

            margin = layout.size_x
            expanded = bounds.adjusted(-margin, -margin, margin, margin)

            for hex_coord, hex_tex in self.textures.items():
                cx, cy = hex_to_pixel(layout, hex_coord)
                if not expanded.contains(QPointF(cx, cy)):
                    continue
                if self._hex_has_overlay(hex_coord):
                    continue  # overlay pass renders these
                self._render_tex_hex(bp, hex_coord, hex_tex, layout)

            bp.end()
            self._tex_buffer = buf
            self._tex_buffer_bounds = QRectF(bounds)
            self._dirty_hexes = set()

        painter.drawPixmap(QPointF(bounds.x(), bounds.y()), self._tex_buffer)
        margin = layout.size_x
        expanded = bounds.adjusted(-margin, -margin, margin, margin)
        self._paint_hex_texture_overlay(painter, expanded, layout)

    def _paint_hex_texture_overlay(
        self, painter: QPainter, expanded: QRectF, layout: Layout,
    ) -> None:
        """Render every texture-fill hex that has a non-default opacity,
        hardness, or extend-at-edge flag on top of the buffered crisp
        hexes — using the SAME unified-polygon + offset-expansion
        approach as the colour overlay so that:
          * adjacent hexes with IDENTICAL texture parameters merge
            seamlessly (no visible seam between neighbours at hardness
            < 1 — the user's hard-neighbour requirement)
          * extend_at_edge hexes get a clean hard cut at the map
            boundary via the offset-polygon trick
        The old per-hex path used the wrong neighbour-direction index
        (corner-indexed edge treated as direction → hard sides ended up
        rotated), and never grouped hexes, producing double-fade seams
        at every shared edge.
        """
        if (not self.opacities and not self.hardnesses
                and not self.extend_at_edges):
            return
        from app.io.texture_cache import get_texture_image
        overlay = (
            set(self.opacities.keys())
            | set(self.hardnesses.keys())
            | set(self.extend_at_edges.keys())
        )
        # Group hexes by full visual key: texture + transform params +
        # overlay params.  Only hexes with IDENTICAL keys may merge
        # seamlessly; a difference in zoom / rotation / offset / etc.
        # would make the brush pattern not line up across the boundary
        # so those hexes are kept in separate groups.
        groups: dict[tuple, list[Hex]] = {}
        for h in overlay:
            tex = self.textures.get(h)
            if tex is None:
                continue
            cx, cy = hex_to_pixel(layout, h)
            if not expanded.contains(QPointF(cx, cy)):
                continue
            key = (
                tex.texture_id,
                round(tex.zoom, 4),
                round(tex.offset_x, 4),
                round(tex.offset_y, 4),
                round(tex.rotation, 4),
                round(self.get_hex_opacity(h), 4),
                round(self.get_hex_hardness(h), 4),
                self.get_hex_extend_at_edge(h),
            )
            groups.setdefault(key, []).append(h)

        for key, hexes in groups.items():
            (tex_id, zoom, offx, offy, rot,
             opacity, hardness, extend) = key
            # Build the unified polygon for this group.
            unified = QPainterPath()
            unified.setFillRule(Qt.FillRule.WindingFill)
            for h in hexes:
                corners = hex_corners(layout, h)
                poly = QPolygonF(
                    [QPointF(x, y) for x, y in corners]
                )
                sub = QPainterPath()
                sub.addPolygon(poly)
                sub.closeSubpath()
                unified = unified.united(sub)
            if unified.isEmpty():
                continue

            # World-tiled texture brush (same as _render_tex_hex).
            if tex_id not in self._texture_pixmap_cache:
                image = get_texture_image(tex_id)
                if image is None:
                    continue
                self._texture_pixmap_cache[tex_id] = (
                    QPixmap.fromImage(image)
                )
            pixmap = self._texture_pixmap_cache.get(tex_id)
            if pixmap is None:
                continue
            brush = QBrush(pixmap)
            brush_xf = QTransform()
            if offx != 0.0 or offy != 0.0:
                brush_xf.translate(offx, offy)
            if rot != 0.0:
                brush_xf.rotate(rot)
            if zoom != 1.0:
                brush_xf.scale(zoom, zoom)
            brush.setTransform(brush_xf)

            painter.save()
            if opacity < 1.0:
                painter.setOpacity(painter.opacity() * opacity)
            if hardness >= 0.999:
                painter.setBrush(brush)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(unified)
            else:
                feather_px = layout.size_x * (1.0 - hardness)
                paint_poly = unified
                if extend:
                    paint_poly = self._expand_unified_past_oom(
                        hexes, unified, feather_px * 1.5, layout,
                    )
                # Per-hex fallback when the unified soft-fill exceeds
                # the 16 M pixel offscreen cap (see colour branch above
                # for details — export mode needs this to keep soft
                # edges from reverting to hard).
                xf = painter.worldTransform()
                sx = max(1e-6, abs(xf.m11()))
                sy = max(1e-6, abs(xf.m22()))
                br_poly = paint_poly.boundingRect()
                margin = max(2.0, feather_px)
                img_w = int(math.ceil((br_poly.width() + 2 * margin) * sx))
                img_h = int(math.ceil((br_poly.height() + 2 * margin) * sy))
                if img_w * img_h > 15_000_000:
                    hexes_set = set(hexes)
                    for h in hexes:
                        self._draw_overlay_hex(
                            painter, h, layout, brush,
                            opacity, hardness, texture_mode=True,
                            same_group_hexes=hexes_set,
                        )
                else:
                    Layer._draw_soft_fill(
                        painter, paint_poly, brush, hardness, feather_px,
                    )
            painter.restore()

    def _render_tex_hex(
        self, painter: QPainter, hex_coord: Hex,
        hex_tex: HexTexture, layout: Layout,
    ) -> None:
        """Render a single textured hex into the given painter."""
        from app.io.texture_cache import get_texture_image

        # Get or create cached QPixmap for this texture_id
        if hex_tex.texture_id not in self._texture_pixmap_cache:
            image = get_texture_image(hex_tex.texture_id)
            if image is None:
                return
            self._texture_pixmap_cache[hex_tex.texture_id] = (
                QPixmap.fromImage(image)
            )
        pixmap = self._texture_pixmap_cache.get(hex_tex.texture_id)
        if pixmap is None:
            return

        cx, cy = hex_to_pixel(layout, hex_coord)
        corners = hex_corners(layout, hex_coord)
        # Expand polygon slightly to prevent hairline gaps when grid is hidden
        exp_factor = 1.0 + 0.7 / layout.size_x
        polygon = QPolygonF([
            QPointF(cx + (x - cx) * exp_factor, cy + (y - cy) * exp_factor)
            for x, y in corners
        ])

        clip_path = QPainterPath()
        clip_path.addPolygon(polygon)
        clip_path.closeSubpath()

        # Create tiled brush in world space
        brush = QBrush(pixmap)
        brush_xf = QTransform()
        if hex_tex.offset_x != 0.0 or hex_tex.offset_y != 0.0:
            brush_xf.translate(hex_tex.offset_x, hex_tex.offset_y)
        if hex_tex.rotation != 0.0:
            brush_xf.rotate(hex_tex.rotation)
        if hex_tex.zoom != 1.0:
            brush_xf.scale(hex_tex.zoom, hex_tex.zoom)
        brush.setTransform(brush_xf)

        painter.save()
        painter.setBrush(brush)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(clip_path)
        painter.restore()

    # --- Grunge rendering --------------------------------------------------

    def _grunge_merged_edges(self, h: Hex) -> list[bool]:
        """Return a list of 6 bools: True if the edge in direction i is shared
        with a neighbor that has an identical-merge-key grunge (so the shape
        extends across that edge without inset).

        When ``extend_at_edge`` is enabled on the grunge AND a valid-hex
        predicate is available, edges whose neighbour hex lies OUTSIDE the
        map are ALSO reported as merged.  The grunge shape then sits flush
        against the hex edge there — once the layer's grid-clip crops the
        drawing at the map boundary, the pattern reads as if it continued
        into the fictional hexes beyond the map.
        """
        g = self.grunges.get(h)
        if g is None:
            return [False] * 6
        key = g.merge_key()
        pred = self._valid_hex_pred if g.extend_at_edge else None
        merged = []
        for d in range(6):
            nb = hex_neighbor(h, d)
            ng = self.grunges.get(nb)
            if ng is not None and ng.merge_key() == key:
                merged.append(True)
            elif pred is not None and not pred(nb):
                # Out-of-map neighbour → treat as merged to extend outward.
                merged.append(True)
            else:
                merged.append(False)
        return merged

    def _grunge_path(
        self, h: Hex, grunge: GrungeFill, layout: Layout,
    ) -> QPainterPath:
        """Build the grunge QPainterPath for one hex using HexDraw-style
        automatic boundaries.

        Cache (perf-audit Phase 3.1): the full Chaikin build runs on
        every visible-hex / every outlined-hex per frame.  Caches the
        result on the GrungeFill object keyed by every field + layout +
        merged-edge tuple that affects the path shape.  Also caches
        ``_last_points`` + ``_last_seg_visible`` on the object (those
        are required by _grunge_outline_subpaths downstream)."""
        # Build the cache key BEFORE doing any work.
        merged = self._grunge_merged_edges(h)
        cache_key = (
            h,
            round(layout.size_x, 4),
            round(layout.size_y, 4),
            getattr(layout, "flat", None),
            round(float(grunge.distance), 4),
            round(float(grunge.in_shift), 4),
            round(float(grunge.out_shift), 4),
            int(grunge.points),
            round(float(grunge.jitter), 4),
            int(grunge.seed),
            bool(grunge.extend_at_edge),
            tuple(merged),
        )
        if (grunge._path_cache is not None
                and grunge._path_cache_key == cache_key):
            return grunge._path_cache  # type: ignore[return-value]
        path = self._grunge_path_uncached(h, grunge, layout)
        grunge._path_cache = path
        grunge._path_cache_key = cache_key
        return path

    def _grunge_path_uncached(
        self, h: Hex, grunge: GrungeFill, layout: Layout,
    ) -> QPainterPath:
        """Original grunge-path builder, now wrapped by the cache above.

        Slider semantics:
          * distance   — perpendicular inset for samples on *exposed* edges
            (0 = on edge, 0.5 = at center) as fraction of hex radius.
          * in_shift   — at a corner between a merged and a non-merged edge
            (2 of 3 adjacent hexes have the terrain): 1.0 keeps the corner
            on the hex vertex; <1.0 pulls it inward toward the junction
            spine; >1.0 pushes past the vertex (rarely useful).
          * out_shift  — at a corner between two non-merged edges (only 1 of
            3 adjacent hexes has the terrain): 1.0 inset = distance, >1.0
            pushes the corner further outward from the terrain body, <1.0
            pulls it further inward.
          * points     — intermediate samples per edge for a more detailed
            contour (0 = corners only).
          * jitter     — stable seeded perturbation of each contour point
            along the inward normal (not curve bulge).

        All sliders at their defaults (distance=0, in_shift=1, out_shift=1,
        points=0, jitter=0) collapse to the plain hex polygon.
        """
        R = float(layout.size_x)
        corners = hex_corners(layout, h)
        is_flat = layout.orientation.start_angle == 0.0
        merged = self._grunge_merged_edges(h)

        def start_ci(direction: int) -> int:
            if is_flat:
                return (-direction) % 6
            return (direction - 1) % 6

        cx, cy = hex_to_pixel(layout, h)
        rng = _random.Random(grunge.seed if grunge.seed else 0)

        n_mid = max(0, int(grunge.points))
        # Signed distance: positive = inset into the hex (classic HexDraw
        # behaviour), negative = bleed OUT past the hex edges into the
        # neighbouring hexes.  Range -0.3..0.5 fraction of R.
        d0 = max(-0.3, min(0.5, float(grunge.distance))) * R
        in_shift = max(0.0, min(2.0, float(grunge.in_shift)))
        out_shift = max(0.0, min(2.0, float(grunge.out_shift)))
        jitter_amp = max(0.0, min(1.0, float(grunge.jitter))) * R * 0.22

        # Smooth 1D noise along the closed contour (sum of a few sinusoids
        # with pseudo-random phases/amplitudes — gently flowing variation
        # instead of high-frequency per-point jitter).
        # Parameter `u` is the arc-position around the contour in [0, 1).
        #
        # Frequencies scale with the number of mid-points (`n_mid`) so that
        # raising "Points" actually adds MORE bumps around the contour, not
        # just denser samples of the same shape.  The top frequency stays
        # below the Nyquist limit of the point count.
        _max_freq = max(3, n_mid + 2)
        _mid_freq = max(3, _max_freq // 2)
        _freqs = sorted({1, 2, _mid_freq, _max_freq})
        _phases = [rng.random() * 2.0 * math.pi for _ in _freqs]
        _amps   = [0.5 + 0.5 * rng.random()   for _ in _freqs]
        _amp_sum = sum(_amps) or 1.0
        # Second independent noise set for the TANGENTIAL displacement
        # component — different phases/amps so radial and tangential
        # shake don't move together.  Lets the contour not only bulge
        # in/out but also slide slightly left/right along the edge,
        # producing a more natural organic edge instead of pure
        # fan-shaped "breathing".
        _phases_t = [rng.random() * 2.0 * math.pi for _ in _freqs]
        _amps_t   = [0.5 + 0.5 * rng.random()     for _ in _freqs]
        _amp_sum_t = sum(_amps_t) or 1.0

        def smooth_noise(u: float) -> float:
            """Return a smooth value in roughly [-1, 1] that is continuous
            around the closed loop (u = 0 and u = 1 produce the same value)."""
            total = 0.0
            for freq, amp, phase in zip(_freqs, _amps, _phases):
                total += amp * math.sin(2.0 * math.pi * freq * u + phase)
            return total / _amp_sum

        def smooth_noise_tan(u: float) -> float:
            """Independent tangential noise channel (kept separate from
            the radial one so left/right shake isn't coupled to in/out
            bulge)."""
            total = 0.0
            for freq, amp, phase in zip(_freqs, _amps_t, _phases_t):
                total += amp * math.sin(2.0 * math.pi * freq * u + phase)
            return total / _amp_sum_t

        def inset_point(x: float, y: float, inset_amount: float) -> tuple[float, float]:
            """Move (x,y) along the centroid-vector by *inset_amount* world
            units.  Positive = toward the centroid (classic inset).
            Negative = away from the centroid, past the hex boundary into
            the neighbouring hex (grunge bleed-out mode)."""
            if inset_amount == 0:
                return x, y
            dx, dy = cx - x, cy - y
            dlen = math.hypot(dx, dy) or 1.0
            k = inset_amount / dlen
            return x + dx * k, y + dy * k

        # Precompute edge direction samples (merged flag per direction)
        # Build the point list going around the hex: for each direction d:
        #   - 1 corner (shared with prev direction's end)
        #   - n_mid intermediate samples
        # Direction d connects corner[start_ci(d)] → corner[start_ci(d)+1].
        # We iterate corners sequentially: corner_k is start of edge d_k
        # where edge-direction ordering matches corner ordering.
        edge_order: list[tuple[int, int]] = []  # (corner_index, direction)
        for direction in range(6):
            edge_order.append((start_ci(direction), direction))
        # Sort by corner index so the walk is sequential around the polygon
        edge_order.sort(key=lambda t: t[0])

        pts: list[tuple[float, float]] = []
        seg_visible: list[bool] = []  # visibility of segment pts[i] → pts[i+1]
        n_edges = len(edge_order)
        P = n_mid + 1   # points contributed per edge (1 corner + n_mid mids)
        total_pts = n_edges * P

        def jitter_at(global_idx: int) -> float:
            """Smooth noise value for the global point index (-jitter_amp .. +jitter_amp)."""
            if jitter_amp <= 0 or total_pts == 0:
                return 0.0
            u = global_idx / total_pts  # arc-position in [0, 1)
            return smooth_noise(u) * jitter_amp

        # Tangential jitter is a subtle secondary displacement along the
        # local edge direction — kept at ~40 % of the radial amplitude so
        # the organic variation reads as "the edge wiggled a bit" rather
        # than the contour sliding around.  Uses the independent
        # smooth_noise_tan channel so radial and tangential noise are
        # decorrelated.
        tan_jitter_amp = jitter_amp * 0.4

        def tan_jitter_at(global_idx: int) -> float:
            if tan_jitter_amp <= 0 or total_pts == 0:
                return 0.0
            u = global_idx / total_pts
            return smooth_noise_tan(u) * tan_jitter_amp

        # Duplicate corner points at MERGED junctions (one or both adjacent
        # edges merged) so Chaikin corner-cutting preserves the exact vertex
        # position.  Without this, Chaikin pulls the corner inward:
        #   * at a 3-hex interior corner this leaves a visible gap between
        #     the three merged grunge blobs where they should touch;
        #   * at a 2-hex junction corner it "pinches" the contour inward
        #     along the merged shared edge, breaking the clean straight run.
        # A duplication count of 4 is enough for 3 Chaikin iterations to keep
        # the vertex within sub-pixel accuracy.
        CORNER_DUP = 4

        for k, (ci, direction) in enumerate(edge_order):
            # Previous edge in the walk shares this corner
            prev_direction = edge_order[(k - 1) % n_edges][1]
            prev_merged = merged[prev_direction]
            this_merged = merged[direction]

            # Corner inset per HexDraw rules:
            #   * both edges merged (3-of-3 or interior corner) → stay on hex vertex
            #   * exactly one edge merged (2-of-3 junction) → scaled by in_shift:
            #       in_shift = 1 keeps on vertex; <1 pulls inward toward the
            #       spine of the junction (distance * (1 - in_shift) inward).
            #   * both edges non-merged (1-of-3 exposed corner) → inset by
            #       distance * out_shift (so out_shift=1 matches the edge inset,
            #       >1 pushes further out, <1 pulls further in).
            if this_merged and prev_merged:
                # 3-of-3 interior corner.  Mathematically the three
                # adjacent same-grunge hexes all pass through this exact
                # shared vertex, so the natural value is corner_inset=0.
                # In practice that leaves each polygon TANGENT to the
                # vertex (meets as a single point, zero overlap area),
                # and Chaikin smoothing plus the sub-pixel drift of
                # QPainterPath.simplified() then leaves a tiny visible
                # notch at the three-way meeting point.  A small
                # OUTWARD overshoot (~1 % of hex radius) pushes each
                # polygon a few pixels past the vertex into the
                # neighbours' territories so the three polygons
                # OVERLAP by a non-zero area around the vertex; the
                # overlap is harmlessly hidden inside the merged
                # silhouette because the neighbouring hexes have the
                # same grunge fill.
                corner_inset = -0.01 * R
            elif this_merged or prev_merged:
                # 2-of-3 junction corner: preserves sign of d0, so a negative
                # distance keeps bleeding outward here as well.
                corner_inset = d0 * (1.0 - in_shift)
            else:
                corner_inset = d0 * out_shift
            # Smooth-noise jitter at exposed corners.  Jitter is only added
            # when the corner is a VISIBLE exposed/junction corner (not the
            # locked 3-of-3 interior corner, which must stay stable so the
            # three-way overlap trick above works).
            is_interior = this_merged and prev_merged
            if corner_inset != 0.0 and not is_interior:
                corner_inset += jitter_at(k * P)
            ax, ay = corners[ci]
            corner_pt = inset_point(ax, ay, corner_inset)
            # Tangential jitter: nudge the (already inset) corner along
            # the direction of the OUTGOING edge by a small amount —
            # only on VISIBLE (non-interior) corners.  Interior 3-of-3
            # corners keep their stable outward overshoot so the three
            # neighbouring polygons overlap cleanly at the vertex.
            if (corner_inset != 0.0 and tan_jitter_amp > 0
                    and not is_interior):
                tbx, tby = corners[(ci + 1) % 6]
                edx = tbx - ax
                edy = tby - ay
                _elen = math.hypot(edx, edy) or 1.0
                _tn = tan_jitter_at(k * P)
                corner_pt = (
                    corner_pt[0] + (edx / _elen) * _tn,
                    corner_pt[1] + (edy / _elen) * _tn,
                )

            at_merged_junction = this_merged or prev_merged
            dup = CORNER_DUP if at_merged_junction else 1
            for di in range(dup):
                pts.append(corner_pt)
                if di < dup - 1:
                    # Internal zero-length segment between duplicates — mark
                    # non-visible so outline runs terminate cleanly at vertex.
                    seg_visible.append(False)
                else:
                    # Outgoing segment follows this edge.
                    seg_visible.append(not this_merged)

            # Mid-point samples along this edge
            bx, by = corners[(ci + 1) % 6]
            spacing = 1.0 / (n_mid + 1) if n_mid > 0 else 0.0
            if this_merged or n_mid == 0:
                # Merged edge: samples stay on the actual hex edge (no inset).
                for i in range(1, n_mid + 1):
                    t = i * spacing
                    pts.append((ax + t * (bx - ax), ay + t * (by - ay)))
                    seg_visible.append(not this_merged)
            else:
                # Non-merged edge: inset by d0 + smooth jitter (signed, so
                # a negative d0 lets the contour drift outward past the
                # raw hex edge into the neighbouring hex).
                # Tangential component slides the point slightly along
                # the edge direction (ax→bx) for a more organic look.
                edx = bx - ax
                edy = by - ay
                _elen_edge = math.hypot(edx, edy) or 1.0
                for i in range(1, n_mid + 1):
                    t = i * spacing
                    ex = ax + t * (bx - ax)
                    ey = ay + t * (by - ay)
                    inset_amount = d0 + jitter_at(k * P + i)
                    px, py = inset_point(ex, ey, inset_amount)
                    if tan_jitter_amp > 0:
                        _tn = tan_jitter_at(k * P + i)
                        px += (edx / _elen_edge) * _tn
                        py += (edy / _elen_edge) * _tn
                    pts.append((px, py))
                    seg_visible.append(not this_merged)

        # Stash the point list + segment-visibility flags on the object so the
        # outline builder can reuse them without recomputing.  Segment k
        # connects pts[k] → pts[(k+1) % N].
        grunge._last_points = pts
        grunge._last_seg_visible = seg_visible

        # Build path
        path = QPainterPath()
        if not pts:
            return path

        # Fast path: defaults → plain hex polygon.
        if (d0 == 0 and in_shift == 1.0 and out_shift == 1.0
                and jitter_amp == 0 and n_mid == 0):
            path.moveTo(pts[0][0], pts[0][1])
            for x, y in pts[1:]:
                path.lineTo(x, y)
            path.closeSubpath()
            return path

        # Chaikin corner-cutting smoothing.  Each iteration replaces every
        # vertex with two new ones at 1/4 and 3/4 along each outgoing edge;
        # after 3 iterations the polygon converges to a very smooth
        # quadratic-B-spline-like curve — flowing gracefully through even a
        # sparse control-point set (so low "Points" values still produce the
        # smooth organic shapes shown in the HexDraw reference).
        smoothed = self._chaikin_smooth(pts, iterations=3)
        path.moveTo(smoothed[0][0], smoothed[0][1])
        for x, y in smoothed[1:]:
            path.lineTo(x, y)
        path.closeSubpath()
        return path

    @staticmethod
    def _chaikin_smooth(
        pts: list[tuple[float, float]], iterations: int = 3,
    ) -> list[tuple[float, float]]:
        """Chaikin's closed-loop corner-cutting algorithm.  Returns a denser
        polygon that is locally quadratic-B-spline smooth."""
        for _ in range(max(0, iterations)):
            n = len(pts)
            new: list[tuple[float, float]] = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                new.append((0.75 * x1 + 0.25 * x2, 0.75 * y1 + 0.25 * y2))
                new.append((0.25 * x1 + 0.75 * x2, 0.25 * y1 + 0.75 * y2))
            pts = new
        return pts

    def _grunge_outline_subpaths(
        self, h: Hex, grunge: GrungeFill, layout: Layout,
    ) -> list[QPainterPath]:
        """Return open Bézier sub-paths covering only the EXPOSED portions
        of the grunge contour (segments not shared with a merged neighbour).

        Must be called AFTER _grunge_path() because it reuses the cached
        point list + per-segment visibility flags stashed on the object.

        Cached (perf-audit Phase 3.1): the open Chaikin runs were
        previously rebuilt every frame per outlined hex (300 × runs ×
        Chaikin per frame on a 300-hex outlined field).  Reuses
        ``grunge._path_cache_key`` as the invalidation signal — since
        outline subpaths are a pure function of _last_points +
        _last_seg_visible (which are refreshed only when _grunge_path
        misses its cache), we can share the same cache_key.
        """
        # Share the body-path cache_key as our invalidation signal —
        # if the body is still valid, the subpaths are too.
        if (grunge._outline_subpaths_cache is not None
                and grunge._outline_subpaths_cache_key == grunge._path_cache_key):
            return grunge._outline_subpaths_cache  # type: ignore[return-value]
        pts = getattr(grunge, "_last_points", None)
        seg_visible = getattr(grunge, "_last_seg_visible", None)
        if not pts or not seg_visible:
            grunge._outline_subpaths_cache = []
            grunge._outline_subpaths_cache_key = grunge._path_cache_key
            return []
        n = len(pts)
        if all(seg_visible):
            # Everything exposed — just return the closed fill path (no gaps).
            return [self._grunge_path(h, grunge, layout)]
        if not any(seg_visible):
            return []

        # Build runs of consecutive visible segments; apply Chaikin smoothing
        # within each run so the outline exactly matches the body contour
        # curvature (both use the same algorithm).  Each run becomes an OPEN
        # QPainterPath of line segments through the smoothed points.
        subs: list[QPainterPath] = []
        start = 0
        for i in range(n):
            if seg_visible[i] and not seg_visible[(i - 1) % n]:
                start = i
                break
        # Collect runs: each run is a list of POLYLINE points (from_point,
        # mids between visible segments, final to_point of last segment).
        runs: list[list[tuple[float, float]]] = []
        current: list[tuple[float, float]] | None = None
        for step in range(n):
            k = (start + step) % n
            if seg_visible[k]:
                if current is None:
                    current = [pts[k]]
                current.append(pts[(k + 1) % n])
            else:
                if current is not None:
                    runs.append(current)
                    current = None
        if current is not None:
            runs.append(current)
        # Smooth each run with open-Chaikin (preserves endpoints so the open
        # ends stay anchored to the actual hex-boundary corner points).
        for run in runs:
            smoothed = self._chaikin_open(run, iterations=3)
            if not smoothed:
                continue
            sub = QPainterPath()
            sub.moveTo(smoothed[0][0], smoothed[0][1])
            for x, y in smoothed[1:]:
                sub.lineTo(x, y)
            subs.append(sub)
        # Stash on the grunge so the next frame with the same path cache
        # key (= same grunge body) reuses the full subpath list.
        grunge._outline_subpaths_cache = subs
        grunge._outline_subpaths_cache_key = grunge._path_cache_key
        return subs

    @staticmethod
    def _chaikin_open(
        pts: list[tuple[float, float]], iterations: int = 3,
    ) -> list[tuple[float, float]]:
        """Open (non-looping) Chaikin corner-cutting that preserves endpoints."""
        if len(pts) < 3:
            return list(pts)
        for _ in range(max(0, iterations)):
            new: list[tuple[float, float]] = [pts[0]]
            n = len(pts)
            for i in range(n - 1):
                x1, y1 = pts[i]
                x2, y2 = pts[i + 1]
                new.append((0.75 * x1 + 0.25 * x2, 0.75 * y1 + 0.25 * y2))
                new.append((0.25 * x1 + 0.75 * x2, 0.25 * y1 + 0.75 * y2))
            new.append(pts[-1])
            pts = new
        return pts

    def _grunge_brush(
        self, grunge: GrungeFill, paint_mode: str,
        color: str, tex_id: str,
        tex_scale: float = 1.0, tex_rotation: float = 0.0,
    ) -> QBrush | None:
        """Build a QBrush for the body or outline paint."""
        if paint_mode == "texture" and tex_id:
            from app.io.texture_cache import get_texture_pixmap
            pm = get_texture_pixmap(tex_id)
            if pm is None or pm.isNull():
                return None
            brush = QBrush(pm)
            if tex_scale != 1.0 or tex_rotation != 0.0:
                t = QTransform()
                if tex_rotation:
                    t.rotate(tex_rotation)
                if tex_scale and tex_scale > 0:
                    t.scale(tex_scale, tex_scale)
                brush.setTransform(t)
            return brush
        return QBrush(QColor(color))

    def _paint_grunges(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Paint all grunge fills.  When layer-level shadow or bevel are
        enabled we route the drawing through an off-screen composite so a
        single combined shadow / bevel can be applied to the UNION silhouette
        of all grunge contours (matches the Hexside-layer behaviour)."""
        gfx = self._gfx_effects_enabled
        needs_composite = gfx and (
            self.shadow_enabled or self.bevel_enabled or self.structure_enabled
        )
        if not needs_composite:
            self._paint_grunge_content(painter, viewport_rect, layout)
            return

        # Skip the outline pass inside the composite when the user wants
        # it stamped ABOVE the effects instead of being affected by them.
        self._skip_grunge_outline_in_content = bool(
            self.grunge_outline_above_effects,
        )
        try:
            composite, screen_tl, device_scale, display_w, display_h = self._build_shadow_composite(
                painter, viewport_rect, layout, self._paint_grunge_content,
            )
        finally:
            self._skip_grunge_outline_in_content = False
        if composite is None:
            self._paint_grunge_content(painter, viewport_rect, layout)
            return

        # Structure is applied to a COPY of the composite; `display` is the
        # body we actually paint on screen.
        display = composite
        if self.structure_enabled and self.structure_pattern_id:
            display = self._apply_structure_to_composite(
                composite, zoom_scale=device_scale,
            )

        painter.save()
        painter.resetTransform()
        sx, sy = screen_tl.x(), screen_tl.y()
        # Outer shadow BEHIND the composite
        if self.shadow_enabled and self.shadow_type == "outer":
            self._paint_outer_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        # Outer bevel also behind
        if self.bevel_enabled and self.bevel_type == "outer":
            self._paint_outer_bevel(painter, composite, sx, sy, device_scale, dst_w=display_w, dst_h=display_h)
        # Composite body (with structure bump-map applied)
        self._blit_composite(painter, screen_tl, display, display_w, display_h)
        # Inner effects OVER the composite
        if self.bevel_enabled and self.bevel_type == "inner":
            self._paint_inner_bevel(painter, composite, sx, sy, device_scale, dst_w=display_w, dst_h=display_h)
        if self.shadow_enabled and self.shadow_type == "inner":
            self._paint_inner_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        painter.restore()

        # Outlines on TOP of the composite + effects (world-space painter).
        if self.grunge_outline_above_effects:
            self._paint_grunge_outlines_only(painter, viewport_rect, layout)

    def _paint_grunge_content(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Raw grunge contour rendering — called either directly or via the
        shadow-composite pipeline.

        Body fills are rendered PER MERGE GROUP (all grunges sharing the same
        merge_key), with their individual hex paths unioned via
        ``QPainterPath.united()`` before drawing.  This way the Hardness
        feather carve only happens along the OUTER boundary of each merged
        blob — interior seams between identically-painted neighbours stay
        invisible (no feathered rings inside the blob).

        Outlines remain per-hex since ``_grunge_outline_subpaths`` already
        emits only EXPOSED segments (non-merged edges), so interior seams
        never get outlined.
        """
        # --- Step 1: build or reuse the per-group unified silhouette cache --
        # Rebuilding the Chaikin-smoothed per-hex paths and then unioning
        # them is expensive; cache keyed by (merge_key, frozenset-of-hexes,
        # hex_size).  Each entry stores the unified QPainterPath plus the
        # representative GrungeFill providing colour/texture/hardness.
        R = max(1.0, float(layout.size_x))
        # Defer window: skip the (expensive) union rebuild and reuse the
        # last cached groups even if hex-size or grunge set changed in
        # between.  Canvas clears the flag once the layer-cache or
        # zoom-settle timer has fired, so the next paint triggers a fresh
        # build.  `_grunge_cache_stale` is set by set_grunge during the
        # defer window and promotes to full rebuild once settled.
        hex_size_changed = abs(self._grunge_body_cache_size - R) > 1e-3
        needs_rebuild = (
            self._grunge_body_cache is None
            or (
                (hex_size_changed or self._grunge_cache_stale)
                and not Layer._cache_defer_active
            )
        )
        if needs_rebuild:
            groups: dict[tuple, dict] = {}
            # First pass: collect hex sets per merge key.
            key_hexes: dict[tuple, list[Hex]] = {}
            for h, _grunge in self.grunges.items():
                key = _grunge.merge_key()
                key_hexes.setdefault(key, []).append(h)
            # Second pass: split each merge-key group into TRANSITIVELY
            # CONNECTED components (flood-fill over hex neighbours).
            # Two blobs with the same colour that don't touch must stay
            # separate — otherwise the first blob's hardness / texture
            # settings would override the second one's (classic bug:
            # sliding hardness on one blob leaves the other unchanged
            # because they share the same merge_key).
            for key, hexes in key_hexes.items():
                remaining = set(hexes)
                comp_idx = 0
                while remaining:
                    # BFS from the DETERMINISTIC lowest-(q,r) hex.
                    # Using ``next(iter(remaining))`` would pick in
                    # Python-set-iteration order — non-deterministic, so
                    # the group's representative grunge (and thus its
                    # erode_seed) could change between paint passes,
                    # making one blob appear to "re-roll" when the user
                    # paints an unrelated hex and the cache rebuilds.
                    seed = min(remaining, key=lambda h: (h.q, h.r))
                    comp: set[Hex] = set()
                    stack = [seed]
                    while stack:
                        h = stack.pop()
                        if h in comp:
                            continue
                        comp.add(h)
                        remaining.discard(h)
                        for d in range(6):
                            nb = hex_neighbor(h, d)
                            if nb in remaining:
                                stack.append(nb)
                    # Pick the representative deterministically (same hex
                    # across paint passes → stable erode pattern).
                    rep_hex = min(comp, key=lambda h: (h.q, h.r))
                    rep = self.grunges[rep_hex]
                    paths = [
                        self._grunge_path(h, self.grunges[h], layout)
                        for h in comp
                    ]
                    # Combine all per-hex paths into one silhouette:
                    # addPath (just stuffs subpaths in) + simplified()
                    # produces the OUTER boundary of their fill union
                    # robustly, even when shared edges have sub-pixel
                    # mismatches from Chaikin smoothing (where the
                    # pure united() chain leaves tiny slivers at the
                    # seam that make the Hardness feather carve
                    # re-appear along internal edges).
                    combined = QPainterPath()
                    combined.setFillRule(Qt.FillRule.WindingFill)
                    for sub in paths:
                        combined.addPath(sub)
                    unified = combined.simplified()
                    groups[(key, comp_idx)] = {
                        "rep": rep,
                        "path": unified,
                        "hexes": frozenset(comp),
                        # Lazy per-group soft-fill offscreen cache — filled
                        # in the draw loop below, invalidated by key
                        # mismatch (scale / hardness / feather / brush).
                        "soft_img": None,
                        "soft_img_key": None,
                        "soft_img_rect": None,
                    }
                    comp_idx += 1
            self._grunge_body_cache = groups
            self._grunge_body_cache_size = R
            self._grunge_cache_stale = False
        else:
            # Cache hit — but outlines still need per-hex _last_points /
            # _last_seg_visible, which _grunge_path stashes on the grunge
            # object.  Rebuild those lightweight attrs by calling
            # _grunge_path once per hex (its output path is discarded here).
            for h, grunge in self.grunges.items():
                if grunge.outline and grunge.outline_width > 0:
                    self._grunge_path(h, grunge, layout)

        # --- Step 2: viewport cull + draw one soft fill per visible group ---
        # Soft-fill offscreen image is cached PER GROUP across paints —
        # the DestOut carve (32 passes on a potentially large image) is
        # the dominant cost; reusing the finished image means an active
        # drag only pays for the FIRST paint after settle.
        feather_px = R * 0.6
        xf = painter.worldTransform()
        painter_sx = max(1e-6, abs(xf.m11()))
        painter_sy = max(1e-6, abs(xf.m22()))
        for key, g in self._grunge_body_cache.items():
            rep = g["rep"]
            unified = g["path"]
            br = unified.boundingRect().adjusted(-R, -R, R, R)
            if not viewport_rect.intersects(br):
                continue
            brush = self._grunge_brush(
                rep, rep.paint_mode, rep.color, rep.texture_id,
                tex_scale=rep.texture_zoom,
                tex_rotation=rep.texture_rotation,
            )
            if brush is None:
                continue
            hardness = float(getattr(rep, "hardness", 1.0))
            erode_v = float(getattr(rep, "erode", 0.0))
            body_opacity = max(
                0.0, min(1.0, float(getattr(rep, "opacity", 1.0))),
            )
            painter.save()
            if body_opacity < 1.0:
                painter.setOpacity(painter.opacity() * body_opacity)
            # Hard-edge fast path only when BOTH hardness is ~1 AND no
            # erosion is requested — otherwise go through the offscreen
            # pipeline so erode can carve holes via DestinationIn.
            if hardness >= 0.99 and erode_v <= 1e-4:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                painter.drawPath(unified)
            else:
                # Cache key captures everything that affects the carved
                # image.  Brush identity via a cheap signature (texture
                # id + color string + zoom/rotation + paint mode).
                brush_sig = (
                    rep.paint_mode,
                    rep.color.lower(),
                    rep.texture_id,
                    round(float(rep.texture_zoom), 3),
                    round(float(rep.texture_rotation), 2),
                )
                # Erode seed is derived from the merged group's hex set so
                # the hole pattern stays stable across repaints but
                # differs between groups.  rep.seed is used as fallback.
                erode_seed = int(getattr(rep, "seed", 0))
                # Outline brush signature so the pixel-edge outline
                # invalidates when any outline param changes.  Only
                # relevant when erode > 0 (pixel-edge outline only runs
                # then), but keep the signature stable to be safe.
                ol_sig = (
                    bool(rep.outline),
                    rep.outline_paint_mode,
                    (rep.outline_color or "").lower(),
                    rep.outline_texture_id or "",
                    round(float(rep.outline_width), 3),
                    round(float(rep.outline_tex_scale), 3),
                    round(float(rep.outline_tex_rotation), 2),
                )
                soft_key = (
                    round(painter_sx, 3), round(painter_sy, 3),
                    round(hardness, 4),
                    round(feather_px, 3),
                    brush_sig,
                    round(erode_v, 4),
                    erode_seed,
                    ol_sig,
                )
                cached_img = g.get("soft_img")
                cached_key = g.get("soft_img_key")
                cached_rect = g.get("soft_img_rect")
                # Defer window: accept stale cache BUT reject when the
                # cached scale differs too much from current (mini-view
                # contamination from Minimap / Tool-Preview — same bug
                # pattern as in base_layer._draw_soft_stroke).
                scale_ok = True
                if (cached_key is not None and cached_key != soft_key
                        and Layer._cache_defer_active):
                    prev_sx = cached_key[0]
                    prev_sy = cached_key[1]
                    if prev_sx > 1e-6 and prev_sy > 1e-6:
                        ratio_x = max(painter_sx, prev_sx) / min(painter_sx, prev_sx)
                        ratio_y = max(painter_sy, prev_sy) / min(painter_sy, prev_sy)
                        scale_ok = (ratio_x < 2.0 and ratio_y < 2.0)
                    else:
                        scale_ok = False
                use_cached = (
                    cached_img is not None
                    and cached_rect is not None
                    and (cached_key == soft_key
                         or (Layer._cache_defer_active and scale_ok))
                )
                if not use_cached:
                    # Build the outline brush + width ONLY when erode is
                    # active — then _build_soft_fill_image traces a pixel-
                    # edge outline that follows the actual visible solid
                    # boundary (= outer silhouette + hole perimeters).
                    # Without erode, outline comes from the smoother
                    # vector path via _paint_grunge_outlines_only.
                    ol_brush = None
                    ol_width = 0.0
                    if (erode_v > 1e-4
                            and rep.outline and rep.outline_width > 0):
                        ol_brush = self._grunge_brush(
                            rep, rep.outline_paint_mode,
                            rep.outline_color, rep.outline_texture_id,
                            tex_scale=rep.outline_tex_scale,
                            tex_rotation=rep.outline_tex_rotation,
                        )
                        ol_width = float(rep.outline_width)
                    # Extend-past-map-edge: expand the unified polygon
                    # OUTWARD past every out-of-map hex side of hexes
                    # in the group that have extend_at_edge=True so the
                    # inward alpha carve starts outside the raw edge.
                    # The raw edge then stays at full alpha and the
                    # grid clip gives a razor-sharp cut at the map
                    # boundary WITHOUT disturbing the in-map soft
                    # feather or creating hard notches at the corners
                    # shared between an OOM edge and an in-map edge.
                    paint_unified = unified
                    carve_path_grunge = None
                    carve_cap_grunge = None
                    any_extend_at_edge = any(
                        (self.grunges.get(h) is not None
                         and self.grunges[h].extend_at_edge)
                        for h in g["hexes"]
                    )
                    # The carve-path approach is used whenever the
                    # group has MULTIPLE hexes merged OR any hex has
                    # extend_at_edge.  Multi-hex merged groups need it
                    # so the per-hex polylines don't double-carve at
                    # shared shoulder vertices.  extend_at_edge groups
                    # need it so OOM segments are excluded from the
                    # carve (keeps map-boundary hard).
                    # Perf guard: skip the whole carve-path construction
                    # when hardness >= 0.99 (no soft feather means
                    # _build_soft_fill_image returns None anyway, so
                    # the carve path would be wasted work).
                    needs_carve_path = (
                        feather_px > 0.5
                        and hardness < 0.99
                        and (any_extend_at_edge or len(g["hexes"]) > 1)
                    )
                    if feather_px > 0.5 and any_extend_at_edge:
                        def _grunge_ext_pred(h, _grunges=self.grunges):
                            gf = _grunges.get(h)
                            return bool(gf and gf.extend_at_edge)
                        paint_unified = self._expand_unified_past_oom(
                            g["hexes"], unified, feather_px * 1.5,
                            layout, is_extend_hex=_grunge_ext_pred,
                        )
                    if needs_carve_path:
                        # Build a CONTINUOUS carve path over the whole
                        # group by chaining visible segments across
                        # hexes at their shared vertices.
                        # Per-hex separate polylines would double-stroke
                        # alpha at merged shoulder vertices (two caps
                        # meeting) producing visible darker seams
                        # between adjacent merged hexes.  Chaining into
                        # one continuous polyline per visible run
                        # eliminates the seam entirely.
                        # Visible = not merged with same-key neighbour
                        # AND (if extend_at_edge) not OOM-extended.
                        # Collect all visible segments as directed
                        # edges (v_a → v_b) and walk the graph.
                        def _vk(p, _scale=10.0):
                            return (
                                int(round(p[0] * _scale)),
                                int(round(p[1] * _scale)),
                            )
                        all_segs: list[tuple[tuple, tuple]] = []
                        for h in g["hexes"]:
                            grunge_h = self.grunges.get(h)
                            if grunge_h is None:
                                continue
                            pts = getattr(
                                grunge_h, "_last_points", None,
                            )
                            seg_vis = getattr(
                                grunge_h, "_last_seg_visible", None,
                            )
                            if (pts is None or seg_vis is None
                                    or len(pts) == 0):
                                continue
                            N = len(pts)
                            for k in range(N):
                                if seg_vis[k]:
                                    all_segs.append(
                                        (pts[k], pts[(k + 1) % N])
                                    )
                        if all_segs:
                            # UNDIRECTED graph: each vertex key maps
                            # to list of (segment_idx, OTHER_vertex)
                            # tuples.  Allows the walk to traverse any
                            # segment in either direction so merged
                            # hex pairs — whose per-hex chains both go
                            # shoulder→shoulder in the same direction
                            # — connect into ONE closed loop instead
                            # of two separate polylines that would
                            # double-carve at the shared shoulders
                            # (visible as darker/lighter streaks
                            # emanating from the vertices).
                            vmap: dict[tuple, list[tuple[int, tuple]]] = {}
                            for idx, (va, vb) in enumerate(all_segs):
                                vmap.setdefault(
                                    _vk(va), []
                                ).append((idx, vb))
                                vmap.setdefault(
                                    _vk(vb), []
                                ).append((idx, va))
                            used = [False] * len(all_segs)
                            cp = QPainterPath()
                            for start_idx in range(len(all_segs)):
                                if used[start_idx]:
                                    continue
                                # Build chain as a list of vertex
                                # positions (walked in traversal
                                # order).  Walk forward and backward.
                                sa, sb = all_segs[start_idx]
                                chain_pts = [sa, sb]
                                used[start_idx] = True
                                # Forward (extend chain_pts[-1]).
                                cur_v = _vk(chain_pts[-1])
                                while True:
                                    nxt = -1
                                    nxt_other = None
                                    for (ci, other) in vmap.get(
                                        cur_v, ()
                                    ):
                                        if not used[ci]:
                                            nxt = ci
                                            nxt_other = other
                                            break
                                    if nxt < 0:
                                        break
                                    chain_pts.append(nxt_other)
                                    used[nxt] = True
                                    cur_v = _vk(nxt_other)
                                # Backward (prepend before chain_pts[0]).
                                cur_v = _vk(chain_pts[0])
                                while True:
                                    nxt = -1
                                    nxt_other = None
                                    for (ci, other) in vmap.get(
                                        cur_v, ()
                                    ):
                                        if not used[ci]:
                                            nxt = ci
                                            nxt_other = other
                                            break
                                    if nxt < 0:
                                        break
                                    chain_pts.insert(0, nxt_other)
                                    used[nxt] = True
                                    cur_v = _vk(nxt_other)
                                # Emit the polyline.
                                cp.moveTo(QPointF(
                                    chain_pts[0][0], chain_pts[0][1],
                                ))
                                for pt in chain_pts[1:]:
                                    cp.lineTo(QPointF(pt[0], pt[1]))
                                # Closed loop if chain comes back to
                                # itself (common for merged groups
                                # with no extend_at_edge).
                                if _vk(chain_pts[0]) == _vk(
                                    chain_pts[-1]
                                ):
                                    cp.closeSubpath()
                            if not cp.isEmpty():
                                carve_path_grunge = cp
                                carve_cap_grunge = Qt.PenCapStyle.FlatCap
                    img, rect = Layer._build_soft_fill_image(
                        paint_unified, brush, hardness, feather_px,
                        painter_sx, painter_sy,
                        erode=erode_v, erode_seed=erode_seed,
                        erode_uniform=True,
                        erode_cell_world=25.0,
                        erode_outline_brush=ol_brush,
                        erode_outline_width=ol_width,
                        carve_path=carve_path_grunge,
                        carve_cap=carve_cap_grunge,
                    )
                    if img is not None and rect is not None:
                        g["soft_img"] = img
                        g["soft_img_key"] = soft_key
                        g["soft_img_rect"] = rect
                        cached_img = img
                        cached_rect = rect
                        use_cached = True
                if use_cached:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawImage(
                        cached_rect, cached_img,
                        QRectF(0, 0,
                               cached_img.width(), cached_img.height()),
                    )
                else:
                    # Over-budget fallback — hard fill.
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(brush)
                    painter.drawPath(unified)

                # (OOM-edge hardness is now handled by passing a
                # dedicated carve_path to _build_soft_fill_image —
                # the pen only strokes visible in-map segments, so
                # OOM-edge interior stays at full alpha without
                # needing a geometric overpaint.)
            painter.restore()

        # --- Step 2b: new hexes added during the current defer window ---
        # These were set on the layer AFTER the cache was built; render
        # them with a cheap per-hex hard-edge fill so the drag gets
        # immediate visual feedback.  After settle (defer off, stale
        # flag set) the next paint promotes stale → full rebuild that
        # unifies them into the proper group with the soft feather.
        if Layer._cache_defer_active and self._grunge_cache_stale:
            cached_hexes: set[Hex] = set()
            for g in self._grunge_body_cache.values():
                cached_hexes |= g["hexes"]
            new_hexes = [
                h for h in self.grunges.keys() if h not in cached_hexes
            ]
            for h in new_hexes:
                grunge = self.grunges[h]
                cx, cy = hex_to_pixel(layout, h)
                if not viewport_rect.contains(QPointF(cx, cy)):
                    continue
                brush = self._grunge_brush(
                    grunge, grunge.paint_mode, grunge.color,
                    grunge.texture_id,
                    tex_scale=grunge.texture_zoom,
                    tex_rotation=grunge.texture_rotation,
                )
                if brush is None:
                    continue
                path = self._grunge_path(h, grunge, layout)
                painter.save()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                painter.drawPath(path)
                painter.restore()

        # --- Step 3: draw outlines per hex (exposed segments only).
        # Skipped when the composite pipeline is going to redraw them ON
        # TOP of the Shadow / Bevel / Structure effects separately via
        # _paint_grunge_outlines_only().
        if not self._skip_grunge_outline_in_content:
            self._paint_grunge_outlines_only(painter, viewport_rect, layout)

    def _paint_grunge_outlines_only(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Render ONLY the grunge outline pass — used both inline (during
        normal content rendering) and separately after the composite when
        ``grunge_outline_above_effects`` is on, so the outline stays crisp
        and unaffected by Shadow / Bevel / Structure."""
        for h, grunge in self.grunges.items():
            cx, cy = hex_to_pixel(layout, h)
            if not viewport_rect.contains(QPointF(cx, cy)):
                continue
            # When erosion is active, the outline is drawn as a pixel-edge
            # trace INSIDE _build_soft_fill_image — it follows the ACTUAL
            # visible solid boundary (outer silhouette + hole perimeters),
            # which the path-based outline cannot do.  Skip the path
            # outline here to avoid a doubled outer edge.
            if float(getattr(grunge, "erode", 0.0)) > 1e-4:
                continue
            # Outline — only along EXPOSED (non-merged) segments so the seam
            # between two identically-painted neighbours stays invisible.
            if grunge.outline and grunge.outline_width > 0:
                ol_brush = self._grunge_brush(
                    grunge, grunge.outline_paint_mode,
                    grunge.outline_color, grunge.outline_texture_id,
                    tex_scale=grunge.outline_tex_scale,
                    tex_rotation=grunge.outline_tex_rotation,
                )
                if ol_brush is not None:
                    pen = QPen(ol_brush, float(grunge.outline_width))
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.save()
                    # Outline opacity is independent of the body opacity.
                    ol_op = max(0.0, min(1.0, getattr(grunge, "outline_opacity", 1.0)))
                    if ol_op < 1.0:
                        painter.setOpacity(painter.opacity() * ol_op)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    for sub in self._grunge_outline_subpaths(h, grunge, layout):
                        painter.drawPath(sub)
                    painter.restore()

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "fill"
        data["hexes"] = {
            f"{h.q},{h.r}": color.name() for h, color in self.fills.items()
        }
        data["dot_colors"] = {
            f"{h.q},{h.r}": color.name() for h, color in self.dot_colors.items()
        }
        data["coord_colors"] = {
            f"{h.q},{h.r}": color.name() for h, color in self.coord_colors.items()
        }
        if self.textures:
            data["textures"] = {
                f"{h.q},{h.r}": tex.serialize()
                for h, tex in self.textures.items()
            }
        if self.edge_fills:
            data["edge_fills"] = {
                f"{h.q},{h.r}": ef.serialize()
                for h, ef in self.edge_fills.items()
            }
        if self.stipples:
            data["stipples"] = {
                f"{h.q},{h.r}": s.serialize()
                for h, s in self.stipples.items()
            }
        if self.hidden_hexes:
            data["hidden_hexes"] = [[h.q, h.r] for h in self.hidden_hexes]
        if self.hidden_coord_hexes:
            data["hidden_coord_hexes"] = [
                [h.q, h.r] for h in self.hidden_coord_hexes
            ]
        # Per-hex Hex-mode opacity / hardness — only non-default values.
        if self.opacities:
            data["opacities"] = {
                f"{h.q},{h.r}": round(v, 4)
                for h, v in self.opacities.items()
                if abs(v - 1.0) > 1e-4
            }
        if self.hardnesses:
            data["hardnesses"] = {
                f"{h.q},{h.r}": round(v, 4)
                for h, v in self.hardnesses.items()
                if abs(v - 1.0) > 1e-4
            }
        if self.extend_at_edges:
            data["extend_at_edges"] = [
                [h.q, h.r] for h, v in self.extend_at_edges.items() if v
            ]
        if self.grunges:
            data["grunges"] = {
                f"{h.q},{h.r}": g.serialize()
                for h, g in self.grunges.items()
            }
        # Layer-level grunge shadow / bevel / structure settings persist
        # independently of whether any grunge cells are currently painted,
        # so the configuration survives clear-all / repaint cycles.
        data["grunge_shadow_enabled"] = self.shadow_enabled
        data["grunge_shadow_type"] = self.shadow_type
        data["grunge_shadow_color"] = self.shadow_color
        data["grunge_shadow_opacity"] = round(self.shadow_opacity, 2)
        data["grunge_shadow_angle"] = round(self.shadow_angle, 1)
        data["grunge_shadow_distance"] = round(self.shadow_distance, 1)
        data["grunge_shadow_spread"] = round(self.shadow_spread, 1)
        data["grunge_shadow_size"] = round(self.shadow_size, 1)
        data["grunge_bevel_enabled"] = self.bevel_enabled
        data["grunge_bevel_type"] = self.bevel_type
        data["grunge_bevel_angle"] = round(self.bevel_angle, 1)
        data["grunge_bevel_size"] = round(self.bevel_size, 2)
        data["grunge_bevel_depth"] = round(self.bevel_depth, 3)
        data["grunge_bevel_highlight_color"] = self.bevel_highlight_color
        data["grunge_bevel_highlight_opacity"] = round(self.bevel_highlight_opacity, 2)
        data["grunge_bevel_shadow_color"] = self.bevel_shadow_color
        data["grunge_bevel_shadow_opacity"] = round(self.bevel_shadow_opacity, 2)
        data["grunge_structure_enabled"] = self.structure_enabled
        if self.structure_pattern_id:
            data["grunge_structure_pattern_id"] = self.structure_pattern_id
        data["grunge_structure_scale"] = round(self.structure_scale, 2)
        data["grunge_structure_depth"] = round(self.structure_depth, 1)
        data["grunge_structure_invert"] = self.structure_invert
        if self.grunge_outline_above_effects:
            data["grunge_outline_above_effects"] = True
        return data

    @classmethod
    def deserialize(cls, data: dict) -> FillLayer:
        layer = cls(data.get("name", "Fill"))
        layer._base_deserialize(data)
        for key, color_str in data.get("hexes", {}).items():
            q, r = map(int, key.split(","))
            layer.fills[Hex(q, r)] = QColor(color_str)
        for key, color_str in data.get("dot_colors", {}).items():
            q, r = map(int, key.split(","))
            layer.dot_colors[Hex(q, r)] = QColor(color_str)
        for key, color_str in data.get("coord_colors", {}).items():
            q, r = map(int, key.split(","))
            layer.coord_colors[Hex(q, r)] = QColor(color_str)
        for key, tex_data in data.get("textures", {}).items():
            q, r = map(int, key.split(","))
            layer.textures[Hex(q, r)] = HexTexture.deserialize(tex_data)
        for key, ef_data in data.get("edge_fills", {}).items():
            q, r = map(int, key.split(","))
            layer.edge_fills[Hex(q, r)] = HexEdgeFill.deserialize(ef_data)
        for key, s_data in data.get("stipples", {}).items():
            q, r = map(int, key.split(","))
            layer.stipples[Hex(q, r)] = HexStipple.deserialize(s_data)
        for key, g_data in data.get("grunges", {}).items():
            q, r = map(int, key.split(","))
            layer.grunges[Hex(q, r)] = GrungeFill.deserialize(g_data)
        for q, r in data.get("hidden_hexes", []):
            layer.hidden_hexes.add(Hex(int(q), int(r)))
        for q, r in data.get("hidden_coord_hexes", []):
            layer.hidden_coord_hexes.add(Hex(int(q), int(r)))
        for key, v in data.get("opacities", {}).items():
            q, r = map(int, key.split(","))
            try:
                fv = max(0.0, min(1.0, float(v)))
            except (TypeError, ValueError):
                continue
            if abs(fv - 1.0) > 1e-4:
                layer.opacities[Hex(q, r)] = fv
        for key, v in data.get("hardnesses", {}).items():
            q, r = map(int, key.split(","))
            try:
                fv = max(0.0, min(1.0, float(v)))
            except (TypeError, ValueError):
                continue
            if abs(fv - 1.0) > 1e-4:
                layer.hardnesses[Hex(q, r)] = fv
        for q, r in data.get("extend_at_edges", []):
            layer.extend_at_edges[Hex(int(q), int(r))] = True
        # Layer-level grunge shadow/bevel (safe defaults if absent)
        layer.shadow_enabled = data.get("grunge_shadow_enabled", False)
        layer.shadow_type = data.get("grunge_shadow_type", "outer")
        layer.shadow_color = data.get("grunge_shadow_color", "#000000")
        layer.shadow_opacity = data.get("grunge_shadow_opacity", 0.5)
        layer.shadow_angle = data.get("grunge_shadow_angle", 120.0)
        layer.shadow_distance = data.get("grunge_shadow_distance", 5.0)
        layer.shadow_spread = data.get("grunge_shadow_spread", 0.0)
        layer.shadow_size = data.get("grunge_shadow_size", 5.0)
        layer.bevel_enabled = data.get("grunge_bevel_enabled", False)
        layer.bevel_type = data.get("grunge_bevel_type", "inner")
        layer.bevel_angle = data.get("grunge_bevel_angle", 120.0)
        layer.bevel_size = data.get("grunge_bevel_size", 3.0)
        layer.bevel_depth = data.get("grunge_bevel_depth", 0.5)
        layer.bevel_highlight_color = data.get("grunge_bevel_highlight_color", "#ffffff")
        layer.bevel_highlight_opacity = data.get("grunge_bevel_highlight_opacity", 0.75)
        layer.bevel_shadow_color = data.get("grunge_bevel_shadow_color", "#000000")
        layer.bevel_shadow_opacity = data.get("grunge_bevel_shadow_opacity", 0.75)
        layer.structure_enabled = bool(data.get("grunge_structure_enabled", False))
        layer.structure_pattern_id = data.get("grunge_structure_pattern_id") or data.get("grunge_structure_texture_id") or None
        layer.structure_scale = float(data.get("grunge_structure_scale", 1.0))
        layer.structure_depth = float(data.get("grunge_structure_depth", 50.0))
        layer.structure_invert = bool(data.get("grunge_structure_invert", False))
        layer.grunge_outline_above_effects = bool(
            data.get("grunge_outline_above_effects", False),
        )
        return layer
