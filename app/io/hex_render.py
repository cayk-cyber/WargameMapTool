"""Render an isolated group of hexes (1 or 2) into a QImage.

Used by the Terrain Overview feature.  Renders all visible map layers
composited together, then clips the result to the union polygon of the
selected hex(es) so only the hex shape is filled (transparent corners).
"""

from __future__ import annotations

import copy

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF

from app.hex.hex_math import Hex, hex_corners
from app.io.export import _paint_map
from app.models.project import Project


def _hex_union_path(project: Project, hexes: list[Hex]) -> tuple[QPainterPath, QRectF]:
    """Build a QPainterPath for the union of the given hex polygons.

    Returns the path (in world coordinates) and its bounding rect.
    """
    layout = project.grid_config.create_layout()
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    for h in hexes:
        corners = hex_corners(layout, h)
        poly = QPolygonF([QPointF(x, y) for x, y in corners])
        path.addPolygon(poly)
        for x, y in corners:
            if x < min_x:
                min_x = x
            if y < min_y:
                min_y = y
            if x > max_x:
                max_x = x
            if y > max_y:
                max_y = y
    bounds = QRectF(min_x, min_y, max_x - min_x, max_y - min_y)
    return path, bounds


def render_hex_group(
    project: Project,
    hexes: list[Hex],
    scale: float = 1.0,
    transparent_bg: bool = True,
    show_border_outline: bool = True,
) -> QImage | None:
    """Render one or two adjacent hexes as an isolated composite image.

    Args:
        project: The current project.
        hexes: The hex(es) to render (list of length 1 or 2).
        scale: Output pixel scale multiplier (1.0 = 1 world px = 1 image px).
        transparent_bg: Fill outside hex polygon with transparency (True) or
                        the canvas background color (False).
        show_border_outline: Draw a thin black outline along the hex polygon
                             border after rendering.

    Returns a QImage in ARGB32_Premultiplied format, or None if the hex list
    is empty or the resulting image would be zero-sized.
    """
    if not hexes:
        return None

    clip_path, bounds = _hex_union_path(project, hexes)
    if bounds.isEmpty():
        return None

    w = max(1, int(round(bounds.width() * scale)))
    h = max(1, int(round(bounds.height() * scale)))

    image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    if transparent_bg:
        image.fill(Qt.GlobalColor.transparent)
    else:
        image.fill(project.grid_config.canvas_bg_color)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.translate(-bounds.x() * scale, -bounds.y() * scale)
    painter.scale(scale, scale)

    # Global clip to the union polygon so all layer output is confined
    # to the hex shape (transparent corners in bounding box).
    painter.setClipPath(clip_path)

    # Build a render config that disables the canvas-level border/border-fill,
    # which would look wrong inside a per-hex thumbnail.  Grid, dots and
    # coordinates are kept as configured by the user.
    render_config = copy.copy(project.grid_config)
    render_config.edge_color = QColor(project.grid_config.edge_color)
    render_config.center_dot_color = QColor(project.grid_config.center_dot_color)
    render_config.border_color = QColor(project.grid_config.border_color)
    render_config.border_fill_color = QColor(project.grid_config.border_fill_color)
    render_config.center_dot_outline_color = QColor(
        project.grid_config.center_dot_outline_color
    )
    render_config.global_lighting_color = QColor(
        project.grid_config.global_lighting_color
    )
    render_config.show_border = False
    render_config.border_fill = False
    # Override the grid clip path used by _paint_map for layers with
    # clip_to_grid=True.  Without this, those layers would clip to the FULL
    # grid polygon (making neighbor-hex content visible inside our render).
    # We inject our tight per-hex clip via the cached-clip-path fields.
    render_config._cached_grid_clip_path = clip_path
    render_config._clip_path_cache_key = render_config._clip_path_key()

    _paint_map(painter, project, bounds, render_config, single_layer_id=None)

    # Border outline (drawn on top, inside the clip so it hugs the hex shape).
    if show_border_outline:
        pen = painter.pen()
        pen.setColor(QColor(0, 0, 0))
        pen.setWidthF(max(1.0, project.grid_config.line_width * 1.5))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(clip_path)

    painter.end()
    return image
