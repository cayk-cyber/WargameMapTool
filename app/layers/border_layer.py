"""Border layer - styled lines drawn along hex edges (borders, fences, etc.)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPainterPathStroker, QPen, Qt

_CAP_MAP = {
    "flat": Qt.PenCapStyle.FlatCap,
    "round": Qt.PenCapStyle.RoundCap,
    "square": Qt.PenCapStyle.SquareCap,
}

from app.hex.hex_math import (
    HEX_DIRECTIONS,
    Hex,
    Layout,
    hex_edge_key,
    hex_edge_vertices,
    hex_neighbor,
    hex_to_pixel,
)
from app.layers.base_layer import Layer
from app.models.border_object import BorderObject


class BorderLayer(Layer):
    clip_to_grid = True

    @property
    def cacheable(self) -> bool:
        """Sharp lines mode: screen-res cache. Default: world-res cache."""
        return not Layer._sharp_lines

    def __init__(self, name: str = "Border"):
        super().__init__(name)
        # Dict keyed by owner-based key: (owner_q, owner_r, direction).  This
        # allows TWO borders on the same shared edge, one anchored to each
        # neighbouring hex.
        self.borders: dict[tuple[int, int, int], BorderObject] = {}
        # QPainterPath cache: owner-key -> (params_tuple, QPainterPath)
        # Self-validating: cache entry is used only when params_tuple matches current params.
        # Not cleared on mark_dirty() so undragged objects keep their cached paths during drag.
        self._path_cache: dict = {}
        # Layer-level drop shadow
        self.shadow_enabled: bool = False
        self.shadow_type: str = "outer"  # "outer" or "inner"
        self.shadow_color: str = "#000000"
        self.shadow_opacity: float = 0.5
        self.shadow_angle: float = 120.0
        self.shadow_distance: float = 5.0
        self.shadow_spread: float = 0.0
        self.shadow_size: float = 5.0

    def add_border(self, obj: BorderObject) -> None:
        self.borders[obj.key()] = obj
        self.mark_dirty()

    def remove_border(self, obj: BorderObject) -> None:
        self._path_cache.pop(obj.key(), None)
        self.borders.pop(obj.key(), None)
        self.mark_dirty()

    def get_border_owned_by(self, owner: Hex, direction: int) -> BorderObject | None:
        """Return the border anchored to `owner` on the given side (0-5)."""
        return self.borders.get((owner.q, owner.r, direction))

    def get_border_at_edge(self, hex_a: Hex, hex_b: Hex) -> BorderObject | None:
        """Legacy lookup — returns ANY border on the shared edge between
        hex_a and hex_b (prefers one anchored to hex_a)."""
        from app.hex.hex_math import HEX_DIRECTIONS
        dq, dr = hex_b.q - hex_a.q, hex_b.r - hex_a.r
        for i, d in enumerate(HEX_DIRECTIONS):
            if d.q == dq and d.r == dr:
                b = self.borders.get((hex_a.q, hex_a.r, i))
                if b is not None:
                    return b
                # Fall back to the other-hex anchor:
                opp = (i + 3) % 6
                return self.borders.get((hex_b.q, hex_b.r, opp))
        return None

    def hit_test(
        self, world_x: float, world_y: float, layout: Layout, threshold: float = 8.0,
    ) -> BorderObject | None:
        """Find the nearest border to a world point within threshold."""
        point = QPointF(world_x, world_y)
        for obj in self.borders.values():
            path = self._get_cached_border_path(layout, obj)
            if path.isEmpty():
                continue
            stroker = QPainterPathStroker()
            effective_width = obj.width
            if obj.line_type == "dotted":
                effective_width = max(obj.width, obj.element_size)
            stroker.setWidth(max(effective_width, threshold * 2))
            stroked = stroker.createStroke(path)
            if stroked.contains(point):
                return obj
        return None

    # --- Rendering ---

    def paint(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        if not (self._gfx_effects_enabled and self.shadow_enabled):
            self._paint_content(painter, viewport_rect, layout)
            return
        composite, screen_tl, device_scale, display_w, display_h = self._build_shadow_composite(
            painter, viewport_rect, layout, self._paint_content
        )
        if composite is None:
            self._paint_content(painter, viewport_rect, layout)
            return
        painter.save()
        painter.resetTransform()
        if self.shadow_type == "outer":
            self._paint_outer_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        self._blit_composite(painter, screen_tl, composite, display_w, display_h)
        if self.shadow_type == "inner":
            self._paint_inner_shadow(painter, composite, screen_tl, device_scale, display_w, display_h)
        painter.restore()

    def _paint_content(self, painter: QPainter, viewport_rect: QRectF, layout: Layout) -> None:
        margin = layout.size_x * 2
        expanded = viewport_rect.adjusted(-margin, -margin, margin, margin)

        # Collect visible borders and pre-compute paths
        visible: list[tuple[BorderObject, QPainterPath]] = []
        for obj in self.borders.values():
            cx_a, cy_a = hex_to_pixel(layout, obj.hex_a())
            cx_b, cy_b = hex_to_pixel(layout, obj.hex_b())
            mid_x = (cx_a + cx_b) / 2
            mid_y = (cy_a + cy_b) / 2
            if not expanded.contains(QPointF(mid_x, mid_y)):
                continue
            path = self._get_cached_border_path(layout, obj)
            if not path.isEmpty():
                visible.append((obj, path))

        # Pre-scan: for every fixed-count border that includes its
        # corners, decide which border "owns" each shared corner point
        # so neighbouring borders don't stack duplicate dots/dashes on
        # top of each other.  Ownership rule: deterministically pick the
        # border with the smallest id — both sides suppress their corner
        # element unless they ARE the owner.
        # IMPORTANT: computed BEFORE the outline pass so the outline
        # pass can apply the SAME suppression.  Previously the outline
        # pass drew all N outline rectangles even when the main-line
        # pass suppressed some of them → stacked outline boxes at the
        # shared vertex with no dash inside (classic "outline ghost"
        # at corners).
        corner_owners: dict[tuple[int, int], str] = {}
        for obj, path in visible:
            if (getattr(obj, "element_count", 0) > 0
                    and getattr(obj, "include_corners", True)
                    and obj.line_type in ("dashed", "dotted")):
                for t in (0.0, 1.0):
                    pt = path.pointAtPercent(t)
                    key = (round(pt.x() * 20), round(pt.y() * 20))
                    existing = corner_owners.get(key)
                    if existing is None or obj.id < existing:
                        corner_owners[key] = obj.id

        # Two-pass rendering: outlines first, then main lines.
        # SOLID line_type + outline is routed through the unified
        # chain-based outline pass so adjacent borders' outlines meet
        # cleanly at shared corners (same reason we chain the main
        # line: single multi-segment QPainterPath → Qt's PenJoinStyle
        # fills the interior vertex).  Dashed / dotted / hatch keep
        # the per-border outline pass because their dash-alignment
        # logic assumes one path per object.
        outlined_unified: list[tuple[BorderObject, QPainterPath]] = []
        other_outlined: list[tuple[BorderObject, QPainterPath]] = []
        for obj, path in visible:
            if not obj.outline:
                continue
            # Unified chain-based outline supports solid + non-fixed-count
            # dashed / dotted.  Hatch and fixed-count go through the old
            # per-border pass because their geometry is procedural
            # (per-stroke parallel lines / explicit per-dash rectangles)
            # and doesn't survive the simple stroker+subtract idiom.
            is_fixed = (obj.line_type in ("dashed", "dotted")
                        and getattr(obj, "element_count", 0) > 0)
            if (obj.line_type in ("solid", "dashed", "dotted", "dash_dot")
                    and not is_fixed):
                outlined_unified.append((obj, path))
            else:
                other_outlined.append((obj, path))
        self._paint_unified_outlines(painter, outlined_unified)
        for obj, path in other_outlined:
            self._paint_outline(painter, obj, path, corner_owners=corner_owners)

        # Split visible borders into two buckets:
        #   solids_eligible: solid / dashed / dotted WITHOUT fixed-count,
        #     rendered via the unified chain+group path which fixes two
        #     visual bugs:
        #       1) Opacity accumulation at shared corners (two adjacent
        #          borders with opacity<1 painted twice → alpha sums up).
        #       2) Flat/Square caps leaving a V-notch at shared corners
        #          because the stroke ends perpendicular to its own
        #          direction (RoundCap's half-disc hides this; Flat/Square
        #          don't).  Chaining two adjacent borders into a single
        #          QPainterPath subpath turns the shared endpoint into an
        #          INTERIOR vertex so Qt's PenJoinStyle fills it cleanly.
        #   special: hatch / fixed-count dashed / fixed-count dotted,
        #     rendered via their dedicated paths (unchanged behaviour).
        solids_eligible: list[tuple[BorderObject, QPainterPath]] = []
        special: list[tuple[BorderObject, QPainterPath]] = []
        for obj, path in visible:
            if obj.line_type == "hatch":
                special.append((obj, path))
                continue
            if (obj.line_type in ("dashed", "dotted")
                    and getattr(obj, "element_count", 0) > 0):
                special.append((obj, path))
                continue
            solids_eligible.append((obj, path))

        self._paint_unified_solids(painter, solids_eligible)

        for obj, path in special:
            if obj.line_type == "hatch":
                self._paint_hatch_line(painter, obj, path)
                continue
            self._paint_fixed_count_line(painter, obj, path, corner_owners)

    def _paint_unified_solids(
        self,
        painter: QPainter,
        items: list[tuple[BorderObject, QPainterPath]],
    ) -> None:
        """Render the solid / non-fixed-count borders grouped by style,
        chaining adjacent borders into multi-segment paths so:
          * Opacity < 1 stays uniform (one drawPath per chain → no
            pixel re-application at shared corners).
          * Flat / Square caps join cleanly at shared hex corners
            because the shared endpoint becomes an INTERIOR vertex and
            Qt's PenJoinStyle paints it (RoundJoin for Round cap,
            MiterJoin for Flat/Square).

        When a style group has opacity < 1 AND contains two chains that
        still overlap at a 3-way corner, we additionally render the
        group offscreen at opacity=1 and blit at the target opacity —
        this collapses the remaining accumulation into a single alpha
        value per pixel.
        """
        if not items:
            return
        # Group by (color, width, line_type, dash_cap, element_size,
        # gap_size, round(opacity, 3)).
        groups: dict[tuple, list[tuple[BorderObject, QPainterPath]]] = {}
        for obj, path in items:
            key = (
                obj.color,
                round(float(obj.width), 3),
                obj.line_type,
                obj.dash_cap,
                round(float(getattr(obj, "element_size", 0.0)), 3),
                round(float(getattr(obj, "gap_size", 0.0)), 3),
                round(max(0.0, min(1.0, float(getattr(obj, "opacity", 1.0)))), 3),
            )
            groups.setdefault(key, []).append((obj, path))

        for key, group in groups.items():
            color, width, line_type, dash_cap, es, gs, opacity = key
            chains = self._build_chains(group)
            pen = self._make_pen(color, width, line_type, es, gs, dash_cap)
            # For Flat/Square cap users expect MITER corners at shared
            # vertices (sharp pointy join matching the cap geometry).
            # Round cap keeps RoundJoin so the disc-shaped join feels
            # continuous with the cap style.  Applies to dash_dot too
            # because the dash pen now honours user cap.
            if dash_cap in ("flat", "square"):
                pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                pen.setMiterLimit(8.0)
            else:
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            # For dash_dot the main render requires a SECOND pen pass
            # that places round dots in the middle of each gap between
            # two dashes.  Pre-built here, applied below alongside the
            # main pen.
            dot_pen = None
            if line_type == "dash_dot":
                dot_pen = self._make_dash_dot_dot_pen(color, width, es, gs)
            # Build one QPainterPath with N subpaths (one per chain).
            unified = QPainterPath()
            for chain in chains:
                if not chain:
                    continue
                unified.moveTo(QPointF(chain[0][0], chain[0][1]))
                for px, py in chain[1:]:
                    unified.lineTo(QPointF(px, py))

            if opacity >= 0.999:
                painter.save()
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(unified)
                if dot_pen is not None:
                    painter.setPen(dot_pen)
                    painter.drawPath(unified)
                painter.restore()
                continue

            # Opacity < 1: render group offscreen at opacity=1 so overlap
            # at any 3-way junction doesn't accumulate, then blit at the
            # target opacity.  Screen-space offscreen keeps the pen width
            # consistent with the main render.
            bbox = unified.boundingRect()
            if bbox.isEmpty():
                continue
            # Inflate by pen-radius so cap/join extensions aren't clipped.
            pad = max(width, 1.0) * 1.5 + 2.0
            xf = painter.worldTransform()
            # Screen-space extents for the offscreen buffer.
            sx = xf.m11()
            sy = xf.m22()
            # Expanded world rect + convert to device pixels.
            world_rect = bbox.adjusted(-pad, -pad, pad, pad)
            dev_w = max(1, int(math.ceil(world_rect.width() * abs(sx))))
            dev_h = max(1, int(math.ceil(world_rect.height() * abs(sy))))
            # Hard cap: don't allocate absurdly large buffers (fall back
            # to direct draw with slight accumulation if group is huge).
            if dev_w * dev_h > 16_000_000:
                painter.save()
                painter.setOpacity(painter.opacity() * opacity)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(unified)
                if dot_pen is not None:
                    painter.setPen(dot_pen)
                    painter.drawPath(unified)
                painter.restore()
                continue
            img = QImage(dev_w, dev_h, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            ip = QPainter(img)
            try:
                ip.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                ip.scale(abs(sx), abs(sy))
                ip.translate(-world_rect.x(), -world_rect.y())
                ip.setPen(pen)
                ip.setBrush(Qt.BrushStyle.NoBrush)
                ip.drawPath(unified)
                if dot_pen is not None:
                    ip.setPen(dot_pen)
                    ip.drawPath(unified)
            finally:
                ip.end()
            painter.save()
            prior_op = painter.opacity()
            painter.setOpacity(prior_op * opacity)
            # Draw back in world space: destination rect = world_rect.
            painter.drawImage(world_rect, img, QRectF(img.rect()))
            painter.setOpacity(prior_op)
            painter.restore()

    def _paint_unified_outlines(
        self,
        painter: QPainter,
        items: list[tuple[BorderObject, QPainterPath]],
    ) -> None:
        """Chain-based outline pass for SOLID / DASHED / DOTTED borders
        (excluding fixed-count dashed / dotted).

        Bug fix: the per-border outline pass (``_paint_outline``)
        strokes a single hex-edge line into a full closed ring with
        ``QPainterPathStroker``.  Two adjacent borders sharing a hex
        corner thus produce two rings with caps meeting at the corner
        → visible dark/light overlap artefact.  For dashed borders the
        per-border ring also restarts the dash pattern at every
        hex-edge endpoint, so dashes don't line up across the corner.

        This method groups eligible borders by (color, width,
        dash_cap, line_type, element_size, gap_size, outline_color,
        outline_width, outline_opacity), chains them (same adjacency
        rule as the main-line unifier), then renders each chain's
        outline as a SINGLE ring:
        ``outer_stroker(chain) - inner_stroker(chain)``.  The chain's
        interior vertex becomes a single interior stroker vertex → the
        cap/join logic fills it cleanly AND the dash pattern flows
        continuously across hex corners.
        """
        if not items:
            return
        groups: dict[tuple, list[tuple[BorderObject, QPainterPath]]] = {}
        for obj, path in items:
            key = (
                round(float(obj.width), 3),
                obj.dash_cap,
                obj.line_type,
                round(float(getattr(obj, "element_size", 0.0)), 3),
                round(float(getattr(obj, "gap_size", 0.0)), 3),
                obj.outline_color,
                round(float(obj.outline_width), 3),
                round(max(0.0, min(1.0, float(getattr(obj, "outline_opacity", 1.0)))), 3),
                # Main-line opacity is part of the key so each group has
                # a uniform value — we switch rendering technique
                # (wider-pen vs ring-subtract) based on it to avoid the
                # AA-gap bug when the main line is opaque.
                round(max(0.0, min(1.0, float(getattr(obj, "opacity", 1.0)))), 3),
            )
            groups.setdefault(key, []).append((obj, path))

        for key, group in groups.items():
            (width, dash_cap, line_type, es, gs,
             outline_color, outline_width, outline_opacity,
             main_opacity) = key
            if outline_width <= 0.0:
                continue
            chains = self._build_chains(group)
            # Dotted ALWAYS renders with RoundCap (dots are rendered
            # by capping zero-length dashes; a flat/square cap would
            # give rectangular dots).  Match the main-line idiom in
            # _make_pen.
            if line_type == "dotted":
                cap = Qt.PenCapStyle.RoundCap
                main_w = max(0.5, float(es))
            else:
                cap = _CAP_MAP.get(dash_cap, Qt.PenCapStyle.RoundCap)
                main_w = max(0.01, float(width))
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
            total_width = main_w + outline_width * 2
            # Match the outline join style with the main-line choice
            # so the outline silhouette follows the body.  Dotted uses
            # RoundJoin because its cap is RoundCap (consistent dot
            # shape at corners).
            if line_type == "dotted" or dash_cap not in ("flat", "square"):
                join = Qt.PenJoinStyle.RoundJoin
            else:
                join = Qt.PenJoinStyle.MiterJoin

            # dash_dot: delegate to the two-wide-pen idiom so the
            # outline inherits the dash+dot GEOMETRY (not a continuous
            # ring across the gaps).  Short-circuit the rest of the
            # generic ring builder.
            if line_type == "dash_dot" and es > 0 and gs > 0:
                self._paint_unified_dash_dot_outline(
                    painter, unified,
                    outline_color=outline_color,
                    outline_opacity=outline_opacity,
                    total_width=total_width,
                    user_cap=cap,
                    es=float(es), gs=float(gs),
                )
                continue

            # ABSOLUTE dash/gap lengths (shared by inner + outer stroker)
            # so dashes line up on both rings — otherwise relative
            # pen-width strides would drift after a few elements.
            dash_abs = 0.0
            gap_abs = 0.0
            if line_type == "dashed" and es > 0 and gs > 0:
                dash_abs = float(es)
                gap_abs = float(gs)
            elif line_type == "dotted" and gs > 0:
                dash_abs = 0.1 * main_w
                gap_abs = float(gs)

            def _stroker(w: float) -> QPainterPathStroker:
                s = QPainterPathStroker()
                s.setWidth(w)
                s.setCapStyle(cap)
                s.setJoinStyle(join)
                if join == Qt.PenJoinStyle.MiterJoin:
                    s.setMiterLimit(8.0)
                if dash_abs > 0 and gap_abs > 0:
                    s.setDashPattern([dash_abs / w, gap_abs / w])
                return s

            # OPAQUE main line → draw outline as a wider pen UNDER the
            # main line (no ring carve, no AA gap between outline and
            # main).  The dash pattern is driven by setDashPattern on
            # the pen so dashed / dotted outlines still align with the
            # main-line dashes.  SEMI-TRANSPARENT main line → fall back
            # to ring-subtract so the outline colour doesn't bleed
            # through the translucent main stroke.
            main_opaque = main_opacity >= 0.999
            if main_opaque:
                painter.save()
                prior_op = painter.opacity()
                painter.setOpacity(prior_op * outline_opacity)
                ol_pen = QPen(QColor(outline_color), total_width)
                ol_pen.setCapStyle(cap)
                ol_pen.setJoinStyle(join)
                if join == Qt.PenJoinStyle.MiterJoin:
                    ol_pen.setMiterLimit(8.0)
                if dash_abs > 0 and gap_abs > 0:
                    ol_pen.setStyle(Qt.PenStyle.CustomDashLine)
                    ol_pen.setDashPattern(
                        [dash_abs / total_width, gap_abs / total_width],
                    )
                painter.setPen(ol_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(unified)
                painter.setOpacity(prior_op)
                painter.restore()
                continue
            outer = _stroker(total_width).createStroke(unified)
            inner = _stroker(main_w).createStroke(unified)
            ring = outer.subtracted(inner)
            if ring.isEmpty():
                continue
            painter.save()
            prior_op = painter.opacity()
            painter.setOpacity(prior_op * outline_opacity)
            painter.setBrush(QColor(outline_color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(ring)
            painter.setOpacity(prior_op)
            painter.restore()

    def _paint_unified_dash_dot_outline(
        self, painter: QPainter, unified: QPainterPath, *,
        outline_color: str, outline_opacity: float,
        total_width: float, user_cap: Qt.PenCapStyle,
        es: float, gs: float,
    ) -> None:
        """Outline for a chained dash_dot border.

        Dashes: wide pen (``total_width``) + user cap, pattern
        ``[dash, gap+dot+gap]`` — strokes exactly where dashes live.
        The main dash pen (narrower, same pattern) is drawn LATER by
        the solids pass and carves the dash body out, leaving only
        the outline ring visible around each dash.

        Dots: each dot drawn as a stand-alone QPainter.drawEllipse so
        the dot outline doesn't inherit the pen-dash's tangential cap
        extension (which was the "solid-block outline" bug — a
        RoundCap dot-pen with pen-width = total_width extends
        ``outline_width`` into neighbouring dash regions, swallowing
        every visible gap).  Dot outline radius is clamped at
        ``gap/2 * 0.95`` so even with a large outline_width the
        outline stays inside the gap region, keeping visible holes.
        """
        if es <= 0 or gs <= 0 or total_width <= 0:
            return
        dot_abs = 0.1  # mirrors _make_dash_dot_dot_pen

        # --- Dash outline (wide pen, carved by main pen later) ---
        dash_pen = QPen(QColor(outline_color), total_width)
        dash_pen.setCapStyle(user_cap)
        dash_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        dash_pen.setStyle(Qt.PenStyle.CustomDashLine)
        dash_pen.setDashPattern([
            es / total_width,
            (gs + dot_abs + gs) / total_width,
        ])

        painter.save()
        prior_op = painter.opacity()
        painter.setOpacity(prior_op * outline_opacity)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(dash_pen)
        painter.drawPath(unified)

        # --- Dot outlines (per-dot ellipses, radius capped by gap) ---
        # Clamp to 95 % of half-gap so there's always a visible slice
        # of background between dot outline and dash outline, even when
        # outline_width is bigger than the gap.
        outer_radius = min(total_width / 2.0, gs * 0.475)
        if outer_radius > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(outline_color))
            # Walk each subpath independently so dot phase restarts at
            # every chain's start (matches the dash pen which does the
            # same via setDashPattern on each subpath).
            period = es + gs + dot_abs + gs
            first_dot_pos = es + gs + dot_abs / 2.0  # center of first gap
            for i in range(unified.elementCount()):
                elem = unified.elementAt(i)
                if elem.type != QPainterPath.ElementType.MoveToElement:
                    continue
                # Find the length of the subpath that starts at `i`.
                # Build a temporary QPainterPath with just this subpath
                # for arcLength + pointAtPercent sampling.
                sub = QPainterPath()
                sub.moveTo(elem.x, elem.y)
                for j in range(i + 1, unified.elementCount()):
                    e = unified.elementAt(j)
                    if e.type == QPainterPath.ElementType.MoveToElement:
                        break
                    if e.type == QPainterPath.ElementType.LineToElement:
                        sub.lineTo(e.x, e.y)
                sub_len = sub.length()
                if sub_len <= first_dot_pos:
                    continue
                pos = first_dot_pos
                while pos < sub_len:
                    t = pos / sub_len
                    centre = sub.pointAtPercent(t)
                    painter.drawEllipse(centre, outer_radius, outer_radius)
                    pos += period

        painter.setOpacity(prior_op)
        painter.restore()

    @staticmethod
    def _build_chains(
        group: list[tuple[BorderObject, QPainterPath]],
    ) -> list[list[tuple[float, float]]]:
        """Greedy chain builder.  Each border contributes its two
        endpoints (from its QPainterPath — these are already the
        offset+miter-trimmed positions).  Borders whose endpoints match
        within ``EPS`` are merged into a single multi-vertex chain.

        A vertex that is shared by MORE than two borders (3-way hex
        corner) is left as a fork point — each incident chain ends
        there.  Qt's JoinStyle then only resolves the two borders that
        merged; the third stays separate and paints its own endpoint.
        """
        EPS = 0.05  # world-space tolerance (sub-pixel at any realistic zoom)
        segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
        for _, path in group:
            if path.isEmpty():
                continue
            # Take endpoints from the path (first + last element).
            start = path.pointAtPercent(0.0)
            end = path.pointAtPercent(1.0)
            segs.append(((start.x(), start.y()), (end.x(), end.y())))
        if not segs:
            return []

        def q(pt: tuple[float, float]) -> tuple[int, int]:
            # Quantise to grid so near-matches hash identically.
            return (round(pt[0] / EPS), round(pt[1] / EPS))

        # Count incidence per quantised endpoint.  Vertices with count>2
        # are forks and are NOT eligible for merging (would create a
        # branched subpath that Qt can't stroke as one path).
        incidence: dict[tuple[int, int], int] = {}
        for a, b in segs:
            incidence[q(a)] = incidence.get(q(a), 0) + 1
            incidence[q(b)] = incidence.get(q(b), 0) + 1

        # Adjacency: endpoint -> list of (seg_index, which_end_is_here)
        adj: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for i, (a, b) in enumerate(segs):
            adj.setdefault(q(a), []).append((i, 0))
            adj.setdefault(q(b), []).append((i, 1))

        used = [False] * len(segs)
        chains: list[list[tuple[float, float]]] = []

        def extend(chain: list[tuple[float, float]], from_end: tuple[float, float]) -> None:
            """Walk forward from ``from_end`` adding segments while the
            next vertex is a degree-2 (non-fork) junction and the
            candidate segment is unused."""
            while True:
                key = q(from_end)
                if incidence.get(key, 0) != 2:
                    return
                candidates = [c for c in adj.get(key, []) if not used[c[0]]]
                if not candidates:
                    return
                seg_idx, end_idx = candidates[0]
                used[seg_idx] = True
                other = segs[seg_idx][1 - end_idx]
                chain.append(other)
                from_end = other

        for i, (a, b) in enumerate(segs):
            if used[i]:
                continue
            used[i] = True
            chain = [a, b]
            # Extend forward from b
            extend(chain, b)
            # Extend backward from a — reverse-insert
            back: list[tuple[float, float]] = []
            # Temporarily repack so extend() can walk the other way.
            tmp: list[tuple[float, float]] = [a]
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

    def _fixed_count_positions(
        self, path: QPainterPath, obj: BorderObject,
    ) -> list[float]:
        """Return a list of path-arc-length positions (t in 0..1 space)
        where each element should be centred.  Honours
        ``obj.include_corners``:
          True  -> N positions from 0 to 1 inclusive (first+last on corners)
          False -> N+1 EQUAL visible gaps (corner↔edge, edge↔edge, edge↔corner),
                   accounting for the element's own size so the visible
                   white-space is identical everywhere.  Falls back to
                   centre-equidistant spacing when the elements would
                   overlap (not enough room for a positive gap).
        """
        n = int(obj.element_count)
        if n <= 0:
            return []
        if obj.include_corners:
            if n == 1:
                return [0.5]
            return [i / (n - 1) for i in range(n)]
        pl = path.length()
        es = max(0.0, float(obj.element_size))
        if pl > 0 and es > 0:
            gap = (pl - n * es) / (n + 1)
            if gap > 0:
                return [
                    (gap + es / 2.0 + i * (es + gap)) / pl
                    for i in range(n)
                ]
        return [(i + 1) / (n + 1) for i in range(n)]

    def _paint_fixed_count_line(
        self, painter: QPainter, obj: BorderObject, path: QPainterPath,
        corner_owners: dict | None = None,
    ) -> None:
        """Dashed / dotted border with exactly ``obj.element_count``
        evenly-distributed elements along the whole stroke.  When
        ``corner_owners`` is supplied, suppress the corner element
        (t == 0 or t == 1) if another border owns that corner."""
        length = path.length()
        if length <= 0:
            return
        positions = self._fixed_count_positions(path, obj)
        if not positions:
            return
        es = max(0.5, float(obj.element_size))
        prior_op = painter.opacity()
        main_op = max(0.0, min(1.0, float(getattr(obj, "opacity", 1.0))))
        painter.save()
        if main_op < 1.0:
            painter.setOpacity(prior_op * main_op)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        color = QColor(obj.color)

        def _should_draw(t: float, pt) -> bool:
            # Skip corner elements that another border already owns.
            if corner_owners is None:
                return True
            if not obj.include_corners:
                return True
            if t not in (0.0, 1.0):
                return True
            key = (round(pt.x() * 20), round(pt.y() * 20))
            owner = corner_owners.get(key)
            return owner is None or owner == obj.id

        if obj.line_type == "dotted":
            # Round dots of diameter element_size, painted via a short
            # zero-length stroke with RoundCap.
            pen = QPen(color, es)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            for t in positions:
                pt = path.pointAtPercent(t)
                if not _should_draw(t, pt):
                    continue
                painter.drawPoint(pt)
        else:
            # Dashed: short stroke of length element_size centred on each
            # position.  Tangent direction follows the path.
            cap = _CAP_MAP.get(obj.dash_cap, Qt.PenCapStyle.RoundCap)
            pen = QPen(color, obj.width)
            pen.setCapStyle(cap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            for t in positions:
                center = path.pointAtPercent(t)
                if not _should_draw(t, center):
                    continue
                angle_deg = path.angleAtPercent(t)
                import math as _m
                rad = _m.radians(angle_deg)
                dx = _m.cos(rad) * es / 2.0
                dy = -_m.sin(rad) * es / 2.0  # Qt y-axis inverted
                p1 = QPointF(center.x() - dx, center.y() - dy)
                p2 = QPointF(center.x() + dx, center.y() + dy)
                painter.drawLine(p1, p2)
        if main_op < 1.0:
            painter.setOpacity(prior_op)
        painter.restore()

    def _paint_fixed_count_outline(
        self,
        painter: QPainter,
        obj: BorderObject,
        path: QPainterPath,
        ol_op: float,
        prior_op: float,
        corner_owners: dict | None = None,
    ) -> None:
        """Outline pass for fixed-count dashed / dotted borders.

        Draws a wider outline-colored element UNDERNEATH each of the N
        main-line positions used by ``_paint_fixed_count_line`` so the
        visible main element appears to sit inside an outline ring (or
        outlined dash segment).  The outline shares the positions
        exactly — no extra "ghost" rings leak between them (which was
        the previous QPainterPathStroker-based behaviour that assumed
        a regular CustomDashLine pattern along the full border).

        When ``corner_owners`` is supplied, suppress the outline for
        corner elements (t == 0 or t == 1) that another border owns —
        otherwise the outlines of 2–3 adjacent borders stack at the
        same hex vertex while the main pass only draws ONE dash in the
        middle, producing a visible stack of empty outline boxes.
        """
        if path.length() <= 0:
            return
        positions = self._fixed_count_positions(path, obj)
        if not positions:
            return
        es = max(0.5, float(obj.element_size))
        ow = max(0.0, float(obj.outline_width))
        if ow <= 0.0:
            return
        include_corners = bool(getattr(obj, "include_corners", True))

        def _should_draw(t: float, pt) -> bool:
            if corner_owners is None:
                return True
            if not include_corners:
                return True
            if t not in (0.0, 1.0):
                return True
            key = (round(pt.x() * 20), round(pt.y() * 20))
            owner = corner_owners.get(key)
            return owner is None or owner == obj.id

        painter.save()
        if ol_op < 1.0:
            painter.setOpacity(prior_op * ol_op)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        color = QColor(obj.outline_color)

        if obj.line_type == "dotted":
            # Round outline dot = main dot diameter + 2 × outline_width.
            pen = QPen(color, es + 2.0 * ow)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            for t in positions:
                pt = path.pointAtPercent(t)
                if not _should_draw(t, pt):
                    continue
                painter.drawPoint(pt)
        else:
            # Dashed: the main element is a short straight stroke of
            # length `es` with `obj.width` thickness and the configured
            # dash cap.  Outline = same stroke drawn wider and slightly
            # longer along its tangent so the outline wraps both ends.
            cap = _CAP_MAP.get(obj.dash_cap, Qt.PenCapStyle.RoundCap)
            pen = QPen(color, max(0.5, float(obj.width)) + 2.0 * ow)
            pen.setCapStyle(cap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            import math as _m
            # Flat / Square caps extend the stroke along its tangent by
            # outline_width so the outline band wraps the main dash's
            # end faces too.  RoundCap already rolls over the end, so
            # no tangent extension is needed there.
            tangent_ext = 0.0 if obj.dash_cap == "round" else ow
            for t in positions:
                center = path.pointAtPercent(t)
                if not _should_draw(t, center):
                    continue
                angle_deg = path.angleAtPercent(t)
                rad = _m.radians(angle_deg)
                half_len = es / 2.0 + tangent_ext
                dx = _m.cos(rad) * half_len
                dy = -_m.sin(rad) * half_len  # Qt y-axis inverted
                p1 = QPointF(center.x() - dx, center.y() - dy)
                p2 = QPointF(center.x() + dx, center.y() + dy)
                painter.drawLine(p1, p2)
        if ol_op < 1.0:
            painter.setOpacity(prior_op)
        painter.restore()

    def _paint_hatch_line(
        self, painter: QPainter, obj: BorderObject, path: QPainterPath,
    ) -> None:
        """Render a hatched band: a rectangular band centered on the edge is
        filled with parallel diagonal strokes that run cleanly from one band
        boundary to the opposite — producing a continuous hatched stripe
        along the edge (not scattered crosses that straddle the edge line).

        * ``element_size`` — **band width** perpendicular to the hex edge
          (world units).  The strokes always span the full band width.
        * ``gap_size``     — spacing between consecutive strokes along the
          edge direction.
        * ``width``        — stroke thickness.
        * ``hatch_rotation`` (°) — **world-space** angle of the hatch
          strokes, measured CCW visually (0° = horizontal in world
          space, 90° = vertical, 45° = diagonal).  Because the angle
          is anchored to the world rather than to the edge, all hex
          sides share the same visual hatch direction — the stripes
          march across the map at one consistent angle, giving the
          whole border a unified look.
        """
        if path.elementCount() < 2:
            return
        p0 = path.elementAt(0); p1 = path.elementAt(1)
        ax, ay = float(p0.x), float(p0.y)
        bx, by = float(p1.x), float(p1.y)
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length < 0.5:
            return
        tx, ty = dx / length, dy / length          # edge tangent (unit)
        nx_e, ny_e = -ty, tx                       # edge normal (unit, 90° CCW)

        band_w = max(0.5, float(obj.element_size))
        half_w = band_w * 0.5
        # Stripe-to-stripe spacing along the global stripe-perpendicular axis:
        # physical stroke thickness + requested gap.  Decoupled from the band
        # width so the band stays clean even when element_size is large.
        base_step = max(0.5, float(obj.width) + float(obj.gap_size))

        import math as _m
        # World-space stroke direction: 0° = horizontal in world space,
        # rotated CCW visually.  Does NOT depend on the edge tangent, so
        # every hex edge on the map shares the same hatch direction.
        angle = _m.radians(float(obj.hatch_rotation))
        sdx = _m.cos(angle)
        sdy = -_m.sin(angle)
        # Perpendicular to stroke (axis along which stripes repeat).
        pdx = -sdy
        pdy = sdx

        # Projection of the stroke direction onto the edge normal — needed to
        # extend the stroke exactly to the two band boundaries.
        sdn = sdx * nx_e + sdy * ny_e
        if abs(sdn) < 1e-6:
            # Stroke runs along the edge direction — it would never cross the
            # band perpendicularly, so nothing meaningful to draw.
            return
        s_half = half_w / abs(sdn)   # half-length of each stroke in world units

        # Projection of edge endpoints onto the stripe-perpendicular axis.
        # The band extends ±half_w along the edge normal, so each endpoint
        # contributes an extra half_w * (edge_normal · pdx,pdy) of coverage.
        pa = ax * pdx + ay * pdy
        pb = bx * pdx + by * pdy
        n_proj = abs(nx_e * pdx + ny_e * pdy)  # edge-normal projection magnitude
        pad = half_w * n_proj
        p_min = min(pa, pb) - pad
        p_max = max(pa, pb) + pad
        k_min = int(_m.ceil(p_min / base_step))
        k_max = int(_m.floor(p_max / base_step))
        if k_min > k_max:
            return

        # Rate at which `t` (edge-parameter 0..length) advances per unit of
        # perpendicular coordinate.  denom = (tangent · perpendicular).
        denom = tx * pdx + ty * pdy
        if abs(denom) < 1e-6:
            return

        # Clip to the rectangular band so strokes cannot leak past the band
        # boundaries at obliquely-oriented edges.
        band_clip = QPainterPath()
        band_clip.moveTo(QPointF(ax + half_w * nx_e, ay + half_w * ny_e))
        band_clip.lineTo(QPointF(bx + half_w * nx_e, by + half_w * ny_e))
        band_clip.lineTo(QPointF(bx - half_w * nx_e, by - half_w * ny_e))
        band_clip.lineTo(QPointF(ax - half_w * nx_e, ay - half_w * ny_e))
        band_clip.closeSubpath()

        pen = QPen(QColor(obj.color), max(0.5, float(obj.width)))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.save()
        painter.setClipPath(band_clip)
        main_op = max(0.0, min(1.0, float(getattr(obj, "opacity", 1.0))))
        if main_op < 1.0:
            painter.setOpacity(painter.opacity() * main_op)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for k in range(k_min, k_max + 1):
            p_target = k * base_step
            t = (p_target - pa) / denom
            cx = ax + tx * t
            cy = ay + ty * t
            painter.drawLine(
                QPointF(cx - sdx * s_half, cy - sdy * s_half),
                QPointF(cx + sdx * s_half, cy + sdy * s_half),
            )
        painter.restore()

    def _paint_outline(
        self, painter: QPainter, obj: BorderObject, path: QPainterPath,
        corner_owners: dict | None = None,
    ) -> None:
        """Draw the outline for the border.

        All four line types (solid / dashed / dotted / hatch) carve the
        main-line footprint out of the outline so a semi-transparent main
        line can never reveal the outline underneath.

        - solid / dashed / dotted: ring via QPainterPathStroker subtract,
          both strokers using the SAME absolute dash lengths so inner and
          outer dashes stay perfectly aligned.
        - fixed-count dashed / dotted: discrete outline elements at the
          same positions as the main-line fixed-count pass (otherwise
          the stroker's dash pattern would create many extra rings
          that don't line up with the N main elements).
        - hatch: offscreen pass — paint the wide outline into a buffer,
          then paint the narrow hatch strokes with CompositionMode_Clear
          to carve the main hatch out, then blit the buffer to the main
          painter.
        """
        prior_op = painter.opacity()
        ol_op = max(0.0, min(1.0, obj.outline_opacity))

        if obj.line_type == "hatch":
            self._paint_hatch_outline(painter, obj, path, ol_op, prior_op)
            return

        # Fixed-count: discrete outline elements at the explicit N
        # positions so they match the main-line pass one-for-one.
        if (obj.line_type in ("dashed", "dotted")
                and getattr(obj, "element_count", 0) > 0):
            self._paint_fixed_count_outline(
                painter, obj, path, ol_op, prior_op,
                corner_owners=corner_owners,
            )
            return

        # dash_dot: two separate ring passes — one around each dash
        # (user-cap, same pattern as the main dash pen) + one around
        # each dot (RoundCap, phase-shifted so it lands in the gap
        # between consecutive dashes).  This keeps the gaps visible in
        # the outline band — a single 4-element pattern would leak the
        # outline across the gaps because the dot marker is too short
        # to open a proper hole in the outer stroker.
        if obj.line_type == "dash_dot":
            self._paint_dash_dot_outline(painter, obj, path, ol_op, prior_op)
            return

        # --- Ring approach for solid / dashed / dotted ---------
        if obj.line_type == "dotted":
            # Dotted: _make_pen ALWAYS uses RoundCap for the main line so
            # the dots render as round.  Our outline ring must match that
            # cap style regardless of obj.dash_cap, otherwise a flat/square
            # dash_cap would produce rectangular outline "dots" sitting
            # around the round main dots → visibly mismatched.
            cap = Qt.PenCapStyle.RoundCap
            # Effective dot diameter = element_size (how _make_pen renders
            # dotted).  Use that as the inner stroke width so the outline
            # band around each dot has thickness outline_width.
            main_w = max(0.5, float(obj.element_size))
        else:
            cap = _CAP_MAP.get(obj.dash_cap, Qt.PenCapStyle.RoundCap)
            main_w = max(0.01, float(obj.width))
        total_width = main_w + obj.outline_width * 2

        # Pre-compute ABSOLUTE dash/gap lengths so the outer and inner
        # strokers agree on where each dash begins — identical absolute
        # strides, just scaled into pen-width units per stroker.  Using
        # relative pen-width lengths for both would drift (different
        # widths → different absolute strides → dots diverge after a
        # handful of elements).
        dash_abs = 0.0
        gap_abs = 0.0
        if obj.line_type == "dashed" and obj.element_size > 0 and obj.gap_size > 0:
            dash_abs = float(obj.element_size)
            gap_abs = float(obj.gap_size)
        elif obj.line_type == "dotted" and obj.gap_size > 0:
            # Near-zero dash length so the round cap paints a dot of
            # diameter ≈ pen width.  Matches the main-line idiom in
            # _make_pen which uses [0.1 * pen_w, gap_size].
            dash_abs = 0.1 * main_w  # anchor to main-line width so outer stride matches
            gap_abs = float(obj.gap_size)

        def _make_stroker(w: float) -> QPainterPathStroker:
            s = QPainterPathStroker()
            s.setWidth(w)
            s.setCapStyle(cap)
            s.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if dash_abs > 0 and gap_abs > 0:
                s.setDashPattern([dash_abs / w, gap_abs / w])
            return s

        # Outline ring cache (Pattern E) — the outer.subtracted(inner)
        # Bezier boolean is O(N_elements²) and was the single most
        # expensive op per border per frame.  Cache per BorderObject
        # keyed by (width, outline_width, dash, cap) + path identity.
        # Path objects come from _get_cached_border_path (upstream cache)
        # and are stable across frames unless the border geometry
        # mutates, so id(path) is a reliable change signal.
        ring_key = (
            id(path),
            round(total_width, 4),
            round(main_w, 4),
            cap,  # Qt enums are hashable; int() cast fails on PySide6 enums
            round(dash_abs, 4),
            round(gap_abs, 4),
        )
        if obj._outline_ring_cache_key == ring_key and obj._outline_ring_cache is not None:
            ring = obj._outline_ring_cache
        else:
            outer = _make_stroker(total_width).createStroke(path)
            inner = _make_stroker(main_w).createStroke(path)
            ring = outer.subtracted(inner)
            obj._outline_ring_cache = ring
            obj._outline_ring_cache_key = ring_key
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(obj.outline_color))
        if ol_op < 1.0:
            painter.setOpacity(prior_op * ol_op)
        painter.drawPath(ring)
        if ol_op < 1.0:
            painter.setOpacity(prior_op)

    def _paint_dash_dot_outline(
        self, painter: QPainter, obj: BorderObject,
        path: QPainterPath, ol_op: float, prior_op: float,
    ) -> None:
        """Per-border fallback outline for a dash_dot border.
        Delegates to ``_paint_unified_dash_dot_outline`` with the
        single-border path — same technique, same visual result.
        """
        if obj.element_size <= 0 or obj.gap_size <= 0:
            return
        main_w = max(0.01, float(obj.width))
        total_width = main_w + obj.outline_width * 2
        user_cap = _CAP_MAP.get(obj.dash_cap, Qt.PenCapStyle.RoundCap)
        painter.save()
        self._paint_unified_dash_dot_outline(
            painter, path,
            outline_color=obj.outline_color,
            outline_opacity=ol_op,
            total_width=total_width,
            user_cap=user_cap,
            es=float(obj.element_size),
            gs=float(obj.gap_size),
        )
        painter.restore()

    def _paint_hatch_outline(
        self, painter: QPainter, obj: BorderObject,
        path: QPainterPath, ol_op: float, prior_op: float,
    ) -> None:
        """Paint the outline for a hatch border via offscreen carve-out.

        Hatch strokes are many parallel lines; a geometric ring per
        stroke would be expensive.  Instead we paint the wide outline
        hatch into an offscreen QImage, carve out the narrow main hatch
        with CompositionMode_Clear, then blit the result — so the main
        hatch footprint stays transparent in the outline layer and never
        bleeds through when main opacity is reduced.
        """
        from PySide6.QtGui import QImage
        # Hatch bbox in world coordinates — strokes extend perpendicular
        # to the edge by ±element_size/2 plus outline width for the ring.
        pad = max(1.0, obj.width + obj.outline_width * 2 + obj.element_size)
        bbox = path.boundingRect().adjusted(-pad, -pad, pad, pad)
        # Convert bbox to current device pixels so the offscreen stays
        # sharp at any zoom.
        xf = painter.worldTransform()
        sx = abs(xf.m11()); sy = abs(xf.m22())
        dev_w = max(1, int(math.ceil(bbox.width() * sx)))
        dev_h = max(1, int(math.ceil(bbox.height() * sy)))
        # Hard cap to avoid runaway memory on extreme zoom.
        if dev_w * dev_h > 16_000_000:
            # Fallback to classic wider-pen render (accepts the opacity bleed).
            ol_pen = self._make_outline_pen(
                obj.outline_color, obj.outline_width,
                obj.width, obj.line_type,
                obj.element_size, obj.gap_size, obj.dash_cap,
            )
            painter.setPen(ol_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if ol_op < 1.0:
                painter.setOpacity(prior_op * ol_op)
            painter.drawPath(path)
            if ol_op < 1.0:
                painter.setOpacity(prior_op)
            return

        img = QImage(dev_w, dev_h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        ip = QPainter(img)
        ip.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Map world → offscreen pixel space.
        ip.scale(sx, sy)
        ip.translate(-bbox.x(), -bbox.y())

        # Pass A: wide outline hatch, strokes EXTENDED by outline_width on
        # each end so the resulting parallelogram is longer than the main
        # stroke along the stroke direction.  Together with the greater
        # pen width this gives a true 4-sided ring around each main stroke.
        # Pass pen_width so the clip inflates to also accommodate the wide
        # pen's own perpendicular-to-stroke extension (which has components
        # on BOTH band axes at any non-0° hatch rotation).  Without that,
        # the wide stroke gets truncated at the inflated band boundary →
        # visible outline glitches.
        wide_width = obj.width + obj.outline_width * 2
        ol_pen = self._make_hatch_pen(obj.outline_color, wide_width)
        ip.setPen(ol_pen)
        self._stroke_hatch_lines(
            ip, obj, path,
            length_extend=float(obj.outline_width),
            pen_width=wide_width,
        )

        # Pass B: carve out the main hatch footprint — no length extension,
        # no pen-width clip inflation (so the carved rectangle matches the
        # external main rendering exactly, which also uses the strict band
        # clip at half_w).  The difference against Pass A leaves the
        # outline band on all four sides of the main parallelogram.
        ip.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        clear_pen = self._make_hatch_pen("#000000", obj.width)
        ip.setPen(clear_pen)
        self._stroke_hatch_lines(ip, obj, path, length_extend=0.0, pen_width=0.0)
        ip.end()

        # Blit offscreen back into the main painter at world coords.
        painter.save()
        painter.setOpacity(prior_op * ol_op)
        painter.drawImage(bbox, img, QRectF(img.rect()))
        painter.restore()

    @staticmethod
    def _make_hatch_pen(color: str, width: float) -> QPen:
        """Hatch pen — always FlatCap + MiterJoin to match the main-pass
        rendering in ``_paint_hatch_line``.  The outline offscreen passes
        rely on this so the wide outline rectangle and the main-stroke
        carve align perfectly on the short ends; using the per-border
        dash_cap here would introduce round/square overhang that doesn't
        match the main (flat-capped) hatch strokes."""
        pen = QPen(QColor(color), max(0.01, width))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        return pen

    def _stroke_hatch_lines(
        self, p: QPainter, obj: BorderObject, path: QPainterPath,
        length_extend: float = 0.0, pen_width: float = 0.0,
    ) -> None:
        """Replay the hatch stroke generation from ``_paint_hatch_line`` into
        the given painter so both outline and main passes produce identical
        geometry.  Used by the hatch outline offscreen carve.
        """
        if path.elementCount() < 2:
            return
        p0 = path.elementAt(0); p1 = path.elementAt(1)
        ax, ay = float(p0.x), float(p0.y)
        bx, by = float(p1.x), float(p1.y)
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length < 0.5:
            return
        tx, ty = dx / length, dy / length
        nx_e, ny_e = -ty, tx
        band_w = max(0.5, float(obj.element_size))
        half_w = band_w * 0.5
        base_step = max(0.5, float(obj.width) + float(obj.gap_size))
        import math as _m
        # World-space angle — must match _paint_hatch_line exactly so the
        # outline carve aligns pixel-perfectly with the main hatch strokes.
        angle = _m.radians(float(obj.hatch_rotation))
        sdx = _m.cos(angle); sdy = -_m.sin(angle)
        pdx = -sdy; pdy = sdx
        sdn = sdx * nx_e + sdy * ny_e
        if abs(sdn) < 1e-6:
            return
        s_half = half_w / abs(sdn)
        pa = ax * pdx + ay * pdy
        pb = bx * pdx + by * pdy
        n_proj = abs(nx_e * pdx + ny_e * pdy)
        pad = half_w * n_proj
        p_min = min(pa, pb) - pad
        p_max = max(pa, pb) + pad
        k_min = int(_m.ceil(p_min / base_step))
        k_max = int(_m.floor(p_max / base_step))
        if k_min > k_max:
            return
        denom = tx * pdx + ty * pdy
        if abs(denom) < 1e-6:
            return
        # The wide-outline stroke in Pass A extends in TWO ways beyond the
        # main hatch:
        #   • stroke endpoint extension (length_extend) in stroke direction
        #   • pen width (pen_width/2) in the stroke-perpendicular direction
        # Both project onto BOTH band axes with trig components (sdn, p_proj).
        # If the clip doesn't accommodate the full projection, the wide
        # stroke gets truncated at the inflated band boundary → outline
        # glitches at the hatch ends (short caps) AND at strokes near the
        # band ends in the edge-tangent direction.
        ext_along_stroke = float(length_extend)
        pen_half = max(0.0, float(pen_width)) * 0.5
        p_proj = sdx * tx + sdy * ty
        # Pen-perpendicular-to-stroke direction = (-sdy, sdx); its
        # projection onto (nx_e, ny_e) = p_proj and onto (tx, ty) = |sdn|.
        clip_pad_perp = ext_along_stroke * abs(sdn) + pen_half * abs(p_proj)
        clip_pad_tang = ext_along_stroke * abs(p_proj) + pen_half * abs(sdn)
        clip_half = half_w + clip_pad_perp
        ax_c = ax - clip_pad_tang * tx
        ay_c = ay - clip_pad_tang * ty
        bx_c = bx + clip_pad_tang * tx
        by_c = by + clip_pad_tang * ty
        band_clip = QPainterPath()
        band_clip.moveTo(QPointF(ax_c + clip_half * nx_e, ay_c + clip_half * ny_e))
        band_clip.lineTo(QPointF(bx_c + clip_half * nx_e, by_c + clip_half * ny_e))
        band_clip.lineTo(QPointF(bx_c - clip_half * nx_e, by_c - clip_half * ny_e))
        band_clip.lineTo(QPointF(ax_c - clip_half * nx_e, ay_c - clip_half * ny_e))
        band_clip.closeSubpath()
        # Stroke drawn longer in stroke direction (world units).
        s_half_eff = s_half + ext_along_stroke
        p.save()
        p.setClipPath(band_clip)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k in range(k_min, k_max + 1):
            p_target = k * base_step
            t = (p_target - pa) / denom
            cx = ax + tx * t
            cy = ay + ty * t
            p.drawLine(
                QPointF(cx - sdx * s_half_eff, cy - sdy * s_half_eff),
                QPointF(cx + sdx * s_half_eff, cy + sdy * s_half_eff),
            )
        p.restore()

    @staticmethod
    def _make_outline_pen(
        outline_color: str, outline_width: float,
        main_width: float, line_type: str,
        element_size: float, gap_size: float,
        dash_cap: str = "round",
    ) -> QPen:
        """Create a QPen for the outline behind the main border line."""
        if line_type == "dotted":
            main_pw = max(element_size, 0.5)
            total_pw = main_pw + outline_width * 2
            pen = QPen(QColor(outline_color), total_pw)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if gap_size <= 0:
                return pen
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.1, gap_size / total_pw])
        elif line_type == "dashed":
            total_width = main_width + outline_width * 2
            pen = QPen(QColor(outline_color), total_width)
            cap = _CAP_MAP.get(dash_cap, Qt.PenCapStyle.RoundCap)
            pen.setCapStyle(cap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if element_size <= 0 or gap_size <= 0:
                return pen
            pw = max(total_width, 0.5)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([element_size / pw, gap_size / pw])
        elif line_type == "dash_dot":
            total_width = main_width + outline_width * 2
            pen = QPen(QColor(outline_color), total_width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if element_size <= 0 or gap_size <= 0:
                return pen
            pw = max(total_width, 0.5)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([
                element_size / pw, gap_size / pw,
                0.1, gap_size / pw,
            ])
        else:
            # Solid / hatch: outline inherits dash_cap so the visible
            # cap matches the main stroke (user-selectable in the UI
            # for solid line type as well).
            total_width = main_width + outline_width * 2
            pen = QPen(QColor(outline_color), total_width)
            pen.setCapStyle(_CAP_MAP.get(dash_cap, Qt.PenCapStyle.RoundCap))
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def _find_direction(self, obj: BorderObject) -> int | None:
        """Find the direction index from hex_a to hex_b."""
        dq = obj.hex_b_q - obj.hex_a_q
        dr = obj.hex_b_r - obj.hex_a_r
        from app.hex.hex_math import HEX_DIRECTIONS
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

    def _get_cached_border_path(self, layout: Layout, obj: BorderObject) -> QPainterPath:
        """Return a cached QPainterPath, recomputing only when any parameter changes.

        The cache is self-validating: each entry stores a params-tuple alongside the
        path. If params match the current object state the cached path is returned
        directly, so only the one object being dragged is recomputed each frame.
        """
        # Cross-hex miter-trim: the path depends on every neighbour border at
        # either corner (across all three hexes meeting at the vertex), so we
        # include each neighbour's identity + offset in the cache key.
        direction = self._find_direction(obj)
        nb_key: tuple = ()
        if direction is not None:
            hex_a = obj.hex_a(); hex_b = obj.hex_b()
            for side in (0, 1):
                for nb in self._neighbour_borders_at_corner(
                        hex_a, hex_b, direction, side):
                    nb_key += ((nb.hex_a_q, nb.hex_a_r,
                                nb.hex_b_q, nb.hex_b_r,
                                round(nb.offset, 3)),)
        cache_key = (
            layout.size_x, layout.size_y,
            obj.hex_a_q, obj.hex_a_r, obj.hex_b_q, obj.hex_b_r,
            obj.offset, nb_key,
        )
        obj_key = obj.key()
        entry = self._path_cache.get(obj_key)
        if entry is not None and entry[0] == cache_key:
            return entry[1]
        path = self._compute_border_path(layout, obj)
        self._path_cache[obj_key] = (cache_key, path)
        return path

    @staticmethod
    def _line_intersection(
        p1: tuple[float, float], p2: tuple[float, float],
        p3: tuple[float, float], p4: tuple[float, float],
    ) -> tuple[float, float] | None:
        """Return intersection point of lines (p1,p2) and (p3,p4), or None if parallel."""
        x1, y1 = p1; x2, y2 = p2
        x3, y3 = p3; x4, y4 = p4
        denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(denom) < 1e-9:
            return None
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))

    def _offset_endpoints(
        self, layout: Layout, hex_a: Hex, hex_b: Hex, offset: float,
    ) -> tuple[tuple[float, float], tuple[float, float]] | None:
        """Return the (v1, v2) endpoints of the offset-shifted edge line.

        The returned points lie on the OFFSET line (not on the raw hex edge),
        but still at the original corner-to-corner t positions.  Used to
        intersect with a neighbouring border's offset line for miter-trim.
        """
        d = None
        for i, dir_h in enumerate(HEX_DIRECTIONS):
            if hex_b.q - hex_a.q == dir_h.q and hex_b.r - hex_a.r == dir_h.r:
                d = i; break
        if d is None:
            return None
        v1, v2 = hex_edge_vertices(layout, hex_a, d)
        if offset != 0.0:
            nx, ny = self._get_edge_normal(layout, hex_a, hex_b)
            ox, oy = offset * nx, offset * ny
            v1 = (v1[0] + ox, v1[1] + oy)
            v2 = (v2[0] + ox, v2[1] + oy)
        return v1, v2

    def _neighbour_borders_at_corner(
        self, hex_a: Hex, hex_b: Hex, direction: int, corner_side: int,
    ) -> list[BorderObject]:
        """Find every border whose edge touches the shared corner, across all
        three hexes meeting at that vertex (hex_a, hex_b, and the third
        corner-neighbour hex_c).  All candidates are considered for
        miter-trim — borders on adjacent edges connect regardless of which
        hex owns them.

        Geometry at corner v1 (corner_side=0, = corner between hex_a's
        direction d and direction (d+1)%6):
          * hex_a adjacent edge:   (d+1)%6
          * hex_c = hex_a + D[(d+1)%6]
          * hex_b edge to hex_c:   (d+2)%6
          * hex_c edge to hex_a:   (d+4)%6
          * hex_c edge to hex_b:   (d+5)%6
        Corner v2 (corner_side=1) is the mirror case with offsets negated.
        """
        d = direction
        if corner_side == 0:
            adj_a = (d + 1) % 6
            hex_c = hex_neighbor(hex_a, (d + 1) % 6)
            adj_b = (d + 2) % 6
            adj_c_to_a = (d + 4) % 6
            adj_c_to_b = (d + 5) % 6
        else:
            adj_a = (d - 1) % 6
            hex_c = hex_neighbor(hex_a, (d - 1) % 6)
            adj_b = (d - 2) % 6
            adj_c_to_a = (d + 2) % 6
            adj_c_to_b = (d + 1) % 6

        results: list[BorderObject] = []
        for hx, dr in (
            (hex_a, adj_a),
            (hex_b, adj_b),
            (hex_c, adj_c_to_a),
            (hex_c, adj_c_to_b),
        ):
            b = self.borders.get((hx.q, hx.r, dr))
            if b is not None:
                results.append(b)
        return results

    @staticmethod
    def _facing_hex(obj: BorderObject) -> Hex | None:
        """Return the hex whose centre the border's offset shifts toward.

        A border with offset > 0 shifts toward hex_b (the edge-normal points
        hex_a → hex_b), offset < 0 shifts toward hex_a, offset == 0 has no
        facing (the line sits on the raw edge).
        """
        if obj.offset > 1e-6:
            return obj.hex_b()
        if obj.offset < -1e-6:
            return obj.hex_a()
        return None

    def _trim_to_corner(
        self, layout: Layout, hex_a: Hex, hex_b: Hex, direction: int,
        v1: tuple[float, float], v2: tuple[float, float],
        hex_cx: float, hex_cy: float, this_obj: BorderObject,
    ) -> tuple[tuple[float, float], tuple[float, float]]:
        """Extend/trim (v1, v2) at each end so our offset-shifted line meets
        the offset-shifted line of every neighbour border sharing the corner
        — across all three hexes meeting at that vertex.  This lets borders
        connect cleanly even when they are owned by different hexes
        ("connect across hexes" on adjacent edges).

        The intersection replaces the raw corner so the pen strokes join
        instead of overshooting or leaving a gap.  Only candidates whose
        intersection lies roughly near the original corner are used — a far
        intersection means the two lines diverge and should not be joined.
        """
        max_reach = float(layout.size_x)   # ~hex radius: generous cap
        max_reach2 = max_reach * max_reach
        for side, corner_pt in ((0, v1), (1, v2)):
            neighbours = self._neighbour_borders_at_corner(
                hex_a, hex_b, direction, side,
            )
            if not neighbours:
                continue
            other = v2 if side == 0 else v1
            dx = other[0] - corner_pt[0]
            dy = other[1] - corner_pt[1]
            edge_len2 = dx * dx + dy * dy
            if edge_len2 < 1e-9:
                continue
            best_point = None
            best_dist2 = float("inf")
            for nb in neighbours:
                # Only miter borders that share the SAME offset.  When
                # offsets differ the two lines are not parallel neighbours
                # that want to "fuse" — miter-trimming them would shift
                # the current border's endpoint away from its own
                # offset-vertex every time a neighbour is added, which
                # the user never asked for.
                if abs(float(nb.offset) - float(this_obj.offset)) > 1e-6:
                    continue
                nb_endpoints = self._offset_endpoints(
                    layout, nb.hex_a(), nb.hex_b(), nb.offset,
                )
                if nb_endpoints is None:
                    continue
                intersection = self._line_intersection(v1, v2, *nb_endpoints)
                if intersection is None:
                    continue
                # Distance from original corner — if the two lines meet far
                # from the vertex they aren't visually "at this corner" and
                # we should ignore the candidate.
                tx = intersection[0] - corner_pt[0]
                ty = intersection[1] - corner_pt[1]
                d2 = tx * tx + ty * ty
                if d2 > max_reach2:
                    continue
                if d2 < best_dist2:
                    best_dist2 = d2
                    best_point = intersection
            if best_point is not None:
                if side == 0:
                    v1 = best_point
                else:
                    v2 = best_point
        return v1, v2

    def _compute_border_path(self, layout: Layout, obj: BorderObject) -> QPainterPath:
        """Compute a straight QPainterPath along the hex edge with offset applied.

        When adjacent edges also carry a border with an offset, miter-trim to
        the intersection point so lines do not overshoot / cross at corners.
        """
        direction = self._find_direction(obj)
        if direction is None:
            return QPainterPath()

        v1, v2 = hex_edge_vertices(layout, obj.hex_a(), direction)

        # Apply offset perpendicular to edge (when non-zero)
        if obj.offset != 0.0:
            nx, ny = self._get_edge_normal(layout, obj.hex_a(), obj.hex_b())
            ox, oy = obj.offset * nx, obj.offset * ny
            v1 = (v1[0] + ox, v1[1] + oy)
            v2 = (v2[0] + ox, v2[1] + oy)

        # Miter-trim to adjacent borders at both corners (always — also for
        # offset=0 so borders on different hex owners still fuse at the
        # shared vertex instead of ending as two visually separated pens).
        cx, cy = hex_to_pixel(layout, obj.hex_a())
        v1, v2 = self._trim_to_corner(
            layout, obj.hex_a(), obj.hex_b(), direction, v1, v2, cx, cy, obj,
        )

        path = QPainterPath()
        path.moveTo(QPointF(v1[0], v1[1]))
        path.lineTo(QPointF(v2[0], v2[1]))
        return path

    @staticmethod
    def _make_pen(
        color: str, width: float, line_type: str,
        element_size: float, gap_size: float,
        dash_cap: str = "round",
    ) -> QPen:
        """Create a QPen for the given border style."""
        if line_type == "dotted":
            # Dot diameter = element_size (pen width controls dot size with RoundCap)
            dot_pw = max(element_size, 0.5)
            pen = QPen(QColor(color), dot_pw)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if gap_size <= 0:
                return pen
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.1, gap_size / dot_pw])
            return pen

        cap = _CAP_MAP.get(dash_cap, Qt.PenCapStyle.RoundCap)
        pen = QPen(QColor(color), width)
        pen.setCapStyle(cap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        if line_type == "dashed":
            if element_size <= 0 or gap_size <= 0:
                return pen
            pw = max(width, 0.5)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([element_size / pw, gap_size / pw])

        elif line_type == "dash_dot":
            # dash_dot is drawn in TWO passes (dashes with user-cap,
            # dots with RoundCap) so the user-chosen Cap applies to the
            # dashes while the embedded dots always stay round.  This
            # pen handles ONLY the dash pass — pattern
            # [dash, gap + dot_abs + gap] so dots are skipped here.
            # The dot pass is produced by ``_make_dash_dot_dot_pen``.
            if element_size <= 0 or gap_size <= 0:
                return pen
            pw = max(width, 0.5)
            dot_abs = 0.1  # shared with the dot pass
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([
                element_size / pw,
                (gap_size + dot_abs + gap_size) / pw,
            ])

        return pen

    @staticmethod
    def _make_dash_dot_dot_pen(
        color: str, width: float, element_size: float, gap_size: float,
    ) -> QPen:
        """Second pen for the dash_dot line type: draws ONLY the dots
        (round, pen-width diameter) between consecutive dashes.

        The pattern [dot_abs, dash + gap + gap] has the same period as
        the dash pen's pattern, with a phase offset that places each
        dot in the middle of the gap between two dashes.
        """
        pw = max(width, 0.5)
        pen = QPen(QColor(color), pw)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if element_size <= 0 or gap_size <= 0:
            return pen
        dot_abs = 0.1
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([
            dot_abs / pw,
            (element_size + gap_size + gap_size) / pw,
        ])
        # Shift so first dot starts at pfad-pos (dash + gap).  Using
        # the "+D skips ahead" semantics of setDashOffset: at path 0
        # we want to already be at pattern-pos (dot + gap) within the
        # period so the next dot-start lands at (dash + gap).
        pen.setDashOffset((dot_abs + gap_size) / pw)
        return pen

    # --- Serialization ---

    def serialize(self) -> dict:
        data = self._base_serialize()
        data["type"] = "border"
        data["borders"] = [obj.serialize() for obj in self.borders.values()]
        # Always save all effect fields so disabled settings survive round-trip
        data["shadow_enabled"] = self.shadow_enabled
        data["shadow_type"] = self.shadow_type
        data["shadow_color"] = self.shadow_color
        data["shadow_opacity"] = round(self.shadow_opacity, 2)
        data["shadow_angle"] = round(self.shadow_angle, 1)
        data["shadow_distance"] = round(self.shadow_distance, 1)
        data["shadow_spread"] = round(self.shadow_spread, 1)
        data["shadow_size"] = round(self.shadow_size, 1)
        return data

    @classmethod
    def deserialize(cls, data: dict) -> BorderLayer:
        layer = cls(data.get("name", "Border"))
        layer._base_deserialize(data)
        layer.shadow_enabled = data.get("shadow_enabled", False)
        layer.shadow_type = data.get("shadow_type", "outer")
        layer.shadow_color = data.get("shadow_color", "#000000")
        layer.shadow_opacity = data.get("shadow_opacity", 0.5)
        layer.shadow_angle = data.get("shadow_angle", 120.0)
        layer.shadow_distance = data.get("shadow_distance", 5.0)
        layer.shadow_spread = data.get("shadow_spread", 0.0)
        layer.shadow_size = data.get("shadow_size", data.get("shadow_blur_radius", 5.0))
        for obj_data in data.get("borders", []):
            obj = BorderObject.deserialize(obj_data)
            layer.borders[obj.key()] = obj
        return layer
