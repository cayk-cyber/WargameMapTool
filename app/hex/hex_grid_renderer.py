"""Renders the hex grid lines, center dots, coordinate labels, and border."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from app.hex.hex_grid_config import MM_TO_PX, HexGridConfig
from app.hex.hex_math import (
    Hex,
    Layout,
    axial_to_offset,
    hex_corner_offset,
    hex_corners,
    hex_neighbor,
    hex_to_pixel,
    pixel_to_hex,
)


class HexGridRenderer:
    """Draws the hex grid overlay."""

    def paint_border_fill(
        self,
        painter: QPainter,
        layout: Layout,
        config: HexGridConfig,
    ) -> None:
        """Draw border fill only. Call BEFORE layers so fills aren't covered.

        Supports two paint modes selected via ``config.border_fill_mode``:
          * ``"color"`` (default) — solid fill with ``border_fill_color``.
          * ``"texture"`` — tiled bitmap using ``border_fill_texture_id``
            scaled by ``border_fill_texture_zoom``.  Falls back to the
            colour mode if the texture id is empty or the image cannot
            be resolved from the library.
        """
        if not (config.show_border and config.border_fill):
            return
        bounds = config.get_map_pixel_bounds()
        if bounds.isEmpty():
            return
        margin = config.border_margin * MM_TO_PX
        border_rect = bounds.adjusted(-margin, -margin, margin, margin)

        mode = getattr(config, "border_fill_mode", "color")
        tex_id = getattr(config, "border_fill_texture_id", "")
        if mode == "texture" and tex_id:
            from app.io.texture_cache import get_texture_image
            tex_img = get_texture_image(tex_id)
            if tex_img is not None and not tex_img.isNull():
                from PySide6.QtGui import QBrush, QPixmap, QTransform
                brush = QBrush(QPixmap.fromImage(tex_img))
                zoom = max(0.01, float(
                    getattr(config, "border_fill_texture_zoom", 1.0)
                ))
                if zoom != 1.0:
                    xf = QTransform()
                    xf.scale(zoom, zoom)
                    brush.setTransform(xf)
                painter.save()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(brush)
                painter.drawRect(border_rect)
                painter.restore()
                return
        # Fallback / colour mode
        painter.fillRect(border_rect, config.border_fill_color)

    def paint(
        self,
        painter: QPainter,
        viewport_rect: QRectF,
        layout: Layout,
        config: HexGridConfig,
        dot_overrides: dict | None = None,
        coord_overrides: dict | None = None,
        hidden_hexes: set | None = None,
        hidden_coord_hexes: set | None = None,
    ) -> None:
        visible_hexes = self._get_visible_hexes(viewport_rect, layout, config)

        # Border outline (fill is drawn earlier via paint_border_fill)
        if config.show_border:
            self._draw_border(painter, layout, config)

        # Grid lines — use offscreen buffer when opacity < 100% to prevent
        # alpha accumulation on shared hex edges (drawn twice by adjacent hexes).
        grid_op = config.grid_opacity / 100.0
        if grid_op > 0.0:
            def _draw_grid(p: QPainter) -> None:
                if config.grid_style == "crossings":
                    self._draw_hex_crossings(
                        p, visible_hexes, layout, config, hidden_hexes,
                    )
                else:
                    self._draw_hex_outlines(
                        p, visible_hexes, layout, config, hidden_hexes,
                    )

            if grid_op < 1.0:
                self._paint_buffered(painter, grid_op, _draw_grid)
            else:
                _draw_grid(painter)

        # Megahexes (own opacity, independent of grid lines)
        if config.megahex_enabled:
            mega_op = config.megahex_opacity / 100.0
            if mega_op > 0.0:
                def _draw_mega(p: QPainter) -> None:
                    self._draw_megahexes(p, visible_hexes, layout, config)

                if mega_op < 1.0:
                    self._paint_buffered(painter, mega_op, _draw_mega)
                else:
                    _draw_mega(painter)

        # Hide Hex marks suppress the dot + coord for individual hexes.
        if hidden_hexes:
            drawable_hexes = [h for h in visible_hexes if h not in hidden_hexes]
        else:
            drawable_hexes = visible_hexes

        # Center dots (one per hex center — no overlap, but buffer keeps
        # consistency if outline + fill dots would stack)
        if config.show_center_dots:
            dot_op = config.center_dot_opacity / 100.0
            if dot_op > 0.0:
                def _draw_dots(p: QPainter) -> None:
                    self._draw_center_dots(p, drawable_hexes, layout, config, dot_overrides)

                if dot_op < 1.0:
                    self._paint_buffered(painter, dot_op, _draw_dots)
                else:
                    _draw_dots(painter)

        # Coordinates — additionally filter out hexes with "hide coord only"
        # marks (these keep their dot visible but suppress just the label).
        if config.show_coordinates:
            if hidden_coord_hexes:
                coord_hexes = [
                    h for h in drawable_hexes if h not in hidden_coord_hexes
                ]
            else:
                coord_hexes = drawable_hexes
            coord_op = config.coord_opacity / 100.0
            if coord_op > 0.0:
                def _draw_coords(p: QPainter) -> None:
                    self._draw_coordinates(p, coord_hexes, layout, config, coord_overrides)

                if coord_op < 1.0:
                    self._paint_buffered(painter, coord_op, _draw_coords)
                else:
                    _draw_coords(painter)

    @staticmethod
    def _paint_buffered(
        painter: QPainter,
        opacity: float,
        callback,
    ) -> None:
        """Render *callback* into an offscreen buffer, then composite at *opacity*.

        This avoids alpha accumulation when overlapping geometry (e.g. shared
        hex edges) would be drawn more than once.
        """
        device = painter.device()
        buf = QImage(device.width(), device.height(),
                     QImage.Format.Format_ARGB32_Premultiplied)
        buf.fill(Qt.GlobalColor.transparent)

        bp = QPainter(buf)
        bp.setRenderHints(painter.renderHints())
        bp.setTransform(painter.transform())
        if painter.hasClipping():
            bp.setClipPath(painter.clipPath())
        callback(bp)
        bp.end()

        base_op = painter.opacity()
        painter.save()
        painter.resetTransform()
        painter.setOpacity(base_op * opacity)
        painter.drawImage(0, 0, buf)
        painter.restore()

    def _get_visible_hexes(
        self,
        viewport_rect: QRectF,
        layout: Layout,
        config: HexGridConfig,
    ) -> list[Hex]:
        """Determine which hexes are visible in the viewport."""
        corners = [
            viewport_rect.topLeft(),
            viewport_rect.topRight(),
            viewport_rect.bottomLeft(),
            viewport_rect.bottomRight(),
        ]

        hex_coords = [
            pixel_to_hex(layout, c.x(), c.y()) for c in corners
        ]

        min_q = min(h.q for h in hex_coords) - 2
        max_q = max(h.q for h in hex_coords) + 2
        min_r = min(h.r for h in hex_coords) - 2
        max_r = max(h.r for h in hex_coords) + 2

        # L04: clamp iteration range to grid size to prevent huge loops at low zoom
        _grid_max = config.width + config.height + 4
        min_q = max(min_q, -_grid_max)
        max_q = min(max_q, _grid_max)
        min_r = max(min_r, -_grid_max)
        max_r = min(max_r, _grid_max)

        visible = []
        for r in range(min_r, max_r + 1):
            for q in range(min_q, max_q + 1):
                h = Hex(q, r)
                # Use config.is_valid_hex so staggered-edge extras are included.
                if config.is_valid_hex(h):
                    visible.append(h)

        return visible

    def _draw_hex_outlines(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
        hidden_hexes: set | None = None,
    ) -> None:
        pen = QPen(config.edge_color, config.line_width)
        painter.setPen(pen)
        painter.setBrush(QColor(0, 0, 0, 0))

        if not hidden_hexes:
            # Fast path: no hidden hexes, draw each polygon whole.
            for h in hexes:
                corners = hex_corners(layout, h)
                polygon = QPolygonF([QPointF(x, y) for x, y in corners])
                painter.drawPolygon(polygon)
            return

        # Hide Hex: a hex grid edge is suppressed ONLY when BOTH adjacent
        # hexes are hidden.  A shared edge between a hidden and a visible
        # hex stays visible so the surviving hex keeps a complete outline
        # (no gap in the grid at the border of the hidden area).
        is_flat = layout.orientation.start_angle == 0.0
        drawn: set[frozenset] = set()
        for h in hexes:
            if h in hidden_hexes:
                continue
            corners = hex_corners(layout, h)
            for d in range(6):
                nb = hex_neighbor(h, d)
                # Deduplicate: each shared edge is drawn once.
                edge_key = frozenset(((h.q, h.r), (nb.q, nb.r)))
                if edge_key in drawn:
                    continue
                drawn.add(edge_key)
                ci = (-d) % 6 if is_flat else (d - 1) % 6
                ax, ay = corners[ci]
                bx, by = corners[(ci + 1) % 6]
                painter.drawLine(QPointF(ax, ay), QPointF(bx, by))

    def _draw_hex_crossings(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
        hidden_hexes: set | None = None,
    ) -> None:
        """Draw only vertex marks where hexes meet (no full edge lines).

        With Hide-Hex: skip the hidden hex entirely (no stubs along its
        edges).  But VISIBLE hexes still draw all their stubs — a shared
        edge between a visible and a hidden hex keeps its crossing marks
        on the visible side, so hiding does not punch a hole in the
        surviving hex's grid overlay.
        """
        pen = QPen(config.edge_color, config.line_width)
        painter.setPen(pen)

        frac = 0.25  # Draw 25% of each edge from the vertex
        hidden = hidden_hexes or set()

        for h in hexes:
            if h in hidden:
                continue
            corners = hex_corners(layout, h)
            n = len(corners)
            for i in range(n):
                cx, cy = corners[i]
                nx, ny = corners[(i + 1) % n]
                painter.drawLine(
                    QPointF(cx, cy),
                    QPointF(cx + (nx - cx) * frac, cy + (ny - cy) * frac),
                )

    def _draw_center_dots(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
        dot_overrides: dict | None = None,
    ) -> None:
        # Outline pass (larger dot behind the fill dot)
        if config.center_dot_outline:
            outline_size = config.center_dot_size + config.center_dot_outline_width * 2
            outline_pen = QPen(config.center_dot_outline_color, outline_size)
            outline_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(outline_pen)
            for h in hexes:
                cx, cy = hex_to_pixel(layout, h)
                painter.drawPoint(QPointF(cx, cy))

        # Fill dots - use override color per hex if available
        if dot_overrides:
            default_pen = QPen(config.center_dot_color, config.center_dot_size)
            default_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            for h in hexes:
                override = dot_overrides.get(h)
                if override is not None:
                    pen = QPen(override, config.center_dot_size)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(pen)
                else:
                    painter.setPen(default_pen)
                cx, cy = hex_to_pixel(layout, h)
                painter.drawPoint(QPointF(cx, cy))
        else:
            pen = QPen(config.center_dot_color, config.center_dot_size)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            for h in hexes:
                cx, cy = hex_to_pixel(layout, h)
                painter.drawPoint(QPointF(cx, cy))

    def _draw_coordinates(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
        coord_overrides: dict | None = None,
    ) -> None:
        from PySide6.QtGui import QFontMetricsF, QPainterPath
        font = QFont("Arial", 8)
        font.setPixelSize(max(6, int(config.hex_size * config.coord_font_scale / 100.0)))
        painter.setFont(font)
        default_pen = QPen(config.edge_color)
        painter.setPen(default_pen)

        x_offset = config.coord_offset_x * config.hex_size
        y_offset = config.coord_offset_y * config.hex_size
        rotation = int(config.coord_rotation) % 360

        # Stroke parameters (same for every label this pass).
        stroke_enabled = bool(getattr(config, "coord_stroke_enabled", False))
        stroke_color = getattr(config, "coord_stroke_color", QColor(255, 255, 255))
        stroke_width = float(getattr(config, "coord_stroke_width", 2.0))
        stroke_pen: QPen | None = None
        if stroke_enabled and stroke_width > 0:
            stroke_pen = QPen(stroke_color, stroke_width)
            stroke_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            stroke_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        fm = QFontMetricsF(font)

        def _draw_label_at_rect(rect: QRectF, text: str,
                                fill_color: QColor, align) -> None:
            """Draw the label, with an optional stroke around the glyph path.

            Falls back to plain ``drawText`` when stroking is disabled so the
            unchanged behaviour stays cheap (stroking via QPainterPath is
            more expensive than drawText).
            """
            if not stroke_pen:
                painter.drawText(rect, int(align), text)
                return
            # Compute the text baseline position from the rect + alignment
            # so the path matches what drawText would have produced.
            tw = fm.horizontalAdvance(text)
            th = fm.ascent() + fm.descent()
            x_align = align & Qt.AlignmentFlag.AlignHorizontal_Mask
            y_align = align & Qt.AlignmentFlag.AlignVertical_Mask
            if x_align == Qt.AlignmentFlag.AlignHCenter:
                tx = rect.x() + (rect.width() - tw) * 0.5
            elif x_align == Qt.AlignmentFlag.AlignRight:
                tx = rect.right() - tw
            else:
                tx = rect.x()
            if y_align == Qt.AlignmentFlag.AlignBottom:
                baseline_y = rect.bottom() - fm.descent()
            elif y_align == Qt.AlignmentFlag.AlignVCenter:
                baseline_y = rect.y() + (rect.height() + th) * 0.5 - fm.descent()
            else:  # AlignTop (default)
                baseline_y = rect.y() + fm.ascent()
            path = QPainterPath()
            path.addText(float(tx), float(baseline_y), font, text)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.strokePath(path, stroke_pen)
            painter.fillPath(path, fill_color)
            painter.restore()

        for h in hexes:
            # Per-hex coordinate color override
            if coord_overrides:
                override = coord_overrides.get(h)
                fill_color = override if override is not None else config.edge_color
            else:
                fill_color = config.edge_color
            painter.setPen(QPen(fill_color))

            cx, cy = hex_to_pixel(layout, h)
            col, row = axial_to_offset(h, config.first_row_offset, config.orientation)
            label = config.format_coordinate(col, row)

            if config.coord_position == "bottom":
                base_dy = config.hex_size * 0.30 + y_offset
                alignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom
            else:
                base_dy = -config.hex_size * 0.55 + y_offset
                alignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop

            base_dx = x_offset
            # Rotate the label around the hex center.  All offsets are kept
            # consistent: offset_x stays "right" and offset_y stays "down" from
            # the user's point of view regardless of rotation (they shift the
            # text in the rotated frame).
            if rotation == 0:
                text_rect = QRectF(
                    cx - config.hex_size * 0.5 + base_dx,
                    cy + base_dy,
                    config.hex_size,
                    config.hex_size * 0.3,
                )
                _draw_label_at_rect(text_rect, label, fill_color, alignment)
            else:
                painter.save()
                painter.translate(cx, cy)
                painter.rotate(rotation)
                text_rect = QRectF(
                    -config.hex_size * 0.5 + base_dx,
                    base_dy,
                    config.hex_size,
                    config.hex_size * 0.3,
                )
                _draw_label_at_rect(text_rect, label, fill_color, alignment)
                painter.restore()

    @staticmethod
    def _megahex_center_of(h: Hex, radius: int, offset_q: int, offset_r: int) -> tuple[int, int]:
        """Return the megahex center (q, r) that hex h belongs to.

        Uses the Eisenstein lattice for proper hexagonal tiling.
        Basis vectors: v1 = (R+1, R), v2 = (-R, 2R+1)
        This produces N = 3R^2 + 3R + 1 hexes per cell with uniform,
        non-tilted hexagonal groupings.
        """
        R = radius
        N = 3 * R * R + 3 * R + 1
        hq = h.q - offset_q
        hr = h.r - offset_r

        # Fractional lattice coordinates
        m_f = ((2 * R + 1) * hq + R * hr) / N
        n_f = ((R + 1) * hr - R * hq) / N
        m0 = round(m_f)
        n0 = round(n_f)

        # Check 7 nearest lattice points and pick closest by hex distance
        best_dist = 999999
        best = (0, 0)

        for dm, dn in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1)):
            m = m0 + dm
            n = n0 + dn
            cq = m * (R + 1) - n * R + offset_q
            cr = m * R + n * (2 * R + 1) + offset_r
            dq = abs(h.q - cq)
            dr = abs(h.r - cr)
            ds = abs((-h.q - h.r) - (-cq - cr))
            dist = (dq + dr + ds) // 2
            if dist < best_dist or (dist == best_dist and (cq, cr) < best):
                best_dist = dist
                best = (cq, cr)

        return best

    def _draw_megahexes(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
    ) -> None:
        """Draw megahex overlay (thick borders between clusters or geometric hexagons)."""
        R = config.megahex_radius
        off_q = config.megahex_offset_q
        off_r = config.megahex_offset_r

        # Non-cosmetic pen: width scales with the map so it looks correct
        # in both the main canvas and the minimap.
        pen_width = config.megahex_width * layout.size_x / 50.0
        pen = QPen(config.megahex_color, pen_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QColor(0, 0, 0, 0))

        # Clip to the actual hex grid outline so megahex lines (including
        # rounded pen caps) never extend outside the outer edges of the grid.
        # IntersectClip preserves any existing clip (e.g. half-hex rect).
        painter.save()
        painter.setClipPath(
            config.get_grid_clip_path(), Qt.ClipOperation.IntersectClip
        )

        if config.megahex_mode == "geometric":
            step = 2 * R + 1
            self._draw_megahexes_geometric(painter, hexes, layout, config, step, off_q, off_r)
        else:
            self._draw_megahexes_edges(painter, hexes, layout, config, R, off_q, off_r)

        painter.restore()

    def _draw_megahexes_edges(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
        radius: int,
        off_q: int,
        off_r: int,
    ) -> None:
        """Draw megahex boundaries along hex edges."""
        is_flat = config.orientation == "flat"
        drawn_edges: set[tuple[tuple[float, float], tuple[float, float]]] = set()

        for h in hexes:
            center_h = self._megahex_center_of(h, radius, off_q, off_r)
            corners_h = hex_corners(layout, h)

            for direction in range(6):
                nb = hex_neighbor(h, direction)
                center_nb = self._megahex_center_of(nb, radius, off_q, off_r)

                if center_h == center_nb:
                    continue

                # Map direction to the correct shared edge corners.  Use the
                # SAME mapping as hex_math.hex_edge_vertices so megahex
                # boundary lines land on the exact edges all other layers
                # paint along.
                #   For flat-top:   ci = (-direction) % 6
                #   For pointy-top: ci = (direction - 1) % 6
                ci = (-direction) % 6 if is_flat else (direction - 1) % 6
                p1 = corners_h[ci]
                p2 = corners_h[(ci + 1) % 6]

                # Deduplicate (round to avoid float comparison issues)
                edge_key = (
                    (round(p1[0], 1), round(p1[1], 1)),
                    (round(p2[0], 1), round(p2[1], 1)),
                )
                rev_key = (edge_key[1], edge_key[0])
                if edge_key in drawn_edges or rev_key in drawn_edges:
                    continue
                drawn_edges.add(edge_key)

                painter.drawLine(QPointF(p1[0], p1[1]), QPointF(p2[0], p2[1]))

    def _draw_megahexes_geometric(
        self,
        painter: QPainter,
        hexes: list[Hex],
        layout: Layout,
        config: HexGridConfig,
        step: int,
        off_q: int,
        off_r: int,
    ) -> None:
        """Draw perfect hexagons at megahex center positions.

        Uses axial supergrid for center positions. Each mega-hexagon has
        vertex radius = step * hex_size, which makes adjacent mega-hexagons
        share edges and tile the plane perfectly.
        Clipping to the grid boundary is handled by the caller (_draw_megahexes).
        """
        # Collect megahex centers from visible hexes using simple axial grid,
        # then expand to include neighbor centers so that megahexes at the
        # grid edge are drawn fully.
        core_centers: set[tuple[int, int]] = set()
        for h in hexes:
            aq = h.q - off_q
            ar = h.r - off_r
            a0 = round(aq / step)
            b0 = round(ar / step)
            core_centers.add((a0 * step + off_q, b0 * step + off_r))

        centers: set[tuple[int, int]] = set()
        for cq, cr in core_centers:
            for dq, dr in ((0, 0), (step, 0), (-step, 0), (0, step),
                           (0, -step), (step, -step), (-step, step)):
                centers.add((cq + dq, cr + dr))

        for cq, cr in centers:
            center_hex = Hex(cq, cr)
            cx, cy = hex_to_pixel(layout, center_hex)

            # hex_corner_offset returns (size * cos(angle), size * sin(angle)).
            # Multiplying by step gives the correct mega-hex vertex positions
            # so that adjacent mega-hexes touch edge-to-edge.
            points = []
            for i in range(6):
                ox, oy = hex_corner_offset(layout, i)
                points.append(QPointF(cx + ox * step, cy + oy * step))

            polygon = QPolygonF(points)
            painter.drawPolygon(polygon)

    def _draw_border(
        self,
        painter: QPainter,
        layout: Layout,
        config: HexGridConfig,
    ) -> None:
        bounds = config.get_map_pixel_bounds()
        if bounds.isEmpty():
            return

        margin = config.border_margin * MM_TO_PX
        border_rect = bounds.adjusted(-margin, -margin, margin, margin)

        pen = QPen(config.border_color, max(config.line_width, 2.0))
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QColor(0, 0, 0, 0))
        painter.drawRect(border_rect)
