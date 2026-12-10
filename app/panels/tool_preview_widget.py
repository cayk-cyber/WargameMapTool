"""Live preview of the current drawing tool's output.

Sits in the right dock above the minimap.  For every supported layer
type it builds a throwaway mini-project seeded with the tool's own
construction logic (same attributes, same QColor <-> hex conversions)
and lets the real layer class paint it.  Because the real layer paint
pipeline is used, every layer-level effect (Shadow, Bevel, Structure,
Outline-Above) renders exactly as on the canvas.

Double-click the widget to open a large pop-up window with the same
preview.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDialog, QFrame, QSizePolicy, QVBoxLayout

from app.hex.hex_grid_config import HexGridConfig
from app.hex.hex_math import Hex, hex_corners, hex_neighbor, hex_to_pixel
from app.layers.asset_layer import AssetLayer
from app.layers.background_layer import BackgroundImageLayer
from app.layers.blueprint_layer import BlueprintLayer
from app.layers.border_layer import BorderLayer
from app.layers.draw_layer import DrawLayer
from app.layers.fill_layer import FillLayer, GrungeFill, HexEdgeFill, HexStipple, HexTexture
from app.layers.freeform_path_layer import FreeformPathLayer
from app.layers.hexside_layer import HexsideLayer
from app.layers.path_layer import PathLayer
from app.layers.shape_layer import ShapeLayer
from app.layers.sketch_layer import SketchLayer
from app.layers.text_layer import TextLayer
from app.models.asset_object import AssetObject
from app.models.blueprint_objects import BlueprintPath, BlueprintText
from app.models.border_object import BorderObject
from app.models.freeform_path_object import FreeformPathObject
from app.models.hexside_object import HexsideObject
from app.models.path_object import PathObject
from app.models.shape_object import ShapeObject
from app.models.sketch_object import SketchObject
from app.models.text_object import TextObject

if TYPE_CHECKING:
    from app.models.project import Project
    from app.tools.tool_manager import ToolManager


# ---------------------------------------------------------------------------
# Field sets used by the state-hash + the mini-layer builder
# ---------------------------------------------------------------------------

_LAYER_EFFECT_ATTRS = (
    # Shadow
    "shadow_enabled", "shadow_type", "shadow_color", "shadow_opacity",
    "shadow_angle", "shadow_distance", "shadow_spread", "shadow_size",
    # Bevel
    "bevel_enabled", "bevel_type", "bevel_angle", "bevel_size", "bevel_depth",
    "bevel_highlight_color", "bevel_highlight_opacity",
    "bevel_shadow_color", "bevel_shadow_opacity",
    # Structure
    "structure_enabled", "structure_pattern_id", "structure_scale",
    "structure_depth", "structure_invert",
    # Outline-above (Hexside / Path / Freeform / Sketch / Shape)
    "outline_above_effects", "grunge_outline_above_effects",
)


def _copy_layer_effects(src, dst) -> None:
    """Copy every shared layer-level effect attribute from src to dst."""
    for a in _LAYER_EFFECT_ATTRS:
        if hasattr(src, a) and hasattr(dst, a):
            try:
                setattr(dst, a, getattr(src, a))
            except Exception:
                pass


def _color_hex(value) -> str:
    """Normalise a tool attribute that may be a QColor OR a hex string."""
    if isinstance(value, QColor):
        return value.name()
    if isinstance(value, str):
        return value
    return "#000000"


class ToolPreviewWidget(QFrame):
    """Live preview of the current tool's output.

    Toggled via View > Show Tool Preview (Ctrl+Shift+V).
    Double-click to open an enlarged pop-up window.
    """

    PREVIEW_H = 200

    def __init__(self, parent=None, resizable: bool = False):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        if resizable:
            self.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding,
            )
            self.setMinimumSize(200, 150)
        else:
            self.setFixedHeight(self.PREVIEW_H)
            self.setMinimumWidth(100)
            # Expand horizontally to match the minimap's width
            self.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed,
            )
        self.setToolTip(
            "Live preview of what the current tool would draw.\n"
            "Includes layer-level Shadow / Bevel / Structure effects.\n"
            "Double-click to open an enlarged view.\n"
            "Toggle via View > Show Tool Preview (Ctrl+Shift+V)."
        )

        self._project: "Project | None" = None
        self._tool_manager: "ToolManager | None" = None
        self._last_hash: tuple | None = None
        # Remembered "last hex fill colour" per FillTool — so that the
        # Dot Color / Coord Color preview uses the hex colour the user
        # was painting with before they switched mode.  Keyed by id(tool).
        self._last_hex_fill_color: dict[int, QColor] = {}

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(150)
        self._poll_timer.timeout.connect(self._poll_for_changes)
        self._poll_timer.start()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_context(self, project, tool_manager) -> None:
        self._project = project
        self._tool_manager = tool_manager
        self._last_hash = None
        self.update()

    def refresh(self) -> None:
        self._last_hash = None
        self.update()

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseDoubleClickEvent(event); return
        if self._project is None or self._tool_manager is None:
            return
        dlg = ToolPreviewDialog(self._project, self._tool_manager, self)
        dlg.show()

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------

    def _poll_for_changes(self) -> None:
        if not self.isVisible() or self._project is None:
            return
        h = self._compute_state_hash()
        if h != self._last_hash:
            self._last_hash = h
            self.update()

    def _compute_state_hash(self) -> tuple:
        if self._project is None:
            return ("none",)
        layer = self._project.layer_stack.active_layer
        if layer is None:
            return ("no-layer",)
        parts: list = [type(layer).__name__, getattr(layer, "id", 0)]
        for a in _LAYER_EFFECT_ATTRS:
            if hasattr(layer, a):
                parts.append((a, repr(getattr(layer, a))[:80]))
        tool = self._tool_manager.active_tool if self._tool_manager else None
        if tool is not None:
            for name in dir(tool):
                if name.startswith("_"):
                    continue
                try:
                    val = getattr(tool, name)
                except Exception:
                    continue
                if callable(val):
                    continue
                try:
                    parts.append((name, repr(val)[:120]))
                except Exception:
                    pass
        # Asset tool stores its current pick in a private attribute —
        # add it to the hash so the preview refreshes when the user
        # picks a different asset in the browser.
        if tool is not None:
            for a in ("_pending_image_path",):
                if hasattr(tool, a):
                    parts.append((a, repr(getattr(tool, a))))

        # Also include draw-layer's active channel state (not a tool attr).
        # Use a HASH of the full dict (instead of a 400-char repr slice)
        # so toggles of fields whose string repr lives past the slice
        # boundary — like paint_mode when alphabetically-sorted channel
        # dicts are long — actually invalidate the preview cache.
        if isinstance(layer, DrawLayer):
            ch_id = getattr(layer, "active_channel_id", None)
            for ch in getattr(layer, "channels", []):
                try:
                    fingerprint = hash(
                        repr(sorted(ch.__dict__.items())),
                    )
                except Exception:
                    fingerprint = id(ch)
                parts.append(("ch", ch.id, ch_id == ch.id, fingerprint))
        # Grid-config attrs that affect how a hex-based preview looks
        cfg = getattr(self._project, "grid_config", None)
        if cfg is not None:
            parts.append(("grid", cfg.orientation, cfg.first_row_offset,
                          cfg.hex_size_mm))
        parts.append(("sz", self.width(), self.height()))
        return tuple(parts)

    # ------------------------------------------------------------------
    # paintEvent + dispatch
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.fillRect(self.rect(), QColor("#303030"))
            p.setPen(QColor("#555"))
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))

            if self._project is None:
                self._draw_text(p, "No project"); return
            layer = self._project.layer_stack.active_layer
            if layer is None:
                self._draw_text(p, "No active layer"); return
            tool = self._tool_manager.active_tool if self._tool_manager else None
            try:
                self._dispatch(p, layer, tool)
            except Exception as e:  # pragma: no cover
                self._draw_text(p, f"Preview error: {type(e).__name__}")
        finally:
            p.end()

    def _draw_text(self, p: QPainter, msg: str) -> None:
        p.setPen(QColor("#999"))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), msg)

    def _dispatch(self, p: QPainter, layer, tool) -> None:
        if isinstance(layer, BackgroundImageLayer):
            self._draw_text(p, "No preview for this layer"); return
        if tool is None:
            self._draw_text(p, "No active tool"); return
        if isinstance(layer, AssetLayer):
            self._render_asset(p, layer, tool); return
        if isinstance(layer, FillLayer):
            self._render_fill(p, layer, tool)
        elif isinstance(layer, HexsideLayer):
            self._render_hexside(p, layer, tool)
        elif isinstance(layer, BorderLayer):
            self._render_border(p, layer, tool)
        elif isinstance(layer, PathLayer):
            self._render_path_center(p, layer, tool)
        elif isinstance(layer, FreeformPathLayer):
            self._render_freeform(p, layer, tool)
        elif isinstance(layer, DrawLayer):
            self._render_draw(p, layer, tool)
        elif isinstance(layer, TextLayer):
            self._render_text(p, layer, tool)
        elif isinstance(layer, SketchLayer):
            self._render_sketch(p, layer, tool)
        elif isinstance(layer, ShapeLayer):
            self._render_shape(p, layer, tool)
        elif isinstance(layer, BlueprintLayer):
            self._render_blueprint(p, layer, tool)
        else:
            self._draw_text(p, f"{type(layer).__name__}")

    # ------------------------------------------------------------------
    # Mini-project helpers
    # ------------------------------------------------------------------

    def _mini_config(
        self, width: int = 2, height: int = 2,
    ) -> HexGridConfig:
        """Mini config that inherits every visually relevant setting
        from the live project so previews render identically to the
        canvas (hex geometry, grid lines, center dots, coordinate
        labels, grid-line style, coord format, ...).  Only the global
        map-area effects (border, lighting, grain, megahex) and the
        canvas background are stripped so they don't swamp the mini
        rendering."""
        src = self._project.grid_config
        cfg = HexGridConfig(
            hex_size=src.hex_size,
            hex_size_mm=src.hex_size_mm,
            width=width, height=height,
            orientation=src.orientation,
            first_row_offset=src.first_row_offset,
        )
        # Grid lines are ALWAYS drawn in the preview (otherwise the user
        # would not see which area belongs to a hex).  Center dots and
        # coordinate labels follow the real project's visibility flags.
        cfg.show_grid = True
        cfg.show_center_dots = src.show_center_dots
        cfg.show_coordinates = src.show_coordinates
        # Inherit grid-line appearance
        cfg.grid_style = src.grid_style
        cfg.line_width = src.line_width
        cfg.edge_color = QColor(src.edge_color)
        cfg.grid_opacity = src.grid_opacity
        # Center dot appearance
        cfg.center_dot_size = src.center_dot_size
        cfg.center_dot_color = QColor(src.center_dot_color)
        cfg.center_dot_outline = src.center_dot_outline
        cfg.center_dot_outline_width = src.center_dot_outline_width
        cfg.center_dot_outline_color = QColor(src.center_dot_outline_color)
        cfg.center_dot_opacity = src.center_dot_opacity
        # Coordinate label appearance
        cfg.coord_position = src.coord_position
        cfg.coord_format = src.coord_format
        cfg.coord_offset_x = src.coord_offset_x
        cfg.coord_offset_y = src.coord_offset_y
        cfg.coord_rotation = src.coord_rotation
        cfg.coord_font_scale = src.coord_font_scale
        cfg.coord_start_one = src.coord_start_one
        cfg.coord_stroke_enabled = src.coord_stroke_enabled
        cfg.coord_stroke_color = QColor(src.coord_stroke_color)
        cfg.coord_stroke_width = src.coord_stroke_width
        cfg.coord_opacity = src.coord_opacity
        # Canvas background (mirrors the main canvas).
        cfg.canvas_bg_color = QColor(src.canvas_bg_color)
        # Drop map-area effects that would dominate a 2-hex rendering
        # (borders would leave only a sliver of hex visible; megahex
        # needs many hexes to make sense; lighting/grain would swamp
        # the preview).
        cfg.show_border = False
        cfg.megahex_enabled = False
        cfg.global_lighting_enabled = False
        cfg.grain_enabled = False
        cfg.half_hexes = False
        return cfg

    def _fit_painter(
        self, p: QPainter, bounds: QRectF, pad_px: int = 10,
    ) -> float:
        """Translate + scale the painter so ``bounds`` (world-space) fits
        inside the widget's client rect with a small padding.  Returns
        the applied scale factor."""
        if bounds.isEmpty():
            return 1.0
        avail_w = max(1.0, self.width() - 2 * pad_px)
        avail_h = max(1.0, self.height() - 2 * pad_px)
        sx = avail_w / bounds.width() if bounds.width() > 0 else 1.0
        sy = avail_h / bounds.height() if bounds.height() > 0 else 1.0
        scale = min(sx, sy)
        dx = (self.width() - bounds.width() * scale) / 2 - bounds.x() * scale
        dy = (self.height() - bounds.height() * scale) / 2 - bounds.y() * scale
        p.translate(dx, dy)
        p.scale(scale, scale)
        return scale

    # Neutral background fill used for every preview hex that doesn't
    # already have an explicit fill from the layer being previewed —
    # keeps the Hexside / Border / Path / Draw / Text / Sketch / Shape
    # samples from sitting on an empty dark panel.
    _DEFAULT_HEX_UNDERLAY = QColor("#c3d89b")

    def _fill_preview_hexes(
        self, p: QPainter, cfg: HexGridConfig,
        color: QColor | None = None,
    ) -> None:
        """Paint a filled polygon behind every hex in the mini-config."""
        if color is None:
            color = self._DEFAULT_HEX_UNDERLAY
        layout = cfg.create_layout()
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        for h in cfg.get_all_hexes():
            corners = hex_corners(layout, h)
            from PySide6.QtGui import QPolygonF
            poly = QPolygonF([QPointF(x, y) for (x, y) in corners])
            p.drawPolygon(poly)
        p.restore()

    def _pick_adjacent_hex_pair(
        self, cfg: HexGridConfig,
    ) -> tuple[Hex, Hex] | None:
        """Return two hexes from the mini-grid that are DIRECT neighbours
        in axial space, or None if the grid is too small."""
        hexes = cfg.get_all_hexes()
        hset = set(hexes)
        for h in hexes:
            for d in range(6):
                n = hex_neighbor(h, d)
                if n in hset:
                    return h, n
        return None

    def _paint_mini(
        self, p: QPainter, cfg: HexGridConfig, layer, *,
        render_grid_overlays: bool = False,  # kept for API compat; unused
        fill_underlay: bool = True,
    ) -> None:
        """Paint the mini-layer PLUS the grid overlay on top so the
        preview matches the full canvas-rendering pipeline (hex lines,
        center dots, coordinate labels — all respecting the live
        project's show_grid / show_center_dots / show_coordinates
        flags)."""
        bounds = cfg.get_map_pixel_bounds()
        if bounds.isEmpty():
            self._draw_text(p, "Empty preview"); return
        # Give effects a bit of headroom for drop-shadow / outer-bevel blur
        pad = max(cfg.hex_size * 0.25, 10.0)
        self._fit_painter(p, bounds.adjusted(-pad, -pad, pad, pad), pad_px=6)
        layout = cfg.create_layout()
        margin = cfg.hex_size * 1.5
        viewport = bounds.adjusted(-margin, -margin, margin, margin)

        # 0. Default fill underlay so no hex ever looks empty.  Fill
        # layers skip this (they paint their own colour via the tool).
        if fill_underlay and not isinstance(layer, FillLayer):
            self._fill_preview_hexes(p, cfg)

        # Detect draw_over_grid for layers that support it.  When ANY
        # object in the mini-layer wants to render above the grid, flip
        # the Grid <-> Layer order so the grid becomes a background
        # overlay just like on the real canvas.
        def _any_over_grid(lyr) -> bool:
            for attr in ("objects", "texts", "assets", "shapes"):
                for o in getattr(lyr, attr, []) or []:
                    if bool(getattr(o, "draw_over_grid", False)):
                        return True
            return False

        over_grid = _any_over_grid(layer)

        def _paint_layer():
            p.save()
            if layer.clip_to_grid:
                p.setClipPath(cfg.get_grid_clip_path())
            layer.paint(p, viewport, layout)
            p.restore()

        def _paint_grid_overlay():
            from app.hex.hex_grid_renderer import HexGridRenderer
            renderer = HexGridRenderer()
            dot_over_, coord_over_ = {}, {}
            if hasattr(layer, "dot_colors"):
                dot_over_.update(layer.dot_colors)
            if hasattr(layer, "coord_colors"):
                coord_over_.update(layer.coord_colors)
            hidden = set()
            if hasattr(layer, "hidden_hexes"):
                hidden |= layer.hidden_hexes
            renderer.paint(p, viewport, layout, cfg,
                           dot_over_, coord_over_, hidden)

        if over_grid:
            _paint_grid_overlay()
            _paint_layer()
        else:
            _paint_layer()
            _paint_grid_overlay()

    # ==================================================================
    # Per-layer renderers (each mirrors the real tool's object-creation code)
    # ==================================================================

    # -- Fill ----------------------------------------------------------

    def _render_fill(self, p: QPainter, layer: FillLayer, tool) -> None:
        # Two neighbouring hexes so the user can see how the fill behaves
        # at a shared boundary (grunge merging, stipple bleed, etc.).
        # BOTH hexes receive the current fill so the preview shows the
        # cross-boundary behaviour of the chosen paint mode.
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = FillLayer("Preview")
        _copy_layer_effects(layer, mini)
        hexes = cfg.get_all_hexes()
        mode = getattr(tool, "paint_mode", "hex_fill")
        cur_color = tool.current_color
        cur_color_name = _color_hex(cur_color)

        def _qcolor(c):
            return QColor(c) if isinstance(c, QColor) else QColor(_color_hex(c))

        # Remember the current hex-fill colour whenever we're in hex_fill
        # mode, so Dot Color / Coord Color previews can use it as the
        # hex background colour.
        if mode == "hex_fill":
            self._last_hex_fill_color[id(tool)] = _qcolor(cur_color)
        hex_bg = self._last_hex_fill_color.get(
            id(tool), QColor("#c3d89b"),
        )

        if mode == "hex_fill":
            for h in hexes:
                mini.fills[h] = _qcolor(cur_color)
        elif mode == "texture":
            tex_id = getattr(tool, "current_texture_id", None)
            if tex_id:
                for h in hexes:
                    mini.textures[h] = HexTexture(
                        texture_id=tex_id,
                        zoom=float(getattr(tool, "texture_zoom", 1.0)),
                        offset_x=float(getattr(tool, "texture_offset_x", 0.0)),
                        offset_y=float(getattr(tool, "texture_offset_y", 0.0)),
                        rotation=float(getattr(tool, "texture_rotation", 0.0)),
                    )
            else:
                for h in hexes:
                    mini.fills[h] = QColor("#666")
        elif mode == "hex_edge":
            for h in hexes:
                mini.fills[h] = QColor(hex_bg)
                mini.edge_fills[h] = HexEdgeFill(
                    color=cur_color_name,
                    width=float(getattr(tool, "edge_width", 2.0)),
                    outline=bool(getattr(tool, "edge_outline", False)),
                    outline_color=_color_hex(getattr(tool, "edge_outline_color", "#ffffff")),
                    outline_width=float(getattr(tool, "edge_outline_width", 1.0)),
                    line_type=str(getattr(tool, "edge_line_type", "solid")),
                    dash_length=float(getattr(tool, "edge_dash_length", 4.0)),
                    gap_length=float(getattr(tool, "edge_gap_length", 2.0)),
                    element_count=int(getattr(tool, "edge_element_count", 0)),
                    include_corners=bool(getattr(tool, "edge_include_corners", True)),
                    opacity=float(getattr(tool, "edge_opacity", 1.0)),
                )
        elif mode == "stipple":
            # Only ONE hex gets the stipple so the user sees the full
            # outward gradient bleed in all six directions (two
            # same-key stipples would merge on the shared edge and
            # cancel the gradient there).  Both hexes use the user's
            # tracked hex-fill background colour.
            for h in hexes:
                mini.fills[h] = QColor(hex_bg)
            target = hexes[0]
            mini.stipples[target] = HexStipple(
                color=_color_hex(tool.stipple_color),
                spread=float(getattr(tool, "stipple_spread", 6.0)),
                falloff=float(getattr(tool, "stipple_falloff", 1.0)),
                jitter=float(getattr(tool, "stipple_jitter", 0.4)),
                priority=int(getattr(tool, "stipple_priority", 0)),
                inset=float(getattr(tool, "stipple_inset", 0.0)),
                inset_falloff=float(getattr(tool, "stipple_inset_falloff", 1.0)),
                texture_id=getattr(tool, "stipple_texture_id", None) or None,
                texture_zoom=float(getattr(tool, "stipple_texture_zoom", 1.0)),
                texture_rotation=float(getattr(tool, "stipple_texture_rotation", 0.0)),
            )
        elif mode == "grunge":
            # Use the SAME construction as fill_tool._fill_hex:286-328.
            # BOTH hexes get a grunge so the shared-edge merge is visible.
            gpm = getattr(tool, "grunge_paint_mode", "color")
            tex_id = getattr(tool, "current_texture_id", None)
            if gpm == "texture" and not tex_id:
                for h in hexes:
                    mini.fills[h] = QColor(cur_color_name)
                self._paint_mini(p, cfg, mini); return

            def _build_grunge(seed):
                if gpm == "texture":
                    return GrungeFill(
                        paint_mode="texture",
                        texture_id=tex_id,
                        texture_zoom=float(getattr(tool, "texture_zoom", 1.0)),
                        texture_rotation=float(getattr(tool, "texture_rotation", 0.0)),
                        distance=float(getattr(tool, "grunge_distance", 0.2)),
                        in_shift=float(getattr(tool, "grunge_in_shift", 1.0)),
                        out_shift=float(getattr(tool, "grunge_out_shift", 1.2)),
                        points=int(getattr(tool, "grunge_points", 7)),
                        jitter=float(getattr(tool, "grunge_jitter", 0.4)),
                        seed=seed,
                        outline=bool(getattr(tool, "grunge_outline", False)),
                        outline_paint_mode=getattr(tool, "grunge_outline_paint_mode", "color"),
                        outline_color=_color_hex(getattr(tool, "grunge_outline_color", "#000000")),
                        outline_texture_id=getattr(tool, "grunge_outline_texture_id", "") or "",
                        outline_width=float(getattr(tool, "grunge_outline_width", 3.0)),
                        outline_tex_scale=float(getattr(tool, "grunge_outline_tex_scale", 1.0)),
                        outline_tex_rotation=float(getattr(tool, "grunge_outline_tex_rotation", 0.0)),
                        outline_opacity=float(getattr(tool, "grunge_outline_opacity", 1.0)),
                        extend_at_edge=bool(getattr(tool, "grunge_extend_at_edge", False)),
                        hardness=float(getattr(tool, "grunge_hardness", 1.0)),
                        erode=float(getattr(tool, "grunge_erode", 0.0)),
                    )
                return GrungeFill(
                    paint_mode="color",
                    color=cur_color_name,
                    distance=float(getattr(tool, "grunge_distance", 0.2)),
                    in_shift=float(getattr(tool, "grunge_in_shift", 1.0)),
                    out_shift=float(getattr(tool, "grunge_out_shift", 1.2)),
                    points=int(getattr(tool, "grunge_points", 7)),
                    jitter=float(getattr(tool, "grunge_jitter", 0.4)),
                    seed=seed,
                    outline=bool(getattr(tool, "grunge_outline", False)),
                    outline_paint_mode=getattr(tool, "grunge_outline_paint_mode", "color"),
                    outline_color=_color_hex(getattr(tool, "grunge_outline_color", "#000000")),
                    outline_texture_id=getattr(tool, "grunge_outline_texture_id", "") or "",
                    outline_width=float(getattr(tool, "grunge_outline_width", 3.0)),
                    outline_tex_scale=float(getattr(tool, "grunge_outline_tex_scale", 1.0)),
                    outline_tex_rotation=float(getattr(tool, "grunge_outline_tex_rotation", 0.0)),
                    outline_opacity=float(getattr(tool, "grunge_outline_opacity", 1.0)),
                    extend_at_edge=bool(getattr(tool, "grunge_extend_at_edge", False)),
                    hardness=float(getattr(tool, "grunge_hardness", 1.0)),
                    erode=float(getattr(tool, "grunge_erode", 0.0)),
                )
            for i, h in enumerate(hexes):
                mini.fills[h] = QColor(hex_bg)
                # Different seeds per hex so the blobs don't overlap identically
                mini.grunges[h] = _build_grunge(42 + i)
        elif mode == "dot_color":
            # Dots are only visible when the live project has "Show
            # Center Dots" enabled (View menu) — matches the canvas.
            # Use the last hex-fill colour as background so the preview
            # mirrors the user's current working palette.
            for h in hexes:
                mini.fills[h] = QColor(hex_bg)
                mini.dot_colors[h] = _qcolor(cur_color)
        elif mode == "coord_color":
            # Coordinates are only visible when the live project has
            # "Show Coordinates" enabled (View menu) — matches the canvas.
            for h in hexes:
                mini.fills[h] = QColor(hex_bg)
                mini.coord_colors[h] = _qcolor(cur_color)
        elif mode == "hide_hex":
            for h in hexes:
                mini.fills[h] = QColor("#555")
                mini.hidden_hexes.add(h)
        else:
            for h in hexes:
                mini.fills[h] = QColor(cur_color_name)

        self._paint_mini(p, cfg, mini)

    # -- Hexside -------------------------------------------------------

    def _render_hexside(self, p: QPainter, layer: HexsideLayer, tool) -> None:
        # Two adjacent hexes; direction depends on orientation
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = HexsideLayer("Preview")
        _copy_layer_effects(layer, mini)
        # Use the REAL shared-edge between the two mini-grid hexes
        pair = self._pick_adjacent_hex_pair(cfg)
        if pair is None:
            self._draw_text(p, "Grid too small"); return
        ha, hb = pair
        a, b = (ha.q, ha.r), (hb.q, hb.r)
        if a > b:
            a, b = b, a
        # Enable the mode-specific decorator fields so Falloff + Gradient
        # modes actually show something in the preview.
        hs_mode = getattr(tool, "mode", "place")
        gradient_type = getattr(tool, "gradient_type", "teeth")
        kwargs = dict(
            hex_a_q=a[0], hex_a_r=a[1], hex_b_q=b[0], hex_b_r=b[1],
            color=_color_hex(tool.color),
            width=float(tool.width),
            cap=str(getattr(tool, "cap", "round")),
            outline=bool(tool.outline),
            outline_color=_color_hex(tool.outline_color),
            outline_width=float(tool.outline_width),
            outline_texture_id=getattr(tool, "outline_texture_id", "") or "",
            outline_texture_zoom=float(getattr(tool, "outline_texture_zoom", 1.0)),
            outline_texture_rotation=float(getattr(tool, "outline_texture_rotation", 0.0)),
            shift=float(tool.shift),
            random=bool(tool.random),
            random_amplitude=float(tool.random_amplitude),
            random_distance=float(tool.random_distance),
            random_jitter=float(tool.random_jitter),
            random_endpoint=float(tool.random_endpoint),
            random_offset=float(tool.random_offset),
            taper=bool(tool.taper),
            taper_length=float(tool.taper_length),
            texture_id=(getattr(tool, "current_texture_id", None)
                        if getattr(tool, "paint_mode", "color") == "texture" else None),
            texture_zoom=float(tool.texture_zoom),
            texture_rotation=float(tool.texture_rotation),
            opacity=float(tool.opacity),
            outline_opacity=float(tool.outline_opacity),
            hardness=float(getattr(tool, "hardness", 1.0)),
        )
        if hs_mode == "falloff":
            # Render the gradient band into hex_b (the "second" hex of the pair)
            kwargs.update(
                falloff_side="b",
                falloff_width=float(getattr(tool, "falloff_width", 20.0)),
                falloff_amount=float(getattr(tool, "falloff_amount", 1.0)),
                falloff_random=float(getattr(tool, "falloff_random", 0.0)),
                # Zero main line so only the band shows
                width=0.0, outline=False,
            )
        elif hs_mode == "teeth":
            # Gradient mode: the preview should show ONLY the gradient
            # decoration (teeth or lines), NOT the base hexside line
            # underneath — matches Falloff's suppression below.
            kwargs.update(width=0.0, outline=False)
            if gradient_type == "lines":
                kwargs.update(
                    lines_enabled=True,
                    lines_color=_color_hex(getattr(tool, "lines_color", "#4a3326")),
                    lines_count=int(getattr(tool, "lines_count", 10)),
                    lines_length=float(getattr(tool, "lines_length", 6.0)),
                    lines_width=float(getattr(tool, "lines_width", 1.0)),
                    lines_curve=float(getattr(tool, "lines_curve", 0.0)),
                    lines_bend=float(getattr(tool, "lines_bend", 0.0)),
                    lines_opacity=float(getattr(tool, "lines_opacity", 1.0)),
                    teeth_side="b",  # lines rendering reuses teeth_side as orientation flag
                )
            else:
                kwargs.update(
                    teeth_side="b",
                    teeth_count=int(getattr(tool, "teeth_count", 4)),
                    teeth_size=float(getattr(tool, "teeth_size", 8.0)),
                    teeth_length=float(getattr(tool, "teeth_length", 0.0)),
                    teeth_color=_color_hex(getattr(tool, "teeth_color", "#000000")),
                    teeth_opacity=float(getattr(tool, "teeth_opacity", 1.0)),
                )
        obj = HexsideObject(**kwargs)
        mini.add_hexside(obj)
        self._paint_mini(p, cfg, mini)

    # -- Border --------------------------------------------------------

    def _render_border(self, p: QPainter, layer: BorderLayer, tool) -> None:
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = BorderLayer("Preview")
        _copy_layer_effects(layer, mini)
        pair = self._pick_adjacent_hex_pair(cfg)
        if pair is None:
            self._draw_text(p, "Grid too small"); return
        ha, hb = pair
        a, b = (ha.q, ha.r), (hb.q, hb.r)
        if a > b:
            a, b = b, a
        obj = BorderObject(
            hex_a_q=a[0], hex_a_r=a[1], hex_b_q=b[0], hex_b_r=b[1],
            color=_color_hex(tool.color),
            width=float(tool.width),
            line_type=tool.line_type,
            element_size=float(tool.element_size),
            gap_size=float(tool.gap_size),
            dash_cap=tool.dash_cap,
            outline=bool(tool.outline),
            outline_color=_color_hex(tool.outline_color),
            outline_width=float(tool.outline_width),
            offset=float(tool.offset),
            opacity=float(tool.opacity),
            outline_opacity=float(tool.outline_opacity),
            hatch_rotation=float(getattr(tool, "hatch_rotation", 45.0)),
            element_count=int(getattr(tool, "element_count", 0)),
            include_corners=bool(getattr(tool, "include_corners", True)),
        )
        mini.add_border(obj)
        self._paint_mini(p, cfg, mini)

    # -- Path Center ---------------------------------------------------

    def _render_path_center(self, p: QPainter, layer: PathLayer, tool) -> None:
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = PathLayer("Preview")
        _copy_layer_effects(layer, mini)
        pair = self._pick_adjacent_hex_pair(cfg)
        if pair is None:
            self._draw_text(p, "Grid too small"); return
        ha, hb = pair
        a, b = (ha.q, ha.r), (hb.q, hb.r)
        if a > b:
            a, b = b, a
        obj = self._build_path_obj(PathObject, tool, hex_a_q=a[0], hex_a_r=a[1],
                                    hex_b_q=b[0], hex_b_r=b[1])
        mini.add_path(obj)
        self._paint_mini(p, cfg, mini)

    # -- Freeform Path -------------------------------------------------

    def _render_freeform(self, p: QPainter, layer: FreeformPathLayer, tool) -> None:
        # Two hexes side by side so the stroke clearly crosses a hex
        # boundary — matches the other layer previews.
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = FreeformPathLayer("Preview")
        _copy_layer_effects(layer, mini)
        bounds = cfg.get_map_pixel_bounds()
        cx = bounds.center().x(); cy = bounds.center().y()
        hs = cfg.hex_size
        pts = [
            (cx - 1.4 * hs, cy),
            (cx - 0.7 * hs, cy - 0.4 * hs),
            (cx - 0.1 * hs, cy + 0.3 * hs),
            (cx + 0.5 * hs, cy - 0.3 * hs),
            (cx + 1.0 * hs, cy + 0.3 * hs),
            (cx + 1.4 * hs, cy),
        ]
        obj = self._build_path_obj(FreeformPathObject, tool, points=pts,
                                    smoothness=float(getattr(tool, "smoothness", 0.5)))
        mini.add_path(obj)
        self._paint_mini(p, cfg, mini)

    def _build_path_obj(self, cls, tool, **extra):
        """Shared PathObject/FreeformPathObject constructor — copies every
        attribute that both classes support directly from the tool."""
        kwargs = dict(
            color=_color_hex(tool.color),
            width=float(tool.width),
            line_type=tool.line_type,
            dash_length=float(tool.dash_length),
            gap_length=float(tool.gap_length),
            dash_cap=tool.dash_cap,
            texture_id=getattr(tool, "texture_id", "") or "",
            texture_zoom=float(tool.texture_zoom),
            texture_rotation=float(tool.texture_rotation),
            bg_enabled=bool(tool.bg_enabled),
            bg_color=_color_hex(tool.bg_color),
            bg_width=float(tool.bg_width),
            bg_line_type=tool.bg_line_type,
            bg_dash_length=float(tool.bg_dash_length),
            bg_gap_length=float(tool.bg_gap_length),
            bg_dash_cap=tool.bg_dash_cap,
            bg_texture_id=getattr(tool, "bg_texture_id", "") or "",
            bg_texture_zoom=float(tool.bg_texture_zoom),
            bg_texture_rotation=float(tool.bg_texture_rotation),
            bg2_enabled=bool(tool.bg2_enabled),
            bg2_color=_color_hex(tool.bg2_color),
            bg2_width=float(tool.bg2_width),
            bg2_line_type=tool.bg2_line_type,
            bg2_dash_length=float(tool.bg2_dash_length),
            bg2_gap_length=float(tool.bg2_gap_length),
            bg2_dash_cap=tool.bg2_dash_cap,
            bg2_texture_id=getattr(tool, "bg2_texture_id", "") or "",
            bg2_texture_zoom=float(tool.bg2_texture_zoom),
            bg2_texture_rotation=float(tool.bg2_texture_rotation),
            bg2_opacity=float(tool.bg2_opacity),
            bg2_hardness=float(tool.bg2_hardness),
            bg2_as_ring=bool(tool.bg2_as_ring),
            bg3_enabled=bool(getattr(tool, "bg3_enabled", False)),
            bg3_color=_color_hex(getattr(tool, "bg3_color", "#000000")),
            bg3_width=float(getattr(tool, "bg3_width", 12.0)),
            bg3_line_type=getattr(tool, "bg3_line_type", "solid"),
            bg3_dash_length=float(getattr(tool, "bg3_dash_length", 6.0)),
            bg3_gap_length=float(getattr(tool, "bg3_gap_length", 4.0)),
            bg3_dash_cap=getattr(tool, "bg3_dash_cap", "flat"),
            bg3_texture_id=getattr(tool, "bg3_texture_id", "") or "",
            bg3_texture_zoom=float(getattr(tool, "bg3_texture_zoom", 1.0)),
            bg3_texture_rotation=float(getattr(tool, "bg3_texture_rotation", 0.0)),
            bg3_opacity=float(getattr(tool, "bg3_opacity", 1.0)),
            bg3_hardness=float(getattr(tool, "bg3_hardness", 1.0)),
            bg3_as_ring=bool(getattr(tool, "bg3_as_ring", False)),
            opacity=float(tool.opacity),
            bg_opacity=float(tool.bg_opacity),
            bg_as_ring=bool(tool.bg_as_ring),
            hardness=float(tool.hardness),
            bg_hardness=float(tool.bg_hardness),
        )
        kwargs.update(extra)
        # Random fields only exist on PathObject (center), not on FreeformPathObject
        if cls is PathObject:
            kwargs.update(
                random=bool(tool.random),
                random_amplitude=float(tool.random_amplitude),
                random_distance=float(tool.random_distance),
                random_endpoint=float(tool.random_endpoint),
                random_jitter=float(tool.random_jitter),
                random_offset=float(tool.random_offset),
            )
        return cls(**kwargs)

    # -- Text ----------------------------------------------------------

    def _render_text(self, p: QPainter, layer: TextLayer, tool) -> None:
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = TextLayer("Preview")
        _copy_layer_effects(layer, mini)
        bounds = cfg.get_map_pixel_bounds()
        text = (tool.pending_text or "Abc") if hasattr(tool, "pending_text") else "Abc"
        if not text:
            text = "Abc"
        obj = TextObject(
            x=0.0, y=0.0,   # placeholder — recentred below
            text=text,
            font_family=tool.font_family,
            font_size=float(tool.font_size),
            bold=bool(tool.bold),
            italic=bool(tool.italic),
            underline=bool(tool.underline),
            color=_color_hex(tool.color),
            alignment=tool.alignment,
            opacity=float(tool.opacity),
            rotation=float(tool.rotation),
            outline=bool(tool.outline),
            outline_color=_color_hex(tool.outline_color),
            outline_width=float(tool.outline_width),
            bend=float(getattr(tool, "bend", 0.0)),
            over_grid=bool(getattr(tool, "over_grid", False)),
        )
        # Shift the text's anchor so its local bounding-rect centre
        # lands exactly on the preview's centre — makes the text appear
        # perfectly centred regardless of font size, alignment or bend.
        local_br = obj._local_text_rect()
        obj.x = bounds.center().x() - local_br.center().x()
        obj.y = bounds.center().y() - local_br.center().y()
        if hasattr(mini, "add_text"):
            mini.add_text(obj)
        else:
            mini.texts.append(obj)
        self._paint_mini(p, cfg, mini)

    # -- Sketch (Polygon) ---------------------------------------------

    def _render_sketch(self, p: QPainter, layer: SketchLayer, tool) -> None:
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = SketchLayer("Preview")
        _copy_layer_effects(layer, mini)
        bounds = cfg.get_map_pixel_bounds()
        cx, cy = bounds.center().x(), bounds.center().y()
        hs = cfg.hex_size
        shape_type = tool.shape_type
        # Pick points that match what the tool produces for each shape_type
        if shape_type == "line":
            points = [(cx - 1.5 * hs, cy), (cx + 1.5 * hs, cy)]
        elif shape_type == "ellipse":
            points = [(cx, cy), (cx + 1.3 * hs, cy + 0.9 * hs)]
        elif shape_type == "polygon":
            points = [(cx, cy), (cx + 1.3 * hs, cy)]
        elif shape_type == "freehand":
            # Build a small scribble
            import math as _m
            n = 24
            points = [
                (cx + 1.6 * hs * _m.cos(2 * _m.pi * i / n) * (0.8 + 0.15 * _m.sin(5 * _m.pi * i / n)),
                 cy + 1.0 * hs * _m.sin(2 * _m.pi * i / n) * (0.8 + 0.15 * _m.sin(5 * _m.pi * i / n)))
                for i in range(n)
            ]
        else:  # rect
            points = [(cx - 1.3 * hs, cy - 0.9 * hs), (cx + 1.3 * hs, cy + 0.9 * hs)]
        obj = SketchObject(
            shape_type=shape_type,
            points=points,
            radius=1.2 * hs,
            num_sides=int(tool.num_sides),
            rx=1.3 * hs, ry=0.9 * hs,
            closed=(bool(tool.closed) or shape_type == "freehand"),
            stroke_enabled=bool(tool.stroke_enabled),
            stroke_color=_color_hex(tool.stroke_color),
            stroke_width=float(tool.stroke_width),
            stroke_type=tool.stroke_type,
            dash_length=float(tool.dash_length),
            gap_length=float(tool.gap_length),
            stroke_cap=tool.stroke_cap,
            fill_enabled=bool(tool.fill_enabled),
            fill_color=_color_hex(tool.fill_color),
            fill_opacity=float(tool.fill_opacity),
            fill_type=tool.fill_type,
            fill_texture_id=getattr(tool, "fill_texture_id", "") or "",
            fill_texture_zoom=float(tool.fill_texture_zoom),
            fill_texture_rotation=float(tool.fill_texture_rotation),
            rotation=float(tool.rotation),
        )
        if hasattr(mini, "add_object"):
            mini.add_object(obj)
        else:
            mini.objects.append(obj)
        self._paint_mini(p, cfg, mini)

    def _render_shape(self, p: QPainter, layer: ShapeLayer, tool) -> None:
        # ShapeLayer is a freeform closed shape (list of points).  Draw
        # a rounded demo blob that spans the two hexes so the user can
        # see fill + outline + textures + hardness.
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = ShapeLayer("Preview")
        _copy_layer_effects(layer, mini)
        bounds = cfg.get_map_pixel_bounds()
        cx, cy = bounds.center().x(), bounds.center().y()
        rx = min(bounds.width(), bounds.height()) * 0.42
        ry = min(bounds.width(), bounds.height()) * 0.35
        # 24-point ellipse-shaped blob
        import math as _m
        n = 24
        points = [
            (cx + rx * _m.cos(2 * _m.pi * i / n),
             cy + ry * _m.sin(2 * _m.pi * i / n))
            for i in range(n)
        ]
        obj = ShapeObject(
            points=points,
            smoothness=float(getattr(tool, "smoothness", 0.5)),
            fill_color=_color_hex(getattr(tool, "fill_color", "#3399ff")),
            fill_texture_id=getattr(tool, "fill_texture_id", "") or "",
            fill_texture_zoom=float(getattr(tool, "fill_texture_zoom", 1.0)),
            fill_texture_rotation=float(getattr(tool, "fill_texture_rotation", 0.0)),
            fill_opacity=float(getattr(tool, "fill_opacity", 1.0)),
            outline_enabled=bool(getattr(tool, "outline_enabled", True)),
            outline_color=_color_hex(getattr(tool, "outline_color", "#000000")),
            outline_width=float(getattr(tool, "outline_width", 2.0)),
            outline_texture_id=getattr(tool, "outline_texture_id", "") or "",
            outline_texture_zoom=float(getattr(tool, "outline_texture_zoom", 1.0)),
            outline_texture_rotation=float(getattr(tool, "outline_texture_rotation", 0.0)),
            opacity=float(getattr(tool, "opacity", 1.0)),
            hardness=float(getattr(tool, "hardness", 1.0)),
        )
        if hasattr(mini, "add_shape"):
            mini.add_shape(obj)
        elif hasattr(mini, "add_object"):
            mini.add_object(obj)
        else:
            mini.shapes.append(obj)
        self._paint_mini(p, cfg, mini)

    # -- Asset ---------------------------------------------------------

    def _render_asset(self, p: QPainter, layer: AssetLayer, tool) -> None:
        # Two neighbouring hexes with a demo filling + the selected asset
        # placed centred between them.
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = AssetLayer("Preview")
        _copy_layer_effects(layer, mini)

        img_path = getattr(tool, "_pending_image_path", None)
        if not img_path:
            # No asset chosen yet — just paint the underlay + grid so
            # the user sees where an asset would land.
            self._paint_mini(p, cfg, mini)
            return

        # Centre the asset inside the FIRST hex (not between both hexes).
        layout = cfg.create_layout()
        hexes = cfg.get_all_hexes()
        if not hexes:
            self._paint_mini(p, cfg, mini); return
        cx, cy = hex_to_pixel(layout, hexes[0])
        # Load image to find its native size so we can scale it to fit
        from PySide6.QtGui import QPixmap
        pm = QPixmap(img_path)
        if pm.isNull():
            self._paint_mini(p, cfg, mini)
            p.setPen(QColor("#f66"))
            p.drawText(self.rect().adjusted(0, 0, 0, -6),
                       int(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter),
                       "Missing asset file")
            return

        # Scale the asset so it fits comfortably in a single hex while
        # honouring the tool's placement_scale slider.
        target = cfg.hex_size * 1.4
        base_scale = target / max(pm.width(), pm.height(), 1)
        # Apply Random-Size / Random-Rotation with a fixed preview seed
        # (stable across repaints, still signals that randomisation is
        # active).  Matches asset_tool.py behaviour: random_size
        # REPLACES placement_scale rather than multiplying it.
        import random as _r
        preview_rng = _r.Random(12345)
        if bool(getattr(tool, "random_size", False)):
            lo = float(getattr(tool, "random_size_min", 0.5))
            hi = float(getattr(tool, "random_size_max", 1.5))
            user_scale = preview_rng.uniform(lo, hi)
        else:
            user_scale = float(getattr(tool, "placement_scale", 1.0))
        if bool(getattr(tool, "random_rotation", False)):
            rot = preview_rng.uniform(0.0, 360.0)
        else:
            rot = float(getattr(tool, "placement_rotation", 0.0))
        scale = base_scale * user_scale
        # AssetObject.x/y is the CENTRE of the asset.
        obj = AssetObject(
            image_path=img_path,
            x=cx,
            y=cy,
            scale=scale,
            rotation=rot,
            snap_to_hex=False,
            draw_over_grid=bool(getattr(tool, "draw_over_grid", False)),
        )
        if hasattr(mini, "add_asset"):
            mini.add_asset(obj)
        elif hasattr(mini, "add_object"):
            mini.add_object(obj)
        else:
            mini.assets.append(obj)
        self._paint_mini(p, cfg, mini)

    # -- Draw ----------------------------------------------------------

    def _render_draw(self, p: QPainter, layer: DrawLayer, tool) -> None:
        """Preview the currently-active channel's content masked by a
        real brush stamp (from the brush cache / organic blob), so the
        user sees exactly what a single click would deposit."""
        active_ch = None
        for ch in getattr(layer, "channels", []):
            if ch.id == getattr(layer, "active_channel_id", None):
                active_ch = ch; break
        if active_ch is None and layer.channels:
            active_ch = layer.channels[0]
        if active_ch is None:
            self._draw_text(p, "No draw channel"); return

        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        bounds = cfg.get_map_pixel_bounds()
        self._fit_painter(p, bounds, pad_px=6)
        layout = cfg.create_layout()

        # 1. Hex underlay so the brush dab sits on a map-like background
        self._fill_preview_hexes(p, cfg)

        # 2. Build the brush stamp as a greyscale alpha mask.
        from app.io.brush_cache import get_brush_stamp, get_organic_blob
        brush_size_px = max(8, int(cfg.hex_size * 0.9))
        if getattr(tool, "random_brush_shape", False):
            stamp = get_organic_blob(
                brush_size_px, 1234,
                float(getattr(tool, "hardness", 1.0)),
                points=int(getattr(tool, "random_brush_shape_points", 5)),
                squareness=float(getattr(tool, "random_brush_shape_squareness", 0.0)),
                aspect=float(getattr(tool, "random_brush_shape_aspect", 0.0)),
                depth=float(getattr(tool, "random_brush_shape_depth", 0.35)),
                erode=float(getattr(tool, "random_brush_shape_erode", 0.0)),
            )
        else:
            stamp = get_brush_stamp(
                getattr(tool, "brush_id", "round_hard"),
                brush_size_px,
                float(getattr(tool, "hardness", 1.0)),
            )
        if stamp is None or stamp.isNull():
            self._draw_text(p, "No brush"); return

        # 3. Composite: fill a QImage with the channel content, then
        # multiply its alpha by the stamp.
        from PySide6.QtGui import QImage, QBrush, QTransform
        from app.hex.hex_math import hex_to_pixel
        cx, cy = hex_to_pixel(layout, cfg.get_all_hexes()[0])
        sw, sh = stamp.width(), stamp.height()
        comp = QImage(sw, sh, QImage.Format.Format_ARGB32_Premultiplied)
        comp.fill(Qt.GlobalColor.transparent)
        cp = QPainter(comp)
        cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # IMPORTANT: match draw_layer's actual gating.  The layer
        # renderer decides color-vs-texture purely by `if ch.texture_id:`
        # — `ch.paint_mode` is a UI-only flag that stays "color" even
        # after a texture gets assigned because `_update_channel_content`
        # drives its mode toggle from `bool(ch.texture_id)`, never
        # writing `paint_mode` back to the channel.  Earlier versions
        # of this preview keyed on `paint_mode == "texture"` and so
        # never entered the texture branch → black blob regardless of
        # what fix we tried further down the pipeline.
        tex_id = getattr(active_ch, "texture_id", "") or ""
        pm = "texture" if tex_id else "color"
        textured = False
        if tex_id:
            try:
                from app.io.texture_cache import get_texture_image
                from PySide6.QtGui import QPixmap as _QPixmap
                tex = get_texture_image(tex_id)
            except Exception:
                tex = None
            if tex is not None and not tex.isNull():
                # Use drawTiledPixmap directly on the comp buffer —
                # QBrush(QPixmap)+fillRect inside an ARGB32 Premultiplied
                # QImage renders as a solid-black blob on some Qt builds
                # because the brush-sampler fast-path mis-handles the
                # colour-space conversion.  drawTiledPixmap goes through
                # Qt's regular tiled blit and is reliable.  Zoom + rotation
                # are baked by pre-transforming the pixmap.
                tex_px = _QPixmap.fromImage(tex)
                zoom = float(getattr(active_ch, "texture_zoom", 1.0))
                rot = float(getattr(active_ch, "texture_rotation", 0.0))
                if zoom != 1.0 and tex_px.width() > 0 and tex_px.height() > 0:
                    new_w = max(1, int(round(tex_px.width() * zoom)))
                    new_h = max(1, int(round(tex_px.height() * zoom)))
                    tex_px = tex_px.scaled(
                        new_w, new_h,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                if rot != 0.0:
                    xf = QTransform()
                    xf.rotate(rot)
                    tex_px = tex_px.transformed(
                        xf, Qt.TransformationMode.SmoothTransformation,
                    )
                cp.drawTiledPixmap(QRectF(0, 0, sw, sh), tex_px, QPointF(0, 0))
                textured = True
            else:
                cp.fillRect(0, 0, sw, sh, QColor("#808080"))
                textured = True  # skip the colour-fill fallback below
        if not textured:
            col = QColor(_color_hex(getattr(active_ch, "color", "#000000")))
            cp.setBrush(col)
            cp.setPen(Qt.PenStyle.NoPen)
            cp.fillRect(0, 0, sw, sh, col)
        # Mask by the stamp's alpha
        cp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        cp.drawImage(0, 0, stamp)
        cp.end()
        # Edge bleeding: if the channel has an edge colour configured
        # (colour paint-mode only — same as the layer renderer), fade
        # the stamp's fill from the channel colour at the centre to
        # the edge colour toward the alpha-boundary.  Uses the stamp's
        # own alpha as the distance proxy: high alpha = interior = main
        # colour, low alpha (but still visible) = near boundary = edge
        # colour.  A tiny amount of value noise mimics `edge_noise`.
        ec = str(getattr(active_ch, "edge_color", "") or "")
        if pm == "color" and ec:
            try:
                import numpy as _np
                edge_q = QColor(_color_hex(ec))
                base_q = QColor(_color_hex(getattr(active_ch, "color", "#000000")))
                # Mix in numpy on the comp image.
                ptr = comp.bits()
                bpl = comp.bytesPerLine()
                size = sh * bpl
                arr = _np.frombuffer(ptr, dtype=_np.uint8,
                                     count=size).reshape((sh, bpl))
                alpha = arr[:, 3::4][:, :sw].astype(_np.float32) / 255.0
                # edge_distance maps to a fraction of stamp radius; use
                # a reasonable linear ramp near the alpha boundary.
                dist_frac = float(getattr(active_ch, "edge_distance", 20.0)) / float(brush_size_px)
                dist_frac = max(0.05, min(1.0, dist_frac))
                # weight = 1 at full alpha → base, 0 at low alpha → edge
                w = _np.clip((alpha - 0.0) / dist_frac, 0.0, 1.0)
                noise_amt = float(getattr(active_ch, "edge_noise", 0.0))
                if noise_amt > 0.001:
                    rng = _np.random.default_rng(42)
                    n = rng.uniform(-noise_amt, noise_amt, size=w.shape)
                    w = _np.clip(w + n * 0.3, 0.0, 1.0)
                # Interpolate RGB per pixel
                br_r, br_g, br_b = base_q.red(), base_q.green(), base_q.blue()
                er_r, er_g, er_b = edge_q.red(), edge_q.green(), edge_q.blue()
                out_r = (w * br_r + (1.0 - w) * er_r).astype(_np.uint8)
                out_g = (w * br_g + (1.0 - w) * er_g).astype(_np.uint8)
                out_b = (w * br_b + (1.0 - w) * er_b).astype(_np.uint8)
                # Premultiplied: multiply RGB by alpha.
                a_u8 = (alpha * 255).astype(_np.uint8)
                arr[:, 3::4][:, :sw] = a_u8
                arr[:, 2::4][:, :sw] = ((out_r.astype(_np.uint16) * a_u8) // 255).astype(_np.uint8)
                arr[:, 1::4][:, :sw] = ((out_g.astype(_np.uint16) * a_u8) // 255).astype(_np.uint8)
                arr[:, 0::4][:, :sw] = ((out_b.astype(_np.uint16) * a_u8) // 255).astype(_np.uint8)
            except Exception:
                pass
        # Honour channel opacity + flow (flow is per-stamp accumulation,
        # approximated here as a global opacity multiplier — the real
        # effect builds up over many strokes, impossible in a single
        # preview stamp).
        ch_op = float(getattr(active_ch, "opacity", 1.0))
        flow = float(getattr(active_ch, "brush_flow", 1.0))

        # 4. Apply layer-level effects (Shadow / Outline / Bevel /
        #    Structure) BEFORE blitting — same order as
        #    DrawLayer._draw_composite_screen.  Effects + composite are
        #    rendered into a SEPARATE padded QImage (effects pipeline
        #    needs room around the stamp for outer shadow / outline /
        #    bevel) and then blitted in world coords.  Using a self-
        #    contained offscreen image avoids painter-state interference
        #    with the hex underlay and grid overlay around this block.
        gfx = getattr(layer, "_gfx_effects_enabled", True)
        has_effects = (
            getattr(layer, "outline_enabled", False)
            or (gfx and getattr(layer, "shadow_enabled", False))
            or (gfx and getattr(layer, "bevel_enabled", False))
            or (gfx and getattr(layer, "structure_enabled", False)
                and getattr(layer, "structure_pattern_id", None))
        )

        p.save()
        p.setOpacity(ch_op * flow)
        if not has_effects:
            # Fast path — no layer effects, just blit the composite.
            p.drawImage(QPointF(cx - sw / 2, cy - sh / 2), comp)
        else:
            # Build an offscreen padded image: comp is placed at (pad, pad);
            # outer effects extend outside the stamp but stay inside the
            # padded buffer.  Blit the final buffer in world coords offset
            # by -pad so comp lands on (cx-sw/2, cy-sh/2).
            pad = 60
            full_w = sw + 2 * pad
            full_h = sh + 2 * pad
            eff_img = QImage(full_w, full_h,
                             QImage.Format.Format_ARGB32_Premultiplied)
            eff_img.fill(Qt.GlobalColor.transparent)
            ep = QPainter(eff_img)
            try:
                above = bool(getattr(layer, "outline_above_effects", False))
                # Effect helpers want (sx, sy, zoom_x, zoom_y, dst_w, dst_h);
                # we draw at 1:1 scale into this buffer.
                sx, sy = float(pad), float(pad)
                zx = zy = 1.0
                dw, dh = float(sw), float(sh)

                # Outer shadow (behind composite)
                if gfx and getattr(layer, "shadow_enabled", False) \
                        and getattr(layer, "shadow_type", "outer") == "outer":
                    layer._paint_outer_shadow(
                        ep, comp, sx, sy, zx, zy, dw, dh,
                    )
                # Outline below composite unless above_effects is on
                if getattr(layer, "outline_enabled", False) and not above:
                    layer._paint_outline(
                        ep, comp, sx, sy, zx, zy, dw, dh,
                    )
                # Outer bevel
                if gfx and getattr(layer, "bevel_enabled", False) \
                        and getattr(layer, "bevel_type", "inner") == "outer":
                    avg_zoom = (zx + zy) * 0.5
                    layer._paint_outer_bevel(
                        ep, comp, sx, sy, avg_zoom, dw, dh,
                    )
                # Structure (works on a copy of composite)
                draw_comp = comp
                if gfx and getattr(layer, "structure_enabled", False) \
                        and getattr(layer, "structure_pattern_id", None):
                    draw_comp = layer._apply_structure_to_composite(
                        comp, zoom_scale=1.0,
                    )
                # Blit the composite itself
                ep.setOpacity(1.0)
                ep.drawImage(QRectF(sx, sy, dw, dh),
                             draw_comp, QRectF(draw_comp.rect()))
                # Inner bevel (over composite)
                if gfx and getattr(layer, "bevel_enabled", False) \
                        and getattr(layer, "bevel_type", "inner") == "inner":
                    avg_zoom = (zx + zy) * 0.5
                    layer._paint_inner_bevel(
                        ep, comp, sx, sy, avg_zoom, dw, dh,
                    )
                # Inner shadow
                if gfx and getattr(layer, "shadow_enabled", False) \
                        and getattr(layer, "shadow_type", "outer") == "inner":
                    layer._paint_inner_shadow(
                        ep, comp, sx, sy, zx, zy, dw, dh,
                    )
                # Outline above effects when requested
                if getattr(layer, "outline_enabled", False) and above:
                    layer._paint_outline(
                        ep, comp, sx, sy, zx, zy, dw, dh,
                    )
            finally:
                ep.end()
            # Blit the effects-composite in world coords so it aligns
            # with the hex underlay drawn earlier at native world scale.
            p.drawImage(
                QPointF(cx - sw / 2 - pad, cy - sh / 2 - pad),
                eff_img,
            )
        p.restore()

        # 5. Grid overlay on top
        from app.hex.hex_grid_renderer import HexGridRenderer
        margin = cfg.hex_size * 1.5
        viewport = bounds.adjusted(-margin, -margin, margin, margin)
        HexGridRenderer().paint(p, viewport, layout, cfg, {}, {}, set())

    # -- Blueprint ------------------------------------------------------

    def _render_blueprint(
        self, p: QPainter, layer: BlueprintLayer, tool,
    ) -> None:
        """Mini preview for the Blueprint layer.  Shows whichever
        element the current tool mode produces: a marked hex (hex mode),
        a short freeform path (freeform mode), a text label (text mode),
        or everything at once (select mode)."""
        if self._project.grid_config.orientation == "flat":
            cfg = self._mini_config(width=2, height=1)
        else:
            cfg = self._mini_config(width=1, height=2)
        mini = BlueprintLayer("Preview")
        _copy_layer_effects(layer, mini)

        hs = cfg.get_all_hexes()
        if not hs:
            self._draw_text(p, "Grid too small"); return
        layout = cfg.create_layout()
        center_hex = hs[0]
        other_hex = hs[1] if len(hs) > 1 else hs[0]

        color = str(getattr(tool, "current_color", "#1e88e5"))
        mode = str(getattr(tool, "mode", "hex"))
        is_select = (mode == "select")

        # Hex mark — shown in hex mode AND in select mode.
        if mode == "hex" or is_select:
            mini.marked_hexes[center_hex] = color

        # Freeform path — a short zig-zag between the two sample hexes
        # so the user sees width + colour at the current settings.
        if mode == "freeform" or is_select:
            ax, ay = hex_to_pixel(layout, center_hex)
            bx, by = hex_to_pixel(layout, other_hex)
            mx = (ax + bx) * 0.5
            my = (ay + by) * 0.5
            # Small perpendicular wiggle so the path isn't just a line.
            dx, dy = bx - ax, by - ay
            import math as _m
            length = max(1.0, _m.hypot(dx, dy))
            nx, ny = -dy / length, dx / length
            wiggle = cfg.hex_size * 0.25
            pts = [
                (ax, ay),
                (ax + dx * 0.3 + nx * wiggle, ay + dy * 0.3 + ny * wiggle),
                (mx, my),
                (ax + dx * 0.7 - nx * wiggle, ay + dy * 0.7 - ny * wiggle),
                (bx, by),
            ]
            obj = BlueprintPath(
                points=pts,
                color=color,
                width=float(getattr(tool, "path_width", 4.0)),
                smoothness=float(getattr(tool, "path_smoothness", 0.5)),
            )
            mini.paths[obj.id] = obj

        # Text label — rendered in text mode OR select mode, at the
        # centre hex.  Uses the pending text if the user has typed one,
        # otherwise a placeholder so the preview isn't empty.
        if mode == "text" or is_select:
            txt = str(getattr(tool, "pending_text", "") or "Label")
            cx, cy = hex_to_pixel(layout, center_hex)
            tobj = BlueprintText(
                x=cx, y=cy,
                text=txt,
                color=color,
                size=float(getattr(tool, "text_size", 24.0)),
            )
            mini.texts[tobj.id] = tobj

        self._paint_mini(p, cfg, mini)


# ---------------------------------------------------------------------------
# Enlarged pop-up (opens on double-click of the dock widget)
# ---------------------------------------------------------------------------

class ToolPreviewDialog(QDialog):
    """Non-modal dialog that shows a large-size Tool Preview.  Lives for
    as long as the user keeps it open; polls the tool just like the dock
    widget."""

    def __init__(self, project, tool_manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tool Preview")
        self.resize(640, 480)
        self.setMinimumSize(300, 220)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self._preview = ToolPreviewWidget(self, resizable=True)
        self._preview.set_context(project, tool_manager)
        layout.addWidget(self._preview, 1)
