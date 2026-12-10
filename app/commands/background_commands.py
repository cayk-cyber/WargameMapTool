"""Commands for background image editing."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from app.commands.command import Command
from app.layers.background_layer import BackgroundImageLayer


class EditImageCommand(Command):
    """Replace the background layer's QImage (Posterize, Delete Selection, Outline)."""

    def __init__(self, layer: BackgroundImageLayer, new_image: QImage, description: str = "Edit Image"):
        self._layer = layer
        self._new_image = new_image.copy()
        self._old_image: QImage | None = None
        self._desc = description

    def execute(self) -> None:
        old = self._layer.get_qimage()
        self._old_image = old.copy() if (old and not old.isNull()) else None
        self._layer.set_qimage(self._new_image.copy())

    def undo(self) -> None:
        if self._old_image and not self._old_image.isNull():
            self._layer.set_qimage(self._old_image.copy())
        else:
            self._layer.set_qimage(QImage())

    @property
    def description(self) -> str:
        return self._desc


class BakeImageBlendCommand(Command):
    """Flatten a BackgroundImageLayer's active blend-mode effect into a new
    BackgroundImageLayer sitting directly above the source.

    The baked layer contains only the pixels the source image actually
    covered (its alpha mask) — pre-composited with every visible layer
    beneath the source using the chosen blend formula.  After baking:
      - the new layer has ``blend_mode = "normal"`` so it renders as a
        plain overlay;
      - the ORIGINAL source layer is marked invisible (not deleted) so
        the user can re-enable or re-bake it later;
      - Undo restores the source's visibility and removes the baked layer.

    The baked image is anchored at the source image's world rect and
    uses the source's native pixel resolution — no up- or down-sampling.
    """

    def __init__(self, project, layer_stack, source_layer):
        self._project = project
        self._layer_stack = layer_stack
        self._source_layer = source_layer
        self._created_layer: BackgroundImageLayer | None = None
        self._old_visible: bool = True
        self._source_idx: int = -1

    def _find_source_index(self) -> int:
        for i, l in enumerate(self._layer_stack):
            if l is self._source_layer:
                return i
        return -1

    def execute(self) -> None:
        import math
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QImage, QPainter

        src = self._source_layer
        img = src.get_qimage()
        if img is None or img.isNull():
            return
        self._source_idx = self._find_source_index()
        if self._source_idx < 0:
            return
        self._old_visible = src.visible

        iw = img.width()
        ih = img.height()
        if iw <= 0 or ih <= 0 or src.scale <= 0:
            return

        # World rect the image occupies.  When Morph is active the
        # image is rendered into an arbitrary quadrilateral whose
        # bounding box can be much larger than offset+scale — honour
        # that so the baked PNG covers EVERYTHING the live source
        # paints (not just the un-morphed rectangle).
        use_morph = (
            src.has_custom_morph()
            or (src.morph_enabled and src.morph_corners is not None)
        )
        if use_morph:
            corners = src.get_morph_corners() or []
            xs = [c[0] for c in corners]
            ys = [c[1] for c in corners]
            if not xs or not ys:
                return
            bounds_world = QRectF(
                min(xs), min(ys),
                max(xs) - min(xs), max(ys) - min(ys),
            )
        else:
            bounds_world = QRectF(
                src.offset_x, src.offset_y,
                iw * src.scale, ih * src.scale,
            )

        if bounds_world.isEmpty():
            return

        # Target buffer resolution — keep roughly the source's native
        # pixel density (1 image-pixel per src.scale world units).
        # Without morph this is exactly iw × ih; with morph the quad
        # bounding box may be bigger so the buffer grows accordingly.
        # Capped at 100 Mpx to avoid pathological allocations when the
        # user morphed one corner way off the map.
        density = 1.0 / float(src.scale) if src.scale > 0 else 1.0
        w_px = max(1, int(math.ceil(bounds_world.width() * density)))
        h_px = max(1, int(math.ceil(bounds_world.height() * density)))
        _CAP = 100_000_000
        if w_px * h_px > _CAP:
            sf = math.sqrt(_CAP / (w_px * h_px))
            w_px = max(1, int(w_px * sf))
            h_px = max(1, int(h_px * sf))
        layout = self._project.grid_config.create_layout()

        def _make_buffer() -> tuple[QImage, QPainter]:
            buf = QImage(w_px, h_px, QImage.Format.Format_ARGB32_Premultiplied)
            buf.fill(Qt.GlobalColor.transparent)
            p = QPainter(buf)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            # Map world → image-pixel coords.
            p.scale(w_px / bounds_world.width(), h_px / bounds_world.height())
            p.translate(-bounds_world.x(), -bounds_world.y())
            return buf, p

        # 1) Composite of every VISIBLE layer strictly below the source.
        below_buf, bp = _make_buffer()
        for i in range(self._source_idx):
            layer = self._layer_stack[i] if hasattr(self._layer_stack, "__getitem__") else list(self._layer_stack)[i]
            if not layer.visible:
                continue
            bp.save()
            bp.setOpacity(layer.opacity)
            layer.paint(bp, bounds_world, layout)
            bp.restore()
        bp.end()

        # 2) Same composite PLUS the source layer blended on top.  Must
        #    use a COPY of below_buf so the blend formula sees the real
        #    destination pixels underneath.
        blended = below_buf.copy()
        blp = QPainter(blended)
        blp.setRenderHint(QPainter.RenderHint.Antialiasing)
        blp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        blp.scale(w_px / bounds_world.width(), h_px / bounds_world.height())
        blp.translate(-bounds_world.x(), -bounds_world.y())
        blp.setOpacity(src.opacity)
        src.paint(blp, bounds_world, layout)  # uses current blend_mode
        blp.end()

        # 3) Alpha mask of the source image: where did the image actually
        #    draw non-transparent pixels?  Render with blend_mode forced
        #    to "normal" so we capture the pure alpha footprint.
        mask_buf, mp = _make_buffer()
        old_bm = src.blend_mode
        src.blend_mode = "normal"
        try:
            mp.setOpacity(1.0)  # full alpha footprint
            src.paint(mp, bounds_world, layout)
        finally:
            src.blend_mode = old_bm
            mp.end()

        # 4) Clip ``blended`` down to the source image's alpha footprint
        #    using DestinationIn.  Outside the footprint the baked layer
        #    is transparent so lower layers render through unchanged; the
        #    blend effect is baked in only where the source image covered.
        cp = QPainter(blended)
        cp.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_DestinationIn,
        )
        cp.drawImage(0, 0, mask_buf)
        cp.end()

        # 5) Build the new Image layer at the same world position.
        baked = BackgroundImageLayer(f"{src.name} (baked blend)")
        baked.set_qimage(blended)
        baked.offset_x = bounds_world.x()
        baked.offset_y = bounds_world.y()
        baked.scale = bounds_world.width() / w_px
        baked.opacity = 1.0  # already incorporates source opacity
        baked.blend_mode = "normal"
        baked.clip_to_grid = src.clip_to_grid
        self._created_layer = baked

        # Insert directly above the source layer and hide the source so
        # the composite does not render twice.
        self._layer_stack.add_layer(baked, index=self._source_idx + 1)
        src.visible = False
        src.mark_dirty()

    def undo(self) -> None:
        if self._created_layer is not None:
            for i, l in enumerate(self._layer_stack):
                if l is self._created_layer:
                    self._layer_stack.remove_layer(i)
                    break
            self._created_layer = None
        self._source_layer.visible = self._old_visible
        self._source_layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Bake Image Blend to New Layer"


