"""Data classes for Blueprint layer: freeform paths and text labels.

Marked hexes live directly on the layer as a ``dict[Hex, str]`` and do not
need their own model class.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class BlueprintPath:
    """A freeform-drawn path in the Blueprint layer."""

    points: list[tuple[float, float]] = field(default_factory=list)
    color: str = "#1e88e5"
    width: float = 4.0
    smoothness: float = 0.5

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def __post_init__(self) -> None:
        self._points_version: int = 0

    def increment_points_version(self) -> None:
        self._points_version += 1

    def serialize(self) -> dict:
        data = {
            "id": self.id,
            "points": [[round(x, 2), round(y, 2)] for x, y in self.points],
            "color": self.color,
            "width": round(self.width, 2),
        }
        if self.smoothness != 0.5:
            data["smoothness"] = round(self.smoothness, 3)
        return data

    @classmethod
    def deserialize(cls, data: dict) -> BlueprintPath:
        raw_points = data.get("points", [])
        points = [(p[0], p[1]) for p in raw_points if len(p) >= 2]
        return cls(
            id=data.get("id", uuid.uuid4().hex[:8]),
            points=points,
            color=data.get("color", "#1e88e5"),
            width=float(data.get("width", 4.0)),
            smoothness=float(data.get("smoothness", 0.5)),
        )


@dataclass
class BlueprintText:
    """A simple text label placed on the Blueprint layer."""

    x: float = 0.0
    y: float = 0.0
    text: str = ""
    color: str = "#1e88e5"
    size: float = 24.0

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def serialize(self) -> dict:
        return {
            "id": self.id,
            "x": round(self.x, 2),
            "y": round(self.y, 2),
            "text": self.text,
            "color": self.color,
            "size": round(self.size, 2),
        }

    @classmethod
    def deserialize(cls, data: dict) -> BlueprintText:
        return cls(
            id=data.get("id", uuid.uuid4().hex[:8]),
            x=float(data.get("x", 0.0)),
            y=float(data.get("y", 0.0)),
            text=str(data.get("text", "")),
            color=data.get("color", "#1e88e5"),
            size=float(data.get("size", 24.0)),
        )
