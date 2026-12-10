"""Border style preset management - save/load/delete named border presets."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from app.io.user_data import get_border_presets_dir, get_builtin_presets_dir


@dataclass
class BorderPreset:
    """A named collection of border tool settings."""

    name: str
    color: str = "#000000"
    width: float = 3.0
    line_type: str = "solid"
    element_size: float = 4.0
    gap_size: float = 4.0
    dash_cap: str = "round"
    opacity: float = 1.0
    outline: bool = False
    outline_color: str = "#000000"
    outline_width: float = 1.0
    outline_opacity: float = 1.0
    offset: float = 0.0
    hatch_rotation: float = 45.0
    element_count: int = 0
    include_corners: bool = True
    # --- Layer-level drop shadow ---
    shadow_enabled: bool = False
    shadow_type: str = "outer"
    shadow_color: str = "#000000"
    shadow_opacity: float = 0.5
    shadow_angle: float = 120.0
    shadow_distance: float = 5.0
    shadow_spread: float = 0.0
    shadow_size: float = 5.0

    def serialize(self) -> dict:
        return {
            "name": self.name,
            "color": self.color,
            "width": self.width,
            "opacity": self.opacity,
            "line_type": self.line_type,
            "element_size": self.element_size,
            "gap_size": self.gap_size,
            "dash_cap": self.dash_cap,
            "outline": self.outline,
            "outline_color": self.outline_color,
            "outline_width": self.outline_width,
            "outline_opacity": self.outline_opacity,
            "offset": self.offset,
            "hatch_rotation": self.hatch_rotation,
            "element_count": int(self.element_count),
            "include_corners": bool(self.include_corners),
            "shadow_enabled": self.shadow_enabled,
            "shadow_type": self.shadow_type,
            "shadow_color": self.shadow_color,
            "shadow_opacity": self.shadow_opacity,
            "shadow_angle": self.shadow_angle,
            "shadow_distance": self.shadow_distance,
            "shadow_spread": self.shadow_spread,
            "shadow_size": self.shadow_size,
        }

    @classmethod
    def deserialize(cls, data: dict) -> BorderPreset:
        return cls(
            name=data.get("name", "Unnamed"),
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
            outline=data.get("outline", False),
            outline_color=data.get("outline_color", "#000000"),
            outline_width=data.get("outline_width", 1.0),
            outline_opacity=float(data.get("outline_opacity", 1.0)),
            offset=data.get("offset", 0.0),
            hatch_rotation=float(data.get("hatch_rotation", 45.0)),
            element_count=int(data.get("element_count", 0)),
            include_corners=bool(data.get("include_corners", True)),
            shadow_enabled=bool(data.get("shadow_enabled", False)),
            shadow_type=data.get("shadow_type", "outer"),
            shadow_color=data.get("shadow_color", "#000000"),
            shadow_opacity=float(data.get("shadow_opacity", 0.5)),
            shadow_angle=float(data.get("shadow_angle", 120.0)),
            shadow_distance=float(data.get("shadow_distance", 5.0)),
            shadow_spread=float(data.get("shadow_spread", 0.0)),
            shadow_size=float(data.get("shadow_size", 5.0)),
        )


def _sanitize_name(name: str) -> str:
    """Strip path separators and dots to prevent directory traversal."""
    return name.replace("/", "_").replace("\\", "_").replace("..", "_").strip()


def _resolve_preset_path(name: str, *dirs: str | None) -> str | None:
    """Find a preset JSON file, tolerating whitespace in filenames."""
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        exact = os.path.join(d, f"{name}.json")
        if os.path.exists(exact):
            return exact
        for f in os.listdir(d):
            if f.endswith(".json") and f[:-5].strip() == name:
                return os.path.join(d, f)
    return None


def list_border_presets() -> list[str]:
    """Return sorted list of border preset names (without .json extension)."""
    names: set[str] = set()
    for d in (get_border_presets_dir(), get_builtin_presets_dir("border")):
        if d and os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith(".json"):
                    names.add(f[:-5].strip())
    return sorted(names)


def save_border_preset(preset: BorderPreset) -> None:
    """Save border preset to disk. Overwrites existing."""
    name = _sanitize_name(preset.name)
    path = os.path.join(get_border_presets_dir(), f"{name}.json")
    data = preset.serialize()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_border_preset(name: str) -> BorderPreset:
    """Load border preset by name. Checks user dir first, then built-in."""
    name = _sanitize_name(name)
    path = _resolve_preset_path(name, get_border_presets_dir(), get_builtin_presets_dir("border"))
    if path:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return BorderPreset.deserialize(data)
    raise FileNotFoundError(f"Border preset '{name}' not found")


def delete_border_preset(name: str) -> bool:
    """Delete a border preset file from user dir. Returns False if built-in only."""
    name = _sanitize_name(name)
    path = _resolve_preset_path(name, get_border_presets_dir())
    if path:
        os.remove(path)
        return True
    return False


def is_builtin_border_preset(name: str) -> bool:
    """Check if a preset exists only as a built-in (not in user dir)."""
    name = _sanitize_name(name)
    if _resolve_preset_path(name, get_border_presets_dir()):
        return False
    return _resolve_preset_path(name, get_builtin_presets_dir("border")) is not None