class SetBlendModeCommand(Command):
    """Set the ``blend_mode`` of a Background Image layer in one undoable
    step.  The blend mode controls how the image compositor combines this
    layer's pixels with whatever is drawn below (Normal / Multiply /
    Screen / Overlay / Darken / Lighten / Color Dodge / Color Burn /
    Hard Light / Soft Light / Difference / Exclusion / Plus).  The
    underlying pixel data of this image and the layers below is NEVER
    modified — the blend is purely a render-time effect."""

    def __init__(self, layer: BackgroundImageLayer, new_mode: str):
        self._layer = layer
        self._new_mode = str(new_mode)
        self._old_mode = str(layer.blend_mode)

    def execute(self) -> None:
        self._layer.blend_mode = self._new_mode
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._layer.blend_mode = self._old_mode
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return f"Set Image Blend Mode to {self._new_mode}"


class SetBlendStrengthCommand(Command):
    """Set the ``blend_strength`` of a Background Image layer in one
    undoable step.  Range 0.0–1.0, applied as an opacity multiplier
    INSIDE the blend path (independent of the layer-level opacity
    slider)."""

    def __init__(self, layer: BackgroundImageLayer, new_strength: float):
        self._layer = layer
        self._new = max(0.0, min(1.0, float(new_strength)))
        self._old = float(layer.blend_strength)

    def execute(self) -> None:
        self._layer.blend_strength = self._new
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._layer.blend_strength = self._old
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return f"Set Image Blend Strength to {int(round(self._new * 100))}%"


