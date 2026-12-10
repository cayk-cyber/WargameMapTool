"""Path style preset management - save/load/delete named path presets."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from app.io.user_data import get_builtin_presets_dir, get_path_presets_dir


@dataclass
class PathPreset:
    """A named collection of path tool settings."""

    name: str
    color: str = "#000000"
    width: float = 3.0
    line_type: str = "solid"
    dash_length: float = 6.0
    gap_length: float = 4.0
    dash_cap: str = "flat"
    texture_id: str = ""
    texture_zoom: float = 1.0
    texture_rotation: float = 0.0
    bg_enabled: bool = False
    bg_color: str = "#000000"
    bg_width: float = 6.0
    bg_line_type: str = "solid"
    bg_dash_length: float = 6.0
    bg_gap_length: float = 4.0
    bg_dash_cap: str = "flat"
    bg_texture_id: str = ""
    bg_texture_zoom: float = 1.0
    bg_texture_rotation: float = 0.0
    opacity: float = 1.0
    bg_opacity: float = 1.0
    hardness: float = 1.0
    bg_hardness: float = 1.0
    bg_as_ring: bool = False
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
    bg2_as_ring: bool = False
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
    bg3_as_ring: bool = False
    draw_on_bottom: bool = False
    random: bool = False
    random_amplitude: float = 2.0
    random_distance: float = 0.0
    random_endpoint: float = 0.0
    random_offset: float = 0.0
    random_jitter: float = 0.0  # M08: width jitter matching PathObject.random_jitter
    smoothness: float = 0.5  # Freeform path only (shared presets)
    # Freeform-only: tool-level "snap to endpoints" toggle (ignored by
    # the Center-to-Center Path tool, which has no such setting).
    snap_to_endpoints: bool = True
    # --- Layer-level effects (shadow / bevel / structure) ---
    shadow_enabled: bool = False
    shadow_type: str = "outer"
    shadow_color: str = "#000000"
    shadow_opacity: float = 0.5
    shadow_angle: float = 120.0
    shadow_distance: float = 5.0
    shadow_spread: float = 0.0
    shadow_size: float = 5.0
    bevel_enabled: bool = False
    bevel_type: str = "inner"
    bevel_angle: float = 120.0
    bevel_size: float = 3.0
    bevel_depth: float = 0.5
    bevel_highlight_color: str = "#ffffff"
    bevel_highlight_opacity: float = 0.75
    bevel_shadow_color: str = "#000000"
    bevel_shadow_opacity: float = 0.75
    structure_enabled: bool = False
    structure_pattern_id: str | None = None
    structure_scale: float = 1.0
    structure_depth: float = 50.0
    structure_invert: bool = False
    outline_above_effects: bool = False

    def serialize(self) -> dict:
        data = {
            "name": self.name,
            "color": self.color,
            "width": self.width,
            "line_type": self.line_type,
            "dash_length": self.dash_length,
            "gap_length": self.gap_length,
            "dash_cap": self.dash_cap,
            "texture_id": self.texture_id,
            "texture_zoom": self.texture_zoom,
            "texture_rotation": self.texture_rotation,
            "bg_enabled": self.bg_enabled,
            "bg_color": self.bg_color,
            "bg_width": self.bg_width,
            "bg_line_type": self.bg_line_type,
            "bg_dash_length": self.bg_dash_length,
            "bg_gap_length": self.bg_gap_length,
            "bg_dash_cap": self.bg_dash_cap,
            "bg_texture_id": self.bg_texture_id,
            "bg_texture_zoom": self.bg_texture_zoom,
            "bg_texture_rotation": self.bg_texture_rotation,
            "opacity": self.opacity,
            "bg_opacity": self.bg_opacity,
            "hardness": self.hardness,
            "bg_hardness": self.bg_hardness,
            "bg_as_ring": self.bg_as_ring,
            "bg2_enabled": self.bg2_enabled,
            "bg2_color": self.bg2_color,
            "bg2_width": self.bg2_width,
            "bg2_line_type": self.bg2_line_type,
            "bg2_dash_length": self.bg2_dash_length,
            "bg2_gap_length": self.bg2_gap_length,
            "bg2_dash_cap": self.bg2_dash_cap,
            "bg2_texture_id": self.bg2_texture_id,
            "bg2_texture_zoom": self.bg2_texture_zoom,
            "bg2_texture_rotation": self.bg2_texture_rotation,
            "bg2_opacity": self.bg2_opacity,
            "bg2_hardness": self.bg2_hardness,
            "bg2_as_ring": self.bg2_as_ring,
            "bg3_enabled": self.bg3_enabled,
            "bg3_color": self.bg3_color,
            "bg3_width": self.bg3_width,
            "bg3_line_type": self.bg3_line_type,
            "bg3_dash_length": self.bg3_dash_length,
            "bg3_gap_length": self.bg3_gap_length,
            "bg3_dash_cap": self.bg3_dash_cap,
            "bg3_texture_id": self.bg3_texture_id,
            "bg3_texture_zoom": self.bg3_texture_zoom,
            "bg3_texture_rotation": self.bg3_texture_rotation,
            "bg3_opacity": self.bg3_opacity,
            "bg3_hardness": self.bg3_hardness,
            "bg3_as_ring": self.bg3_as_ring,
            "draw_on_bottom": self.draw_on_bottom,
            "random": self.random,
            "random_amplitude": self.random_amplitude,
            "random_distance": self.random_distance,
            "random_endpoint": self.random_endpoint,
            "random_offset": self.random_offset,
            "random_jitter": self.random_jitter,
            "smoothness": self.smoothness,
            "snap_to_endpoints": self.snap_to_endpoints,
            "shadow_enabled": self.shadow_enabled,
            "shadow_type": self.shadow_type,
            "shadow_color": self.shadow_color,
            "shadow_opacity": self.shadow_opacity,
            "shadow_angle": self.shadow_angle,
            "shadow_distance": self.shadow_distance,
            "shadow_spread": self.shadow_spread,
            "shadow_size": self.shadow_size,
            "bevel_enabled": self.bevel_enabled,
            "bevel_type": self.bevel_type,
            "bevel_angle": self.bevel_angle,
            "bevel_size": self.bevel_size,
            "bevel_depth": self.bevel_depth,
            "bevel_highlight_color": self.bevel_highlight_color,
            "bevel_highlight_opacity": self.bevel_highlight_opacity,
            "bevel_shadow_color": self.bevel_shadow_color,
            "bevel_shadow_opacity": self.bevel_shadow_opacity,
            "structure_enabled": self.structure_enabled,
            "structure_scale": self.structure_scale,
            "structure_depth": self.structure_depth,
            "structure_invert": self.structure_invert,
            "outline_above_effects": self.outline_above_effects,
        }
        if self.structure_pattern_id is not None:
            data["structure_pattern_id"] = self.structure_pattern_id
        return data

    @classmethod
    def deserialize(cls, data: dict) -> PathPreset:
        return cls(
            name=data.get("name", "Unnamed"),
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
            opacity=data.get("opacity", 1.0),
            bg_opacity=data.get("bg_opacity", 1.0),
            hardness=float(data.get("hardness", 1.0)),
            bg_hardness=float(data.get("bg_hardness", 1.0)),
            bg_as_ring=bool(data.get("bg_as_ring", False)),
            bg2_enabled=bool(data.get("bg2_enabled", False)),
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
            bg2_hardness=float(data.get("bg2_hardness", 1.0)),
            bg2_as_ring=bool(data.get("bg2_as_ring", False)),
            bg3_enabled=bool(data.get("bg3_enabled", False)),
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
            bg3_hardness=float(data.get("bg3_hardness", 1.0)),
            bg3_as_ring=bool(data.get("bg3_as_ring", False)),
            draw_on_bottom=bool(data.get("draw_on_bottom", False)),
            random=data.get("random", False),
            random_amplitude=data.get("random_amplitude", 2.0),
            random_distance=data.get("random_distance", 0.0),
            random_endpoint=data.get("random_endpoint", 0.0),
            random_offset=data.get("random_offset", 0.0),
            random_jitter=data.get("random_jitter", 0.0),
            smoothness=data.get("smoothness", 0.5),
            snap_to_endpoints=bool(data.get("snap_to_endpoints", True)),
            shadow_enabled=bool(data.get("shadow_enabled", False)),
            shadow_type=data.get("shadow_type", "outer"),
            shadow_color=data.get("shadow_color", "#000000"),
            shadow_opacity=float(data.get("shadow_opacity", 0.5)),
            shadow_angle=float(data.get("shadow_angle", 120.0)),
            shadow_distance=float(data.get("shadow_distance", 5.0)),
            shadow_spread=float(data.get("shadow_spread", 0.0)),
            shadow_size=float(data.get("shadow_size", 5.0)),
            bevel_enabled=bool(data.get("bevel_enabled", False)),
            bevel_type=data.get("bevel_type", "inner"),
            bevel_angle=float(data.get("bevel_angle", 120.0)),
            bevel_size=float(data.get("bevel_size", 3.0)),
            bevel_depth=float(data.get("bevel_depth", 0.5)),
            bevel_highlight_color=data.get("bevel_highlight_color", "#ffffff"),
            bevel_highlight_opacity=float(data.get("bevel_highlight_opacity", 0.75)),
            bevel_shadow_color=data.get("bevel_shadow_color", "#000000"),
            bevel_shadow_opacity=float(data.get("bevel_shadow_opacity", 0.75)),
            structure_enabled=bool(data.get("structure_enabled", False)),
            structure_pattern_id=data.get("structure_pattern_id") or data.get("structure_texture_id"),
            structure_scale=float(data.get("structure_scale", 1.0)),
            structure_depth=float(data.get("structure_depth", 50.0)),
            structure_invert=bool(data.get("structure_invert", False)),
            outline_above_effects=bool(data.get("outline_above_effects", False)),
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


def list_path_presets() -> list[str]:
    """Return sorted list of path preset names (without .json extension)."""
    names: set[str] = set()
    for d in (get_path_presets_dir(), get_builtin_presets_dir("path")):
        if d and os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith(".json"):
                    names.add(f[:-5].strip())
    return sorted(names)


def save_path_preset(preset: PathPreset) -> None:
    """Save path preset to disk. Overwrites existing."""
    name = _sanitize_name(preset.name)
    path = os.path.join(get_path_presets_dir(), f"{name}.json")
    data = preset.serialize()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_path_preset(name: str) -> PathPreset:
    """Load path preset by name. Checks user dir first, then built-in."""
    name = _sanitize_name(name)
    path = _resolve_preset_path(name, get_path_presets_dir(), get_builtin_presets_dir("path"))
    if path:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return PathPreset.deserialize(data)
    raise FileNotFoundError(f"Path preset '{name}' not found")


def delete_path_preset(name: str) -> bool:
    """Delete a path preset file from user dir. Returns False if built-in only."""
    name = _sanitize_name(name)
    path = _resolve_preset_path(name, get_path_presets_dir())
    if path:
        os.remove(path)
        return True
    return False


def is_builtin_path_preset(name: str) -> bool:
    """Check if a preset exists only as a built-in (not in user dir)."""
    name = _sanitize_name(name)
    if _resolve_preset_path(name, get_path_presets_dir()):
        return False
    return _resolve_preset_path(name, get_builtin_presets_dir("path")) is not None
