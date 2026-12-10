"""Draw layer preset management - save/load/delete named draw presets.

A ``DrawPreset`` captures every Draw tool option — all per-channel brush /
colour / texture / edge / random-shape / fill settings AND every layer-
level effect (outline, shadow, bevel, structure).  Applying a preset to
the currently-active Draw channel pushes the channel-level fields into
that channel and the layer-level fields into the owning layer, so the
user gets the same look with one click as the original author produced
by hand.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from app.io.user_data import get_builtin_presets_dir, get_draw_presets_dir


@dataclass
class DrawPreset:
    """A named collection of Draw tool options (channel + layer level)."""

    name: str

    # --- Per-channel: content ---
    color: str = "#000000"
    texture_id: str = ""
    texture_zoom: float = 1.0
    texture_rotation: float = 0.0
    opacity: float = 1.0

    # --- Per-channel: edge bleeding ---
    edge_enabled: bool = False
    edge_paint_mode: str = "color"
    edge_color: str = "#aaccee"
    edge_distance: float = 20.0
    edge_noise: float = 0.3
    edge_texture_id: str = ""
    edge_texture_zoom: float = 1.0
    edge_texture_rotation: float = 0.0

    # --- Per-channel: brush ---
    brush_id: str = "round_hard"
    brush_size: float = 20.0
    brush_hardness: float = 1.0
    brush_flow: float = 1.0
    random_brush_size: bool = False
    random_brush_min: float = 1.0
    random_brush_max: float = 50.0
    # Rotate every stamp along the stroke by a fresh random angle.
    random_brush_rotation: bool = False
    random_brush_shape: bool = False
    random_brush_shape_points: int = 5
    random_brush_shape_squareness: float = 0.0
    random_brush_shape_aspect: float = 0.0
    random_brush_shape_depth: float = 0.35
    random_brush_shape_erode: float = 0.0

    # --- Per-channel: fill-mode expand ---
    fill_expand_px: int = 2

    # --- Layer-level outline ---
    outline_enabled: bool = False
    outline_paint_mode: str = "color"
    outline_color: str = "#000000"
    outline_texture_id: str = ""
    outline_texture_zoom: float = 1.0
    outline_texture_rotation: float = 0.0
    outline_width: float = 2.0
    outline_opacity: float = 1.0
    outline_above_effects: bool = False

    # --- Layer-level drop shadow ---
    shadow_enabled: bool = False
    shadow_type: str = "outer"
    shadow_color: str = "#000000"
    shadow_opacity: float = 0.5
    shadow_angle: float = 120.0
    shadow_distance: float = 5.0
    shadow_spread: float = 0.0
    shadow_size: float = 5.0

    # --- Layer-level bevel & emboss ---
    bevel_enabled: bool = False
    bevel_type: str = "inner"
    bevel_angle: float = 120.0
    bevel_size: float = 3.0
    bevel_depth: float = 0.5
    bevel_highlight_color: str = "#ffffff"
    bevel_highlight_opacity: float = 0.75
    bevel_shadow_color: str = "#000000"
    bevel_shadow_opacity: float = 0.75

    # --- Layer-level structure (bump map) ---
    structure_enabled: bool = False
    structure_pattern_id: str | None = None
    structure_scale: float = 1.0
    structure_depth: float = 50.0
    structure_invert: bool = False

    def serialize(self) -> dict:
        data = {
            "name": self.name,
            "color": self.color,
            "texture_id": self.texture_id,
            "texture_zoom": self.texture_zoom,
            "texture_rotation": self.texture_rotation,
            "opacity": self.opacity,
            "edge_enabled": self.edge_enabled,
            "edge_paint_mode": self.edge_paint_mode,
            "edge_color": self.edge_color,
            "edge_distance": self.edge_distance,
            "edge_noise": self.edge_noise,
            "edge_texture_id": self.edge_texture_id,
            "edge_texture_zoom": self.edge_texture_zoom,
            "edge_texture_rotation": self.edge_texture_rotation,
            "brush_id": self.brush_id,
            "brush_size": self.brush_size,
            "brush_hardness": self.brush_hardness,
            "brush_flow": self.brush_flow,
            "random_brush_size": self.random_brush_size,
            "random_brush_rotation": self.random_brush_rotation,
            "random_brush_min": self.random_brush_min,
            "random_brush_max": self.random_brush_max,
            "random_brush_shape": self.random_brush_shape,
            "random_brush_shape_points": self.random_brush_shape_points,
            "random_brush_shape_squareness": self.random_brush_shape_squareness,
            "random_brush_shape_aspect": self.random_brush_shape_aspect,
            "random_brush_shape_depth": self.random_brush_shape_depth,
            "random_brush_shape_erode": self.random_brush_shape_erode,
            "fill_expand_px": self.fill_expand_px,
            "outline_enabled": self.outline_enabled,
            "outline_paint_mode": self.outline_paint_mode,
            "outline_color": self.outline_color,
            "outline_texture_id": self.outline_texture_id,
            "outline_texture_zoom": self.outline_texture_zoom,
            "outline_texture_rotation": self.outline_texture_rotation,
            "outline_width": self.outline_width,
            "outline_opacity": self.outline_opacity,
            "outline_above_effects": self.outline_above_effects,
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
        }
        if self.structure_pattern_id is not None:
            data["structure_pattern_id"] = self.structure_pattern_id
        return data

    @classmethod
    def deserialize(cls, data: dict) -> DrawPreset:
        return cls(
            name=data.get("name", "Unnamed"),
            color=data.get("color", "#000000"),
            texture_id=data.get("texture_id", ""),
            texture_zoom=float(data.get("texture_zoom", 1.0)),
            texture_rotation=float(data.get("texture_rotation", 0.0)),
            opacity=float(data.get("opacity", 1.0)),
            edge_enabled=bool(data.get("edge_enabled", False)),
            edge_paint_mode=data.get("edge_paint_mode", "color"),
            edge_color=data.get("edge_color", "#aaccee"),
            edge_distance=float(data.get("edge_distance", 20.0)),
            edge_noise=float(data.get("edge_noise", 0.3)),
            edge_texture_id=data.get("edge_texture_id", ""),
            edge_texture_zoom=float(data.get("edge_texture_zoom", 1.0)),
            edge_texture_rotation=float(data.get("edge_texture_rotation", 0.0)),
            brush_id=data.get("brush_id", "round_hard"),
            brush_size=float(data.get("brush_size", 20.0)),
            brush_hardness=float(data.get("brush_hardness", 1.0)),
            brush_flow=float(data.get("brush_flow", 1.0)),
            random_brush_size=bool(data.get("random_brush_size", False)),
            random_brush_rotation=bool(
                data.get("random_brush_rotation", False),
            ),
            random_brush_min=float(data.get("random_brush_min", 1.0)),
            random_brush_max=float(data.get("random_brush_max", 50.0)),
            random_brush_shape=bool(data.get("random_brush_shape", False)),
            random_brush_shape_points=int(data.get("random_brush_shape_points", 5)),
            random_brush_shape_squareness=float(
                data.get("random_brush_shape_squareness", 0.0),
            ),
            random_brush_shape_aspect=float(
                data.get("random_brush_shape_aspect", 0.0),
            ),
            random_brush_shape_depth=float(
                data.get("random_brush_shape_depth", 0.35),
            ),
            random_brush_shape_erode=float(
                data.get("random_brush_shape_erode", 0.0),
            ),
            fill_expand_px=int(data.get("fill_expand_px", 2)),
            outline_enabled=bool(data.get("outline_enabled", False)),
            outline_paint_mode=data.get("outline_paint_mode", "color"),
            outline_color=data.get("outline_color", "#000000"),
            outline_texture_id=data.get("outline_texture_id", ""),
            outline_texture_zoom=float(data.get("outline_texture_zoom", 1.0)),
            outline_texture_rotation=float(data.get("outline_texture_rotation", 0.0)),
            outline_width=float(data.get("outline_width", 2.0)),
            outline_opacity=float(data.get("outline_opacity", 1.0)),
            outline_above_effects=bool(data.get("outline_above_effects", False)),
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


def list_draw_presets() -> list[str]:
    """Return sorted list of draw preset names (without .json extension)."""
    names: set[str] = set()
    for d in (get_draw_presets_dir(), get_builtin_presets_dir("draw")):
        if d and os.path.isdir(d):
            for f in os.listdir(d):
                if f.endswith(".json"):
                    names.add(f[:-5].strip())
    return sorted(names)


def save_draw_preset(preset: DrawPreset) -> None:
    """Save a draw preset to the user preset directory. Overwrites existing."""
    name = _sanitize_name(preset.name)
    path = os.path.join(get_draw_presets_dir(), f"{name}.json")
    data = preset.serialize()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_draw_preset(name: str) -> DrawPreset:
    """Load a draw preset by name. Checks user dir first, then built-in."""
    name = _sanitize_name(name)
    path = _resolve_preset_path(
        name, get_draw_presets_dir(), get_builtin_presets_dir("draw"),
    )
    if path:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return DrawPreset.deserialize(data)
    raise FileNotFoundError(f"Draw preset '{name}' not found")


def delete_draw_preset(name: str) -> bool:
    """Delete a draw preset file from user dir. Returns False if built-in only."""
    name = _sanitize_name(name)
    path = _resolve_preset_path(name, get_draw_presets_dir())
    if path:
        os.remove(path)
        return True
    return False


def is_builtin_draw_preset(name: str) -> bool:
    """Check if a preset exists only as built-in (not in user dir)."""
    name = _sanitize_name(name)
    if _resolve_preset_path(name, get_draw_presets_dir()):
        return False
    return _resolve_preset_path(name, get_builtin_presets_dir("draw")) is not None
