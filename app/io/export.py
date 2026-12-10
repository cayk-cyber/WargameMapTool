"""Export map as PNG, PDF, or Hexmap."""

from __future__ import annotations

import copy
import json
import os

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from app.hex.hex_grid_config import MM_TO_PX, HexGridConfig
from app.layers.base_layer import Layer
from app.layers.asset_layer import AssetLayer
from app.layers.fill_layer import FillLayer
from app.layers.hexside_layer import HexsideLayer
from app.layers.sketch_layer import SketchLayer
from app.layers.text_layer import TextLayer
from app.models.project import Project
from app.panels.export_dialog import ExportSettings


def _get_export_bounds(config: HexGridConfig) -> QRectF:
    """Get map bounds considering half_hexes or border margin."""
    return config.get_effective_bounds()


def _get_extended_bounds(project: Project, config: HexGridConfig) -> QRectF:
    """Return the union of map bounds and unclipped Image-layer bounds.

    Used when ExportSettings.include_image_overhang is True.  Image layers
    with clip_to_grid=False that extend beyond the hex grid contribute their
    full pixel footprint (in world coords) to the exported canvas.
    """
    from app.layers.background_layer import BackgroundImageLayer

    result = QRectF(_get_export_bounds(config))
    for layer in project.layer_stack:
        if not layer.visible:
            continue
        if not isinstance(layer, BackgroundImageLayer):
            continue
        if layer.clip_to_grid:
            continue
        img = layer.get_qimage()
        if img is None or img.isNull():
            continue
        w = img.width() * float(layer.scale)
        h = img.height() * float(layer.scale)
        layer_rect = QRectF(
            float(layer.offset_x), float(layer.offset_y), w, h,
        )
        result = result.united(layer_rect)
    return result


def _make_export_config(config: HexGridConfig, settings: ExportSettings) -> HexGridConfig:
    """Create a config copy with export-specific overrides."""
    export_config = copy.copy(config)
    # Deep copy QColor fields so originals are not affected
    export_config.edge_color = QColor(config.edge_color)
    export_config.center_dot_color = QColor(config.center_dot_color)
    export_config.border_color = QColor(config.border_color)
    export_config.border_fill_color = QColor(config.border_fill_color)
    export_config.center_dot_outline_color = QColor(config.center_dot_outline_color)
    export_config.global_lighting_color = QColor(config.global_lighting_color)
    # Apply export overrides
    export_config.show_grid = settings.show_grid
    export_config.show_center_dots = settings.show_center_dots
    export_config.show_coordinates = settings.show_coordinates
    export_config.megahex_enabled = settings.show_megahexes
    return export_config


