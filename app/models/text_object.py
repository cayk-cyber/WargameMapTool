"""Text object data class."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QColor, QTransform


@dataclass
class TextObject:
    text: str = "Text"
    x: float = 0.0
    y: float = 0.0
    font_family: str = "Arial"
    font_size: float = 12.0  # World-space points
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: str = "#000000"
    alignment: str = "left"  # "left", "center", "right"
    opacity: float = 1.0
    rotation: float = 0.0  # Degrees
    outline: bool = False
    outline_color: str = "#ffffff"
    outline_width: float = 1.0
    # Arc-bend of the text baseline. 0.0 = straight; positive = concave down
    # (text arches "up"); negative = concave up (text arches "down").  Range
    # [-1, 1]; ±1.0 maps to a 180° arc.
    bend: float = 0.0
    over_grid: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    # ---- Caches (lazy, invalidate on any field change via _invalidate_caches)
    _bbox_cache: QRectF | None = field(default=None, repr=False, compare=False)
    _bbox_cache_key: tuple | None = field(default=None, repr=False, compare=False)
    _text_path_cache: QPainterPath | None = field(default=None, repr=False, compare=False)
    _text_path_cache_key: tuple | None = field(default=None, repr=False, compare=False)
    _local_rect_cache: QRectF | None = field(default=None, repr=False, compare=False)
    _local_rect_cache_key: tuple | None = field(default=None, repr=False, compare=False)

    def _font_key(self) -> tuple:
        """Compact key encoding every font / layout field that affects
        metrics + text path.  Used to validate the local-rect and path
        caches."""
        return (
            self.text,
            self.font_family,
            round(float(self.font_size), 3),
            self.bold, self.italic, self.underline,
            self.alignment,
            round(float(self.bend), 4),
            self.outline,
            round(float(self.outline_width), 3),
            round(float(self.rotation), 3),
        )

    def make_font(self) -> QFont:
        """Create a QFont from the object's font settings."""
        font = QFont(self.font_family)
        font.setPointSizeF(self.font_size)
        font.setBold(self.bold)
        font.setItalic(self.italic)
        font.setUnderline(self.underline)
        return font

    def _local_text_rect(self) -> QRectF:
        """Get the text bounding rect in local (unrotated) coordinates at origin.

        Cached — recomputed only when any font/layout field changes.  The
        previous implementation allocated a fresh QFont + QFontMetricsF
        PER CALL, and this method is called from both ``bounding_rect``
        (per-frame viewport cull) and ``_build_text_path`` — up to 3
        font-metrics allocations per text object per frame.
        """
        key = self._font_key()
        if (self._local_rect_cache is not None
                and self._local_rect_cache_key == key):
            return self._local_rect_cache
        font = self.make_font()
        fm = QFontMetricsF(font)
        # QFontMetrics returns rect relative to baseline; normalize
        w = fm.horizontalAdvance(self.text) if self.text else 10.0
        h = fm.height()
        # Alignment offset (x-axis)
        if self.alignment == "center":
            x_off = -w / 2
        elif self.alignment == "right":
            x_off = -w
        else:
            x_off = 0.0
        y_off = -fm.ascent()
        rect = QRectF(x_off, y_off, w, h)
        self._local_rect_cache = rect
        self._local_rect_cache_key = key
        return rect

    def bounding_rect(self) -> QRectF:
        """Get the world-space bounding rect, accounting for rotation.

        Cached — bbox includes x/y so the key covers position too.
        Previous implementation re-ran _local_text_rect (expensive font
        metrics) on every viewport-cull check per frame per object.
        """
        key = (
            self._font_key(),
            round(float(self.x), 3),
            round(float(self.y), 3),
        )
        if self._bbox_cache is not None and self._bbox_cache_key == key:
            return self._bbox_cache
        local = self._local_text_rect()
        if self.outline:
            # Expand for outline width
            ow = self.outline_width
            local = local.adjusted(-ow, -ow, ow, ow)
        if self.rotation != 0.0:
            transform = QTransform()
            transform.rotate(self.rotation)
            rotated = transform.mapRect(local)
        else:
            rotated = local
        result = QRectF(
            self.x + rotated.x(),
            self.y + rotated.y(),
            rotated.width(),
            rotated.height(),
        )
        self._bbox_cache = result
        self._bbox_cache_key = key
        return result

    def contains_point(self, world_x: float, world_y: float) -> bool:
        """Check if a world-space point is inside the bounding rect."""
        return self.bounding_rect().contains(QPointF(world_x, world_y))

    def _build_text_path(self, font: QFont) -> QPainterPath:
        """Build a QPainterPath for the text, applying arc-bend if set.

        Straight text (bend ≈ 0) is a single addText call at the alignment-
        adjusted baseline.  When bend is set, each glyph is placed along an
        arc and rotated to its tangent direction.

        Cached — bent text constructs a QPainterPath per character +
        QTransform per character, which is expensive for 20-character
        strings at 60 fps.  The cache key covers every field that
        changes the output path.
        """
        key = self._font_key()
        if (self._text_path_cache is not None
                and self._text_path_cache_key == key):
            return self._text_path_cache
        result = self._build_text_path_uncached(font)
        self._text_path_cache = result
        self._text_path_cache_key = key
        return result

    def _build_text_path_uncached(self, font: QFont) -> QPainterPath:
        """Unmemoized body of _build_text_path — kept separate so the
        cached entrypoint reads cleanly."""
        local = self._local_text_rect()
        baseline = QPointF(local.x(), local.y() + QFontMetricsF(font).ascent())

        path = QPainterPath()
        if abs(self.bend) < 1e-4 or not self.text:
            path.addText(baseline, font, self.text)
            return path

        import math
        fm = QFontMetricsF(font)
        total_w = fm.horizontalAdvance(self.text)
        if total_w < 1.0:
            path.addText(baseline, font, self.text)
            return path

        # Bend range [-1, 1]; |1| = 180° arc.
        arc_span_abs = abs(float(self.bend)) * math.pi
        radius = total_w / arc_span_abs
        sign = 1.0 if self.bend > 0 else -1.0   # +1 = arch up, -1 = arch down
        alpha = arc_span_abs / 2.0

        base_x = baseline.x()
        base_y = baseline.y()
        cx = base_x + total_w / 2.0
        # Perpendicular distance from chord to arc centre (always positive).
        d_from_chord = radius * math.cos(alpha)
        # bend > 0 (arch up) → centre BELOW the chord (Qt +y = down)
        # bend < 0 (arch down) → centre ABOVE the chord
        cy = base_y + sign * d_from_chord

        # Walk the string char-by-char along the arc.  `s` is arc length from
        # the LEFT end; chord endpoints at s=0 and s=total_w are the chord's
        # left/right extremities.
        s = 0.0
        for ch in self.text:
            w = fm.horizontalAdvance(ch)
            mid_s = s + w / 2.0
            # Angle at the character centre measured from the vertical through
            # the arc centre.  Left end at -alpha, right end at +alpha,
            # parameterised by arc length.
            char_angle = -alpha + (mid_s / radius)

            # Position on the arc.  For bend > 0 (centre below chord):
            #   px = cx + R*sin(θ),  py = cy - R*cos(θ)   (points lie ABOVE centre)
            # For bend < 0 (centre above chord): mirror vertical.
            px = cx + radius * math.sin(char_angle)
            py = cy - sign * radius * math.cos(char_angle)

            # Tangent rotation.  For bend > 0 the baseline tilts up to the
            # right at the left end, so left glyph rotates CCW in Qt coords
            # (negative tangent_deg since QPainter.rotate() is CW with Qt y-down).
            # For bend < 0 the orientation is mirrored, so flip the sign.
            tangent_deg = math.degrees(char_angle) * sign

            # Transform glyph: centred on (-w/2, 0) so its baseline centre
            # lands at (px, py) after translate + rotate.
            glyph_path = QPainterPath()
            glyph_path.addText(QPointF(-w / 2.0, 0.0), font, ch)
            t_matrix = QTransform()
            t_matrix.translate(px, py)
            t_matrix.rotate(tangent_deg)
            path.addPath(t_matrix.map(glyph_path))

            s += w
        return path

    def paint(self, painter: QPainter) -> None:
        """Render this text object. Caller should have set world transform."""
        if not self.text:
            return
        font = self.make_font()

        painter.save()
        painter.translate(self.x, self.y)
        if self.rotation != 0.0:
            painter.rotate(self.rotation)
        painter.setOpacity(self.opacity)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        path = self._build_text_path(font)

        if self.outline:
            pen = QPen(QColor(self.outline_color), self.outline_width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(QColor(self.color))
            painter.drawPath(path)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.color))
            painter.drawPath(path)

        painter.restore()

    def serialize(self) -> dict:
        data = {
            "id": self.id,
            "text": self.text,
            "x": self.x,
            "y": self.y,
            "font_family": self.font_family,
            "font_size": self.font_size,
            "color": self.color,
            "alignment": self.alignment,
            "opacity": self.opacity,
            "rotation": self.rotation,
        }
        if self.bold:
            data["bold"] = True
        if self.italic:
            data["italic"] = True
        if self.underline:
            data["underline"] = True
        if self.outline:
            data["outline"] = True
            data["outline_color"] = self.outline_color
            data["outline_width"] = self.outline_width
        if self.over_grid:
            data["over_grid"] = True
        if self.bend != 0.0:
            data["bend"] = round(self.bend, 4)
        return data

    @classmethod
    def deserialize(cls, data: dict) -> TextObject:
        return cls(
            id=data.get("id", uuid.uuid4().hex[:8]),
            text=data.get("text", "Text"),
            x=data.get("x", 0.0),
            y=data.get("y", 0.0),
            font_family=data.get("font_family", "Arial"),
            font_size=data.get("font_size", 12.0),
            bold=data.get("bold", False),
            italic=data.get("italic", False),
            underline=data.get("underline", False),
            color=data.get("color", "#000000"),
            alignment=data.get("alignment", "left"),
            opacity=data.get("opacity", 1.0),
            rotation=data.get("rotation", 0.0),
            outline=data.get("outline", False),
            outline_color=data.get("outline_color", "#ffffff"),
            outline_width=data.get("outline_width", 1.0),
            over_grid=data.get("over_grid", False),
            bend=float(data.get("bend", 0.0)),
        )