class SetImageTransformCommand(Command):
    """Set scale + offset (and optionally hex-grid anchor) of a background
    image layer in one undoable step.

    Used by the 'Define Hexgrid' feature to fit an existing map image to the
    app's hex grid size and align it to a hex center, and to remember the
    anchor pixel + orientation so the 'Snap image hex to map' checkbox can
    keep the alignment during drags.
    """

    def __init__(
        self,
        layer: BackgroundImageLayer,
        new_scale: float,
        new_offset_x: float,
        new_offset_y: float,
        new_anchor_px: tuple[float, float] | None = None,
        new_anchor_orientation: str | None = None,
        description: str = "Fit Image to Hexgrid",
    ):
        self._layer = layer
        self._new_scale = float(new_scale)
        self._new_ox = float(new_offset_x)
        self._new_oy = float(new_offset_y)
        self._new_anchor = new_anchor_px
        self._new_orient = new_anchor_orientation
        self._old_scale = float(layer.scale)
        self._old_ox = float(layer.offset_x)
        self._old_oy = float(layer.offset_y)
        self._old_anchor = layer.hex_anchor_px
        self._old_orient = layer.hex_anchor_orientation
        self._desc = description

    def execute(self) -> None:
        self._layer.scale = self._new_scale
        self._layer.offset_x = self._new_ox
        self._layer.offset_y = self._new_oy
        if self._new_anchor is not None:
            self._layer.hex_anchor_px = self._new_anchor
        if self._new_orient is not None:
            self._layer.hex_anchor_orientation = self._new_orient
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._layer.scale = self._old_scale
        self._layer.offset_x = self._old_ox
        self._layer.offset_y = self._old_oy
        self._layer.hex_anchor_px = self._old_anchor
        self._layer.hex_anchor_orientation = self._old_orient
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return self._desc


class SetMorphCornersCommand(Command):
    """Set the 4 corner-morph points of a background image layer in one
    undoable step.  Used by the Morph edit mode when the user drags a
    single handle to a new position."""

    def __init__(
        self,
        layer: BackgroundImageLayer,
        new_corners: list[tuple[float, float]],
        description: str = "Morph Image Corner",
    ):
        self._layer = layer
        self._new = [(float(x), float(y)) for (x, y) in new_corners]
        old = layer.get_morph_corners() or layer._default_morph_corners() or []
        self._old = [(float(x), float(y)) for (x, y) in old]
        self._desc = description

    def execute(self) -> None:
        self._layer.morph_corners = list(self._new)
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._layer.morph_corners = list(self._old)
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return self._desc


class SetMorphEnabledCommand(Command):
    """Toggle corner-morph mode on a background image layer (and lazily
    initialise the 4 corner points to the current rectangle on first enable)."""

    def __init__(self, layer: BackgroundImageLayer, enabled: bool):
        self._layer = layer
        self._new = bool(enabled)
        self._old = bool(layer.morph_enabled)
        self._prev_corners = (
            list(layer.morph_corners) if layer.morph_corners is not None else None
        )

    def execute(self) -> None:
        self._layer.morph_enabled = self._new
        if self._new and self._layer.morph_corners is None:
            self._layer.morph_corners = self._layer._default_morph_corners()
        self._layer.mark_dirty()

    def undo(self) -> None:
        self._layer.morph_enabled = self._old
        self._layer.morph_corners = (
            list(self._prev_corners) if self._prev_corners is not None else None
        )
        self._layer.mark_dirty()

    @property
    def description(self) -> str:
        return "Toggle Image Morph"