def _paint_map(
    painter: QPainter,
    project: Project,
    bounds: QRectF,
    config: HexGridConfig,
    single_layer_id: str | None = None,
    export_scale: float = 1.0,
    cap_gb: int = 2,
    progress_cb=None,
) -> tuple[int, int]:
    """Paint the map with correct render order.

    Args:
        single_layer_id: When set, only the layer with this id is painted.
        export_scale: Painter scale in use (1.0 for 96-DPI-equivalent, >1 for
            higher DPI).
        cap_gb: Max GB of RAM per layer for Shadow / Bevel / Structure
            composite.  When exceeded, Option D downscale kicks in.

    Returns:
        ``(dropped_layers, downscaled_layers)`` — counts of layers where
        the shadow composite was (a) completely skipped due to allocation
        failure, (b) rendered at reduced resolution.  Caller uses this
        to surface a warning in the Export success dialog.
    """
    # Force ALL performance settings to highest quality during export
    # regardless of the live performance toggles.
    import app.layers.draw_layer as _dl
    import app.layers.fill_layer as _fl
    import app.models.draw_object as _do

    prev_gfx = Layer._gfx_effects_enabled
    prev_eb = _dl._edge_bleed_quality
    prev_fq = _fl._quality_mode
    prev_sl = Layer._sharp_lines
    prev_dq = _do._draw_quality_scale
    prev_cap_override = Layer._shadow_composite_cap_override

    Layer._gfx_effects_enabled = True
    _dl.set_edge_bleed_quality_mode(True)
    _fl.set_fill_quality_mode(True)
    Layer._sharp_lines = True
    # Force Draw-layer mask quality to 2× so brush strokes AND the
    # derived outline ring are computed at full resolution — matches
    # the composite's export-scale fidelity and eliminates the sub-
    # pixel gap between outline and content that's visible at 1× mask.
    _do.set_draw_quality_mode(True)

    # Rescale every existing Draw-channel mask to match the export
    # scale as closely as possible — so the final composite is NOT
    # bilinearly upsampled from a 2× mask into a 3.125× (= 300 DPI)
    # target buffer.  Each mask's target scale is clamped by
    # _MAX_MASK_DIM / world_size so a single mask never allocates
    # more than ~64 MP.  We never rescale DOWN (would lose detail
    # the user already painted), and never below 2.0 (Quality
    # baseline).  Original TiledMasks are swapped back after export
    # so the user's project state is untouched.
    _saved_masks: dict[str, object] = {}
    from app.layers.draw_layer import DrawLayer
    from app.models.draw_object import _MAX_MASK_DIM
    try:
        for _layer in project.layer_stack:
            if isinstance(_layer, DrawLayer):
                for _ch in _layer.channels:
                    if _ch.mask is None:
                        continue
                    current_scale = max(1.0, float(_ch.mask.world_scale))
                    world_w = max(1.0, _ch.mask.mask_width / current_scale)
                    world_h = max(1.0, _ch.mask.mask_height / current_scale)
                    max_for_mem = (
                        min(_MAX_MASK_DIM / world_w, _MAX_MASK_DIM / world_h)
                        if _MAX_MASK_DIM > 0 else float("inf")
                    )
                    target = min(float(export_scale), max_for_mem)
                    # Never rescale below the current mask or the
                    # 2× quality baseline — the 2.0 floor matches the
                    # pre-dynamic behaviour so legacy mask fidelity is
                    # preserved even at low-DPI export.
                    target = max(target, current_scale, 2.0)
                    _saved_masks[_ch.id] = _ch.mask
                    _ch.rescale_mask(target)
    except Exception:
        # Rescale failure must never block the export — fall back to
        # the user's current mask resolution.
        pass

    # Shadow composite cap: user-selectable via ExportSettings
    # (max_effect_memory_gb).  When a layer needs more, Option D
    # downscale fallback kicks in (effects at reduced resolution,
    # bilinear-upscaled for display — diffuse shadow stays
    # imperceptibly similar).
    # ``cap_gb`` param overrides the ExportSettings default — passed
    # explicitly from main_window when running an export.
    cap_pixels = max(
        Layer._SHADOW_COMPOSITE_CAP_PIXELS,
        cap_gb * (1024 ** 3) // 4,
    )
    Layer._shadow_composite_cap_override = cap_pixels
    # Reset counters.  Incremented inside _build_shadow_composite.
    Layer._shadow_composite_dropped_layers = 0
    Layer._shadow_composite_downscaled_layers = 0

    try:
        _paint_map_impl(
            painter, project, bounds, config, single_layer_id,
            progress_cb=progress_cb,
        )
    finally:
        Layer._gfx_effects_enabled = prev_gfx
        _dl.set_edge_bleed_quality_mode(prev_eb)
        _fl.set_fill_quality_mode(prev_fq)
        Layer._sharp_lines = prev_sl
        Layer._shadow_composite_cap_override = prev_cap_override
        # Restore the original mask scale for new channels AND swap the
        # original (pre-rescale) TiledMask back on every channel we
        # touched above.  Without this the user's live project would
        # keep the 2× masks (= 4× RAM) after every export.
        _do._draw_quality_scale = prev_dq
        try:
            for _layer in project.layer_stack:
                if isinstance(_layer, DrawLayer):
                    for _ch in _layer.channels:
                        orig = _saved_masks.get(_ch.id)
                        if orig is not None:
                            _ch.mask = orig
                            # The outline + edge-bleed caches are keyed
                            # by mask_scale, so they'll rebuild on the
                            # next paint automatically.
        except Exception:
            pass
    return (
        int(getattr(Layer, "_shadow_composite_dropped_layers", 0)),
        int(getattr(Layer, "_shadow_composite_downscaled_layers", 0)),
    )


