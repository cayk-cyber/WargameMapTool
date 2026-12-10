"""Shift map content when the grid is resized asymmetrically.

Used by Edit > Map Settings when the user selects a Column or Row side
("Left"/"Top") so that adding or removing rows/columns happens on the
opposite side from the default.  The function remaps hex-keyed layer data
and translates pixel-based object positions so content stays attached to
the same visual hexes after the resize.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.hex.hex_math import (
    Hex, Layout, axial_to_offset, hex_to_pixel, offset_to_axial,
)

if TYPE_CHECKING:
    from app.hex.hex_grid_config import HexGridConfig
    from app.layers.layer_stack import LayerStack


def _remap_hex(
    h: Hex,
    shift_cols: int,
    shift_rows: int,
    old_cfg: HexGridConfig,
    new_cfg: HexGridConfig,
) -> Hex | None:
    """Return remapped hex, or None if it falls outside the new grid."""
    col, row = axial_to_offset(h, old_cfg.first_row_offset, old_cfg.orientation)
    nc, nr = col + shift_cols, row + shift_rows
    if nc < 0 or nc >= new_cfg.width or nr < 0 or nr >= new_cfg.height:
        return None
    return offset_to_axial(nc, nr, new_cfg.first_row_offset, new_cfg.orientation)


def _update_edge_object_coords(value, h_a: Hex, h_b: Hex) -> None:
    """Update an object's stored (hex_a_q/r, hex_b_q/r) to the remapped hexes.

    Hexside / Path / Border objects embed the coord pair they belong to;
    those must be rewritten when the owning dict key is remapped, otherwise
    the object and its storage key drift apart.
    """
    if hasattr(value, "hex_a_q"):
        try:
            value.hex_a_q = h_a.q
            value.hex_a_r = h_a.r
            value.hex_b_q = h_b.q
            value.hex_b_r = h_b.r
        except Exception:
            pass


def _remap_dict(
    src: dict, shift_cols: int, shift_rows: int,
    old_cfg: HexGridConfig, new_cfg: HexGridConfig,
) -> dict:
    out: dict = {}
    for key, value in src.items():
        if isinstance(key, Hex):
            new_h = _remap_hex(key, shift_cols, shift_rows, old_cfg, new_cfg)
            if new_h is not None:
                out[new_h] = value
        elif (
            isinstance(key, tuple) and len(key) == 2
            and all(isinstance(e, tuple) and len(e) == 2 for e in key)
        ):
            # Canonical edge / pair key: ((qa, ra), (qb, rb))
            h1 = Hex(key[0][0], key[0][1])
            h2 = Hex(key[1][0], key[1][1])
            n1 = _remap_hex(h1, shift_cols, shift_rows, old_cfg, new_cfg)
            n2 = _remap_hex(h2, shift_cols, shift_rows, old_cfg, new_cfg)
            if n1 is not None and n2 is not None:
                # Preserve the order the object knows about (hex_a is the one
                # listed first in the key, which is already lexicographically
                # smaller after _remap_hex).
                a_tup, b_tup = (n1.q, n1.r), (n2.q, n2.r)
                if a_tup > b_tup:
                    a_tup, b_tup = b_tup, a_tup
                    a_hex, b_hex = n2, n1
                else:
                    a_hex, b_hex = n1, n2
                _update_edge_object_coords(value, a_hex, b_hex)
                out[(a_tup, b_tup)] = value
        elif (
            isinstance(key, tuple) and len(key) == 3
            and all(isinstance(e, int) for e in key)
        ):
            # BorderLayer: (owner_q, owner_r, direction) — only the owner hex
            # is in the key but the object also stores hex_b (the neighbour).
            owner = Hex(key[0], key[1])
            new_owner = _remap_hex(owner, shift_cols, shift_rows, old_cfg, new_cfg)
            if new_owner is None:
                continue
            # Translate the neighbour too, if present on the object.
            new_other = None
            if hasattr(value, "hex_b_q"):
                other = Hex(value.hex_b_q, value.hex_b_r)
                new_other = _remap_hex(other, shift_cols, shift_rows, old_cfg, new_cfg)
                if new_other is None:
                    # Neighbour is off-map now — drop this border too.
                    continue
            if new_other is not None:
                _update_edge_object_coords(value, new_owner, new_other)
            else:
                try:
                    value.hex_a_q = new_owner.q
                    value.hex_a_r = new_owner.r
                except Exception:
                    pass
            out[(new_owner.q, new_owner.r, key[2])] = value
        else:
            # Unknown key schema — pass through untouched
            out[key] = value
    return out


def _remap_set(
    src: set, shift_cols: int, shift_rows: int,
    old_cfg: HexGridConfig, new_cfg: HexGridConfig,
) -> set:
    out: set = set()
    for h in src:
        new_h = _remap_hex(h, shift_cols, shift_rows, old_cfg, new_cfg)
        if new_h is not None:
            out.add(new_h)
    return out


def _pixel_delta(
    shift_cols: int, shift_rows: int, new_cfg: HexGridConfig,
) -> tuple[float, float]:
    """Return world-pixel offset that shifting by (shift_cols, shift_rows)
    columns/rows corresponds to in the NEW config's layout."""
    if shift_cols == 0 and shift_rows == 0:
        return 0.0, 0.0
    layout = new_cfg.create_layout()
    h0 = offset_to_axial(0, 0, new_cfg.first_row_offset, new_cfg.orientation)
    h1 = offset_to_axial(
        shift_cols, shift_rows,
        new_cfg.first_row_offset, new_cfg.orientation,
    )
    p0 = hex_to_pixel(layout, h0)
    p1 = hex_to_pixel(layout, h1)
    return p1[0] - p0[0], p1[1] - p0[1]