class ApplyToNewLayerCommand(Command):
    """Create a new image layer from an edited image, positioned like
    the source.

    The new layer inherits the FULL transform from the source:
      * offset_x / offset_y
      * scale
      * morph_corners (deep-copied so later source edits don't mutate
        the new layer's corners)
      * clip_to_grid  ("cut at edges" toggle — matches source)
      * locked        ("lock position and zoom" toggle — matches source)
    This is the same behaviour as a Copy-Transform + Paste-Transform
    done explicitly, so the edited image lands over the original
    pixel-for-pixel and keeps the same lock + clip state.
    """

    def __init__(
        self,
        layer_stack,
        source_layer: BackgroundImageLayer,
        new_image: QImage,
    ):
        self._layer_stack = layer_stack
        self._source = source_layer
        self._new_image = new_image.copy()
        self._new_layer: BackgroundImageLayer | None = None
        self._insert_index: int = -1

    def execute(self) -> None:
        # Find source position in stack
        src_idx = -1
        for i, lyr in enumerate(self._layer_stack):
            if lyr is self._source:
                src_idx = i
                break
        self._insert_index = src_idx + 1 if src_idx >= 0 else len(self._layer_stack)

        self._new_layer = BackgroundImageLayer(f"{self._source.name} (edited)")
        self._new_layer.set_qimage(self._new_image.copy())
        # Full transform inheritance (mirrors Paste-Transform semantics).
        self._new_layer.offset_x = self._source.offset_x
        self._new_layer.offset_y = self._source.offset_y
        self._new_layer.scale = self._source.scale
        # Deep-copy morph_corners so the new layer owns its own list.
        src_morph = getattr(self._source, "morph_corners", None)
        self._new_layer.morph_corners = (
            [tuple(c) for c in src_morph] if src_morph is not None else None
        )
        # clip_to_grid + locked mirror the source so the edited image
        # behaves identically on the canvas.
        self._new_layer.clip_to_grid = bool(self._source.clip_to_grid)
        self._new_layer.locked = bool(getattr(self._source, "locked", False))
        self._layer_stack.add_layer(self._new_layer, self._insert_index)

    def undo(self) -> None:
        if self._new_layer is None:
            return
        for i, lyr in enumerate(self._layer_stack):
            if lyr is self._new_layer:
                self._layer_stack.remove_layer(i)
                break

    @property
    def description(self) -> str:
        return "Apply to New Layer"