def _paint_map_impl(
    painter: QPainter,
    project: Project,
    bounds: QRectF,
    config: HexGridConfig,
    single_layer_id: str | None = None,
    progress_cb=None,
) -> None:
    layout = config.create_layout()

    # 0. Grid clip path (applied selectively per layer, not globally)
    grid_clip = config.get_grid_clip_path()

    # In half-hex mode, clip all drawing to the boundary rectangle so that
    # partial edge hexes, grid lines, and all layers are invisible outside it.
    if config.half_hexes:
        painter.setClipPath(grid_clip)

    if single_layer_id is not None:
        # --- Single-layer export ---
        target = next(
            (l for l in project.layer_stack if l.id == single_layer_id), None
        )
        if target is None:
            return

        # Gather Hide-Hex marks from visible Fill layers so the grid overlay
        # also respects them in single-layer export.
        single_hidden: set = set()
        for layer in project.layer_stack:
            if layer.visible and hasattr(layer, 'hidden_hexes'):
                single_hidden |= layer.hidden_hexes

        # Provide fill context in case the target is a HexsideLayer
        if isinstance(target, HexsideLayer):
            fill_colors: dict[tuple[int, int], str] = {}
            fill_textures: dict[tuple[int, int], object] = {}
            for layer in project.layer_stack:
                if layer.visible and isinstance(layer, FillLayer):
                    for h, color in layer.fills.items():
                        fill_colors[(h.q, h.r)] = color.name()
                    for h, tex in layer.textures.items():
                        fill_textures[(h.q, h.r)] = tex
            target.set_fill_context(fill_colors, fill_textures)
            target.set_hidden_hexes(single_hidden)

        # Paint the layer (handle over-grid split for Sketch / Text / Asset)
        if isinstance(target, (SketchLayer, TextLayer, AssetLayer)) and target.has_over_grid_objects:
            painter.save()
            painter.setOpacity(target.opacity)
            if target.clip_to_grid:
                painter.setClipPath(grid_clip)
            target.paint_filtered(painter, bounds, layout, over_grid=False)
            painter.restore()
            if config.show_grid:
                project.grid_renderer.paint(
                    painter, bounds, layout, config, {}, None, single_hidden,
                )
            painter.save()
            painter.setOpacity(target.opacity)
            if target.clip_to_grid:
                painter.setClipPath(grid_clip)
            target.paint_filtered(painter, bounds, layout, over_grid=True)
            painter.restore()
        else:
            painter.save()
            painter.setOpacity(target.opacity)
            if target.clip_to_grid:
                painter.setClipPath(grid_clip)
            target.paint(painter, bounds, layout)
            painter.restore()
            if config.show_grid:
                project.grid_renderer.paint(
                    painter, bounds, layout, config, {}, None, single_hidden,
                )
        return

    # --- Full export (all layers) ---

    # 1. Border fill (before layers!)
    project.grid_renderer.paint_border_fill(painter, layout, config)

    # 2. Collect fill data for hexside auto-shift and texture matching
    fill_colors: dict[tuple[int, int], str] = {}
    fill_textures: dict[tuple[int, int], object] = {}
    for layer in project.layer_stack:
        if layer.visible and isinstance(layer, FillLayer):
            for h, color in layer.fills.items():
                fill_colors[(h.q, h.r)] = color.name()
            for h, tex in layer.textures.items():
                fill_textures[(h.q, h.r)] = tex
    for layer in project.layer_stack:
        if isinstance(layer, HexsideLayer):
            layer.set_fill_context(fill_colors, fill_textures)
    # Supply the map-boundary predicate to Fill layers so Grunge's
    # extend-at-edge option can detect out-of-map neighbours in the export.
    for layer in project.layer_stack:
        if isinstance(layer, FillLayer):
            layer.set_valid_hex_predicate(config.is_valid_hex)

    # 3. Layers bottom-to-top (split sketch/text/asset layers with over-grid objects)
    over_grid_layers: list = []
    visible_layers = [l for l in project.layer_stack if l.visible]
    total_layers = len(visible_layers)
    for layer_idx, layer in enumerate(visible_layers):
        if progress_cb:
            progress_cb(
                layer_idx, total_layers,
                f"Rendering layer {layer_idx + 1}/{total_layers}: "
                f"{getattr(layer, 'name', type(layer).__name__)}",
            )
        if isinstance(layer, (SketchLayer, TextLayer, AssetLayer)) and layer.has_over_grid_objects:
            over_grid_layers.append(layer)
            painter.save()
            painter.setOpacity(layer.opacity)
            if layer.clip_to_grid:
                painter.setClipPath(grid_clip)
            layer.paint_filtered(painter, bounds, layout, over_grid=False)
            painter.restore()
            continue
        painter.save()
        painter.setOpacity(layer.opacity)
        if layer.clip_to_grid:
            painter.setClipPath(grid_clip)
        layer.paint(painter, bounds, layout)
        painter.restore()

    # 4. Global lighting tint (over layers, under grid)
    if config.global_lighting_enabled and config.global_lighting_opacity > 0:
        color = QColor(config.global_lighting_color)
        color.setAlpha(config.global_lighting_opacity)
        hex_path = config.get_grid_clip_path()
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(hex_path)
        painter.restore()

    # 4b. Grain overlay (after lighting tint, before grid)
    if config.grain_enabled and config.grain_intensity > 0:
        tile = config.get_grain_tile()
        if tile is not None and not tile.isNull():
            hex_path = config.get_grid_clip_path()
            map_bounds = config.get_map_pixel_bounds()
            painter.save()
            painter.setClipPath(hex_path)
            painter.setOpacity(config.grain_intensity / 100.0)
            painter.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_Overlay
            )
            painter.drawTiledPixmap(
                map_bounds.toAlignedRect(), QPixmap.fromImage(tile)
            )
            painter.restore()

    # 5. Collect dot/coord color overrides + Hide-Hex marks from visible fill layers
    dot_overrides = {}
    coord_overrides = {}
    hidden_hexes: set = set()
    hidden_coord_hexes: set = set()
    for layer in project.layer_stack:
        if layer.visible and hasattr(layer, 'dot_colors'):
            dot_overrides.update(layer.dot_colors)
        if layer.visible and hasattr(layer, 'coord_colors'):
            coord_overrides.update(layer.coord_colors)
        if layer.visible and hasattr(layer, 'hidden_hexes'):
            hidden_hexes |= layer.hidden_hexes
        if layer.visible and hasattr(layer, 'hidden_coord_hexes'):
            hidden_coord_hexes |= layer.hidden_coord_hexes
    # Propagate hidden hexes to hexside layers so their decorators also
    # disappear on hidden hexes in the export.
    for layer in project.layer_stack:
        if isinstance(layer, HexsideLayer):
            layer.set_hidden_hexes(hidden_hexes)

    # 6. Grid overlay (conditional) — hide grid lines, dots and coords
    # for hexes marked by Fill Layer's Hide Hex mode.
    if config.show_grid:
        project.grid_renderer.paint(
            painter, bounds, layout, config,
            dot_overrides, coord_overrides, hidden_hexes,
            hidden_coord_hexes,
        )

    # 7. Over-grid objects (sketch + text) above grid
    for layer in over_grid_layers:
        painter.save()
        painter.setOpacity(layer.opacity)
        if layer.clip_to_grid:
            painter.setClipPath(grid_clip)
        layer.paint_filtered(painter, bounds, layout, over_grid=True)
        painter.restore()


