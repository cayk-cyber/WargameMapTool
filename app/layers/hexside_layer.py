"""Hexside layer - lines drawn along hex edges (rivers, walls, hedges, etc.)."""

from __future__ import annotations

import math
import random as _random
from collections import defaultdict

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath,
    QPainterPathStroker, QPen, QPixmap, QTransform, Qt,
)

from app.io.texture_cache import get_texture_image, get_texture_pixmap

from app.hex.hex_math import (
    HEX_DIRECTIONS,
    Hex,
    Layout,
    hex_corners,
    hex_edge_key,
    hex_edge_vertices,
    hex_to_pixel,
)
from app.layers.base_layer import Layer
from app.layers.fill_layer import HexTexture
from app.models.hexside_object import HexsideObject


def _line_intersection(
    p1: tuple[float, float], d1: tuple[float, float],
    p2: tuple[float, float], d2: tuple[float, float],
) -> tuple[float, float] | None:
    """Return the intersection point of line (p1 + s*d1) and (p2 + t*d2),
    or None when the two lines are parallel (det ≈ 0)."""
    det = d1[0] * (-d2[1]) - d1[1] * (-d2[0])
    if abs(det) < 1e-9:
        return None
    rhs0 = p2[0] - p1[0]
    rhs1 = p2[1] - p1[1]
    s = (rhs0 * (-d2[1]) - rhs1 * (-d2[0])) / det
    return (p1[0] + s * d1[0], p1[1] + s * d1[1])


def hex_vertex_endpoint_offset(vx: float, vy: float, amplitude: float) -> tuple[float, float]:
    """Deterministic hash-based displacement for a hex vertex position.

    Uses the pixel position (at 0.1-pixel precision) as hash input so that
    all hexsides meeting at the same vertex share the same displacement when
    given the same amplitude, preserving visual connectivity.
    """
    if amplitude <= 0:
        return (0.0, 0.0)
    vxi = round(vx * 10)
    vyi = round(vy * 10)
    hash_val = ((vxi * 73856093) ^ (vyi * 19349663)) & 0x7FFFFFFF
    rng = _random.Random(hash_val)
    angle = rng.uniform(0, 2 * math.pi)
    raw = rng.gauss(0, 0.6)
    raw = max(-1.5, min(1.5, raw))
    return (raw * amplitude * math.cos(angle), raw * amplitude * math.sin(angle))