def resize_map_data(
    stack: LayerStack,
    old_cfg: HexGridConfig,
    new_cfg: HexGridConfig,
    col_anchor: str,
    row_anchor: str,
) -> None:
    """Remap/translate every layer's content for an asymmetric resize.

    *col_anchor*: ``"left"`` or ``"right"``.  ``"left"`` shifts existing
    data toward higher column indices; ``"right"`` is a no-op (default).
    *row_anchor*: ``"top"`` or ``"bottom"`` — analogous.
    """
    from app.layers.asset_layer import AssetLayer
    from app.layers.background_layer import BackgroundImageLayer
    from app.layers.blueprint_layer import BlueprintLayer
    from app.layers.border_layer import BorderLayer
    from app.layers.draw_layer import DrawLayer
    from app.layers.fill_layer import FillLayer
    from app.layers.freeform_path_layer import FreeformPathLayer
    from app.layers.hexside_layer import HexsideLayer
    from app.layers.path_layer import PathLayer
    from app.layers.shape_layer import ShapeLayer
    from app.layers.sketch_layer import SketchLayer
    from app.layers.text_layer import TextLayer

    delta_cols = new_cfg.width - old_cfg.width
    delta_rows = new_cfg.height - old_cfg.height
    shift_cols = delta_cols if col_anchor == "left" else 0
    shift_rows = delta_rows if row_anchor == "top" else 0

    # Even without a shift we still need to drop content that now falls
    # outside the shrunken grid (e.g. right-anchor remove: col >= new_w).
    if shift_cols == 0 and shift_rows == 0 and delta_cols >= 0 and delta_rows >= 0:
        return

    dpx, dpy = _pixel_delta(shift_cols, shift_rows, new_cfg)

    for layer in stack:
        if isinstance(layer, FillLayer):
            layer.fills = _remap_dict(layer.fills, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.textures = _remap_dict(layer.textures, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.edge_fills = _remap_dict(layer.edge_fills, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.stipples = _remap_dict(layer.stipples, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.grunges = _remap_dict(layer.grunges, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.dot_colors = _remap_dict(layer.dot_colors, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.coord_colors = _remap_dict(layer.coord_colors, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.hidden_hexes = _remap_set(layer.hidden_hexes, shift_cols, shift_rows, old_cfg, new_cfg)
            layer.hidden_coord_hexes = _remap_set(layer.hidden_coord_hexes, shift_cols, shift_rows, old_cfg, new_cfg)
            # Buffers / caches rebuilt on next paint
            layer._tex_buffer = None
            layer._color_buffer = None
            layer._dirty_hexes = None
            layer._dirty_color_hexes = None
            layer._overrides_version += 1
        elif isinstance(layer, HexsideLayer):
            layer.hexsides = _remap_dict(layer.hexsides, shift_cols, shift_rows, old_cfg, new_cfg)
        elif isinstance(layer, BorderLayer):
            layer.borders = _remap_dict(layer.borders, shift_cols, shift_rows, old_cfg, new_cfg)
        elif isinstance(layer, PathLayer):
            layer.paths = _remap_dict(layer.paths, shift_cols, shift_rows, old_cfg, new_cfg)
        elif isinstance(layer, (AssetLayer, TextLayer, SketchLayer)):
            if dpx or dpy:
                _translate_point_objects(layer.objects, dpx, dpy)
        elif isinstance(layer, ShapeLayer):
            if dpx or dpy:
                _translate_point_objects(list(layer.shapes.values()), dpx, dpy)
        elif isinstance(layer, FreeformPathLayer):
            if dpx or dpy:
                for obj in layer.paths.values():
                    obj.points = [(x + dpx, y + dpy) for (x, y) in obj.points]
        elif isinstance(layer, BlueprintLayer):
            layer.marked_hexes = _remap_dict(
                layer.marked_hexes, shift_cols, shift_rows, old_cfg, new_cfg,
            )
            if dpx or dpy:
                for p in layer.paths.values():
                    p.points = [(x + dpx, y + dpy) for (x, y) in p.points]
                    p.increment_points_version()
                for t in layer.texts.values():
                    t.x += dpx
                    t.y += dpy
        elif isinstance(layer, BackgroundImageLayer):
            if dpx or dpy:
                layer.offset_x += dpx
                layer.offset_y += dpy
                if getattr(layer, "hex_anchor_px", None) is not None:
                    # hex_anchor_px is in IMAGE pixel coords — not world —
                    # so it stays as-is.  No action needed.
                    pass
        elif isinstance(layer, DrawLayer):
            if dpx or dpy:
                for ch in layer.channels:
                    if ch.mask is not None:
                        ox, oy = ch.mask.world_offset
                        ch.mask.world_offset = (ox + dpx, oy + dpy)
        layer.mark_dirty()


def _translate_point_objects(
    objects: list, dpx: float, dpy: float,
) -> None:
    """Translate x/y (or points list) on every object in a layer's list."""
    for obj in objects:
        if hasattr(obj, "x") and hasattr(obj, "y"):
            obj.x = float(obj.x) + dpx
            obj.y = float(obj.y) + dpy
        if hasattr(obj, "points") and isinstance(obj.points, list):
            obj.points = [(p[0] + dpx, p[1] + dpy) for p in obj.points]
        # Clear any geometry caches so the object's bounding box is recomputed
        for attr in ("_cached_br", "_br_key", "_cached_path", "_path_key"):
            if hasattr(obj, attr):
                try:
                    setattr(obj, attr, None)
                except Exception:
                    pass