def export_png(
    project: Project, file_path: str, settings: ExportSettings,
    progress_cb=None,
) -> tuple[bool, int, int]:
    """Export map as PNG image.

    Returns ``(success, dropped_effect_layers, downscaled_effect_layers)``.
    """
    export_config = _make_export_config(project.grid_config, settings)
    if settings.include_image_overhang:
        bounds = _get_extended_bounds(project, export_config)
    else:
        bounds = _get_export_bounds(export_config)
    if bounds.isEmpty():
        return (False, 0, 0)

    # Disk-cached rendering path — spill each layer to a temp PNG then
    # composite.  Keeps peak RAM bounded on huge exports.
    if settings.disk_cached_rendering:
        return _export_png_disk_cached(project, file_path, settings,
                                        export_config, bounds)

    scale = settings.dpi / 96.0
    margin = 0 if export_config.half_hexes else 20
    width = int(bounds.width() * scale) + margin * 2
    height = int(bounds.height() * scale) + margin * 2

    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(project.grid_config.canvas_bg_color)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.translate(margin - bounds.x() * scale, margin - bounds.y() * scale)
    painter.scale(scale, scale)

    dropped, downscaled = _paint_map(
        painter, project, bounds, export_config,
        settings.single_layer_id, export_scale=scale,
        cap_gb=settings.max_effect_memory_gb,
        progress_cb=progress_cb,
    )
    painter.end()

    return (image.save(file_path), dropped, downscaled)


