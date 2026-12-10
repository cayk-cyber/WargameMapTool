"""Border object data class - a styled line drawn along a hex edge."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.hex.hex_math import Hex


@dataclass
class BorderObject:
    """Represents a border line drawn along the edge between two adjacent hexes.

    Supports solid, dotted, and dashed line types with optional outline
    and perpendicular offset from the hexside center.
    """

    # Canonical edge identification (hex_a < hex_b lexicographically by (q, r))
    hex_a_q: int = 0
    hex_a_r: int = 0
    hex_b_q: int = 0
    hex_b_r: int = 0

    # Visual properties
    color: str = "#000000"
    width: float = 3.0  # Line width in world pixels
    opacity: float = 1.0  # main line opacity (0..1)

    # Line type: "solid", "dotted", "dashed", "dash_dot", "hatch"
    line_type: str = "solid"
    element_size: float = 4.0  # Dot diameter (dotted) or dash length (dashed)
    gap_size: float = 4.0  # Spacing between dots/dashes or hatch strokes
    dash_cap: str = "round"  # "flat", "round", "square" (for dashed lines)
    # Rotation for the hatch pattern, in degrees (only used when line_type=="hatch")
    hatch_rotation: float = 45.0
    # When > 0 and line_type in ("dotted","dashed","hatch"): render exactly
    # ``element_count`` evenly-distributed elements per stroke, overriding
    # the element_size + gap_size settings (which are derived from the
    # edge length / count instead).  0 = use the element_size / gap_size
    # values directly (classic behaviour).
    element_count: int = 0
    # Only meaningful when element_count > 0: when True the first + last
    # elements sit ON the hex corners; when False they sit INSIDE the
    # stroke so the corners stay empty.
    include_corners: bool = True

    # Outline
    outline: bool = False
    outline_color: str = "#000000"
    outline_width: float = 1.0
    outline_opacity: float = 1.0  # outline only, independent of line opacity

    # Offset: perpendicular shift from hexside center
    # 0 = centered, negative = toward hex_a, positive = toward hex_b
    offset: float = 0.0

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    # Cached outline ring QPainterPath — outer.subtracted(inner) is the
    # most expensive single op in BorderLayer rendering (Bezier boolean
    # algebra, O(N_elements²)).  The cache key covers everything that
    # affects the ring geometry; path identity is checked via id().
    _outline_ring_cache: object | None = field(
        default=None, repr=False, compare=False,
    )
    _outline_ring_cache_key: tuple | None = field(
        default=None, repr=False, compare=False,
    )

    def edge_key(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """Return the canonical (sorted) edge key — identifies the shared edge
        regardless of which side owns the border.  Used for hit-test /
        rendering adjacency checks that need the GEOMETRIC edge."""
        a = (self.hex_a_q, self.hex_a_r)
        b = (self.hex_b_q, self.hex_b_r)
        return (a, b) if a <= b else (b, a)

    def key(self) -> tuple[int, int, int]:
        """Return the owner-based storage key: (owner_q, owner_r, direction).

        With this key two borders can coexist on the same shared edge — one
        anchored to each adjacent hex.  Direction is from hex_a (owner) to
        hex_b (neighbour) in the HEX_DIRECTIONS index space.
        """
        from app.hex.hex_math import HEX_DIRECTIONS
        dq = self.hex_b_q - self.hex_a_q
        dr = self.hex_b_r - self.hex_a_r
        direction = 0
        for i, d in enumerate(HEX_DIRECTIONS):
            if d.q == dq and d.r == dr:
                direction = i
                break
        return (self.hex_a_q, self.hex_a_r, direction)

    def hex_a(self) -> Hex:
        """Owner hex — the border is anchored here (offset is measured relative
        to this hex's center normal pointing toward hex_b)."""
        return Hex(self.hex_a_q, self.hex_a_r)

    def hex_b(self) -> Hex:
        """Neighbour hex across the edge from the owner."""
        return Hex(self.hex_b_q, self.hex_b_r)

    def serialize(self) -> dict:
        data = {
            "id": self.id,
            "hex_a_q": self.hex_a_q,
            "hex_a_r": self.hex_a_r,
            "hex_b_q": self.hex_b_q,
            "hex_b_r": self.hex_b_r,
            "color": self.color,
            "width": self.width,
        }
        if self.opacity != 1.0:
            data["opacity"] = self.opacity
        if self.line_type != "solid":
            data["line_type"] = self.line_type
            data["element_size"] = self.element_size
            data["gap_size"] = self.gap_size
            if self.dash_cap != "round":
                data["dash_cap"] = self.dash_cap
            if self.line_type == "hatch":
                data["hatch_rotation"] = self.hatch_rotation
            if self.element_count > 0:
                data["element_count"] = int(self.element_count)
                if not self.include_corners:
                    data["include_corners"] = False
        if self.outline:
            data["outline"] = True
            data["outline_color"] = self.outline_color
            data["outline_width"] = self.outline_width
            if self.outline_opacity != 1.0:
                data["outline_opacity"] = self.outline_opacity
        if self.offset != 0.0:
            data["offset"] = self.offset
        return data

    @classmethod
    def deserialize(cls, data: dict) -> BorderObject:
        return cls(
            id=data.get("id", uuid.uuid4().hex[:8]),
            hex_a_q=data.get("hex_a_q", 0),
            hex_a_r=data.get("hex_a_r", 0),
            hex_b_q=data.get("hex_b_q", 0),
            hex_b_r=data.get("hex_b_r", 0),
            color=data.get("color", "#000000"),
            width=data.get("width", 3.0),
            opacity=float(data.get("opacity", 1.0)),
            line_type={"lined": "dashed"}.get(
                data.get("line_type", "solid"),
                data.get("line_type", "solid"),
            ),
            element_size=data.get("element_size", 4.0),
            gap_size=data.get("gap_size", 4.0),
            dash_cap=data.get("dash_cap", "round"),
            hatch_rotation=data.get("hatch_rotation", 45.0),
            element_count=int(data.get("element_count", 0)),
            include_corners=bool(data.get("include_corners", True)),
            outline=data.get("outline", False),
            outline_color=data.get("outline_color", "#000000"),
            outline_width=data.get("outline_width", 1.0),
            outline_opacity=data.get("outline_opacity", 1.0),
            offset=data.get("offset", 0.0),
        )
