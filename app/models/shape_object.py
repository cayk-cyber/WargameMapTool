"""Shape object data class - a freehand-drawn filled shape in world space."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class ShapeObject:
    """Represents a freehand-drawn filled polygon shape."""

    # Shape geometry: closed polygon in world-space points
    points: list[tuple[float, float]] = field(default_factory=list)

    # Smoothness used when creating (stored for reference/edit)
    smoothness: float = 0.5

    # Fill
    fill_color: str = "#3399ff"
    fill_texture_id: str = ""
    fill_texture_zoom: float = 1.0
    fill_texture_rotation: float = 0.0
    fill_opacity: float = 1.0

    # Outline (optional, drawn on top of fill)
    outline_enabled: bool = True
    outline_color: str = "#000000"
    outline_width: float = 2.0
    outline_texture_id: str = ""
    outline_texture_zoom: float = 1.0
    outline_texture_rotation: float = 0.0

    # Overall object opacity
    opacity: float = 1.0

    # Outer-edge hardness: 1.0 = crisp edge (fastest, default), lower
    # values carve a feathered band INWARD from the fill silhouette for
    # a soft airbrushed falloff — same semantics as the Grunge hardness.
    # Applied only to the fill (not the outline).
    hardness: float = 1.0

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def __post_init__(self) -> None:
        # Version counter incremented on every points mutation so the layer
        # cache can use (id, _points_version) instead of comparing full lists.
        self._points_version: int = 0

    def increment_points_version(self) -> None:
        """Increment the points version counter to invalidate the path cache."""
        self._points_version += 1

    def serialize(self) -> dict:
        data: dict = {
            "id": self.id,
            "points": [[round(x, 2), round(y, 2)] for x, y in self.points],
        }
        if self.smoothness != 0.5:
            data["smoothness"] = self.smoothness
        if self.fill_texture_id:
            data["fill_texture_id"] = self.fill_texture_id
            if self.fill_texture_zoom != 1.0:
                data["fill_texture_zoom"] = self.fill_texture_zoom
            if self.fill_texture_rotation != 0.0:
                data["fill_texture_rotation"] = self.fill_texture_rotation
        else:
            data["fill_color"] = self.fill_color
        if self.fill_opacity != 1.0:
            data["fill_opacity"] = round(self.fill_opacity, 2)
        if self.outline_enabled:
            data["outline_enabled"] = True
            if self.outline_texture_id:
                data["outline_texture_id"] = self.outline_texture_id
                if self.outline_texture_zoom != 1.0:
                    data["outline_texture_zoom"] = self.outline_texture_zoom
                if self.outline_texture_rotation != 0.0:
                    data["outline_texture_rotation"] = self.outline_texture_rotation
            else:
                data["outline_color"] = self.outline_color
            data["outline_width"] = self.outline_width
        if self.opacity != 1.0:
            data["opacity"] = round(self.opacity, 2)
        if self.hardness != 1.0:
            data["hardness"] = round(self.hardness, 3)
        return data

    @classmethod
    def deserialize(cls, data: dict) -> ShapeObject:
        raw_points = data.get("points", [])
        points = [(p[0], p[1]) for p in raw_points if len(p) >= 2]
        return cls(
            id=data.get("id", uuid.uuid4().hex[:8]),
            points=points,
            smoothness=data.get("smoothness", 0.5),
            fill_color=data.get("fill_color", "#3399ff"),
            fill_texture_id=data.get("fill_texture_id", ""),
            fill_texture_zoom=data.get("fill_texture_zoom", 1.0),
            fill_texture_rotation=data.get("fill_texture_rotation", 0.0),
            fill_opacity=data.get("fill_opacity", 1.0),
            outline_enabled=data.get("outline_enabled", False),
            outline_color=data.get("outline_color", "#000000"),
            outline_width=data.get("outline_width", 2.0),
            outline_texture_id=data.get("outline_texture_id", ""),
            outline_texture_zoom=data.get("outline_texture_zoom", 1.0),
            outline_texture_rotation=data.get("outline_texture_rotation", 0.0),
            opacity=data.get("opacity", 1.0),
            hardness=data.get("hardness", 1.0),
        )