def _export_png_disk_cached(
    project: Project, file_path: str, settings: ExportSettings,
    export_config: HexGridConfig, bounds: QRectF,
) -> tuple[bool, int, int]:
    """Disk-cached PNG export (Plan C).

    Workflow:
      1. For each visible layer: render into its own transparent PNG at
         full export resolution (with all effects baked in) inside
         ``%APPDATA%/WargameMapTool/temp_export_<timestamp>/``.
      2. After all layers rendered: open each temp PNG and composite
         to the final output image.
      3. Clean up the temp folder.

    Peak RAM: only ONE layer + the output in memory at a time, plus the
    per-layer shadow helper buffers.  Independent of layer count — so
    50+ layers on a huge map work on modest hardware.

    Grid overlay + global lighting + grain + border fill are rendered
    in a final "chrome pass" to the output image (fast, small).
    """
    import tempfile
    import shutil
    import datetime
    import time
    from app.io.user_data import get_appdata_dir

    scale = settings.dpi / 96.0
    margin = 0 if export_config.half_hexes else 20
    width = int(bounds.width() * scale) + margin * 2
    height = int(bounds.height() * scale) + margin * 2

    # Temp folder under AppData, timestamped so parallel exports don't clash.
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    temp_root = os.path.join(get_appdata_dir(), f"temp_export_{stamp}")
    try:
        os.makedirs(temp_root, exist_ok=True)
    except OSError as e:
        print(f"[export] Could not create temp folder: {e}")
        return (False, 0, 0)

    # Final output image + painter.  We blit layer PNGs into this.
    final = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    final.fill(project.grid_config.canvas_bg_color)

    total_dropped = 0
    total_downscaled = 0

    try:
        # Set quality flags once for the whole export job.
        import app.layers.draw_layer as _dl
        import app.layers.fill_layer as _fl
        prev_gfx = Layer._gfx_effects_enabled
        prev_eb = _dl._edge_bleed_quality
        prev_fq = _fl._quality_mode
        prev_sl = Layer._sharp_lines
        prev_cap = Layer._shadow_composite_cap_override
        Layer._gfx_effects_enabled = True
        _dl.set_edge_bleed_quality_mode(True)
        _fl.set_fill_quality_mode(True)
        Layer._sharp_lines = True
        # Disk-cache mode still honours max_effect_memory_gb for per-layer
        # safety.  Each layer's composite stays bounded by the cap →
        # downscale fallback can still kick in but one layer at a time.
        cap_pixels = max(
            Layer._SHADOW_COMPOSITE_CAP_PIXELS,
            settings.max_effect_memory_gb * (1024 ** 3) // 4,
        )
        Layer._shadow_composite_cap_override = cap_pixels

        layout = export_config.create_layout()
        grid_clip = export_config.get_grid_clip_path()

        # 1. Border fill (pre-layer) → directly into final.
        p_final = QPainter(final)
        p_final.setRenderHint(QPainter.RenderHint.Antialiasing)
        p_final.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p_final.translate(margin - bounds.x() * scale, margin - bounds.y() * scale)
        p_final.scale(scale, scale)
        project.grid_renderer.paint_border_fill(p_final, layout, export_config)
        p_final.end()

        # 2. Each visible layer → one temp PNG at output-size, then composite.
        visible_layers = [l for l in project.layer_stack if l.visible]
        if settings.single_layer_id is not None:
            visible_layers = [l for l in visible_layers if l.id == settings.single_layer_id]

        # Collect fill-context for Hexside layers.
        fill_colors: dict[tuple[int, int], str] = {}
        fill_textures: dict[tuple[int, int], object] = {}
        for layer in project.layer_stack:
            if layer.visible and isinstance(layer, FillLayer):
                for h, color in layer.fills.items():
                    fill_colors[(h.q, h.r)] = color.name()
                for h, tex in layer.textures.items():
                    fill_textures[(h.q, h.r)] = tex
        for layer in project.layer_stack:
            if isinstance(layer, HexsideLayer):
                layer.set_fill_context(fill_colors, fill_textures)
            if isinstance(layer, FillLayer):
                layer.set_valid_hex_predicate(export_config.is_valid_hex)

        # Hidden-hex union for the grid overlay below.
        hidden_hexes: set = set()
        for layer in project.layer_stack:
            if layer.visible and hasattr(layer, 'hidden_hexes'):
                hidden_hexes |= layer.hidden_hexes
        for layer in project.layer_stack:
            if isinstance(layer, HexsideLayer):
                layer.set_hidden_hexes(hidden_hexes)

        dot_overrides = {}
        coord_overrides = {}
        for layer in project.layer_stack:
            if layer.visible and hasattr(layer, 'dot_colors'):
                dot_overrides.update(layer.dot_colors)
            if layer.visible and hasattr(layer, 'coord_colors'):
                coord_overrides.update(layer.coord_colors)

        for idx, layer in enumerate(visible_layers):
            temp_path = os.path.join(temp_root, f"layer_{idx:03d}.png")
            # Reset counters per-layer.
            Layer._shadow_composite_dropped_layers = 0
            Layer._shadow_composite_downscaled_layers = 0

            layer_img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            if layer_img.isNull():
                # Out of memory: skip this layer gracefully.
                print(f"[export] Could not allocate layer image for '{layer.name}', skipping")
                continue
            layer_img.fill(Qt.GlobalColor.transparent)
            lp = QPainter(layer_img)
            lp.setRenderHint(QPainter.RenderHint.Antialiasing)
            lp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            lp.translate(margin - bounds.x() * scale, margin - bounds.y() * scale)
            lp.scale(scale, scale)
            lp.setOpacity(layer.opacity)
            if layer.clip_to_grid:
                lp.setClipPath(grid_clip)
            # Blend-mode awareness: BackgroundImageLayer with a
            # non-Normal blend mode must NOT bake the composition into
            # its own layer_img (the target is transparent — Multiply
            # etc. produce zero).  Render it with blend_mode temporarily
            # disabled, then apply the Qt composition mode at the FINAL
            # blit against the growing composite in ``final``.
            blend_comp_mode = None
            from app.layers.background_layer import BackgroundImageLayer
            if isinstance(layer, BackgroundImageLayer):
                blend_comp_mode = layer.get_composition_mode()
                if blend_comp_mode is not None:
                    saved_bm = layer.blend_mode
                    layer.blend_mode = "normal"
            try:
                # Over-grid sub-layers (Sketch / Text / Asset) have both
                # parts painted onto this layer image — the grid overlay
                # will go on top later.
                if isinstance(layer, (SketchLayer, TextLayer, AssetLayer)) and layer.has_over_grid_objects:
                    layer.paint_filtered(lp, bounds, layout, over_grid=False)
                    layer.paint_filtered(lp, bounds, layout, over_grid=True)
                else:
                    layer.paint(lp, bounds, layout)
            finally:
                if blend_comp_mode is not None:
                    layer.blend_mode = saved_bm
            lp.end()
            total_dropped += int(getattr(Layer, "_shadow_composite_dropped_layers", 0))
            total_downscaled += int(getattr(Layer, "_shadow_composite_downscaled_layers", 0))
            # Save to disk as compressed PNG (much smaller than raw).
            if not layer_img.save(temp_path, "PNG"):
                print(f"[export] Could not write temp PNG for '{layer.name}'")
                continue
            # Free the layer image before loading the next one.
            del layer_img

            # Immediately composite this temp PNG into the final image.
            # Streaming the composite keeps only 1 layer image + final in RAM.
            tmp_loaded = QImage(temp_path)
            if tmp_loaded.isNull():
                continue
            p_final = QPainter(final)
            if blend_comp_mode is not None:
                p_final.setCompositionMode(blend_comp_mode)
            p_final.drawImage(0, 0, tmp_loaded)
            p_final.end()
            del tmp_loaded

        # 3. Final chrome: global lighting, grain, grid overlay.
        p_final = QPainter(final)
        p_final.setRenderHint(QPainter.RenderHint.Antialiasing)
        p_final.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p_final.translate(margin - bounds.x() * scale, margin - bounds.y() * scale)
        p_final.scale(scale, scale)
        if export_config.global_lighting_enabled and export_config.global_lighting_opacity > 0:
            color = QColor(export_config.global_lighting_color)
            color.setAlpha(export_config.global_lighting_opacity)
            hex_path = export_config.get_grid_clip_path()
            p_final.setPen(Qt.PenStyle.NoPen)
            p_final.setBrush(color)
            p_final.drawPath(hex_path)
        if export_config.grain_enabled and export_config.grain_intensity > 0:
            tile = export_config.get_grain_tile()
            if tile is not None and not tile.isNull():
                hex_path = export_config.get_grid_clip_path()
                map_bounds = export_config.get_map_pixel_bounds()
                p_final.save()
                p_final.setClipPath(hex_path)
                p_final.setOpacity(export_config.grain_intensity / 100.0)
                p_final.setCompositionMode(
                    QPainter.CompositionMode.CompositionMode_Overlay,
                )
                p_final.drawTiledPixmap(
                    map_bounds.toAlignedRect(), QPixmap.fromImage(tile),
                )
                p_final.restore()
        if export_config.show_grid:
            project.grid_renderer.paint(
                p_final, bounds, layout, export_config,
                dot_overrides, coord_overrides, hidden_hexes,
                hidden_coord_hexes,
            )
        p_final.end()

        # 4. Save final.
        ok = final.save(file_path)
    finally:
        # Restore flags.
        Layer._gfx_effects_enabled = prev_gfx
        _dl.set_edge_bleed_quality_mode(prev_eb)
        _fl.set_fill_quality_mode(prev_fq)
        Layer._sharp_lines = prev_sl
        Layer._shadow_composite_cap_override = prev_cap
        # Clean up temp folder.
        try:
            shutil.rmtree(temp_root)
        except OSError as e:
            print(f"[export] Could not clean up temp folder {temp_root}: {e}")

    return (ok, total_dropped, total_downscaled)


