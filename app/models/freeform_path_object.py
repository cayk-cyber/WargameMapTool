"""Freeform path object data class - a freehand-drawn path in world space."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from PySide6.QtCore import QRectF


@dataclass
class FreeformPathObject:
    """Represents a freeform path drawn by mouse input."""

    # Path geometry: list of world-space points
    points: list[tuple[float, float]] = field(default_factory=list)

    # Smoothness used when creating (stored for reference)
    smoothness: float = 0.5

    # Foreground path
    color: str = "#000000"
    width: float = 3.0
    line_type: str = "solid"  # "solid", "dashed", "dotted"
    dash_length: float = 6.0
    gap_length: float = 4.0
    dash_cap: str = "flat"  # "flat", "round", "square"

    # Foreground texture (overrides color when non-empty)
    texture_id: str = ""  # Empty = solid color, non-empty = use texture
    texture_zoom: float = 1.0
    texture_rotation: float = 0.0

    # Background path (drawn underneath as wider second layer)
    bg_enabled: bool = False
    bg_color: str = "#000000"
    bg_width: float = 6.0
    bg_line_type: str = "solid"
    bg_dash_length: float = 6.0
    bg_gap_length: float = 4.0
    bg_dash_cap: str = "flat"  # "flat", "round", "square"

    # Background texture (overrides bg_color when non-empty)
    bg_texture_id: str = ""
    bg_texture_zoom: float = 1.0
    bg_texture_rotation: float = 0.0

    # Second background path (drawn UNDERNEATH bg1 — typically a wider,
    # darker outer rim).  Enabled by the "Number of Paths" dropdown in
    # the tool options (1 = off, 2 = on).  Mirrors the bg1 option set.
    bg2_enabled: bool = False
    bg2_color: str = "#000000"
    bg2_width: float = 9.0
    bg2_line_type: str = "solid"
    bg2_dash_length: float = 6.0
    bg2_gap_length: float = 4.0
    bg2_dash_cap: str = "flat"
    bg2_texture_id: str = ""
    bg2_texture_zoom: float = 1.0
    bg2_texture_rotation: float = 0.0
    bg2_opacity: float = 1.0
    bg2_hardness: float = 1.0

    # Third background path (drawn UNDERNEATH bg2 — typically an even
    # wider, darker outermost rim).  Enabled by the "Number of Paths"
    # dropdown (3 = on).  Mirrors the bg1 / bg2 option sets.
    bg3_enabled: bool = False
    bg3_color: str = "#000000"
    bg3_width: float = 12.0
    bg3_line_type: str = "solid"
    bg3_dash_length: float = 6.0
    bg3_gap_length: float = 4.0
    bg3_dash_cap: str = "flat"
    bg3_texture_id: str = ""
    bg3_texture_zoom: float = 1.0
    bg3_texture_rotation: float = 0.0
    bg3_opacity: float = 1.0
    bg3_hardness: float = 1.0

    # Opacity (0.0 = transparent, 1.0 = opaque)
    opacity: float = 1.0      # foreground / main path
    bg_opacity: float = 1.0   # background path

    # Ring-mode flags: when True the background path is rendered as a ring
    # (bg stroke MINUS the main-line footprint) so a semi-transparent main
    # line does not reveal the solid bg underneath.  Off by default.
    bg_as_ring: bool = False
    bg2_as_ring: bool = False
    bg3_as_ring: bool = False

    # Soft-edge hardness (1.0 = classic hard edge, < 1.0 = feathered halo
    # fading to transparent).  Separate for foreground and background.
    hardness: float = 1.0
    bg_hardness: float = 1.0

    # Straight-line mode: True = lineTo segments, False = Catmull-Rom splines
    straight: bool = False

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def __post_init__(self) -> None:
        # Version counter incremented on every points mutation so the layer
        # cache can use (id, _points_version) instead of tuple(points) to
        # avoid allocating a large tuple every frame.
        self._points_version: int = 0
        # BBox cache — see bbox_cache_pattern.md.  Per-frame viewport
        # culling previously allocated a Python list comprehension over
        # every point just to call min/max; now cached and only
        # recomputed when _points_version changes.
        self._bbox_cache: QRectF | None = None
        self._bbox_cache_version: int = -1

    def increment_points_version(self) -> None:
        """Increment the points version counter to invalidate the path cache."""
        self._points_version += 1

    def bounding_rect(self) -> QRectF:
        """Return the axis-aligned bounding box of the raw points.

        Cached — recomputed only when _points_version changes.  Returns
        an empty QRectF when the path has no points.

        NOTE: perfectly horizontal / vertical paths (preview straight
        lines, single-row sketches) produce width == 0 or height == 0.
        Qt's ``QRectF.intersects()`` treats zero-dim rects as empty and
        always returns False — which would hide the path from viewport
        culls.  We floor each dimension at 1.0 to match the legacy
        ``_bounding_box`` helper's behaviour.
        """
        if (self._bbox_cache is not None
                and self._bbox_cache_version == self._points_version):
            return self._bbox_cache
        if not self.points:
            self._bbox_cache = QRectF()
        else:
            xs = [p[0] for p in self.points]
            ys = [p[1] for p in self.points]
            min_x, max_x = min(xs), max(xs)
            min_y, max_y = min(ys), max(ys)
            self._bbox_cache = QRectF(
                min_x, min_y,
                max(max_x - min_x, 1.0),
                max(max_y - min_y, 1.0),
            )
        self._bbox_cache_version = self._points_version
        return self._bbox_cache

    def serialize(self) -> dict:
        data = {
            "id": self.id,
            "points": [[round(x, 2), round(y, 2)] for x, y in self.points],
            "color": self.color,
            "width": self.width,
        }
        if self.smoothness != 0.5:
            data["smoothness"] = self.smoothness
        if self.line_type != "solid":
            data["line_type"] = self.line_type
            if self.line_type == "dashed":
                data["dash_length"] = self.dash_length
            data["gap_length"] = self.gap_length
            if self.dash_cap != "flat":
                data["dash_cap"] = self.dash_cap
        if self.texture_id:
            data["texture_id"] = self.texture_id
            if self.texture_zoom != 1.0:
                data["texture_zoom"] = self.texture_zoom
            if self.texture_rotation != 0.0:
                data["texture_rotation"] = self.texture_rotation
        if self.bg_enabled:
            data["bg_enabled"] = True
            data["bg_color"] = self.bg_color
            data["bg_width"] = self.bg_width
            if self.bg_line_type != "solid":
                data["bg_line_type"] = self.bg_line_type
                if self.bg_line_type == "dashed":
                    data["bg_dash_length"] = self.bg_dash_length
                data["bg_gap_length"] = self.bg_gap_length
                if self.bg_dash_cap != "flat":
                    data["bg_dash_cap"] = self.bg_dash_cap
            if self.bg_texture_id:
                data["bg_texture_id"] = self.bg_texture_id
                if self.bg_texture_zoom != 1.0:
                    data["bg_texture_zoom"] = self.bg_texture_zoom
                if self.bg_texture_rotation != 0.0:
                    data["bg_texture_rotation"] = self.bg_texture_rotation
        if self.bg2_enabled:
            data["bg2_enabled"] = True
            data["bg2_color"] = self.bg2_color
            data["bg2_width"] = self.bg2_width
            if self.bg2_line_type != "solid":
                data["bg2_line_type"] = self.bg2_line_type
                if self.bg2_line_type == "dashed":
                    data["bg2_dash_length"] = self.bg2_dash_length
                data["bg2_gap_length"] = self.bg2_gap_length
                if self.bg2_dash_cap != "flat":
                    data["bg2_dash_cap"] = self.bg2_dash_cap
            if self.bg2_texture_id:
                data["bg2_texture_id"] = self.bg2_texture_id
                if self.bg2_texture_zoom != 1.0:
                    data["bg2_texture_zoom"] = self.bg2_texture_zoom
                if self.bg2_texture_rotation != 0.0:
                    data["bg2_texture_rotation"] = self.bg2_texture_rotation
            if self.bg2_opacity != 1.0:
                data["bg2_opacity"] = self.bg2_opacity
            if self.bg2_hardness != 1.0:
                data["bg2_hardness"] = self.bg2_hardness
        if self.bg3_enabled:
            data["bg3_enabled"] = True
            data["bg3_color"] = self.bg3_color
            data["bg3_width"] = self.bg3_width
            if self.bg3_line_type != "solid":
                data["bg3_line_type"] = self.bg3_line_type
                if self.bg3_line_type == "dashed":
                    data["bg3_dash_length"] = self.bg3_dash_length
                data["bg3_gap_length"] = self.bg3_gap_length
                if self.bg3_dash_cap != "flat":
                    data["bg3_dash_cap"] = self.bg3_dash_cap
            if self.bg3_texture_id:
                data["bg3_texture_id"] = self.bg3_texture_id
                if self.bg3_texture_zoom != 1.0:
                    data["bg3_texture_zoom"] = self.bg3_texture_zoom
                if self.bg3_texture_rotation != 0.0:
                    data["bg3_texture_rotation"] = self.bg3_texture_rotation
            if self.bg3_opacity != 1.0:
                data["bg3_opacity"] = self.bg3_opacity
            if self.bg3_hardness != 1.0:
                data["bg3_hardness"] = self.bg3_hardness
        if self.opacity != 1.0:
            data["opacity"] = self.opacity
        if self.bg_opacity != 1.0:
            data["bg_opacity"] = self.bg_opacity
        if self.bg_as_ring:
            data["bg_as_ring"] = True
        if self.bg2_as_ring:
            data["bg2_as_ring"] = True
        if self.bg3_as_ring:
            data["bg3_as_ring"] = True
        if self.hardness != 1.0:
            data["hardness"] = self.hardness
        if self.bg_hardness != 1.0:
            data["bg_hardness"] = self.bg_hardness
        if self.straight:
            data["straight"] = True
        return data

    @classmethod
    def deserialize(cls, data: dict) -> FreeformPathObject:
        raw_points = data.get("points", [])
        points = [(p[0], p[1]) for p in raw_points if len(p) >= 2]  # M17: guard against corrupt point data

        return cls(
            id=data.get("id", uuid.uuid4().hex[:8]),
            points=points,
            smoothness=data.get("smoothness", 0.5),
            color=data.get("color", "#000000"),
            width=data.get("width", 3.0),
            line_type=data.get("line_type", "solid"),
            dash_length=data.get("dash_length", 6.0),
            gap_length=data.get("gap_length", 4.0),
            dash_cap=data.get("dash_cap", "flat"),
            texture_id=data.get("texture_id", ""),
            texture_zoom=data.get("texture_zoom", 1.0),
            texture_rotation=data.get("texture_rotation", 0.0),
            bg_enabled=data.get("bg_enabled", False),
            bg_color=data.get("bg_color", "#000000"),
            bg_width=data.get("bg_width", 6.0),
            bg_line_type=data.get("bg_line_type", "solid"),
            bg_dash_length=data.get("bg_dash_length", 6.0),
            bg_gap_length=data.get("bg_gap_length", 4.0),
            bg_dash_cap=data.get("bg_dash_cap", "flat"),
            bg_texture_id=data.get("bg_texture_id", ""),
            bg_texture_zoom=data.get("bg_texture_zoom", 1.0),
            bg_texture_rotation=data.get("bg_texture_rotation", 0.0),
            bg2_enabled=data.get("bg2_enabled", False),
            bg2_color=data.get("bg2_color", "#000000"),
            bg2_width=data.get("bg2_width", 9.0),
            bg2_line_type=data.get("bg2_line_type", "solid"),
            bg2_dash_length=data.get("bg2_dash_length", 6.0),
            bg2_gap_length=data.get("bg2_gap_length", 4.0),
            bg2_dash_cap=data.get("bg2_dash_cap", "flat"),
            bg2_texture_id=data.get("bg2_texture_id", ""),
            bg2_texture_zoom=data.get("bg2_texture_zoom", 1.0),
            bg2_texture_rotation=data.get("bg2_texture_rotation", 0.0),
            bg2_opacity=data.get("bg2_opacity", 1.0),
            bg2_hardness=data.get("bg2_hardness", 1.0),
            bg3_enabled=data.get("bg3_enabled", False),
            bg3_color=data.get("bg3_color", "#000000"),
            bg3_width=data.get("bg3_width", 12.0),
            bg3_line_type=data.get("bg3_line_type", "solid"),
            bg3_dash_length=data.get("bg3_dash_length", 6.0),
            bg3_gap_length=data.get("bg3_gap_length", 4.0),
            bg3_dash_cap=data.get("bg3_dash_cap", "flat"),
            bg3_texture_id=data.get("bg3_texture_id", ""),
            bg3_texture_zoom=data.get("bg3_texture_zoom", 1.0),
            bg3_texture_rotation=data.get("bg3_texture_rotation", 0.0),
            bg3_opacity=data.get("bg3_opacity", 1.0),
            bg3_hardness=data.get("bg3_hardness", 1.0),
            opacity=data.get("opacity", 1.0),
            bg_opacity=data.get("bg_opacity", 1.0),
            bg_as_ring=bool(data.get("bg_as_ring", False)),
            bg2_as_ring=bool(data.get("bg2_as_ring", False)),
            bg3_as_ring=bool(data.get("bg3_as_ring", False)),
            hardness=data.get("hardness", 1.0),
            bg_hardness=data.get("bg_hardness", 1.0),
            straight=data.get("straight", False),
        )