class MergeDownCommand(Command):
    """Merge the active image layer down onto the image layer directly below."""

    def __init__(self, layer_stack, upper: BackgroundImageLayer, lower: BackgroundImageLayer):
        self._layer_stack = layer_stack
        self._upper = upper
        self._lower = lower
        # Undo snapshots
        self._old_lower_image: QImage | None = None
        self._old_lower_offset_x: float = 0.0
        self._old_lower_offset_y: float = 0.0
        self._old_lower_has_edits: bool = False
        self._old_clip_to_grid: bool = False
        self._upper_index: int = -1

    @staticmethod
    def _world_bounds(layer: BackgroundImageLayer) -> tuple[float, float, float, float]:
        """Return (x0, y0, x1, y1) covering everything the layer actually
        paints in world space.  Respects morph corners so a warped image
        contributes its full warped footprint, not just its axis-aligned
        offset+scale rectangle (= old bug)."""
        use_morph = (
            layer.has_custom_morph()
            or (layer.morph_enabled and layer.morph_corners is not None)
        )
        if use_morph:
            corners = layer.get_morph_corners() or []
            if corners:
                xs = [c[0] for c in corners]
                ys = [c[1] for c in corners]
                return (min(xs), min(ys), max(xs), max(ys))
        w = layer.image_width() * layer.scale
        h = layer.image_height() * layer.scale
        return (
            layer.offset_x, layer.offset_y,
            layer.offset_x + w, layer.offset_y + h,
        )

    def execute(self) -> None:
        # Snapshot lower layer for undo
        lower_img = self._lower.get_qimage()
        self._old_lower_image = lower_img.copy() if lower_img and not lower_img.isNull() else None
        self._old_lower_offset_x = self._lower.offset_x
        self._old_lower_offset_y = self._lower.offset_y
        self._old_lower_has_edits = self._lower._has_edits

        # Find upper layer index before removal
        for i, lyr in enumerate(self._layer_stack):
            if lyr is self._upper:
                self._upper_index = i
                break

        # Compute world-space bounding boxes (honouring morph corners).
        l_x0, l_y0, l_x1, l_y1 = self._world_bounds(self._lower)
        u_x0, u_y0, u_x1, u_y1 = self._world_bounds(self._upper)

        # Union bounding box in world space
        min_x = min(l_x0, u_x0)
        min_y = min(l_y0, u_y0)
        max_x = max(l_x1, u_x1)
        max_y = max(l_y1, u_y1)

        # New canvas in lower layer's pixel scale
        if self._lower.scale <= 0:
            return
        new_w = max(1, int(round((max_x - min_x) / self._lower.scale)))
        new_h = max(1, int(round((max_y - min_y) / self._lower.scale)))

        merged = QImage(new_w, new_h, QImage.Format.Format_ARGB32_Premultiplied)
        merged.fill(Qt.GlobalColor.transparent)

        p = QPainter(merged)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # Painter is now in WORLD coords with origin at (min_x, min_y).
        # layer.paint() expects world-coord painters and handles both
        # morph corners AND tile mode internally.
        p.scale(1.0 / self._lower.scale, 1.0 / self._lower.scale)
        p.translate(-min_x, -min_y)

        world_vp = QRectF(min_x, min_y, max_x - min_x, max_y - min_y)

        # Merge-down historically used straight source-over compositing
        # (no blend formula).  Preserve that semantic by forcing both
        # layers to blend_mode="normal" during the render, then
        # restoring.  Users who want the blend baked in should use
        # "Bake Blend to New Layer" before merging.
        saved_bm = (self._lower.blend_mode, self._upper.blend_mode)
        try:
            self._lower.blend_mode = "normal"
            self._upper.blend_mode = "normal"
            # Lower first (opaque base layer), then upper with its opacity.
            p.setOpacity(1.0)
            self._lower.paint(p, world_vp, None)
            p.setOpacity(self._upper.opacity)
            self._upper.paint(p, world_vp, None)
        finally:
            self._lower.blend_mode = saved_bm[0]
            self._upper.blend_mode = saved_bm[1]
            p.end()

        # Convert to standard ARGB32 format
        merged = merged.convertToFormat(QImage.Format.Format_ARGB32)

        # Update lower layer
        self._lower.set_qimage(merged)
        self._lower.offset_x = min_x
        self._lower.offset_y = min_y
        self._old_clip_to_grid = self._lower.clip_to_grid
        self._lower.clip_to_grid = True

        # Remove upper layer from stack
        if self._upper_index >= 0:
            self._layer_stack.remove_layer(self._upper_index)

    def undo(self) -> None:
        # Restore lower layer image and position
        if self._old_lower_image and not self._old_lower_image.isNull():
            self._lower.set_qimage(self._old_lower_image.copy())
        else:
            self._lower.set_qimage(QImage())
        self._lower.offset_x = self._old_lower_offset_x
        self._lower.offset_y = self._old_lower_offset_y
        self._lower._has_edits = self._old_lower_has_edits
        self._lower.clip_to_grid = self._old_clip_to_grid
        self._lower.mark_dirty()

        # Re-insert upper layer at original position
        if self._upper_index >= 0:
            self._layer_stack.add_layer(self._upper, self._upper_index)

    @property
    def description(self) -> str:
        return "Merge Down"


class PaintBrushCommand(Command):
    """Capture before/after for a paint brush stroke on the background image."""

    def __init__(self, layer: BackgroundImageLayer):
        self._layer = layer
        self._old_image: QImage | None = None
        self._new_image: QImage | None = None

    def begin(self) -> None:
        """Call before starting a paint stroke to capture initial state."""
        old = self._layer.get_qimage()
        self._old_image = old.copy() if (old and not old.isNull()) else None

    def commit(self) -> None:
        """Call after finishing a stroke to capture the result."""
        current = self._layer.get_qimage()
        self._new_image = current.copy() if (current and not current.isNull()) else None

    def execute(self) -> None:
        if self._new_image and not self._new_image.isNull():
            self._layer.set_qimage(self._new_image.copy())

    def undo(self) -> None:
        if self._old_image and not self._old_image.isNull():
            self._layer.set_qimage(self._old_image.copy())
        else:
            self._layer.set_qimage(QImage())

    @property
    def description(self) -> str:
        return "Paint on image"