def export_pdf(
    project: Project, file_path: str, settings: ExportSettings,
    progress_cb=None,
) -> tuple[bool, int, int]:
    """Export map as PDF document.

    Returns ``(success, dropped_effect_layers, downscaled_effect_layers)``.
    """
    from PySide6.QtGui import QPdfWriter

    export_config = _make_export_config(project.grid_config, settings)
    if settings.include_image_overhang:
        bounds = _get_extended_bounds(project, export_config)
    else:
        bounds = _get_export_bounds(export_config)
    if bounds.isEmpty():
        return (False, 0, 0)

    writer = QPdfWriter(file_path)

    # Page size exactly matches the map bounds.
    # MM_TO_PX = 96/25.4  →  mm_per_px = 25.4/96
    mm_per_px = 1.0 / MM_TO_PX
    w_mm = bounds.width() * mm_per_px
    h_mm = bounds.height() * mm_per_px

    # setPageLayout is more reliable than setPageSize for custom sizes in Qt 6.
    # Portrait orientation with explicit w×h keeps the dimensions as-is.
    writer.setPageLayout(QPageLayout(
        QPageSize(QSizeF(w_mm, h_mm), QPageSize.Unit.Millimeter),
        QPageLayout.Orientation.Portrait,
        QMarginsF(0, 0, 0, 0),
    ))

    resolution = writer.resolution()
    # World coordinates are at 96 DPI (MM_TO_PX = 96/25.4).
    # QPdfWriter device units are at `resolution` DPI.
    # → scale = resolution / 96  (NOT /72 which would overflow by 33 %)
    scale = resolution / 96.0

    painter = QPainter(writer)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.scale(scale, scale)
    painter.translate(-bounds.x(), -bounds.y())

    dropped, downscaled = _paint_map(
        painter, project, bounds, export_config,
        settings.single_layer_id, export_scale=scale,
        cap_gb=settings.max_effect_memory_gb,
        progress_cb=progress_cb,
    )
    painter.end()

    return (True, dropped, downscaled)