class HexsideLayer(Layer):
    clip_to_grid = True

    @staticmethod
    def _obj_cap(obj) -> Qt.PenCapStyle:
        """Map an object's ``cap`` field to a Qt PenCapStyle.  Defaults
        to RoundCap for legacy objects / tools without the field.

        "flat"   → FlatCap: clean perpendicular termination at the
                   endpoint (no extension).
        "square" → SquareCap: same perpendicular face but extends by
                   half the line width past the endpoint (a short stub
                   for a more boxed look).
        "round"  → RoundCap (default, legacy fallback).

        Outline wrap around flat / square free ends and rounded joins
        at shared vertices are painted as a separate overlay pass after
        the main lines (see ``_paint_flat_cap_joins``).
        """
        cap = getattr(obj, "cap", "round")
        if cap == "flat":
            return Qt.PenCapStyle.FlatCap
        if cap == "square":
            return Qt.PenCapStyle.SquareCap
        return Qt.PenCapStyle.RoundCap

    @staticmethod
    def _path_endpoint_tangent(
        path: QPainterPath, at_end: bool,
    ) -> tuple[QPointF, float, float] | None:
        """Return ``(endpoint, tx, ty)`` where ``(tx, ty)`` is the unit
        OUTWARD tangent at the chosen endpoint (``at_end=False`` → start,
        ``at_end=True`` → end).  Returns None when the path is empty or
        the tangent cannot be derived (zero-length neighbourhood)."""
        if path.isEmpty() or path.length() <= 0:
            return None
        if at_end:
            endpoint = path.pointAtPercent(1.0)
            eps = min(0.01, 1.0 / max(1.0, path.length()))
            inner = path.pointAtPercent(1.0 - eps)
            tx = endpoint.x() - inner.x()
            ty = endpoint.y() - inner.y()
        else:
            endpoint = path.pointAtPercent(0.0)
            eps = min(0.01, 1.0 / max(1.0, path.length()))
            inner = path.pointAtPercent(eps)
            tx = endpoint.x() - inner.x()
            ty = endpoint.y() - inner.y()
        length = math.hypot(tx, ty)
        if length <= 0:
            return None
        return endpoint, tx / length, ty / length

    def _build_flat_cap_connect(
        self, visible: list[tuple[HexsideObject, QPainterPath]],
        layout: Layout,
    ) -> dict[tuple, tuple[bool, bool]]:
        """For every flat-cap hexside in ``visible`` return
        ``edge_key -> (connected_at_v1, connected_at_v2)``.  Shared
        vertices are detected via ``_build_vertex_counts`` (rounded
        pixel-coordinate buckets)."""
        any_flat = any(
            getattr(obj, "cap", "round") == "flat"
            for obj, _ in visible
        )
        if not any_flat:
            return {}
        counts = self._build_vertex_counts(layout)
        out: dict[tuple, tuple[bool, bool]] = {}
        for obj, _ in visible:
            if getattr(obj, "cap", "round") != "flat":
                continue
            direction = self._find_direction(obj)
            if direction is None:
                continue
            v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)
            k1 = (round(v1[0] * 10), round(v1[1] * 10))
            k2 = (round(v2[0] * 10), round(v2[1] * 10))
            out[obj.edge_key()] = (counts.get(k1, 0) > 1,
                                   counts.get(k2, 0) > 1)
        return out

    def _paint_flat_cap_joins(
        self, painter: QPainter,
        visible: list[tuple[HexsideObject, QPainterPath]],
        layout: Layout,
    ) -> None:
        """Flat-cap post-pass: draw outline wraps at free flat ends AND
        round main-disk + outline bridge quadrilaterals at every vertex
        shared by two or more flat-cap hexsides.

        Why both here and not inside _paint_outline / _draw_main_line:
        drawing shapes explicitly at the vertex / endpoint avoids any
        Qt stroker extension trickery (QPainterPathStroker + FlatCap
        terminates exactly at the endpoint, so a ring built from
        outer - inner strokes has ZERO width at a flat end — no wrap
        possible via stroking alone).  Explicit rectangles / trapezia
        in the right colour give us guaranteed per-endpoint control.

        For colour / opacity, each hexside uses its OWN main and outline
        colour/opacity for its own free-end wraps.  For the vertex
        bridge quadrilaterals between two hexsides, the first hexside's
        outline colour/opacity is used (deterministic artefact with
        differing colours)."""
        # ----- Pass 1: free-end outline wraps (per hexside) -----------
        for obj, path in visible:
            if getattr(obj, "cap", "round") != "flat":
                continue
            if not obj.outline or obj.outline_width <= 0:
                continue
            ca, cb = self._flat_cap_connect.get(
                obj.edge_key(), (False, False),
            )
            if ca and cb:
                continue
            # Taper narrows the main line to zero width at a free end —
            # a full-width wrap rectangle would stick out as a visible
            # square stub past the taper tip.  Skip the wrap when the
            # hexside tapers (the taper itself handles the end shape).
            tapered = bool(getattr(obj, "taper", False))
            if tapered:
                continue
            half_total = obj.width * 0.5 + obj.outline_width
            painter.save()
            painter.setOpacity(painter.opacity() * obj.outline_opacity)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(obj.outline_color))
            for at_end, connected in ((False, ca), (True, cb)):
                if connected:
                    continue
                info = self._path_endpoint_tangent(path, at_end)
                if info is None:
                    continue
                p, tx, ty = info
                # Perpendicular to the tangent
                px, py = -ty, tx
                # Rectangle extending outline_width outward from the
                # endpoint, with full perpendicular extent total_width.
                ext = obj.outline_width
                c1 = QPointF(p.x() + px * half_total,
                             p.y() + py * half_total)
                c2 = QPointF(p.x() + px * half_total + tx * ext,
                             p.y() + py * half_total + ty * ext)
                c3 = QPointF(p.x() - px * half_total + tx * ext,
                             p.y() - py * half_total + ty * ext)
                c4 = QPointF(p.x() - px * half_total,
                             p.y() - py * half_total)
                poly = QPainterPath()
                poly.moveTo(c1)
                poly.lineTo(c2)
                poly.lineTo(c3)
                poly.lineTo(c4)
                poly.closeSubpath()
                painter.drawPath(poly)
            painter.restore()

        # ----- Pass 2: shared-vertex bridges ---------------------------
        # Gather every flat-cap endpoint keyed by its hex vertex.
        # Store (obj, path, at_end_bool, vertex_pixel) so we can
        # recover the outward tangent per touching hexside.
        by_vertex: dict[tuple[int, int],
                        list[tuple[HexsideObject, QPainterPath, bool, float, float]]] = \
            defaultdict(list)
        for obj, path in visible:
            if getattr(obj, "cap", "round") != "flat":
                continue
            direction = self._find_direction(obj)
            if direction is None:
                continue
            v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)
            for at_end, (vx, vy) in ((False, v1), (True, v2)):
                key = (round(vx * 10), round(vy * 10))
                by_vertex[key].append((obj, path, at_end, vx, vy))

        for items in by_vertex.values():
            if len(items) < 2:
                continue
            # Compute outward tangent (away from vertex, along hexside)
            # for every touching hexside.  Store as (obj, path, tx, ty).
            touching: list[tuple[HexsideObject, QPainterPath, float, float]] = []
            vx, vy = items[0][3], items[0][4]
            for obj, path, at_end, _, _ in items:
                info = self._path_endpoint_tangent(path, at_end)
                if info is None:
                    continue
                touching.append((obj, path, info[1], info[2]))
            if len(touching) < 2:
                continue
            # Sort by angle around the vertex so adjacent entries in the
            # sorted list are geometrically adjacent around the vertex.
            touching.sort(key=lambda t: math.atan2(t[3], t[2]))

            # Pre-compute main-line stroke areas for every touching
            # hexside — bridges are later clipped against these so
            # outline colour CANNOT bleed into any hexside's main-line
            # footprint (user-visible hard requirement at N-way joins).
            main_area_union = QPainterPath()
            for obj, path, _, _ in touching:
                stk = QPainterPathStroker()
                stk.setWidth(max(0.01, obj.width))
                stk.setCapStyle(Qt.PenCapStyle.FlatCap)
                stk.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                area = stk.createStroke(path)
                if main_area_union.isEmpty():
                    main_area_union = area
                else:
                    main_area_union = main_area_union.united(area)

            vp = QPointF(vx, vy)

            # Main disk — bridges main-colour gap across all FlatCap
            # terminations at the vertex.  Use the first hexside's
            # colour/opacity and texture if available.
            first_obj = touching[0][0]
            painter.save()
            painter.setOpacity(painter.opacity() * first_obj.opacity)
            painter.setPen(Qt.PenStyle.NoPen)
            if first_obj.texture_id:
                brush = self._make_texture_brush(
                    first_obj.texture_id,
                    first_obj.texture_zoom,
                    first_obj.texture_rotation,
                )
                painter.setBrush(brush if brush is not None
                                 else QColor(first_obj.color))
            else:
                painter.setBrush(QColor(first_obj.color))
            painter.drawEllipse(vp, first_obj.width * 0.5,
                                first_obj.width * 0.5)
            painter.restore()

            # Outline bridge quadrilaterals between every consecutive
            # pair of touching hexsides.  For 2 hexsides there are 2
            # pairs (the 2 "outside" wedges of the L); for 3 hexsides
            # at 120° there are 3 pairs.
            outlined = [t for t in touching
                        if t[0].outline and t[0].outline_width > 0]
            if not outlined:
                continue
            n = len(touching)
            for i in range(n):
                objA, _pathA, tax, tay = touching[i]
                objB, _pathB, tbx, tby = touching[(i + 1) % n]
                if not (objA.outline and objA.outline_width > 0):
                    continue
                # Perpendicular to A, rotated TOWARD B.
                paxu, payu = -tay, tax  # +90° CCW
                if paxu * tbx + payu * tby < 0:
                    paxu, payu = tay, -tax
                # Perpendicular to B, rotated TOWARD A.
                pbxu, pbyu = -tby, tbx
                if pbxu * tax + pbyu * tay < 0:
                    pbxu, pbyu = tby, -tbx
                rA_in = objA.width * 0.5
                rA_out = rA_in + objA.outline_width
                rB_in = objB.width * 0.5
                rB_out = rB_in + objB.outline_width
                # Corner points AT the vertex, offset perpendicular from V
                qa_out = (vx + paxu * rA_out, vy + payu * rA_out)
                qa_in = (vx + paxu * rA_in, vy + payu * rA_in)
                qb_out = (vx + pbxu * rB_out, vy + pbyu * rB_out)
                qb_in = (vx + pbxu * rB_in, vy + pbyu * rB_in)
                # Corner points AWAY from vertex — intersection of the two
                # hexsides' main-line / outline-outer edges.  These are
                # STRAIGHT lines (not arcs around V), which is why an arc
                # bridge at radius width/2 would curve INSIDE the hexsides'
                # main-line footprints and bleed outline colour into the
                # main area.  Following the true straight edges is the
                # only way to keep the outline strictly outside the main.
                outer_corner = _line_intersection(
                    qa_out, (tax, tay), qb_out, (tbx, tby),
                )
                inner_corner = _line_intersection(
                    qa_in, (tax, tay), qb_in, (tbx, tby),
                )
                if outer_corner is None or inner_corner is None:
                    # Degenerate (collinear hexsides) — skip the bridge.
                    continue
                # Clamp corner distance from V.  For nearly-parallel
                # hexsides the two outer-edge lines barely converge, so
                # ``_line_intersection`` can return a point far outside
                # the vertex region — rendering as a huge black blob
                # overlapping neighbouring hexes.  A ``max_dist`` of
                # roughly 2× the stroke width keeps the bridge local
                # even at sharp fold-back angles; anything that would
                # extend further is clipped to the sensible envelope.
                max_dist = max(rA_out, rB_out) * 2.0
                def _clamp(pt, vx=vx, vy=vy, md=max_dist):
                    dx = pt[0] - vx
                    dy = pt[1] - vy
                    d = math.hypot(dx, dy)
                    if d > md and d > 1e-9:
                        return (vx + dx / d * md, vy + dy / d * md)
                    return pt
                outer_corner = _clamp(outer_corner)
                inner_corner = _clamp(inner_corner)
                bridge = QPainterPath()
                bridge.moveTo(QPointF(*qa_out))
                bridge.lineTo(QPointF(*outer_corner))
                bridge.lineTo(QPointF(*qb_out))
                bridge.lineTo(QPointF(*qb_in))
                bridge.lineTo(QPointF(*inner_corner))
                bridge.lineTo(QPointF(*qa_in))
                bridge.closeSubpath()
                # HARD-clip: outline bridges may NEVER paint inside any
                # hexside's main-line footprint.  Also guards against a
                # Qt QPainterPath.subtracted() bug where the bridge quad
                # sitting almost entirely inside main_area_union makes Qt
                # return an INVERTED result the size of main_area_union —
                # which would paint outline_color on top of the textured
                # main lines.  A correct subtraction can only shrink the
                # bridge; if the bounding area GROWS, discard the result.
                if not main_area_union.isEmpty():
                    _before = bridge.boundingRect()
                    _candidate = bridge.subtracted(main_area_union)
                    _after = _candidate.boundingRect()
                    if _after.width() * _after.height() > _before.width() * _before.height() * 1.05:
                        bridge = QPainterPath()
                    else:
                        bridge = _candidate
                if bridge.isEmpty():
                    continue
                painter.save()
                painter.setOpacity(painter.opacity() * objA.outline_opacity)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(objA.outline_color))
                painter.drawPath(bridge)
                painter.restore()



    @property
    def cacheable(self) -> bool:
        """Screen-res cache when sharp lines or texture quality is on."""
        from app.layers import fill_layer as _fl
        return not Layer._sharp_lines and not _fl._quality_mode

    def __init__(self, name: str = "Hexside"):
        super().__init__(name)
        # Dict keyed by canonical edge key: ((q_a, r_a), (q_b, r_b))
        self.hexsides: dict[tuple[tuple[int, int], tuple[int, int]], HexsideObject] = {}
        # Fill context for auto-shift and texture matching (set before paint)
        self._fill_colors: dict[tuple[int, int], str] = {}  # (q,r) -> color hex string
        self._fill_textures: dict[tuple[int, int], HexTexture] = {}  # (q,r) -> full HexTexture
        # Hexes marked "Hide Hex" in any visible FillLayer.  Hexsides touching
        # one of these hexes are skipped on render.
        self._hidden_hexes: set = set()
        # QPainterPath cache: edge_key -> (params_tuple, QPainterPath)
        # Self-validating: cache entry is used only when params_tuple matches current params.
        # Not cleared on mark_dirty() so undragged objects keep their cached paths during drag.
        self._path_cache: dict = {}
        # Per-paint flat-cap connection map (edge_key -> (connected_a,
        # connected_b)).  Populated at the top of _paint_content /
        # _paint_outlines_only; read by _paint_flat_cap_joins and the
        # round-join overlay pass.
        self._flat_cap_connect: dict[tuple, tuple[bool, bool]] = {}
        # Layer-level drop shadow
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"  # "outer" or "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0

        # Layer-level bevel & emboss
        self.bevel_enabled: bool = False
        self.bevel_type: str = "inner"  # "inner" or "outer"
        self.bevel_angle: float = 120.0
        self.bevel_size: float = 3.0
        self.bevel_depth: float = 0.5
        self.bevel_highlight_color: str = "#ffffff"
        self.bevel_highlight_opacity: float = 0.75
        self.bevel_shadow_color: str = "#000000"
        self.bevel_shadow_opacity: float = 0.75

        # When True, the Outline pass (Pass 1 of _paint_content) is omitted
        # from the Shadow/Bevel composite and redrawn on top of all effects
        # instead — useful when the outline should stay clean and not be
        # darkened / embossed by the layer-level post-effects.
        self.outline_above_effects: bool = False

        # Transient flag read by _paint_content during composite build:
        # when True, outlines (Pass 1) are skipped so they can be rendered
        # separately above the finished composite.
        self._skip_outline_in_content: bool = False

        # Keys hidden during interactive drag (set by tool, cleared on release)
        self._drag_hidden_keys: set = set()

        # Layer-level structure (texture bump)
        self.structure_enabled: bool = False
        self.structure_pattern_id: str | None = None
        self.structure_scale: float = 1.0
        self.structure_depth: float = 50.0
        self.structure_invert: bool = False

    def set_fill_context(
        self,
        fill_colors: dict[tuple[int, int], str],
        fill_textures: dict[tuple[int, int], HexTexture],
    ) -> None:
        """Set fill data from visible FillLayers for auto-shift and texture matching."""
        self._fill_colors = fill_colors
        self._fill_textures = fill_textures

    def set_hidden_hexes(self, hidden: set) -> None:
        """Receive the union of hidden-hex sets from all visible FillLayers.
        Hexsides touching any of these hexes are suppressed on render."""
        if hidden != self._hidden_hexes:
            self._hidden_hexes = set(hidden)
            self.mark_dirty()

    def add_hexside(self, obj: HexsideObject) -> None:
        self.hexsides[obj.edge_key()] = obj
        self.mark_dirty()

    def remove_hexside(self, obj: HexsideObject) -> None:
        key = obj.edge_key()
        self.hexsides.pop(key, None)
        self._path_cache.pop(key, None)
        self.mark_dirty()

    def get_hexside_at_edge(self, hex_a: Hex, hex_b: Hex) -> HexsideObject | None:
        key = hex_edge_key(hex_a, hex_b)
        return self.hexsides.get(key)

    def hit_test(
        self, world_x: float, world_y: float, layout: Layout, threshold: float = 8.0,
    ) -> HexsideObject | None:
        """Find the nearest hexside to a world point within threshold."""
        point = QPointF(world_x, world_y)
        for obj in self.hexsides.values():
            effective_shift = self._compute_effective_shift(obj)
            path = self._get_cached_hexside_path(layout, obj, effective_shift)
            if path.isEmpty():
                continue
            stroker = QPainterPathStroker()
            stroker.setWidth(max(obj.width, threshold * 2))
            stroked = stroker.createStroke(path)
            if stroked.contains(point):
                return obj
        return None

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        gfx = self._gfx_effects_enabled
        needs_composite = (
            gfx and (self.shadow_enabled or self.bevel_enabled or self.structure_enabled)
        )
        if not needs_composite:
            self._paint_content(painter, viewport_rect, layout)
            return

        # When outline_above_effects is on, build the composite WITHOUT
        # outlines so they can be drawn cleanly on top of all effects.
        self._skip_outline_in_content = bool(self.outline_above_effects)
        try:
            composite, screen_tl, device_scale, display_w, display_h = self._build_shadow_composite(
                painter, viewport_rect, layout, self._paint_content,
            )
        finally:
            self._skip_outline_in_content = False
        if composite is None:
            self._paint_content(painter, viewport_rect, layout)
            return

        # Apply structure to a copy (must not modify composite in place)
        display = composite
        if self.structure_enabled and self.structure_pattern_id:
            display = self._apply_structure_to_composite(
                composite, zoom_scale=device_scale,
            )

        painter.save()
        painter.resetTransform()
        sx, sy = screen_tl.x(), screen_tl.y()

        # Outer effects (behind composite)
        if self.shadow_enabled and self.shadow_type == "outer":
            self._paint_outer_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        if self.bevel_enabled and self.bevel_type == "outer":
            self._paint_outer_bevel(
                painter, composite, sx, sy, device_scale,
            )

        # Composite (with structure baked in)
        self._blit_composite(painter, screen_tl, display, display_w, display_h)

        # Inner effects (over composite)
        if self.bevel_enabled and self.bevel_type == "inner":
            self._paint_inner_bevel(
                painter, composite, sx, sy, device_scale,
            )
        if self.shadow_enabled and self.shadow_type == "inner":
            self._paint_inner_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)

        painter.restore()

        # When outline_above_effects is active, redraw only the outlines on
        # top of all effects.  Uses the original world-space painter (not
        # the screen-space one from the composite path) so outlines render
        # at their normal resolution.
        if self.outline_above_effects:
            self._paint_outlines_only(painter, viewport_rect, layout)

    def _paint_content(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        margin = layout.size_x * 2
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        # Collect visible hexsides and pre-compute paths
        hidden = self._drag_hidden_keys
        hidden_hexes = self._hidden_hexes
        visible: list[tuple[HexsideObject, QPainterPath]] = []
        for obj in self.hexsides.values():
            if hidden and obj.edge_key() in hidden:
                continue
            # Suppress hexsides that touch a "Hide Hex"-marked hex.
            if hidden_hexes and (obj.hex_a() in hidden_hexes
                                 or obj.hex_b() in hidden_hexes):
                continue
            cx_a, cy_a = hex_to_pixel(layout, obj.hex_a())
            cx_b, cy_b = hex_to_pixel(layout, obj.hex_b())
            mid_x = (cx_a + cx_b) / 2
            mid_y = (cy_a + cy_b) / 2
            if not expanded.contains(QPointF(mid_x, mid_y)):
                continue
            effective_shift = self._compute_effective_shift(obj)
            path = self._get_cached_hexside_path(layout, obj, effective_shift)
            if not path.isEmpty():
                visible.append((obj, path))

        # Partition into "chainable" (simple straight hexsides) and
        # "complex" (textured / tapered / random / curved / soft-stroke)
        # so the chain-based unified renderer handles the common case
        # end-to-end and the per-object render handles everything else.
        # Chainable path handles opacity + outline + main + corner joins
        # as one coherent group → no overlap darkening and no outline
        # V-notch at shared hex vertices.
        chainable: list[tuple[HexsideObject, QPainterPath]] = []
        complex_items: list[tuple[HexsideObject, QPainterPath]] = []
        for obj, path in visible:
            if self._is_chainable_hexside(obj):
                chainable.append((obj, path))
            else:
                complex_items.append((obj, path))

        # Flat-cap connection map — read by outline wrap path builder
        # AND by the round-join overlay pass.  Chainable hexsides are
        # excluded: their joins are handled natively by the chain's
        # interior vertices (Qt PenJoinStyle at the shared endpoint).
        self._flat_cap_connect = self._build_flat_cap_connect(complex_items, layout)

        # Taper: build vertex connectivity map when any hexside uses taper
        any_taper = any(obj.taper for obj, _ in complex_items)
        vertex_counts: dict[tuple[int, int], int] = {}
        if any_taper:
            vertex_counts = self._build_vertex_counts(layout)

        # Pre-compute taper info per complex hexside: (taper_start, taper_end, taper_length)
        taper_info: dict = {}
        if any_taper:
            for obj, _ in complex_items:
                if not obj.taper:
                    continue
                direction = self._find_direction(obj)
                if direction is None:
                    continue
                v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)
                k1 = (round(v1[0] * 10), round(v1[1] * 10))
                k2 = (round(v2[0] * 10), round(v2[1] * 10))
                ts = vertex_counts.get(k1, 0) <= 1
                te = vertex_counts.get(k2, 0) <= 1
                taper_info[obj.edge_key()] = (ts, te, obj.taper_length)

        # Multi-pass rendering: falloff bands, outlines, main lines.

        # Pass 0: All falloff bands (below outlines and main lines)
        # Group by target hex so overlapping bands don't darken additively.
        self._paint_all_falloffs(painter, layout, visible)

        # Pass 1: Outlines + main lines for COMPLEX hexsides — skipped
        # when the layer is composing itself for the Shadow/Bevel
        # pipeline AND outline_above_effects is set (outlines are then
        # drawn separately AFTER the composite via _paint_outlines_only
        # so they stay crisp).
        if not self._skip_outline_in_content:
            outline_items = [
                (obj, path, taper_info.get(obj.edge_key(), (False, False, 0.5)))
                for obj, path in complex_items if obj.outline
            ]
            self._render_grouped_by_opacity(
                painter, expanded, outline_items,
                opacity_of=lambda it: it[0].outline_opacity,
                render_one=lambda p, it: self._paint_outline(
                    p, layout, it[0], it[1], *it[2],
                ),
            )

        # Pass 2: Main lines for complex hexsides (on top of outlines)
        main_items = [
            (obj, path, taper_info.get(obj.edge_key(), (False, False, 0.5)))
            for obj, path in complex_items
        ]
        self._render_grouped_by_opacity(
            painter, expanded, main_items,
            opacity_of=lambda it: it[0].opacity,
            render_one=lambda p, it: self._draw_main_line(p, it[0], it[1], *it[2]),
        )

        # Pass 2.5: Flat-cap round-join overlays — cover FlatCap
        # terminations at vertices shared by 2+ flat-cap hexsides with a
        # round disk (outline + main).  Only COMPLEX hexsides need this;
        # chainable ones get their joins natively from the chain's
        # PenJoinStyle at the interior vertex.
        self._paint_flat_cap_joins(painter, complex_items, layout)

        # Pass 2.6: CHAINABLE hexsides — unified chain-based renderer
        # for solid-colour straight hexsides.  Groups adjacent same-style
        # hexsides into multi-segment paths so:
        #   * opacity stays uniform at shared corners (single drawPath
        #     per group → no alpha accumulation),
        #   * flat/square caps join cleanly at hex vertices (the shared
        #     endpoint becomes an INTERIOR vertex → Qt's PenJoinStyle
        #     fills it instead of leaving a V-notch),
        #   * outline rings around chained segments form ONE smooth band
        #     instead of per-segment caps meeting at the corner.
        self._paint_unified_hexsides(painter, chainable)

        # Pass 3: All teeth decorators (on top of lines)
        self._paint_all_teeth(painter, layout, visible)
        # Pass 4: Lines-gradient decorators (fan of parallel short strokes)
        self._paint_all_lines(painter, layout, visible)

    def _paint_outlines_only(
        self, painter: QPainter, viewport_rect: QRectF, layout: Layout,
    ) -> None:
        """Render ONLY the outline pass — used when ``outline_above_effects``
        is active, so the outlines are stamped on top of the fully composed
        Shadow / Bevel / Structure stack without being affected by them."""
        margin = layout.size_x * 2
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)
        hidden = self._drag_hidden_keys
        hidden_hexes = self._hidden_hexes
        visible: list[tuple[HexsideObject, QPainterPath]] = []
        for obj in self.hexsides.values():
            if not obj.outline:
                continue
            if hidden and obj.edge_key() in hidden:
                continue
            if hidden_hexes and (obj.hex_a() in hidden_hexes
                                 or obj.hex_b() in hidden_hexes):
                continue
            cx_a, cy_a = hex_to_pixel(layout, obj.hex_a())
            cx_b, cy_b = hex_to_pixel(layout, obj.hex_b())
            if not expanded.contains(QPointF((cx_a + cx_b) / 2,
                                             (cy_a + cy_b) / 2)):
                continue
            effective_shift = self._compute_effective_shift(obj)
            path = self._get_cached_hexside_path(layout, obj, effective_shift)
            if not path.isEmpty():
                visible.append((obj, path))

        # Partition into chainable / complex — same reasoning as
        # _paint_content so outlines for simple hexsides get the chain
        # treatment (unified ring at shared vertices) even when they are
        # deferred by outline_above_effects.
        chainable: list[tuple[HexsideObject, QPainterPath]] = []
        complex_items: list[tuple[HexsideObject, QPainterPath]] = []
        for obj, path in visible:
            if self._is_chainable_hexside(obj):
                chainable.append((obj, path))
            else:
                complex_items.append((obj, path))

        # Flat-cap connection map (same purpose as in _paint_content).
        self._flat_cap_connect = self._build_flat_cap_connect(complex_items, layout)

        # Taper info (reused logic from _paint_content for consistency).
        any_taper = any(obj.taper for obj, _ in complex_items)
        vertex_counts: dict[tuple[int, int], int] = {}
        if any_taper:
            vertex_counts = self._build_vertex_counts(layout)
        taper_info: dict = {}
        if any_taper:
            for obj, _ in complex_items:
                if not obj.taper:
                    continue
                direction = self._find_direction(obj)
                if direction is None:
                    continue
                v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)
                k1 = (round(v1[0] * 10), round(v1[1] * 10))
                k2 = (round(v2[0] * 10), round(v2[1] * 10))
                ts = vertex_counts.get(k1, 0) <= 1
                te = vertex_counts.get(k2, 0) <= 1
                taper_info[obj.edge_key()] = (ts, te, obj.taper_length)

        outline_items = [
            (obj, path, taper_info.get(obj.edge_key(), (False, False, 0.5)))
            for obj, path in complex_items
        ]
        self._render_grouped_by_opacity(
            painter, expanded, outline_items,
            opacity_of=lambda it: it[0].outline_opacity,
            render_one=lambda p, it: self._paint_outline(
                p, layout, it[0], it[1], *it[2],
            ),
        )
        # Flat-cap round-join overlays — needed again here because
        # outline_above_effects=True defers outlines to this method, and
        # the overlay must sit on top of the just-drawn outlines.
        self._paint_flat_cap_joins(painter, complex_items, layout)
        # Chain-based unified outline ring for simple straight hexsides.
        # Only the outline is drawn here; the main line is handled by
        # the normal paint pass (the main-line pass precedes this
        # outlines-only method call site).
        self._paint_unified_hexsides(painter, chainable, outlines_only=True)

    def _draw_main_line(
        self, painter: QPainter, obj: HexsideObject, path: QPainterPath,
        ts: bool, te: bool, tl: float,
    ) -> None:
        """Draw a single main hexside line at full opacity.  Opacity is
        applied by the enclosing group via ``_render_grouped_by_opacity``
        to prevent overlap darkening at hex vertices."""
        if obj.texture_id:
            self._paint_textured_line(painter, path, obj, ts, te, tl)
        elif obj.random and obj.random_jitter > 0:
            self._draw_path_with_jitter(
                painter, path, obj.width, QColor(obj.color),
                obj.random_jitter, obj.random_seed,
                taper_start=ts, taper_end=te, taper_length=tl,
                hardness=float(getattr(obj, "hardness", 1.0)),
                cache_obj=obj, cache_slot="jit_main",
            )
        elif ts or te:
            self._draw_path_with_jitter(
                painter, path, obj.width, QColor(obj.color),
                0.0, 0,
                taper_start=ts, taper_end=te, taper_length=tl,
                hardness=float(getattr(obj, "hardness", 1.0)),
                cache_obj=obj, cache_slot="taper_main",
            )
        else:
            pen = QPen(QColor(obj.color), obj.width)
            pen.setCapStyle(self._obj_cap(obj))
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            self._draw_soft_stroke(
                painter, path, pen,
                float(getattr(obj, "hardness", 1.0)),
                cache_obj=obj, cache_slot="main",
            )

    def _render_grouped_by_opacity(
        self, painter: QPainter, bounds_world: QRectF,
        items: list, opacity_of, render_one,
    ) -> None:
        """Render a list of items grouped by opacity.  Each group with
        opacity < 1 is rendered into an offscreen buffer at full alpha,
        then the buffer is composited with the group's opacity — so
        overlapping strokes inside the group don't darken each other at
        the shared pixels (the classic SourceOver alpha-additivity bug).

        ``opacity_of(item) -> float`` and ``render_one(painter, item)``
        are injected per pass.
        """
        if not items:
            return
        groups: dict[float, list] = defaultdict(list)
        for it in items:
            op = max(0.0, min(1.0, float(opacity_of(it))))
            if op <= 0.0:
                continue
            groups[round(op, 3)].append(it)
        for op_val, group in groups.items():
            if op_val >= 1.0:
                for it in group:
                    render_one(painter, it)
                continue
            # Clamp the offscreen buffer to this GROUP'S actual visual
            # bounding box (union of each item's path.boundingRect()).
            # Previously we always passed the full viewport rect, which
            # at 4K + device-pixel-ratio allocates a 128 MB buffer per
            # group per frame even when the group covers a tiny area.
            #
            # IMPORTANT: path.boundingRect() returns only the MIDLINE
            # bounds — stroked content extends perpendicularly by
            # (width/2 + outline_width) on each side.  For a horizontal
            # hexside the midline bbox has height ≈ 0, so without the
            # pad below the entire stroked body (main + outline) would
            # sit OUTSIDE the buffer and be clipped away.  Same issue
            # with teeth / lines decorators that extend further still.
            max_pad = 0.0
            group_bounds: QRectF | None = None
            for it in group:
                # Collect obj-derived padding for EVERY item (even those
                # whose midline bbox is empty — e.g. an exactly horizontal
                # hexside has height=0 but still needs the stroked pen
                # radius padded in).
                try:
                    obj = it[0]
                    w = float(getattr(obj, "width", 0.0))
                    ow = float(getattr(obj, "outline_width", 0.0)) if getattr(obj, "outline", False) else 0.0
                    # Decorators (teeth / lines) can extend further than
                    # the main stroke; use their size as a lower bound.
                    tsize = float(getattr(obj, "teeth_size", 0.0))
                    tlen = float(getattr(obj, "teeth_length", 0.0))
                    ldepth = float(getattr(obj, "lines_depth", 0.0))
                    deco = max(tsize, tlen, ldepth)
                    pad = max(w * 0.5 + ow, deco) + 2.0
                    if pad > max_pad:
                        max_pad = pad
                except Exception:
                    pass
                # Union the path midline bbox.  A degenerate (0-height or
                # 0-width) rect is still useful geometric info — build it
                # explicitly so an exactly horizontal/vertical hexside
                # contributes its baseline to the group bounds.  The
                # per-item padding above then inflates the full group.
                try:
                    p = it[1]
                    br = p.boundingRect()
                except Exception:
                    continue
                # Normalise degenerate rects into a real QRectF so unite()
                # handles them (QRectF with width/height == 0 still carries
                # a valid x/y we need).
                if br.width() == 0.0 and br.height() == 0.0:
                    continue  # truly a point — adjacent items + padding cover it
                bbox = QRectF(br)
                group_bounds = bbox if group_bounds is None else group_bounds.united(bbox)
            # QRectF.isEmpty() treats height==0 as empty — which is the
            # case for an exactly horizontal hexside's path bbox.  Use a
            # separate "is this a usable rect" check that accepts a
            # degenerate (0-width or 0-height) rect as long as the
            # padding below will inflate it into something strokable.
            def _unusable(r: QRectF) -> bool:
                return r.width() <= 0 and r.height() <= 0
            if group_bounds is None or _unusable(group_bounds):
                group_bounds = bounds_world
            else:
                if max_pad > 0.0:
                    group_bounds = group_bounds.adjusted(
                        -max_pad, -max_pad, max_pad, max_pad,
                    )
                # Clamp to the caller's expanded viewport so off-screen
                # content doesn't inflate the buffer size.
                group_bounds = group_bounds.intersected(bounds_world)
                if _unusable(group_bounds):
                    group_bounds = bounds_world
            buf = self._begin_opacity_buffer(painter, group_bounds)
            if buf is None:
                # Buffer too large or unavailable — fall back to direct
                # paint (overlap darkening may occur, but rendering works).
                painter.save()
                painter.setOpacity(op_val)
                for it in group:
                    render_one(painter, it)
                painter.restore()
                continue
            buf_painter, buf_image, screen_tl = buf
            try:
                for it in group:
                    render_one(buf_painter, it)
            finally:
                buf_painter.end()
            painter.save()
            painter.resetTransform()
            painter.setOpacity(op_val)
            painter.drawImage(screen_tl, buf_image)
            painter.restore()

    def _begin_opacity_buffer(
        self, painter: QPainter, bounds_world: QRectF,
    ) -> tuple[QPainter, QImage, QPointF] | None:
        """Allocate an offscreen ARGB buffer sized to the screen-pixel
        projection of ``bounds_world``, with a painter whose world
        transform mirrors ``painter``'s.  Returns None when the buffer
        would exceed the 25M-pixel safety cap or when the rect degenerates.
        """
        xform = painter.worldTransform()
        screen_rect = xform.mapRect(bounds_world)
        left = math.floor(screen_rect.left())
        top = math.floor(screen_rect.top())
        w = int(math.ceil(screen_rect.right() - left))
        h = int(math.ceil(screen_rect.bottom() - top))
        if w <= 0 or h <= 0 or w * h > 25_000_000:
            return None
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        bp = QPainter(img)
        bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        bp.translate(-left, -top)
        bp.setWorldTransform(xform, True)
        return bp, img, QPointF(left, top)

    def _paint_all_teeth(
        self, painter: QPainter, layout: Layout,
        visible: list[tuple],
    ) -> None:
        """Draw triangular teeth decorators along hexside paths."""
        for obj, path in visible:
            if not obj.teeth_side:
                continue
            # Teeth and Lines are mutually exclusive on the same hexside.
            # `teeth_side` is reused as the orientation flag for Lines, so
            # skip the triangle rendering when Lines is active.
            if obj.lines_enabled:
                continue

            count = max(1, obj.teeth_count)
            side_len = obj.teeth_size
            half_base = side_len * 0.5        # base width = teeth_size
            # Tip extension (height): obj.teeth_length when > 0 overrides the
            # equilateral default (≈ 0.866 * base).  Lets the user stretch
            # the teeth independently of their base width.
            height = (
                float(obj.teeth_length) if obj.teeth_length > 0.0
                else side_len * 0.8660254
            )

            # Get edge normal (from hex_a toward hex_b)
            nx, ny = self._get_edge_normal(layout, obj.hex_a(), obj.hex_b())

            painter.save()
            if obj.teeth_opacity < 1.0:
                painter.setOpacity(obj.teeth_opacity)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(obj.teeth_color))

            for i in range(count):
                t = (i + 0.5) / count
                pt = path.pointAtPercent(t)

                # Tangent via finite difference
                dt = 0.01
                t1 = max(0.0, t - dt)
                t2 = min(1.0, t + dt)
                p1 = path.pointAtPercent(t1)
                p2 = path.pointAtPercent(t2)
                tang_x = p2.x() - p1.x()
                tang_y = p2.y() - p1.y()
                tang_len = math.hypot(tang_x, tang_y)
                if tang_len < 1e-9:
                    continue
                tang_x /= tang_len
                tang_y /= tang_len

                # Perpendicular: orient toward hex_b by default
                perp_x, perp_y = -tang_y, tang_x
                dot = perp_x * nx + perp_y * ny
                if dot < 0:
                    perp_x, perp_y = -perp_x, -perp_y
                # Flip if teeth point toward hex_a
                if obj.teeth_side == "a":
                    perp_x, perp_y = -perp_x, -perp_y

                # Equilateral triangle vertices
                bx1 = pt.x() - tang_x * half_base
                by1 = pt.y() - tang_y * half_base
                bx2 = pt.x() + tang_x * half_base
                by2 = pt.y() + tang_y * half_base
                ax = pt.x() + perp_x * height
                ay = pt.y() + perp_y * height

                tri = QPainterPath()
                tri.moveTo(bx1, by1)
                tri.lineTo(bx2, by2)
                tri.lineTo(ax, ay)
                tri.closeSubpath()
                painter.drawPath(tri)

            painter.restore()

    def _paint_all_lines(
        self, painter: QPainter, layout: Layout,
        visible: list[tuple],
    ) -> None:
        """Gradient Lines decorator: N short parallel (or fanned) strokes
        emitted perpendicular to the hex edge toward one of the two hexes,
        matching the ``teeth_side`` direction.  The ``lines_curve`` slider
        turns the parallel comb into a fan (0 = parallel, |1| = ±45° per
        side).
        """
        for obj, path in visible:
            if not obj.lines_enabled:
                continue
            count = max(1, int(obj.lines_count))
            if count <= 0:
                continue

            length = float(obj.lines_length)
            curve = max(-1.0, min(1.0, float(obj.lines_curve)))
            bend = max(0.0, min(1.0, float(obj.lines_bend)))
            # Edge-normal: pointing toward hex_b by default.
            nx, ny = self._get_edge_normal(layout, obj.hex_a(), obj.hex_b())

            painter.save()
            if obj.lines_opacity < 1.0:
                painter.setOpacity(obj.lines_opacity)
            pen = QPen(QColor(obj.lines_color), max(0.3, float(obj.lines_width)))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            # Fan angle: full spread (edge end to edge end) covers 2 * curve * (pi/4)
            # radians, so curve=1.0 gives ±45° on the outermost line.
            max_half_angle = curve * (math.pi / 4.0)

            for i in range(count):
                t = (i + 0.5) / count
                pt = path.pointAtPercent(t)

                # Tangent via finite difference
                dt = 0.01
                t1 = max(0.0, t - dt)
                t2 = min(1.0, t + dt)
                p1 = path.pointAtPercent(t1)
                p2 = path.pointAtPercent(t2)
                tang_x = p2.x() - p1.x()
                tang_y = p2.y() - p1.y()
                tang_len = math.hypot(tang_x, tang_y)
                if tang_len < 1e-9:
                    continue
                tang_x /= tang_len
                tang_y /= tang_len

                # Perpendicular oriented toward hex_b by default.
                perp_x, perp_y = -tang_y, tang_x
                dot = perp_x * nx + perp_y * ny
                if dot < 0:
                    perp_x, perp_y = -perp_x, -perp_y
                # Flip to point into hex_a side if teeth_side == "a"
                if obj.teeth_side == "a":
                    perp_x, perp_y = -perp_x, -perp_y

                # Fan: rotate the perpendicular by an angle that linearly
                # scales with the parameter position on the edge
                # (t ∈ [0, 1] → fan_t ∈ [-1, +1]).
                #
                # The path's t-parameterisation direction depends on the
                # canonical hex_a → hex_b ordering, which can flip per
                # edge — so a raw ``fan_t = 2t - 1`` would open the fan
                # in opposite directions on edges whose path happens to
                # run backward.  To keep the fan geometry identical on
                # every edge (always converging toward the perp side) we
                # key the fan_t sign to the handedness of (tang, perp)
                # AFTER both perp flips.
                handedness = tang_x * perp_y - tang_y * perp_x
                fan_sign = 1.0 if handedness >= 0.0 else -1.0
                fan_t = ((2.0 * t) - 1.0) * fan_sign
                angle = max_half_angle * fan_t
                if angle != 0.0:
                    ca = math.cos(angle)
                    sa = math.sin(angle)
                    dir_x = perp_x * ca - perp_y * sa
                    dir_y = perp_x * sa + perp_y * ca
                else:
                    dir_x, dir_y = perp_x, perp_y

                # Bend: shift the whole line inward (into the destination
                # hex) by a parabolic weight — outer lines barely move,
                # middle lines shift most.  Scale factor uses `length` so
                # bend=1.0 lifts the middle line by its own length.
                if bend > 0.0:
                    bend_weight = 1.0 - (fan_t * fan_t)  # 1 at center, 0 at edges
                    shift = bend * bend_weight * length
                    sx = pt.x() + perp_x * shift
                    sy = pt.y() + perp_y * shift
                else:
                    sx, sy = pt.x(), pt.y()

                ex = sx + dir_x * length
                ey = sy + dir_y * length
                painter.drawLine(QPointF(sx, sy), QPointF(ex, ey))

            painter.restore()

    # ------------------------------------------------------------------
    # Chain-based unified rendering (opacity-correct, corner-clean)
    # ------------------------------------------------------------------

    @staticmethod
    def _is_chainable_hexside(obj: HexsideObject) -> bool:
        """Return True when a hexside is simple enough to be rendered
        via the chain-based unified pass.

        Excluded (fall through to per-object rendering): textured main
        or outline, tapered ends, random/jitter waviness, endpoint
        displacement (ep_a / ep_b / random_endpoint), inner control-point
        displacement (ip_a / ip_b / random_offset) and soft-edge
        hardness < 1.0 — any of these produces a non-straight / per-stroke
        path or a multi-pass render that the chain idiom can't cleanly
        subsume.
        """
        if getattr(obj, "texture_id", None):
            return False
        if getattr(obj, "outline_texture_id", ""):
            return False
        if getattr(obj, "taper", False):
            return False
        if getattr(obj, "random", False):
            return False
        if abs(float(getattr(obj, "random_offset", 0.0))) > 1e-6:
            return False
        if float(getattr(obj, "hardness", 1.0)) < 0.999:
            return False
        for attr in ("ep_a", "ep_b", "ip_a", "ip_b"):
            vals = getattr(obj, attr, None)
            if vals is not None and (abs(float(vals[0])) > 1e-6
                                     or abs(float(vals[1])) > 1e-6):
                return False
        return True

    def _paint_unified_hexsides(
        self,
        painter: QPainter,
        items: list[tuple[HexsideObject, QPainterPath]],
        *,
        outlines_only: bool = False,
    ) -> None:
        """Chain-based unified render for straight solid hexsides.

        Groups items by (color, width, cap, outline flag + outline
        attrs, main_opacity, outline_opacity), chains adjacent same-
        style hexsides via shared endpoints, then renders each chain
        as ONE outline ring + ONE main pen stroke.  Opacity < 1 gets
        an offscreen bake (same technique as BorderLayer) so
        overlapping ring pixels at a hex vertex don't accumulate alpha.

        ``outlines_only`` skips the main-line pass — used from
        ``_paint_outlines_only`` when outline_above_effects is set.
        """
        if not items:
            return
        # Group by full visual style so the chain-group render is a
        # faithful 1:1 replacement for the per-object render.
        groups: dict[tuple, list[tuple[HexsideObject, QPainterPath]]] = {}
        for obj, path in items:
            cap_style = getattr(obj, "cap", "round")
            key = (
                obj.color,
                round(float(obj.width), 3),
                cap_style,
                bool(obj.outline),
                obj.outline_color,
                round(float(obj.outline_width), 3),
                round(max(0.0, min(1.0, float(obj.outline_opacity))), 3),
                round(max(0.0, min(1.0, float(obj.opacity))), 3),
            )
            groups.setdefault(key, []).append((obj, path))

        for key, group in groups.items():
            (color, width, cap_style, outline_on, ol_color, ol_width,
             ol_opacity, main_opacity) = key
            chains = self._build_hexside_chains(group)
            # Build one QPainterPath with N subpaths (one per chain).
            unified = QPainterPath()
            for chain in chains:
                if not chain:
                    continue
                unified.moveTo(QPointF(chain[0][0], chain[0][1]))
                for px, py in chain[1:]:
                    unified.lineTo(QPointF(px, py))
            if unified.isEmpty():
                continue

            if cap_style == "flat":
                qt_cap = Qt.PenCapStyle.FlatCap
            elif cap_style == "square":
                qt_cap = Qt.PenCapStyle.SquareCap
            else:
                qt_cap = Qt.PenCapStyle.RoundCap
            # Miter join for flush-perpendicular caps (flat / square)
            # keeps the corner silhouette consistent with the cap face;
            # round cap keeps RoundJoin for a continuous disc feel.
            qt_join = (Qt.PenJoinStyle.MiterJoin
                       if cap_style in ("flat", "square")
                       else Qt.PenJoinStyle.RoundJoin)

            # Opaque main line → use "wider pen first + narrower pen on
            # top" idiom so there is NO anti-aliased gap between the
            # outline ring's hard inner carve and the main line pen's
            # anti-aliased edge (classic cause of 1–2 px background
            # bleed-through visible between outline and body).  When the
            # main line is semi-transparent we fall back to the
            # ring-subtract technique so the outline doesn't bleed
            # through the translucent main stroke.
            main_opaque = main_opacity >= 0.999

            def _render(target: QPainter) -> None:
                if outline_on and ol_width > 0.0:
                    if main_opaque and not outlines_only:
                        # Wider outline pen UNDER the main pen — no carve,
                        # no AA gap.
                        total_width = max(0.01, float(width)) + 2.0 * float(ol_width)
                        target.save()
                        prior = target.opacity()
                        target.setOpacity(prior * ol_opacity)
                        ol_pen = QPen(QColor(ol_color), total_width)
                        ol_pen.setCapStyle(qt_cap)
                        ol_pen.setJoinStyle(qt_join)
                        if qt_join == Qt.PenJoinStyle.MiterJoin:
                            ol_pen.setMiterLimit(8.0)
                        target.setPen(ol_pen)
                        target.setBrush(Qt.BrushStyle.NoBrush)
                        target.drawPath(unified)
                        target.setOpacity(prior)
                        target.restore()
                    else:
                        # Ring-subtract: outer stroke minus inner stroke so
                        # the main-line area is HOLLOW — prevents outline
                        # colour showing through a translucent main line.
                        total_width = max(0.01, float(width)) + 2.0 * float(ol_width)
                        inner_w = max(0.01, float(width))
                        outer_s = QPainterPathStroker()
                        outer_s.setWidth(total_width)
                        outer_s.setCapStyle(qt_cap)
                        outer_s.setJoinStyle(qt_join)
                        if qt_join == Qt.PenJoinStyle.MiterJoin:
                            outer_s.setMiterLimit(8.0)
                        inner_s = QPainterPathStroker()
                        inner_s.setWidth(inner_w)
                        inner_s.setCapStyle(qt_cap)
                        inner_s.setJoinStyle(qt_join)
                        if qt_join == Qt.PenJoinStyle.MiterJoin:
                            inner_s.setMiterLimit(8.0)
                        ring = outer_s.createStroke(unified).subtracted(
                            inner_s.createStroke(unified),
                        )
                        if not ring.isEmpty():
                            target.save()
                            prior = target.opacity()
                            target.setOpacity(prior * ol_opacity)
                            target.setPen(Qt.PenStyle.NoPen)
                            target.setBrush(QColor(ol_color))
                            target.drawPath(ring)
                            target.setOpacity(prior)
                            target.restore()
                # Main line (skipped when drawing outline-above-effects).
                if outlines_only:
                    return
                target.save()
                prior = target.opacity()
                target.setOpacity(prior * main_opacity)
                pen = QPen(QColor(color), max(0.01, float(width)))
                pen.setCapStyle(qt_cap)
                pen.setJoinStyle(qt_join)
                if qt_join == Qt.PenJoinStyle.MiterJoin:
                    pen.setMiterLimit(8.0)
                target.setPen(pen)
                target.setBrush(Qt.BrushStyle.NoBrush)
                target.drawPath(unified)
                target.setOpacity(prior)
                target.restore()

            # When BOTH outline and main opacity are 1.0 we can draw
            # straight to the main painter.  Otherwise we need an
            # offscreen bake so that the alpha from outline + main
            # doesn't accumulate at overlapping pixels (visible as
            # darker-than-expected crossings).
            needs_buffer = (main_opacity < 0.999
                            or (outline_on and ol_opacity < 0.999))
            if not needs_buffer:
                _render(painter)
                continue
            # Buffer bounds: union of the stroked bounding rects
            # expanded by outline width.
            bbox = unified.boundingRect()
            if bbox.isEmpty():
                _render(painter)
                continue
            pad = max(float(width), 1.0) * 0.5 + float(ol_width) + 2.0
            bbox = bbox.adjusted(-pad, -pad, pad, pad)
            buf = self._begin_opacity_buffer(painter, bbox)
            if buf is None:
                _render(painter)
                continue
            bp, img, screen_tl = buf
            try:
                _render(bp)
            finally:
                bp.end()
            painter.save()
            painter.resetTransform()
            painter.drawImage(screen_tl, img)
            painter.restore()

    @staticmethod
    def _build_hexside_chains(
        group: list[tuple[HexsideObject, QPainterPath]],
    ) -> list[list[tuple[float, float]]]:
        """Greedy chain builder for hexside paths (identical algorithm
        to BorderLayer._build_chains).  Uses the path's first and last
        points as the chainable endpoints; degree-2 vertices are
        merged into the same chain, degree-3+ (hex 3-way corners) stay
        as fork points so Qt's PenJoinStyle only resolves the two
        hexsides that genuinely meet in a continuous line."""
        EPS = 0.05
        segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for _, path in group:
            if path.isEmpty():
                continue
            start = path.pointAtPercent(0.0)
            end = path.pointAtPercent(1.0)
            segs.append(((start.x(), start.y()), (end.x(), end.y())))
        if not segs:
            return []

        def q(pt: tuple[float, float]) -> tuple[int, int]:
            return (round(pt[0] / EPS), round(pt[1] / EPS))

        incidence: dict[tuple[int, int], int] = {}
        for a, b in segs:
            incidence[q(a)] = incidence.get(q(a), 0) + 1
            incidence[q(b)] = incidence.get(q(b), 0) + 1

        adj: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for i, (a, b) in enumerate(segs):
            adj.setdefault(q(a), []).append((i, 0))
            adj.setdefault(q(b), []).append((i, 1))

        used = [False] * len(segs)
        chains: list[list[tuple[float, float]]] = []
        for i, (a, b) in enumerate(segs):
            if used[i]:
                continue
            used[i] = True
            chain = [a, b]
            # Extend forward from b
            cur = b
            while True:
                key = q(cur)
                if incidence.get(key, 0) != 2:
                    break
                candidates = [c for c in adj.get(key, []) if not used[c[0]]]
                if not candidates:
                    break
                seg_idx, end_idx = candidates[0]
                used[seg_idx] = True
                other = segs[seg_idx][1 - end_idx]
                chain.append(other)
                cur = other
            # Extend backward from a
            back: list[tuple[float, float]] = []
            cur = a
            while True:
                key = q(cur)
                if incidence.get(key, 0) != 2:
                    break
                candidates = [c for c in adj.get(key, []) if not used[c[0]]]
                if not candidates:
                    break
                seg_idx, end_idx = candidates[0]
                used[seg_idx] = True
                other = segs[seg_idx][1 - end_idx]
                back.append(other)
                cur = other
            if back:
                chain = list(reversed(back)) + chain
            chains.append(chain)
        return chains

    def _paint_outline(
        self, painter: QPainter, layout: Layout, obj: HexsideObject, path: QPainterPath,
        taper_start: bool = False, taper_end: bool = False, taper_length: float = 0.5,
    ) -> None:
        """Draw the outline for a single hexside.

        Two-pass rendering (all outlines first, then all main lines) ensures
        that no outline can cover another hexside's main line. RoundCap
        provides natural joining at shared vertices.
        Supports both solid-color and textured outlines.
        """
        total_width = obj.width + obj.outline_width * 2

        # Textured outline
        if obj.outline_texture_id:
            brush = self._make_texture_brush(
                obj.outline_texture_id,
                obj.outline_texture_zoom,
                obj.outline_texture_rotation,
            )
            if brush is not None:
                if obj.random and obj.random_jitter > 0:
                    self._draw_textured_path_with_jitter(
                        painter, path, obj.width, brush,
                        obj.random_jitter, obj.random_seed,
                        width_offset=obj.outline_width * 2,
                        taper_start=taper_start, taper_end=taper_end,
                        taper_length=taper_length,
                    )
                elif taper_start or taper_end:
                    self._draw_textured_path_with_jitter(
                        painter, path, obj.width, brush,
                        0.0, 0,
                        width_offset=obj.outline_width * 2,
                        taper_start=taper_start, taper_end=taper_end,
                        taper_length=taper_length,
                    )
                else:
                    # Opaque main line → wider textured pen UNDER the
                    # main line (same AA-gap fix as the solid-colour
                    # branch below).  Semi-transparent main line →
                    # ring-subtract so the textured outline doesn't
                    # bleed through the translucent body.
                    main_opaque = float(getattr(obj, "opacity", 1.0)) >= 0.999
                    cap_val = self._obj_cap(obj)
                    if main_opaque:
                        pen = QPen(brush, total_width)
                        pen.setCapStyle(cap_val)
                        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                        painter.setPen(pen)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPath(path)
                    else:
                        outer_stroker = QPainterPathStroker()
                        outer_stroker.setWidth(total_width)
                        outer_stroker.setCapStyle(cap_val)
                        outer_stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                        outer = outer_stroker.createStroke(path)
                        inner_stroker = QPainterPathStroker()
                        inner_stroker.setWidth(max(0.01, obj.width))
                        inner_stroker.setCapStyle(cap_val)
                        inner_stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                        inner = inner_stroker.createStroke(path)
                        ring = outer.subtracted(inner)
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(brush)
                        painter.drawPath(ring)
                return

        # Solid-color outline (default)
        if obj.random and obj.random_jitter > 0:
            self._draw_path_with_jitter(
                painter, path, obj.width, QColor(obj.outline_color),
                obj.random_jitter, obj.random_seed,
                width_offset=obj.outline_width * 2,
                taper_start=taper_start, taper_end=taper_end,
                taper_length=taper_length,
            )
        elif taper_start or taper_end:
            self._draw_path_with_jitter(
                painter, path, obj.width, QColor(obj.outline_color),
                0.0, 0,
                width_offset=obj.outline_width * 2,
                taper_start=taper_start, taper_end=taper_end,
                taper_length=taper_length,
            )
        else:
            # When the main line is OPAQUE, draw the outline as a plain
            # wider pen stroke UNDER the main line.  The main line's
            # pen then fully covers the inner portion AND its anti-
            # aliased edge fades onto the opaque outline band — no
            # background bleed-through visible as a 1–2 pixel gap
            # between outline and main (the classic AA-mismatch bug).
            #
            # When the main line is SEMI-TRANSPARENT we fall back to
            # the ring-subtract technique so the outline colour doesn't
            # show through the translucent main stroke.
            main_opaque = float(getattr(obj, "opacity", 1.0)) >= 0.999
            cap_val = self._obj_cap(obj)
            if main_opaque:
                pen = QPen(QColor(obj.outline_color), total_width)
                pen.setCapStyle(cap_val)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
                return
            # Ring cache (perf-audit Pattern E): outer.subtracted(inner)
            # is the most expensive single op per hexside per frame.
            # Keyed by (path identity, total_width, inner width, cap).
            # Cap enum is hashable directly — no int() cast (PySide6's
            # PenCapStyle doesn't support int()).
            inner_w = max(0.01, float(obj.width))
            ring_key = (
                id(path),
                round(total_width, 4),
                round(inner_w, 4),
                cap_val,
            )
            if (obj._outline_ring_cache_key == ring_key
                    and obj._outline_ring_cache is not None):
                ring = obj._outline_ring_cache
            else:
                outer_stroker = QPainterPathStroker()
                outer_stroker.setWidth(total_width)
                outer_stroker.setCapStyle(cap_val)
                outer_stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                outer = outer_stroker.createStroke(path)
                inner_stroker = QPainterPathStroker()
                inner_stroker.setWidth(inner_w)
                inner_stroker.setCapStyle(cap_val)
                inner_stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                inner = inner_stroker.createStroke(path)
                ring = outer.subtracted(inner)
                obj._outline_ring_cache = ring
                obj._outline_ring_cache_key = ring_key
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(obj.outline_color))
            painter.drawPath(ring)

    def _find_direction(self, obj: HexsideObject) -> int | None:
        """Find the direction index from hex_a to hex_b."""
        dq = obj.hex_b_q - obj.hex_a_q
        dr = obj.hex_b_r - obj.hex_a_r
        for d in range(6):
            if HEX_DIRECTIONS[d].q == dq and HEX_DIRECTIONS[d].r == dr:
                return d
        return None

    def _get_edge_normal(
        self, layout: Layout, hex_a: Hex, hex_b: Hex,
    ) -> tuple[float, float]:
        """Get the unit normal perpendicular to the edge, pointing from hex_a toward hex_b."""
        ca_x, ca_y = hex_to_pixel(layout, hex_a)
        cb_x, cb_y = hex_to_pixel(layout, hex_b)
        dx = cb_x - ca_x
        dy = cb_y - ca_y
        length = math.hypot(dx, dy)
        if length == 0:
            return (0.0, 0.0)
        return (dx / length, dy / length)

    def _compute_effective_shift(self, obj: HexsideObject) -> float:
        """Compute the signed shift value with auto-direction detection.

        Positive = toward hex_b, negative = toward hex_a.
        Auto-detects which adjacent hex has a matching fill color/texture
        and shifts AWAY from it.
        """
        if obj.shift == 0.0:
            return 0.0

        ha = (obj.hex_a_q, obj.hex_a_r)
        hb = (obj.hex_b_q, obj.hex_b_r)

        if obj.texture_id:
            # Textured hexside: match by texture_id — shift away from match
            ft_b = self._fill_textures.get(hb)
            if ft_b and ft_b.texture_id == obj.texture_id:
                return -obj.shift  # Away from hex_b
            ft_a = self._fill_textures.get(ha)
            if ft_a and ft_a.texture_id == obj.texture_id:
                return obj.shift  # Away from hex_a
        else:
            # Color hexside: match by color string — shift away from match
            if self._fill_colors.get(hb) == obj.color:
                return -obj.shift  # Away from hex_b
            if self._fill_colors.get(ha) == obj.color:
                return obj.shift  # Away from hex_a

        return 0.0  # No matching neighbor

    def _paint_all_falloffs(
        self, painter: QPainter, layout: Layout,
        visible: list[tuple[HexsideObject, QPainterPath]],
    ) -> None:
        """Render all falloff bands with true per-pixel max alpha.

        Uses a screen-resolution off-screen buffer (like _paint_stipples)
        with an opaque-black background + Lighten mode to compute
        max(grayscale) per pixel.  One numpy pass converts brightness
        to premultiplied ARGB with the fill color.

        This avoids the Porter-Duff alpha accumulation that makes
        overlapping semi-transparent bands darker.
        """
        # Collect bands, grouped by source fill color
        color_groups: dict[str, list[tuple[QPainterPath, QLinearGradient, float]]] = (
            defaultdict(list)
        )
        tex_bands: list[tuple[QPainterPath, QLinearGradient, float, object]] = []
        world_bounds = QRectF()

        for obj, path in visible:
            if not obj.falloff_side or obj.falloff_width <= 0:
                continue

            if obj.falloff_side == "a":
                source_key = (obj.hex_b_q, obj.hex_b_r)
            else:
                source_key = (obj.hex_a_q, obj.hex_a_r)

            fill_color = self._fill_colors.get(source_key)
            fill_tex = self._fill_textures.get(source_key)
            if fill_color is None and fill_tex is None:
                continue

            result = self._build_falloff_shape(layout, obj, path)
            if result is None:
                continue
            strip_path, gradient, solid_end = result

            if fill_tex:
                tex_bands.append((strip_path, gradient, solid_end, fill_tex))
            elif fill_color:
                color_groups[fill_color].append((strip_path, gradient, solid_end))

            if world_bounds.isNull():
                world_bounds = strip_path.boundingRect()
            else:
                world_bounds = world_bounds.united(strip_path.boundingRect())

        if not color_groups and not tex_bands:
            return

        # Compute screen-pixel buffer size from painter's world transform
        wb = world_bounds.adjusted(-4, -4, 4, 4)
        xform = painter.transform()
        sx = xform.m11() if abs(xform.m11()) > 0.001 else 1.0
        sy = xform.m22() if abs(xform.m22()) > 0.001 else 1.0

        dev_l = wb.left() * sx + xform.dx()
        dev_t = wb.top() * sy + xform.dy()
        dev_r = wb.right() * sx + xform.dx()
        dev_b = wb.bottom() * sy + xform.dy()
        buf_x = int(min(dev_l, dev_r)) - 1
        buf_y = int(min(dev_t, dev_b)) - 1
        buf_w = int(abs(dev_r - dev_l)) + 3
        buf_h = int(abs(dev_b - dev_t)) + 3

        if buf_w <= 0 or buf_h <= 0 or buf_w * buf_h > 25_000_000:
            return

        # --- Color bands: per-group opaque-black Lighten + numpy ---
        for fill_color, bands in color_groups.items():
            self._paint_color_falloff_group(
                painter, fill_color, bands,
                xform, sx, sy, buf_x, buf_y, buf_w, buf_h,
            )

        # --- Texture bands: per-band buffer + numpy max ---
        if tex_bands:
            self._paint_texture_falloff_bands(
                painter, tex_bands,
                xform, sx, sy, buf_x, buf_y, buf_w, buf_h,
            )

    def _paint_color_falloff_group(
        self,
        painter: QPainter,
        fill_color: str,
        bands: list[tuple[QPainterPath, QLinearGradient, float]],
        xform: QTransform,
        sx: float,
        sy: float,
        buf_x: int,
        buf_y: int,
        buf_w: int,
        buf_h: int,
    ) -> None:
        """Render same-color falloff bands with true max-alpha compositing.

        Uses bounding-rect optimisation: each band is rendered into a
        small QImage covering only its screen-space bounding box, then
        accumulated via numpy per-pixel maximum.  This reduces memory
        throughput by ~500-1000x compared to full-buffer per band.
        """
        source_color = QColor(fill_color)
        transparent = QColor(source_color)
        transparent.setAlpha(0)

        combined = np.zeros((buf_h, buf_w, 4), dtype=np.uint8)

        for strip_path, gradient, solid_end in bands:
            # Compute screen-pixel bounding rect of this band
            br = strip_path.boundingRect()
            bx1 = int(br.left() * sx + xform.dx() - buf_x) - 1
            by1 = int(br.top() * sy + xform.dy() - buf_y) - 1
            bx2 = int(br.right() * sx + xform.dx() - buf_x) + 2
            by2 = int(br.bottom() * sy + xform.dy() - buf_y) + 2
            bx1 = max(0, bx1)
            by1 = max(0, by1)
            bx2 = min(buf_w, bx2)
            by2 = min(buf_h, by2)
            bw = bx2 - bx1
            bh = by2 - by1
            if bw <= 0 or bh <= 0:
                continue

            band_img = QImage(
                bw, bh, QImage.Format.Format_ARGB32_Premultiplied,
            )
            if band_img.isNull():
                continue
            band_img.fill(Qt.GlobalColor.transparent)

            bp = QPainter(band_img)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            bp.setPen(Qt.PenStyle.NoPen)
            bp.translate(
                xform.dx() - buf_x - bx1,
                xform.dy() - buf_y - by1)
            bp.scale(sx, sy)

            gradient.setColorAt(0.0, source_color)
            if solid_end > 0.01:
                gradient.setColorAt(solid_end, source_color)
            gradient.setColorAt(1.0, transparent)
            bp.setBrush(QBrush(gradient))
            bp.drawPath(strip_path)
            bp.end()

            # Per-pixel max into accumulator at the correct offset
            stride = band_img.bytesPerLine()
            raw = np.frombuffer(band_img.constBits(), dtype=np.uint8)
            if stride == bw * 4:
                arr = raw.reshape(bh, bw, 4)
            else:
                arr = raw.reshape(bh, stride)[:, :bw * 4].reshape(
                    bh, bw, 4,
                )
            region = combined[by1:by2, bx1:bx2]
            np.maximum(region, arr, out=region)

        if not combined.any():
            return

        result_data = combined.tobytes()
        result_img = QImage(
            result_data, buf_w, buf_h, buf_w * 4,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        painter.save()
        painter.resetTransform()
        painter.drawImage(buf_x, buf_y, result_img)
        painter.restore()

    def _paint_texture_falloff_bands(
        self,
        painter: QPainter,
        tex_bands: list[tuple[QPainterPath, QLinearGradient, float, object]],
        xform: QTransform,
        sx: float,
        sy: float,
        buf_x: int,
        buf_y: int,
        buf_w: int,
        buf_h: int,
    ) -> None:
        """Render texture falloff bands with bounding-rect numpy max."""
        combined = np.zeros((buf_h, buf_w, 4), dtype=np.uint8)

        for strip_path, gradient, solid_end, fill_tex in tex_bands:
            # Compute screen-pixel bounding rect of this band
            br = strip_path.boundingRect()
            bx1 = int(br.left() * sx + xform.dx() - buf_x) - 1
            by1 = int(br.top() * sy + xform.dy() - buf_y) - 1
            bx2 = int(br.right() * sx + xform.dx() - buf_x) + 2
            by2 = int(br.bottom() * sy + xform.dy() - buf_y) + 2
            bx1 = max(0, bx1)
            by1 = max(0, by1)
            bx2 = min(buf_w, bx2)
            by2 = min(buf_h, by2)
            bw = bx2 - bx1
            bh = by2 - by1
            if bw <= 0 or bh <= 0:
                continue

            band_img = QImage(
                bw, bh, QImage.Format.Format_ARGB32_Premultiplied,
            )
            if band_img.isNull():
                continue
            band_img.fill(Qt.GlobalColor.transparent)
            bp = QPainter(band_img)
            bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            bp.setPen(Qt.PenStyle.NoPen)
            bp.translate(
                xform.dx() - buf_x - bx1,
                xform.dy() - buf_y - by1)
            bp.scale(sx, sy)

            brush = self._make_texture_brush(
                fill_tex.texture_id, fill_tex.zoom, fill_tex.rotation,
                fill_tex.offset_x, fill_tex.offset_y,
            )
            if brush:
                bp.setBrush(brush)
                bp.drawPath(strip_path)
                bp.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_DestinationIn,
                )
                gradient.setColorAt(0.0, QColor(255, 255, 255, 255))
                if solid_end > 0.01:
                    gradient.setColorAt(solid_end, QColor(255, 255, 255, 255))
                gradient.setColorAt(1.0, QColor(255, 255, 255, 0))
                bp.setBrush(QBrush(gradient))
                bp.drawRect(strip_path.boundingRect().adjusted(-4, -4, 4, 4))
            bp.end()

            # Per-pixel max into combined at the correct offset
            stride = band_img.bytesPerLine()
            raw = np.frombuffer(band_img.constBits(), dtype=np.uint8)
            if stride == bw * 4:
                arr = raw.reshape(bh, bw, 4)
            else:
                arr = raw.reshape(bh, stride)[:, :bw * 4].reshape(
                    bh, bw, 4,
                )
            region = combined[by1:by2, bx1:bx2]
            np.maximum(region, arr, out=region)

        if combined.any():
            result_data = combined.tobytes()
            result_img = QImage(
                result_data, buf_w, buf_h, buf_w * 4,
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            painter.save()
            painter.resetTransform()
            painter.drawImage(buf_x, buf_y, result_img)
            painter.restore()

    def _build_falloff_shape(
        self, layout: Layout,
        obj: HexsideObject, hexside_path: QPainterPath,
    ) -> tuple[QPainterPath, QLinearGradient, float] | None:
        """Build the falloff polygon shape with corner fans and gradient.

        Returns (strip_path, gradient, solid_end) or None.
        """
        # Falloff cache (perf-audit Phase 4.1).  _build_falloff_shape is
        # the most expensive single op in HexsideLayer rendering: it
        # samples the path at 10–60 points, builds corner fans, calls
        # QPainterPath.intersected (expensive boolean), and allocates a
        # QLinearGradient — all per hexside per frame.  Key covers every
        # field that changes the shape + fill source colour/texture
        # + layout.size + inner path identity.
        ha_tup = (obj.hex_a_q, obj.hex_a_r)
        hb_tup = (obj.hex_b_q, obj.hex_b_r)
        source_key = hb_tup if obj.falloff_side == "a" else ha_tup
        fill_c = self._fill_colors.get(source_key)
        fill_t = self._fill_textures.get(source_key)
        cache_key = (
            id(hexside_path),
            obj.falloff_side,
            round(float(obj.falloff_width), 3),
            round(float(obj.falloff_amount), 3),
            round(float(obj.falloff_random), 3),
            int(obj.falloff_random_seed),
            round(layout.size_x, 4),
            round(layout.size_y, 4),
            fill_c if fill_c is not None else None,
            fill_t if fill_t is not None else None,
        )
        if (obj._falloff_cache is not None
                and obj._falloff_cache_key == cache_key):
            return obj._falloff_cache  # type: ignore[return-value]

        ha = (obj.hex_a_q, obj.hex_a_r)
        hb = (obj.hex_b_q, obj.hex_b_r)

        # Source = the hex whose fill extends into falloff_side
        if obj.falloff_side == "a":
            source_key = hb
        else:
            source_key = ha

        fill_color = self._fill_colors.get(source_key)
        fill_tex = self._fill_textures.get(source_key)
        if fill_color is None and fill_tex is None:
            return None

        # Band direction: normal pointing INTO falloff_side hex
        nx, ny = self._get_edge_normal(layout, obj.hex_a(), obj.hex_b())
        if obj.falloff_side == "a":
            band_nx, band_ny = -nx, -ny
        else:
            band_nx, band_ny = nx, ny

        # Sample the hexside path to get inner edge points
        path_len = hexside_path.length()
        if path_len <= 0:
            return None
        n_samples = max(10, min(60, int(path_len / 5)))
        inner_points: list[tuple[float, float]] = []
        for i in range(n_samples + 1):
            t = i / n_samples
            p = hexside_path.pointAtPercent(t)
            inner_points.append((p.x(), p.y()))

        fw = obj.falloff_width

        # Compute outer edge with optional organic width variation
        if obj.falloff_random > 0:
            rng = _random.Random(obj.falloff_random_seed)
            amp = obj.falloff_random
            # Damped random walk — strong steps + moderate damping for organic blobs
            raw: list[float] = []
            current = 0.0
            for _ in range(n_samples + 1):
                current += rng.gauss(0, amp * 0.6)
                current *= 0.7  # moderate mean-reversion
                current = max(-amp * 2.0, min(amp * 2.0, current))
                raw.append(current)
            # Smooth with 3-point moving average
            smoothed = list(raw)
            for i in range(1, len(smoothed) - 1):
                smoothed[i] = (raw[i - 1] + raw[i] + raw[i + 1]) / 3.0
            outer_points: list[tuple[float, float]] = [
                (ix + band_nx * max(fw * 0.1, fw + smoothed[i]),
                 iy + band_ny * max(fw * 0.1, fw + smoothed[i]))
                for i, (ix, iy) in enumerate(inner_points)
            ]
        else:
            outer_points: list[tuple[float, float]] = [
                (ix + band_nx * fw, iy + band_ny * fw)
                for ix, iy in inner_points
            ]

        # --- Corner fans: fill gaps at hex vertices ---
        # At each endpoint, sweep 55 degrees from the band normal toward the
        # outward tangent to cover the ~60 degree gap between adjacent bands.
        n_fan = 4
        fan_sweep = math.radians(55)
        base_angle = math.atan2(band_ny, band_nx)

        # Start vertex fan
        if len(inner_points) >= 2:
            vx, vy = inner_points[0]
            tx = inner_points[0][0] - inner_points[1][0]
            ty = inner_points[0][1] - inner_points[1][1]
            tangent_angle = math.atan2(ty, tx)
            delta = tangent_angle - base_angle
            while delta > math.pi:
                delta -= 2 * math.pi
            while delta < -math.pi:
                delta += 2 * math.pi
            sweep_dir = math.copysign(fan_sweep, delta)

            start_fan = []
            for i in range(n_fan, 0, -1):
                angle = base_angle + sweep_dir * (i / n_fan)
                start_fan.append((
                    vx + math.cos(angle) * fw,
                    vy + math.sin(angle) * fw,
                ))
            outer_points = start_fan + outer_points

        # End vertex fan
        if len(inner_points) >= 2:
            vx, vy = inner_points[-1]
            tx = inner_points[-1][0] - inner_points[-2][0]
            ty = inner_points[-1][1] - inner_points[-2][1]
            tangent_angle = math.atan2(ty, tx)
            delta = tangent_angle - base_angle
            while delta > math.pi:
                delta -= 2 * math.pi
            while delta < -math.pi:
                delta += 2 * math.pi
            sweep_dir = math.copysign(fan_sweep, delta)

            end_fan = []
            for i in range(1, n_fan + 1):
                angle = base_angle + sweep_dir * (i / n_fan)
                end_fan.append((
                    vx + math.cos(angle) * fw,
                    vy + math.sin(angle) * fw,
                ))
            outer_points = outer_points + end_fan

        # Build closed polygon: inner edge forward + outer edge reversed
        strip_path = QPainterPath()
        strip_path.moveTo(QPointF(inner_points[0][0], inner_points[0][1]))
        for px, py in inner_points[1:]:
            strip_path.lineTo(QPointF(px, py))
        for px, py in reversed(outer_points):
            strip_path.lineTo(QPointF(px, py))
        strip_path.closeSubpath()

        # Gradient: from inner edge (opaque) to outer edge (transparent)
        inner_mid_x = sum(p[0] for p in inner_points) / len(inner_points)
        inner_mid_y = sum(p[1] for p in inner_points) / len(inner_points)
        grad_start = QPointF(inner_mid_x, inner_mid_y)
        grad_end = QPointF(
            inner_mid_x + band_nx * fw,
            inner_mid_y + band_ny * fw,
        )

        gradient = QLinearGradient(grad_start, grad_end)
        solid_end = 1.0 - obj.falloff_amount

        # Clip to target hex boundary so bands never overflow into
        # adjacent hexes (prevents overlap darkening at outer corners).
        # Expand the clip polygon by ~0.5 px outward so the shared
        # hexside edge (which sits exactly on the hex boundary) is
        # reliably inside the clip — QPainterPath.intersected() can
        # discard geometry that lies exactly on a shared edge.
        target = obj.hex_a() if obj.falloff_side == "a" else obj.hex_b()
        tcx, tcy = hex_to_pixel(layout, target)
        corners = hex_corners(layout, target)
        hex_clip = QPainterPath()
        expand = 1.01  # ~1 % outward to cover the shared edge
        c0x = tcx + (corners[0][0] - tcx) * expand
        c0y = tcy + (corners[0][1] - tcy) * expand
        hex_clip.moveTo(QPointF(c0x, c0y))
        for cx, cy in corners[1:]:
            hex_clip.lineTo(QPointF(tcx + (cx - tcx) * expand,
                                    tcy + (cy - tcy) * expand))
        hex_clip.closeSubpath()
        strip_path = strip_path.intersected(hex_clip)

        result = (strip_path, gradient, solid_end)
        obj._falloff_cache = result
        obj._falloff_cache_key = cache_key
        return result

    def _build_vertex_counts(self, layout: Layout) -> dict[tuple[int, int], int]:
        """Count how many hexsides meet at each hex vertex.

        Uses rounded pixel coordinates (×10) as keys for vertex identity,
        matching the precision in hex_vertex_endpoint_offset().

        Cached — called from 3 paint-pass entrypoints (flat-cap connect,
        taper info, outline-only pass).  Previously ran the full
        O(N_hexsides) scan 3 times per frame; now cached by hexsides-
        signature + layout and reused across all 3 callers.
        Invalidated by mark_dirty (hexsides mutation) and on layout change.
        """
        cache_key = (
            len(self.hexsides),
            # Use the dict's values' id as a proxy for mutation — cheap
            # and changes on every reassignment.  Combined with len
            # this catches 99.9 % of structural changes between frames.
            id(self.hexsides),
            round(layout.size_x, 4),
            round(layout.size_y, 4),
            getattr(layout, "flat", None),
        )
        cached = getattr(self, "_vertex_counts_cache", None)
        cached_key = getattr(self, "_vertex_counts_cache_key", None)
        if cached is not None and cached_key == cache_key:
            return cached
        counts: dict[tuple[int, int], int] = {}
        for obj in self.hexsides.values():
            direction = self._find_direction(obj)
            if direction is None:
                continue
            v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)
            for vx, vy in (v1, v2):
                key = (round(vx * 10), round(vy * 10))
                counts[key] = counts.get(key, 0) + 1
        self._vertex_counts_cache = counts
        self._vertex_counts_cache_key = cache_key
        return counts

    def _get_cached_hexside_path(
        self, layout: Layout, obj: HexsideObject, effective_shift: float,
    ) -> QPainterPath:
        """Return a cached QPainterPath, recomputing only when any parameter changes.

        The cache is self-validating: each entry stores a params-tuple alongside the
        path. If params match the current object state the cached path is returned
        directly, so only the one object being dragged is recomputed each frame.
        """
        cache_key = (
            layout.size_x, layout.size_y,
            obj.hex_a_q, obj.hex_a_r, obj.hex_b_q, obj.hex_b_r,
            obj.ep_a[0], obj.ep_a[1], obj.ep_b[0], obj.ep_b[1],
            obj.ip_a[0], obj.ip_a[1], obj.ip_b[0], obj.ip_b[1],
            tuple(obj.control_points),
            obj.random, obj.random_seed,
            obj.random_amplitude, obj.random_distance, obj.random_endpoint, obj.random_offset,
            effective_shift,
        )
        obj_key = obj.edge_key()
        entry = self._path_cache.get(obj_key)
        if entry is not None and entry[0] == cache_key:
            return entry[1]
        path = self._compute_hexside_path(layout, obj, shift_override=effective_shift)
        self._path_cache[obj_key] = (cache_key, path)
        return path

    def _compute_hexside_path(
        self, layout: Layout, obj: HexsideObject,
        shift_override: float | None = None,
    ) -> QPainterPath:
        """Compute the full QPainterPath for a hexside including shift, control points, random."""
        direction = self._find_direction(obj)
        if direction is None:
            return QPainterPath()

        v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)
        nx, ny = self._get_edge_normal(layout, obj.hex_a(), obj.hex_b())

        # Apply shift to endpoints
        shift = shift_override if shift_override is not None else obj.shift
        sx, sy = shift * nx, shift * ny

        # Compute base vertex positions (shift applied, optional random_endpoint displacement)
        base_v1 = (v1[0] + sx, v1[1] + sy)
        base_v2 = (v2[0] + sx, v2[1] + sy)

        if obj.random and obj.random_endpoint > 0:
            dv1 = hex_vertex_endpoint_offset(v1[0], v1[1], obj.random_endpoint)
            dv2 = hex_vertex_endpoint_offset(v2[0], v2[1], obj.random_endpoint)
            base_v1 = (base_v1[0] + dv1[0], base_v1[1] + dv1[1])
            base_v2 = (base_v2[0] + dv2[0], base_v2[1] + dv2[1])

        # Recompute edge vector from (possibly displaced) base vertices
        ex = base_v2[0] - base_v1[0]
        ey = base_v2[1] - base_v1[1]
        edge_len = math.hypot(ex, ey)
        if edge_len == 0:
            return QPainterPath()
        tx, ty = ex / edge_len, ey / edge_len
        perp_x, perp_y = -ty, tx
        dot = perp_x * nx + perp_y * ny
        if dot < 0:
            perp_x, perp_y = -perp_x, -perp_y

        # Build point list from all control points (including start/end vertices)
        # t-positions may be randomized by distance parameter
        t_positions = obj.cp_t_positions()
        points: list[tuple[float, float]] = []
        num_cp = len(obj.control_points)
        for i in range(num_cp):
            if i == 0:
                # Endpoint A: 2D free offset (ep_a) from base vertex
                points.append((base_v1[0] + obj.ep_a[0], base_v1[1] + obj.ep_a[1]))
            elif i == num_cp - 1:
                # Endpoint B: 2D free offset (ep_b) from base vertex
                points.append((base_v2[0] + obj.ep_b[0], base_v2[1] + obj.ep_b[1]))
            else:
                t = t_positions[i]
                base_x = base_v1[0] + ex * t
                base_y = base_v1[1] + ey * t
                # Each inner CP gets an independent random perpendicular offset
                # (seed varies per control point index so ip_a and ip_b differ)
                if obj.random_offset != 0.0:
                    rng = _random.Random(obj.random_seed + 11111 * i)
                    off = rng.uniform(-obj.random_offset, obj.random_offset)
                    base_x += perp_x * off
                    base_y += perp_y * off
                # Inner points use free 2D offsets (ip_a at i=1, ip_b at i=2)
                ip = obj.ip_a if i == 1 else obj.ip_b
                points.append((base_x + ip[0], base_y + ip[1]))

        # Add random waviness if enabled (amplitude only — jitter affects width, not path)
        if obj.random and obj.random_amplitude > 0:
            points = self._add_random_waviness(
                points, obj.random_seed, obj.random_amplitude,
                perp_x, perp_y,
            )

        # Build smooth path. Force endpoint tangents along the straight edge direction
        # so hexsides depart/arrive predictably at shared vertices, preventing kinks.
        return self._catmull_rom_path(points, entry_tangent=(tx, ty), exit_tangent=(tx, ty))

    @staticmethod
    def _add_random_waviness(
        base_points: list[tuple[float, float]],
        seed: int,
        amplitude: float,
        perp_x: float,
        perp_y: float,
    ) -> list[tuple[float, float]]:
        """Add random waviness between base points via damped random walk.

        Places knot points per segment producing organic flowing curves
        (like a river). Catmull-Rom smooths them further.
        """
        rng = _random.Random(seed)
        n_segments = len(base_points) - 1
        if n_segments < 1:
            return list(base_points)

        pts_per_seg = 4  # More points = more organic, blob-like curves
        total_pts = n_segments * pts_per_seg

        # Damped random walk: strong step + gentle damping = large, organic deviations
        amp_offsets: list[float] = []
        current = 0.0
        for _ in range(total_pts):
            current += rng.gauss(0, amplitude * 1.8)
            current *= 0.65  # Gentle mean reversion — allows bigger blobs
            current = max(-amplitude * 3.5, min(amplitude * 3.5, current))
            amp_offsets.append(current)

        result: list[tuple[float, float]] = []
        idx = 0
        for i in range(n_segments):
            x1, y1 = base_points[i]
            x2, y2 = base_points[i + 1]
            result.append((x1, y1))

            for j in range(pts_per_seg):
                t = (j + 1) / (pts_per_seg + 1)
                mx = x1 + (x2 - x1) * t
                my = y1 + (y2 - y1) * t
                off = amp_offsets[idx]
                idx += 1
                result.append((mx + perp_x * off, my + perp_y * off))

        result.append(base_points[-1])
        return result

    @staticmethod
    def _catmull_rom_path(
        points: list[tuple[float, float]],
        entry_tangent: tuple[float, float] | None = None,
        exit_tangent: tuple[float, float] | None = None,
    ) -> QPainterPath:
        """Build a smooth QPainterPath through points using Catmull-Rom interpolation.

        ``entry_tangent`` / ``exit_tangent``: optional forced unit tangent vectors at the
        first / last point.  Overrides the default phantom-point boundary condition.
        Pass the straight edge direction to prevent kinks at shared vertices.
        """
        path = QPainterPath()
        if len(points) < 2:
            return path

        if len(points) == 2:
            path.moveTo(QPointF(points[0][0], points[0][1]))
            path.lineTo(QPointF(points[1][0], points[1][1]))
            return path

        path.moveTo(QPointF(points[0][0], points[0][1]))

        # Build phantom points at start and end.
        # If forced tangents are provided, position the phantom so that the
        # Catmull-Rom tangent at the first/last real point aligns with the
        # desired direction (phantom = real - tangent * first_segment_length).
        if entry_tangent is not None:
            seg01 = math.hypot(points[1][0] - points[0][0], points[1][1] - points[0][1])
            phantom_s: tuple[float, float] = (
                points[0][0] - entry_tangent[0] * seg01,
                points[0][1] - entry_tangent[1] * seg01,
            )
        else:
            phantom_s = points[0]

        if exit_tangent is not None:
            seg_last = math.hypot(points[-1][0] - points[-2][0], points[-1][1] - points[-2][1])
            phantom_e: tuple[float, float] = (
                points[-1][0] + exit_tangent[0] * seg_last,
                points[-1][1] + exit_tangent[1] * seg_last,
            )
        else:
            phantom_e = points[-1]

        pts = [phantom_s] + list(points) + [phantom_e]

        for i in range(1, len(pts) - 2):
            p0 = pts[i - 1]
            p1 = pts[i]
            p2 = pts[i + 1]
            p3 = pts[i + 2]

            # Catmull-Rom to cubic bezier conversion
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
    def _draw_path_with_jitter(
        painter: QPainter, path: QPainterPath,
        base_width: float, color: QColor, jitter: float, seed: int,
        width_offset: float = 0.0, num_segments: int = 30,
        taper_start: bool = False, taper_end: bool = False,
        taper_length: float = 0.5,
        hardness: float = 1.0,
        cache_obj: object | None = None,
        cache_slot: str = "jit",
    ) -> None:
        """Draw a path with varying width (jitter modulates line thickness).

        Args:
            base_width: The nominal line width.
            color: Line color.
            jitter: Strength of width variation (world pixels).
            seed: Random seed for reproducible variation.
            width_offset: Constant addition per side (used for outlines).
            num_segments: Ignored; computed adaptively from path length.
            taper_start: Taper the start of the path to zero width.
            taper_end: Taper the end of the path to zero width.
            taper_length: Fraction of path over which to taper (0.1–1.0).
        """
        if path.isEmpty() or path.length() == 0:
            return

        # Adaptive segment count: 1 segment per 10 world pixels, clamped to [5, 30]
        # Use more segments when taper is active for smoother width transitions
        path_len = path.length()
        has_taper = taper_start or taper_end
        seg_max = 60 if has_taper else 30
        num_segments = max(5, min(seg_max, int(path_len / (5 if has_taper else 10))))

        rng = _random.Random(seed + 77777)  # Offset from amplitude seed

        # Generate raw width variations
        raw = []
        for _ in range(num_segments + 1):
            noise = rng.gauss(0, jitter) if jitter > 0 else 0.0
            w = base_width + noise
            raw.append(w)

        # Clamp to minimum 15% of base width
        min_w = base_width * 0.15
        raw = [max(min_w, w) for w in raw]

        # Smooth with 3-point moving average for natural transitions
        widths = list(raw)
        for i in range(1, len(widths) - 1):
            widths[i] = (raw[i - 1] + raw[i] + raw[i + 1]) / 3.0

        # Apply taper factors using smoothstep (3x²−2x³) for curved transitions
        if has_taper:
            for i in range(num_segments + 1):
                t = i / num_segments
                factor = 1.0
                if taper_start and t < taper_length:
                    x = t / taper_length if taper_length > 0 else 0.0
                    factor *= x * x * (3.0 - 2.0 * x)
                if taper_end and t > (1.0 - taper_length):
                    x = (1.0 - t) / taper_length if taper_length > 0 else 0.0
                    factor *= x * x * (3.0 - 2.0 * x)
                widths[i] *= factor

        # Draw each segment with its local width.  When hardness < 1.0 we
        # shrink the opaque core to ``w * hardness`` and fill the outer
        # ``w * (1 - hardness)`` with many low-alpha halo passes — same
        # idiom as ``Layer._draw_soft_stroke`` but per-segment because
        # widths vary along the path.  The TOTAL stroke width stays
        # ``w`` regardless of hardness.
        painter.setBrush(Qt.BrushStyle.NoBrush)
        hard = max(0.0, min(1.0, float(hardness)))
        soft = hard < 0.99
        n_halo = 12 if soft else 0

        # --- Per-object cached-bitmap fast path for soft rendering ---
        # ~360 drawLine calls per hexside (30 segs × 12 halo passes) on
        # the full-map pixmap is the pre-cache hot spot.  Render once into
        # a small per-stroke offscreen image sized to the path's bounds
        # at current world scale; subsequent frames with unchanged key
        # just blit the cached image.
        if soft and cache_obj is not None:
            import math as _math
            from PySide6.QtCore import QRectF as _QRectF
            from PySide6.QtGui import QImage as _QImage, QPainter as _QPainter
            xf = painter.worldTransform()
            sx = max(1e-6, abs(xf.m11()))
            sy = max(1e-6, abs(xf.m22()))
            margin = max(widths) * 0.5 + width_offset + 2.0
            br = path.boundingRect().adjusted(-margin, -margin, margin, margin)
            img_w = max(1, int(_math.ceil(br.width() * sx)))
            img_h = max(1, int(_math.ceil(br.height() * sy)))
            if img_w * img_h <= 16_000_000:
                cache_key = (
                    round(sx, 3), round(sy, 3),
                    color.rgba(), round(base_width, 3),
                    round(jitter, 3), int(seed),
                    round(width_offset, 3), int(num_segments),
                    bool(taper_start), bool(taper_end),
                    round(taper_length, 3), round(hard, 4),
                    round(br.left(), 2),   round(br.top(), 2),
                    round(br.width(), 2),  round(br.height(), 2),
                    path.elementCount(),
                )
                cache_dict = getattr(cache_obj, "_soft_cache", None)
                if not isinstance(cache_dict, dict):
                    cache_dict = None
                if cache_dict is not None:
                    cached = cache_dict.get(cache_slot)
                    if cached is not None:
                        # Defer window: reuse stale cache, BUT reject
                        # mini-viewport contamination (see base_layer
                        # _draw_soft_stroke for rationale).  Cached sx/sy
                        # must be within 2× of current sx/sy.
                        scale_ok = True
                        if cached[0] != cache_key and Layer._cache_defer_active:
                            prev_sx = cached[0][0]
                            prev_sy = cached[0][1]
                            if prev_sx > 1e-6 and prev_sy > 1e-6:
                                ratio_x = max(sx, prev_sx) / min(sx, prev_sx)
                                ratio_y = max(sy, prev_sy) / min(sy, prev_sy)
                                scale_ok = (ratio_x < 2.0 and ratio_y < 2.0)
                            else:
                                scale_ok = False
                        if (cached[0] == cache_key
                                or (Layer._cache_defer_active and scale_ok)):
                            _, cimg, cbr = cached
                            painter.setPen(Qt.PenStyle.NoPen)
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawImage(cbr, cimg, _QRectF(cimg.rect()))
                            return
                # Render into offscreen
                img = _QImage(
                    img_w, img_h, _QImage.Format.Format_ARGB32_Premultiplied,
                )
                img.fill(Qt.GlobalColor.transparent)
                ip = _QPainter(img)
                ip.setRenderHint(_QPainter.RenderHint.Antialiasing)
                ip.scale(sx, sy)
                ip.translate(-br.left(), -br.top())
                ip.setBrush(Qt.BrushStyle.NoBrush)
                for i in range(num_segments):
                    t0 = i / num_segments
                    t1 = (i + 1) / num_segments
                    p0 = path.pointAtPercent(t0)
                    p1 = path.pointAtPercent(t1)
                    w = (widths[i] + widths[i + 1]) / 2.0 + width_offset
                    total_w = max(w, 0.5)
                    core_w = total_w * hard
                    halo_range = total_w - core_w
                    for k in range(n_halo, 0, -1):
                        t = k / n_halo
                        hw = core_w + halo_range * t
                        frac = (1.0 - t)
                        a_frac = frac * frac * 0.5
                        c = QColor(color)
                        c.setAlpha(max(0, min(255, int(color.alpha() * a_frac))))
                        hp = QPen(c, hw)
                        hp.setCapStyle(Qt.PenCapStyle.RoundCap)
                        ip.setPen(hp)
                        ip.drawLine(p0, p1)
                    core_pen = QPen(color, max(0.5, core_w))
                    core_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    ip.setPen(core_pen)
                    ip.drawLine(p0, p1)
                ip.end()
                target_rect = _QRectF(
                    br.left(), br.top(), br.width(), br.height(),
                )
                try:
                    if cache_dict is None:
                        cache_dict = {}
                        cache_obj._soft_cache = cache_dict
                    cache_dict[cache_slot] = (cache_key, img, target_rect)
                except (AttributeError, TypeError):
                    pass
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawImage(target_rect, img, _QRectF(0, 0, img_w, img_h))
                return
            # else: fall through to direct per-segment render

        # Direct per-segment render (no caching, or hard edge)
        for i in range(num_segments):
            t0 = i / num_segments
            t1 = (i + 1) / num_segments
            p0 = path.pointAtPercent(t0)
            p1 = path.pointAtPercent(t1)
            w = (widths[i] + widths[i + 1]) / 2.0 + width_offset
            total_w = max(w, 0.5)
            if soft:
                core_w = total_w * hard
                halo_range = total_w - core_w
                for k in range(n_halo, 0, -1):
                    t = k / n_halo
                    hw = core_w + halo_range * t
                    frac = (1.0 - t)
                    a_frac = frac * frac * 0.5
                    c = QColor(color)
                    c.setAlpha(max(0, min(255, int(color.alpha() * a_frac))))
                    hp = QPen(c, hw)
                    hp.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(hp)
                    painter.drawLine(p0, p1)
                core_pen = QPen(color, max(0.5, core_w))
                core_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(core_pen)
                painter.drawLine(p0, p1)
            else:
                pen = QPen(color, total_w)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(p0, p1)

    # --- Texture rendering ---

    @staticmethod
    def _make_texture_brush(
        texture_id: str, zoom: float, rotation: float,
        offset_x: float = 0.0, offset_y: float = 0.0,
    ) -> QBrush | None:
        """Create a textured QBrush from a texture library ID."""
        pm = get_texture_pixmap(texture_id)
        if pm is None:
            return None
        brush = QBrush(pm)
        if offset_x != 0.0 or offset_y != 0.0 or zoom != 1.0 or rotation != 0.0:
            xf = QTransform()
            if offset_x != 0.0 or offset_y != 0.0:
                xf.translate(offset_x, offset_y)
            if rotation != 0.0:
                xf.rotate(rotation)
            if zoom != 1.0:
                xf.scale(zoom, zoom)
            brush.setTransform(xf)
        return brush

    def _find_matching_fill_texture(self, obj: HexsideObject) -> HexTexture | None:
        """Find a fill texture from an adjacent hex that matches this hexside's texture."""
        if not obj.texture_id:
            return None
        ha = (obj.hex_a_q, obj.hex_a_r)
        hb = (obj.hex_b_q, obj.hex_b_r)
        ft = self._fill_textures.get(ha)
        if ft and ft.texture_id == obj.texture_id:
            return ft
        ft = self._fill_textures.get(hb)
        if ft and ft.texture_id == obj.texture_id:
            return ft
        return None

    def _paint_textured_line(
        self, painter: QPainter, path: QPainterPath, obj: HexsideObject,
        taper_start: bool = False, taper_end: bool = False,
        taper_length: float = 0.5,
    ) -> None:
        """Draw a hexside path filled with a texture instead of a solid color.

        If an adjacent hex has the same texture in its fill layer, the brush
        uses that fill's zoom/offset/rotation so the hexside blends seamlessly.
        """
        fill_tex = self._find_matching_fill_texture(obj)
        if fill_tex:
            brush = self._make_texture_brush(
                obj.texture_id, fill_tex.zoom, fill_tex.rotation,
                fill_tex.offset_x, fill_tex.offset_y,
            )
        else:
            brush = self._make_texture_brush(
                obj.texture_id, obj.texture_zoom, obj.texture_rotation,
            )
        if brush is None:
            # Fallback to solid color if texture not found
            pen = QPen(QColor(obj.color), obj.width)
            pen.setCapStyle(self._obj_cap(obj))
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            return

        if obj.random and obj.random_jitter > 0:
            self._draw_textured_path_with_jitter(
                painter, path, obj.width, brush,
                obj.random_jitter, obj.random_seed,
                taper_start=taper_start, taper_end=taper_end,
                taper_length=taper_length,
            )
        elif taper_start or taper_end:
            self._draw_textured_path_with_jitter(
                painter, path, obj.width, brush,
                0.0, 0,
                taper_start=taper_start, taper_end=taper_end,
                taper_length=taper_length,
            )
        else:
            # Honour obj.hardness even for TEXTURED hexsides.  Previously
            # this branch rendered a hard stroker (no feather) so the
            # Hardness slider had zero visible effect on textured
            # hexsides — the user reported "Hardness Slider hat keine
            # Wirkung".  _draw_soft_stroke accepts a textured QPen
            # (QBrush(QPixmap)) and keeps the texture intact across the
            # halo passes, so routing through it fixes the slider
            # without changing the rendered look at hardness >= 0.99.
            hd = float(getattr(obj, "hardness", 1.0))
            if hd < 0.99:
                pen = QPen(brush, obj.width)
                pen.setCapStyle(self._obj_cap(obj))
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                self._draw_soft_stroke(
                    painter, path, pen, hd,
                    cache_obj=obj, cache_slot="tex_main",
                )
            else:
                stroker = QPainterPathStroker()
                stroker.setWidth(obj.width)
                stroker.setCapStyle(self._obj_cap(obj))
                stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                stroked = stroker.createStroke(path)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                painter.drawPath(stroked)

    @staticmethod
    def _draw_textured_path_with_jitter(
        painter: QPainter, path: QPainterPath,
        base_width: float, brush: QBrush, jitter: float, seed: int,
        width_offset: float = 0.0, num_segments: int = 30,
        taper_start: bool = False, taper_end: bool = False,
        taper_length: float = 0.5,
    ) -> None:
        """Draw a textured path with varying width (jitter modulates thickness).

        Args:
            num_segments: Ignored; computed adaptively from path length.
            taper_start: Taper the start of the path to zero width.
            taper_end: Taper the end of the path to zero width.
            taper_length: Fraction of path over which to taper (0.1–1.0).
        """
        if path.isEmpty() or path.length() == 0:
            return

        # Adaptive segment count: 1 segment per 10 world pixels, clamped to [5, 30]
        # Use more segments when taper is active for smoother width transitions
        path_len = path.length()
        has_taper = taper_start or taper_end
        seg_max = 60 if has_taper else 30
        num_segments = max(5, min(seg_max, int(path_len / (5 if has_taper else 10))))

        rng = _random.Random(seed + 77777)

        # Generate smoothed width variations
        raw = []
        for _ in range(num_segments + 1):
            noise = rng.gauss(0, jitter) if jitter > 0 else 0.0
            raw.append(base_width + noise)
        min_w = base_width * 0.15
        raw = [max(min_w, w) for w in raw]
        widths = list(raw)
        for i in range(1, len(widths) - 1):
            widths[i] = (raw[i - 1] + raw[i] + raw[i + 1]) / 3.0

        # Apply taper factors using smoothstep (3x²−2x³) for curved transitions
        if has_taper:
            for i in range(num_segments + 1):
                t = i / num_segments
                factor = 1.0
                if taper_start and t < taper_length:
                    x = t / taper_length if taper_length > 0 else 0.0
                    factor *= x * x * (3.0 - 2.0 * x)
                if taper_end and t > (1.0 - taper_length):
                    x = (1.0 - t) / taper_length if taper_length > 0 else 0.0
                    factor *= x * x * (3.0 - 2.0 * x)
                widths[i] *= factor

        # Draw each segment as a stroked mini-path filled with texture
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(brush)
        stroker = QPainterPathStroker()
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        for i in range(num_segments):
            t0 = i / num_segments
            t1 = (i + 1) / num_segments
            p0 = path.pointAtPercent(t0)
            p1 = path.pointAtPercent(t1)
            w = (widths[i] + widths[i + 1]) / 2.0 + width_offset
            w = max(w, 0.5)

            seg = QPainterPath()
            seg.moveTo(p0)
            seg.lineTo(p1)
            stroker.setWidth(w)
            painter.drawPath(stroker.createStroke(seg))

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "hexside"
        data["hexsides"] = [obj.serialize() for obj in self.hexsides.values()]
        # Always save all effect fields so disabled settings survive round-trip
        data["shadow_enabled"] = self.shadow_enabled
        data["shadow_type"] = self.shadow_type
        data["shadow_color"] = self.shadow_color
        data["shadow_opacity"] = round(self.shadow_opacity, 2)
        data["shadow_angle"] = round(self.shadow_angle, 1)
        data["shadow_distance"] = round(self.shadow_distance, 1)
        data["shadow_spread"] = round(self.shadow_spread, 1)
        data["shadow_size"] = round(self.shadow_size, 1)
        data["bevel_enabled"] = self.bevel_enabled
        data["bevel_type"] = self.bevel_type
        data["bevel_angle"] = round(self.bevel_angle, 1)
        data["bevel_size"] = round(self.bevel_size, 2)
        data["bevel_depth"] = round(self.bevel_depth, 3)
        data["bevel_highlight_color"] = self.bevel_highlight_color
        data["bevel_highlight_opacity"] = round(self.bevel_highlight_opacity, 2)
        data["bevel_shadow_color"] = self.bevel_shadow_color
        data["bevel_shadow_opacity"] = round(self.bevel_shadow_opacity, 2)
        data["structure_enabled"] = self.structure_enabled
        if self.structure_pattern_id is not None:
            data["structure_pattern_id"] = self.structure_pattern_id
        data["structure_scale"] = round(self.structure_scale, 3)
        data["structure_depth"] = round(self.structure_depth, 1)
        data["structure_invert"] = self.structure_invert
        data["outline_above_effects"] = self.outline_above_effects
        return data

    @classmethod
    def deserialize(cls, data: dict) -> HexsideLayer:
        layer = cls(data.get("name", "Hexside"))
        layer._base_deserialize(data)
        layer.shadow_enabled = data.get("shadow_enabled", False)
        layer.shadow_type = data.get("shadow_type", "outer")
        layer.shadow_color = data.get("shadow_color", "#000000")
        layer.shadow_opacity = data.get("shadow_opacity", 0.5)
        layer.shadow_angle = data.get("shadow_angle", 120.0)
        layer.shadow_distance = data.get("shadow_distance", 5.0)
        layer.shadow_spread = data.get("shadow_spread", 0.0)
        layer.shadow_size = data.get("shadow_size", data.get("shadow_blur_radius", 5.0))
        layer.bevel_enabled = data.get("bevel_enabled", False)
        layer.bevel_type = data.get("bevel_type", "inner")
        layer.bevel_angle = data.get("bevel_angle", 120.0)
        layer.bevel_size = data.get("bevel_size", 3.0)
        layer.bevel_depth = data.get("bevel_depth", 0.5)
        layer.bevel_highlight_color = data.get("bevel_highlight_color", "#ffffff")
        layer.bevel_highlight_opacity = data.get("bevel_highlight_opacity", 0.75)
        layer.bevel_shadow_color = data.get("bevel_shadow_color", "#000000")
        layer.bevel_shadow_opacity = data.get("bevel_shadow_opacity", 0.75)
        layer.structure_enabled = data.get("structure_enabled", False)
        layer.structure_pattern_id = data.get("structure_pattern_id") or data.get("structure_texture_id") or None
        layer.structure_scale = data.get("structure_scale", 1.0)
        layer.structure_depth = data.get("structure_depth", 50.0)
        layer.structure_invert = data.get("structure_invert", False)
        layer.outline_above_effects = data.get("outline_above_effects", False)
        for obj_data in data.get("hexsides", []):
            obj = HexsideObject.deserialize(obj_data)
            layer.hexsides[obj.edge_key()] = obj
        return layer