def render_layer_to_image(
    project: Project, layer_id: str, file_path: str, dpi: int = 192,
) -> bool:
    """Render a single layer to a PNG image at export quality.

    Mirrors the PNG-export pipeline (same scale derivation, same forced
    performance settings via ``_paint_map``) so the output looks EXACTLY
    like exporting the layer as a PNG — regardless of what the user has
    toggled in the Performance dialog.  Default DPI 192 = 2× native
    (96 DPI) → matches the max Draw-mask resolution so brush strokes
    aren't bilinearly upsampled from a 2× mask into a higher-res
    target buffer.  Caller can override for layer types that benefit
    from higher DPI (e.g. pure vector / texture layers).

    Transparent background, no grid / dots / coords overlays.

    Returns True on success.
    """
    config = project.grid_config
    bounds = config.get_effective_bounds()
    if bounds.isEmpty():
        return False

    scale = dpi / 96.0
    width = max(1, int(bounds.width() * scale))
    height = max(1, int(bounds.height() * scale))

    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.translate(-bounds.x() * scale, -bounds.y() * scale)
    painter.scale(scale, scale)

    # Use the real config (no export overrides) but suppress grid
    render_config = copy.copy(config)
    render_config.show_grid = False
    render_config.show_center_dots = False
    render_config.show_coordinates = False
    _paint_map(
        painter, project, bounds, render_config,
        single_layer_id=layer_id, export_scale=scale,
    )

    painter.end()
    return image.save(file_path)


def export_hexmap(project: Project, file_path: str) -> bool:
    """Export map as .hexmap file (project copy without changing project state)."""
    data = {
        "version": 1,
        "grid": project.grid_config.serialize(),
        "layers": [layer.serialize() for layer in project.layer_stack],
    }
    tmp_path = file_path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, file_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise
    return True
