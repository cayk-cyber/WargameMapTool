"""Main application window."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
)

from app.canvas.canvas_widget import CanvasWidget
from app.commands.command_stack import CommandStack
from app.io.export import export_hexmap, export_pdf, export_png, render_layer_to_image
from app.io.export_svg import export_svg
from app.panels.export_dialog import ExportDialog
from app.panels.palette_editor_dialog import PaletteEditorDialog
from app.panels.calculate_grid_dialog import CalculateGridDialog
from app.panels.shortcuts_dialog import ShortcutsDialog
from app.panels.documentation_dialog import DocumentationDialog
from app.panels.about_dialog import AboutDialog
from app.panels.performance_dialog import PerformanceDialog
from app.io.project_bundle import (
    BUNDLE_EXTENSION,
    export_bundle,
    import_bundle,
)
from app.io.project_io import load_project, save_project
from app.panels.bundle_import_dialog import BundleImportDialog
from app.layers.base_layer import Layer
from app.layers.asset_layer import AssetLayer
from app.layers.background_layer import BackgroundImageLayer
from app.layers.blueprint_layer import BlueprintLayer
from app.layers.border_layer import BorderLayer
from app.layers.draw_layer import DrawLayer
from app.layers.fill_layer import FillLayer, set_fill_quality_mode
from app.layers.freeform_path_layer import FreeformPathLayer
from app.layers.hexside_layer import HexsideLayer
from app.layers.path_layer import PathLayer
from app.layers.shape_layer import ShapeLayer
from app.layers.sketch_layer import SketchLayer
from app.layers.text_layer import TextLayer
from app.models.project import Project
from app.panels.layer_panel import LayerPanel
from app.panels.new_map_dialog import NewMapDialog
from app.panels.tool_options_panel import ToolOptionsPanel
from app.tools.asset_tool import AssetTool
from app.tools.background_tool import BackgroundTool
from app.tools.blueprint_tool import BlueprintTool
from app.tools.border_tool import BorderTool
from app.tools.draw_tool import DrawTool
from app.tools.fill_tool import FillTool
from app.tools.freeform_path_tool import FreeformPathTool
from app.tools.hexside_tool import HexsideTool
from app.tools.path_tool import PathTool
from app.tools.shape_tool import ShapeTool
from app.tools.sketch_tool import SketchTool
from app.tools.text_tool import TextTool
from app.tools.tool_manager import ToolManager
from app.io.user_data import load_app_settings, save_app_settings
from app.version import VERSION


def _render_project_thumbnail(
    project, max_w: int = 320, max_h: int = 200,
):
    """Render a reliable project thumbnail directly from the layer
    stack, CPU-raster (never touches the canvas widget's GL FBO).

    Reused approach from the Minimap: iterate the layer stack, call
    each layer's ``paint()`` with a QPainter targeting a QPixmap.
    Independent of the canvas rendering backend → works identically
    on raster QWidget and QOpenGLWidget canvases.

    Returns a QPixmap sized to fit inside ``max_w × max_h`` while
    preserving the map's aspect ratio.  Returns None if the project
    has no visible content (empty map / no layers).
    """
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
    from app.hex.hex_math import hex_corners, hex_neighbor
    from app.layers.fill_layer import FillLayer
    from app.layers.hexside_layer import HexsideLayer

    cfg = project.grid_config
    bounds = cfg.get_effective_bounds()
    if bounds.isEmpty() or bounds.width() <= 0 or bounds.height() <= 0:
        return None

    # Fit max_w × max_h while preserving aspect.
    sx = max_w / bounds.width()
    sy = max_h / bounds.height()
    scale = min(sx, sy)
    tw = max(1, int(round(bounds.width() * scale)))
    th = max(1, int(round(bounds.height() * scale)))

    pm = QPixmap(tw, th)
    pm.fill(cfg.canvas_bg_color)
    painter = QPainter(pm)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform, True,
        )
        painter.scale(scale, scale)
        painter.translate(-bounds.x(), -bounds.y())

        layout = cfg.create_layout()
        if cfg.half_hexes:
            painter.setClipRect(cfg.get_half_hex_bounds())

        # Border fill
        project.grid_renderer.paint_border_fill(painter, layout, cfg)

        # Prime HexsideLayer fill-context (needs the FillLayer snapshot
        # for auto-shift + texture matching).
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

        grid_clip = (
            cfg.get_grid_clip_path() if not cfg.half_hexes else None
        )

        for layer in project.layer_stack:
            if not layer.visible:
                continue
            painter.save()
            painter.setOpacity(layer.opacity)
            if grid_clip is not None and layer.clip_to_grid:
                painter.setClipPath(grid_clip)
            try:
                layer.paint(painter, bounds, layout)
            except Exception:
                pass
            painter.restore()

        # Outer boundary outline so empty maps still show a shape.
        grid_set = set(cfg.get_all_hexes())
        is_flat = cfg.orientation == "flat"
        pen = QPen(cfg.edge_color, cfg.line_width)
        pen.setCosmetic(True)
        painter.setPen(pen)
        for h in grid_set:
            corners = hex_corners(layout, h)
            for direction in range(6):
                if hex_neighbor(h, direction) not in grid_set:
                    ci = (-direction) % 6 if is_flat else (direction - 1) % 6
                    p1 = corners[ci]
                    p2 = corners[(ci + 1) % 6]
                    from PySide6.QtCore import QPointF
                    painter.drawLine(
                        QPointF(p1[0], p1[1]), QPointF(p2[0], p2[1]),
                    )
    finally:
        painter.end()
    return pm


def _grab_canvas_pixmap(canvas):
    """Legacy helper — kept for callers that explicitly want a snapshot
    of the current canvas viewport.  For the project-save thumbnail use
    :func:`_render_project_thumbnail` instead because it does not depend
    on the canvas's rendering backend.

    QOpenGLWidget renders into an off-screen FBO that becomes invalid
    on many drivers once Qt has swapped it to screen, so
    ``grabFramebuffer()`` can silently return a black image.  We try a
    synchronous repaint + grab first, then fall back to
    ``canvas.render(pixmap)`` (raster).  On a plain QWidget canvas
    ``grab()`` drives its own paintEvent and just works."""
    from PySide6.QtGui import QPixmap
    try:
        from PySide6.QtOpenGLWidgets import QOpenGLWidget
        is_gl = isinstance(canvas, QOpenGLWidget)
    except Exception:
        is_gl = False
    if is_gl:
        try:
            canvas.repaint()
            img = canvas.grabFramebuffer()
            if img is not None and not img.isNull():
                return QPixmap.fromImage(img)
        except Exception:
            pass
        try:
            w = max(1, canvas.width())
            h = max(1, canvas.height())
            pm = QPixmap(w, h)
            pm.fill(Qt.GlobalColor.transparent)
            canvas.render(pm)
            if not pm.isNull():
                return pm
        except Exception:
            pass
        return None
    try:
        return canvas.grab()
    except Exception:
        return None


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Wargame Map Tool {VERSION}")
        self.resize(1400, 900)

        # Set window icon explicitly (taskbar on Windows uses the window icon)
        import sys as _sys
        _base = getattr(_sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        _icon_path = os.path.join(_base, "assets", "icon.ico")
        if os.path.isfile(_icon_path):
            self.setWindowIcon(QIcon(_icon_path))

        # Core objects
        self._project = Project()
        self._command_stack = CommandStack(max_size=20)
        self._tool_manager = ToolManager()
        self._global_lighting_dlg = None
        self._random_map_dlg = None
        self._terrain_overview_dlg = None

        # Autosave timer
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self._on_autosave_tick)

        # Canvas
        self._canvas = CanvasWidget(self._project)
        self._canvas.set_tool_manager(self._tool_manager)
        self.setCentralWidget(self._canvas)

        # Register tools
        self._bg_tool = BackgroundTool(self._project, self._command_stack)
        # Live cursor feedback when hovering morph handles.
        self._bg_tool.on_cursor_hint_changed = self._tool_manager.notify_cursor_changed
        self._fill_tool = FillTool(self._project, self._command_stack)
        self._asset_tool = AssetTool(self._project, self._command_stack)
        self._text_tool = TextTool(self._project, self._command_stack)
        self._hexside_tool = HexsideTool(self._project, self._command_stack)
        self._border_tool = BorderTool(self._project, self._command_stack)
        self._draw_tool = DrawTool(self._project, self._command_stack)
        self._path_tool = PathTool(self._project, self._command_stack)
        self._freeform_path_tool = FreeformPathTool(self._project, self._command_stack)
        self._sketch_tool = SketchTool(self._project, self._command_stack)
        self._shape_tool = ShapeTool(self._project, self._command_stack)
        self._blueprint_tool = BlueprintTool(self._project, self._command_stack)

        self._tool_manager.register_tool(self._bg_tool)
        self._tool_manager.register_tool(self._fill_tool)
        self._tool_manager.register_tool(self._asset_tool)
        self._tool_manager.register_tool(self._text_tool)
        self._tool_manager.register_tool(self._hexside_tool)
        self._tool_manager.register_tool(self._border_tool)
        self._tool_manager.register_tool(self._draw_tool)
        self._tool_manager.register_tool(self._path_tool)
        self._tool_manager.register_tool(self._freeform_path_tool)
        self._tool_manager.register_tool(self._sketch_tool)
        self._tool_manager.register_tool(self._shape_tool)
        self._tool_manager.register_tool(self._blueprint_tool)

        # Panels
        self._layer_panel = LayerPanel(self._project.layer_stack, self)
        self._layer_panel.layer_add_requested.connect(self._on_add_layer)
        # Right-click → "Render Layer to Image" uses the same handler as
        # the Edit-menu entry; the panel has already made the clicked
        # layer active before emitting.
        self._layer_panel.render_layer_requested.connect(self._on_render_layer_to_image)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._layer_panel)

        self._tool_options_panel = ToolOptionsPanel(self._tool_manager, self)
        self._tool_options_panel.connect_layer_stack(self._project.layer_stack)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._tool_options_panel)

        # Status bar
        self._status_bar = QStatusBar()
        self.setStatusBar(self._status_bar)

        # Live memory / RAM usage read-out — permanent widget on the
        # right side of the status bar so transient showMessage() calls
        # can't overwrite it.  Uses the Windows PSAPI WorkingSetSize via
        # ctypes (no psutil dependency), updated on a 5 s QTimer.
        from PySide6.QtWidgets import QLabel as _QLabel
        self._mem_label = _QLabel("Mem: … MB")
        self._mem_label.setToolTip(
            "Current process memory usage (working set).  Reflects the "
            "RAM the application + the loaded project is holding right "
            "now.  Updated every 5 seconds."
        )
        self._mem_label.setStyleSheet("padding-left: 8px; padding-right: 8px;")
        self._status_bar.addPermanentWidget(self._mem_label)
        self._mem_timer = QTimer(self)
        self._mem_timer.setInterval(5000)
        self._mem_timer.timeout.connect(self._update_memory_display)
        self._mem_timer.start()
        self._update_memory_display()

        # Live CPU usage read-out — system-wide %, uses GetSystemTimes via
        # ctypes (no psutil dependency).  Sampled via a 2-tick differential
        # so we need to remember the previous reading.
        self._cpu_label = _QLabel("CPU: … %")
        self._cpu_label.setToolTip(
            "System-wide CPU usage across all logical cores.  Sampled every "
            "5 seconds via Windows GetSystemTimes."
        )
        self._cpu_label.setStyleSheet("padding-left: 8px; padding-right: 8px;")
        self._status_bar.addPermanentWidget(self._cpu_label)
        self._cpu_prev_idle: int = 0
        self._cpu_prev_total: int = 0
        self._cpu_timer = QTimer(self)
        self._cpu_timer.setInterval(5000)
        self._cpu_timer.timeout.connect(self._update_cpu_display)
        self._cpu_timer.start()
        self._update_cpu_display()

        # Menus
        self._create_menus()

        # Wire signals
        self._command_stack.stack_changed.connect(self._canvas.update)
        self._command_stack.stack_changed.connect(self._update_undo_redo)
        self._command_stack.stack_changed.connect(self._mark_dirty)
        self._project.layer_stack.layers_changed.connect(self._canvas.update)
        self._project.layer_stack.layers_changed.connect(self._layer_panel._refresh_list)
        self._project.layer_stack.layers_changed.connect(self._mark_dirty)
        self._project.layer_stack.layers_changed.connect(self._update_random_map_action)

        # Auto-switch tool when active layer changes
        self._project.layer_stack.active_layer_changed.connect(
            self._on_active_layer_changed
        )

        # Reset tool settings when a NEW layer is added by the user
        self._suppress_new_layer_reset: bool = False
        self._new_layer_just_added: bool = False
        self._project.layer_stack.layer_added.connect(self._on_layer_added)

        # Setup minimap + tool preview (needs canvas + project + tools)
        self._layer_panel.setup_minimap(
            self._project, self._canvas, self._tool_manager,
        )
        self._command_stack.stack_changed.connect(
            self._layer_panel._minimap._schedule_render
        )

        # Floating "Commit Grunges" bar over the canvas (hidden until
        # the Fill tool has staged hexes in Grunge Placement Performance
        # mode).  Visual idiom matches the Terrain Overview "Stop Picking"
        # bar: dark rounded panel with a title + hint + big coloured
        # action button.
        self._grunge_commit_bar = QFrame(self._canvas)
        self._grunge_commit_bar.setFrameShape(QFrame.Shape.StyledPanel)
        self._grunge_commit_bar.setStyleSheet(
            "QFrame { background-color: rgba(40, 40, 40, 235); "
            "border-radius: 10px; border: 1px solid #888; } "
            "QLabel { color: #eee; background: transparent; border: none; }"
        )
        _gcb_layout = QVBoxLayout(self._grunge_commit_bar)
        _gcb_layout.setContentsMargins(18, 12, 18, 14)
        _gcb_layout.setSpacing(6)
        self._grunge_commit_title = QLabel(
            "Staged Grunges (Performance mode)"
        )
        _gcb_title_font = QFont()
        _gcb_title_font.setBold(True)
        _gcb_title_font.setPointSize(11)
        self._grunge_commit_title.setFont(_gcb_title_font)
        self._grunge_commit_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _gcb_layout.addWidget(self._grunge_commit_title)
        self._grunge_commit_hint = QLabel(
            "Left-click to stage a hex.  Esc to discard, or click Commit "
            "to bake all staged grunges in one undoable step."
        )
        self._grunge_commit_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _gcb_layout.addWidget(self._grunge_commit_hint)
        # Commit (green) + Abort (red) side by side.
        _gcb_btn_row = QHBoxLayout()
        _gcb_btn_row.setSpacing(10)
        _gcb_btn_row.addStretch(1)
        self._grunge_commit_btn = QPushButton("Commit 0 Hexes")
        self._grunge_commit_btn.setToolTip(
            "Bake every staged grunge hex into a real grunge in one "
            "undoable step (Grunge Placement set to Performance mode)."
        )
        self._grunge_commit_btn.setStyleSheet(
            "QPushButton { background-color: #2e9e4a; color: white; "
            "font-weight: bold; font-size: 15px; padding: 10px 26px; "
            "border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #39b358; }"
        )
        _gcb_btn_row.addWidget(self._grunge_commit_btn)
        self._grunge_abort_btn = QPushButton("Abort")
        self._grunge_abort_btn.setToolTip(
            "Discard every staged change without committing (same as Esc)."
        )
        self._grunge_abort_btn.setStyleSheet(
            "QPushButton { background-color: #d63b3b; color: white; "
            "font-weight: bold; font-size: 15px; padding: 10px 26px; "
            "border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #e85454; }"
        )
        _gcb_btn_row.addWidget(self._grunge_abort_btn)
        _gcb_btn_row.addStretch(1)
        _gcb_layout.addLayout(_gcb_btn_row)
        self._grunge_commit_bar.hide()
        self._grunge_commit_btn.clicked.connect(self._on_commit_staged_grunges)
        self._grunge_abort_btn.clicked.connect(self._on_abort_staged_grunges)
        # Wire every tool that participates in the shared stage/commit
        # workflow to the SAME aggregated refresh callback.  The bar
        # text shows a per-tool breakdown and the single Commit click
        # flushes every tool's stage.
        self._fill_tool._staged_changed_cb = self._refresh_shared_commit_bar
        self._border_tool._staged_changed_cb = self._refresh_shared_commit_bar
        self._hexside_tool._staged_changed_cb = self._refresh_shared_commit_bar
        self._path_tool._staged_changed_cb = self._refresh_shared_commit_bar

        # ---- Committed-Delete floating bar (Ctrl+RMB) -----------------
        # Separate from the placement bar so simultaneous staged ADDs and
        # staged DELETEs each get their own commit button.
        self._delete_commit_bar = QFrame(self._canvas)
        self._delete_commit_bar.setFrameShape(QFrame.Shape.StyledPanel)
        self._delete_commit_bar.setStyleSheet(
            "QFrame { background-color: rgba(40, 40, 40, 235); "
            "border-radius: 10px; border: 1px solid #c04040; } "
            "QLabel { color: #eee; background: transparent; border: none; }"
        )
        _dcb_layout = QVBoxLayout(self._delete_commit_bar)
        _dcb_layout.setContentsMargins(18, 12, 18, 14)
        _dcb_layout.setSpacing(6)
        self._delete_commit_title = QLabel(
            "Staged Deletions (Ctrl+Right-Click)"
        )
        _dcb_title_font = QFont()
        _dcb_title_font.setBold(True)
        _dcb_title_font.setPointSize(11)
        self._delete_commit_title.setFont(_dcb_title_font)
        self._delete_commit_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _dcb_layout.addWidget(self._delete_commit_title)
        self._delete_commit_hint = QLabel(
            "Ctrl+Right-click to stage a deletion.  Esc to discard, or "
            "click Commit Delete to erase all staged hexes in one "
            "undoable step."
        )
        self._delete_commit_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _dcb_layout.addWidget(self._delete_commit_hint)
        self._delete_commit_btn = QPushButton("Commit 0 Deletion(s)")
        self._delete_commit_btn.setToolTip(
            "Erase every staged (red-highlighted) hex in one undoable "
            "step.  Works in Hex + Grunge modes."
        )
        self._delete_commit_btn.setStyleSheet(
            "QPushButton { background-color: #a02020; color: white; "
            "font-weight: bold; font-size: 15px; padding: 10px 26px; "
            "border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #c04040; }"
        )
        _dcb_layout.addWidget(
            self._delete_commit_btn,
            alignment=Qt.AlignmentFlag.AlignCenter,
        )
        self._delete_commit_bar.hide()
        self._delete_commit_btn.clicked.connect(
            self._on_commit_staged_deletes,
        )
        self._fill_tool._staged_deletes_changed_cb = (
            self._on_staged_deletes_changed
        )

        # ---- Scatter Abort floating bar (Draw-Layer Scatter mode) ----
        # Shown while the user is defining a lasso / hex selection in the
        # Draw tool's Scatter mode.  Styled like the red Commit-Delete bar
        # so the user instantly recognises it as a destructive-reset action.
        self._scatter_abort_bar = QFrame(self._canvas)
        self._scatter_abort_bar.setFrameShape(QFrame.Shape.StyledPanel)
        self._scatter_abort_bar.setStyleSheet(
            "QFrame { background-color: rgba(40, 40, 40, 235); "
            "border-radius: 10px; border: 1px solid #c04040; } "
            "QLabel { color: #eee; background: transparent; border: none; }"
        )
        _sab_layout = QVBoxLayout(self._scatter_abort_bar)
        _sab_layout.setContentsMargins(18, 12, 18, 14)
        _sab_layout.setSpacing(6)
        self._scatter_abort_title = QLabel(
            "Scatter Region Active (Draw > Scatter)"
        )
        _sab_title_font = QFont()
        _sab_title_font.setBold(True)
        _sab_title_font.setPointSize(11)
        self._scatter_abort_title.setFont(_sab_title_font)
        self._scatter_abort_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _sab_layout.addWidget(self._scatter_abort_title)
        self._scatter_abort_hint = QLabel(
            "Define a region with Lasso or Hex Selection.  Click Apply "
            "(or Enter) to stamp, Abort (or Esc) to discard."
        )
        self._scatter_abort_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _sab_layout.addWidget(self._scatter_abort_hint)
        _sab_btn_row = QHBoxLayout()
        _sab_btn_row.setSpacing(10)
        _sab_btn_row.addStretch(1)
        self._scatter_apply_btn = QPushButton("Apply")
        self._scatter_apply_btn.setToolTip(
            "Stamp every preview point into the active channel mask as "
            "one undoable batch.  Disabled until a region with at least "
            "one preview point is defined."
        )
        self._scatter_apply_btn.setStyleSheet(
            "QPushButton { background-color: #2e9e4a; color: white; "
            "font-weight: bold; font-size: 15px; padding: 10px 26px; "
            "border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #39b358; } "
            "QPushButton:disabled { background-color: #4a4a4a; color: #888; }"
        )
        self._scatter_apply_btn.setEnabled(False)
        _sab_btn_row.addWidget(self._scatter_apply_btn)
        self._scatter_abort_btn = QPushButton("Abort")
        self._scatter_abort_btn.setToolTip(
            "Discard the current Scatter selection (lasso / hex set) and "
            "the computed preview stamps."
        )
        self._scatter_abort_btn.setStyleSheet(
            "QPushButton { background-color: #d63b3b; color: white; "
            "font-weight: bold; font-size: 15px; padding: 10px 26px; "
            "border-radius: 6px; border: none; } "
            "QPushButton:hover { background-color: #e85454; }"
        )
        _sab_btn_row.addWidget(self._scatter_abort_btn)
        _sab_btn_row.addStretch(1)
        _sab_layout.addLayout(_sab_btn_row)
        self._scatter_abort_bar.hide()
        self._scatter_abort_btn.clicked.connect(self._on_scatter_abort)
        self._scatter_apply_btn.clicked.connect(self._on_scatter_apply)
        # Shared callback for both Draw-tool and Asset-tool scatter — the
        # handler inspects which tool actually has region state right now
        # and routes Apply/Abort accordingly.
        self._draw_tool._scatter_region_changed_cb = (
            self._on_scatter_region_changed
        )
        self._asset_tool._scatter_region_changed_cb = (
            self._on_scatter_region_changed
        )

        # Keep the button positioned on canvas resize.
        self._canvas.installEventFilter(self)

        # Startup is now deferred: MainWindow builds an EMPTY project.
        # The StartupDialog (shown from main.py after showMaximized) lets
        # the user pick between "New Project", "Load User Project" or
        # "Load Test Template" — the latter calls apply_default_template()
        # below to reproduce the former 11-layer startup state.
        self._on_active_layer_changed()
        self._update_random_map_action()
        self._project.dirty = False

        # Hide both dock panels until the first project is actually loaded
        # (via StartupDialog → apply_default_template / _apply_new_project /
        # _open_project_impl).  Prevents the user from seeing a partially
        # built tool-options / layer panel — on slower machines the
        # widget tree rebuild during load/active-layer-change flickers
        # loose widgets across the screen.  Minimap is also deferred
        # until a project is loaded.
        self._panels_ready: bool = False
        self._layer_panel.hide()
        self._tool_options_panel.hide()
        if self._layer_panel._minimap is not None:
            self._layer_panel._minimap.setVisible(False)

    def _update_memory_display(self) -> None:
        """Query current process memory and update the status-bar label.
        Tries Windows PSAPI via two entry points (kernel32.K32… first,
        then psapi.dll).  On total failure the label shows "Mem: n/a"
        instead of being blank, so the user can see the slot exists."""
        try:
            import ctypes
            from ctypes import wintypes

            class _PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                    ("PrivateUsage", ctypes.c_size_t),
                ]

            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetCurrentProcess()
            # Prefer the version-neutral forwarder in kernel32.
            fn = getattr(kernel32, "K32GetProcessMemoryInfo", None)
            if fn is None:
                fn = ctypes.windll.psapi.GetProcessMemoryInfo
            fn.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(_PMC), wintypes.DWORD,
            ]
            fn.restype = wintypes.BOOL
            if fn(handle, ctypes.byref(pmc), pmc.cb):
                mb = pmc.WorkingSetSize / (1024 * 1024)
                self._mem_label.setText(f"Mem: {mb:,.1f} MB")
                return
        except Exception:
            pass
        # Fallback — keep the slot visible so the user sees "something".
        self._mem_label.setText("Mem: n/a")

    def _update_cpu_display(self) -> None:
        """Query system-wide CPU usage % via Windows GetSystemTimes and
        update the status-bar label.  Uses a two-tick differential (the
        reading from the previous call) so the FIRST call seeds the
        baseline and shows "…" while waiting for the next tick."""
        try:
            import ctypes
            from ctypes import wintypes

            class _FILETIME(ctypes.Structure):
                _fields_ = [
                    ("dwLowDateTime", wintypes.DWORD),
                    ("dwHighDateTime", wintypes.DWORD),
                ]

            def _ft_to_int(ft: _FILETIME) -> int:
                return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

            idle_ft = _FILETIME()
            kernel_ft = _FILETIME()
            user_ft = _FILETIME()
            kernel32 = ctypes.windll.kernel32
            fn = kernel32.GetSystemTimes
            fn.argtypes = [
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
                ctypes.POINTER(_FILETIME),
            ]
            fn.restype = wintypes.BOOL
            if not fn(ctypes.byref(idle_ft),
                      ctypes.byref(kernel_ft),
                      ctypes.byref(user_ft)):
                self._cpu_label.setText("CPU: n/a")
                return

            idle_now = _ft_to_int(idle_ft)
            # On Windows kernel_ft INCLUDES idle time, so total = kernel + user.
            total_now = _ft_to_int(kernel_ft) + _ft_to_int(user_ft)

            prev_idle = self._cpu_prev_idle
            prev_total = self._cpu_prev_total
            self._cpu_prev_idle = idle_now
            self._cpu_prev_total = total_now

            if prev_total == 0:
                # First call — no baseline yet.
                self._cpu_label.setText("CPU: … %")
                return

            d_total = total_now - prev_total
            d_idle = idle_now - prev_idle
            if d_total <= 0:
                self._cpu_label.setText("CPU: … %")
                return

            busy = max(0.0, min(1.0, 1.0 - d_idle / d_total))
            self._cpu_label.setText(f"CPU: {busy * 100.0:4.1f} %")
            return
        except Exception:
            pass
        self._cpu_label.setText("CPU: n/a")

    def _show_panels_after_load(self) -> None:
        """Make the dock panels + minimap visible after the first project
        has been fully loaded.  Idempotent — safe to call on every
        subsequent project load as well.

        Also schedules a deferred ``zoom_to_fit()`` on the canvas so the
        freshly loaded / created map always fills the viewport centred.
        Deferred via ``QTimer.singleShot(0, ...)`` because at this point
        Qt hasn't finished re-laying-out the central area after the
        dock widgets re-appeared — measuring ``canvas.width()`` /
        ``canvas.height()`` right now would still return the pre-show
        values and the "fit" would be computed against the wrong size.
        """
        if not self._panels_ready:
            self._panels_ready = True
        self._layer_panel.show()
        self._tool_options_panel.show()
        if self._layer_panel._minimap is not None:
            self._layer_panel._minimap.setVisible(True)
            self._layer_panel._minimap.update()
        QTimer.singleShot(0, self._canvas.zoom_to_fit)

    def apply_default_template(self) -> None:
        """Populate the current (empty) project with the former startup
        template: one layer of each type (bottom-to-top render order) +
        a terrain fill painted in the default green.  Used by the
        'Load Test Template' button in the StartupDialog, and reachable
        later via File > New if the user wants a fresh template."""
        self._suppress_new_layer_reset = True
        try:
            self._project.layer_stack.add_layer(BackgroundImageLayer("Image"))

            terrain_layer = FillLayer("Terrain")
            default_color = QColor("#c3d89b")
            # Pump the event loop every ~1 k hexes so the loading-dialog
            # marquee keeps animating instead of looking frozen on large
            # grids (same pattern as _apply_new_project_impl).
            for i, h in enumerate(self._project.grid_config.get_all_hexes()):
                terrain_layer.set_fill(h, default_color)
                if (i & 1023) == 0:
                    QApplication.processEvents()
            self._project.layer_stack.add_layer(terrain_layer)

            self._project.layer_stack.add_layer(HexsideLayer("Hexsides"))
            self._project.layer_stack.add_layer(BorderLayer("Borders"))
            self._project.layer_stack.add_layer(PathLayer("Paths"))
            self._project.layer_stack.add_layer(FreeformPathLayer("Freeform Paths"))
            self._project.layer_stack.add_layer(DrawLayer("Draw"))
            self._project.layer_stack.add_layer(TextLayer("Text"))
            self._project.layer_stack.add_layer(SketchLayer("Polygons"))
            self._project.layer_stack.add_layer(ShapeLayer("Shapes"))
            self._project.layer_stack.add_layer(AssetLayer("Assets"))
            self._project.layer_stack.add_layer(BlueprintLayer("Blueprint"))
        finally:
            self._suppress_new_layer_reset = False
        self._on_active_layer_changed()
        self._update_random_map_action()
        self._project.dirty = False
        self._show_panels_after_load()

    # ------------------------------------------------------------------
    # Grunge Placement — floating Commit button (Performance mode)
    # ------------------------------------------------------------------

    def _position_grunge_commit_btn(self) -> None:
        """Dock the Commit bar at the top-centre of the canvas."""
        if not hasattr(self, "_grunge_commit_bar"):
            return
        self._grunge_commit_bar.adjustSize()
        bw = self._grunge_commit_bar.width()
        cw = self._canvas.width()
        x = max(10, (cw - bw) // 2)
        self._grunge_commit_bar.move(x, 18)

    def _staged_counts(self) -> tuple[int, int, int, int]:
        """Return (fill, border, hexside, path) staged-count tuple."""
        fill_n = 0
        if hasattr(self, "_fill_tool"):
            fill_n = self._fill_tool.staged_total_count()
        border_n = (
            self._border_tool.staged_count()
            if hasattr(self, "_border_tool") else 0
        )
        hexside_n = (
            self._hexside_tool.staged_count()
            if hasattr(self, "_hexside_tool") else 0
        )
        path_n = (
            self._path_tool.staged_count()
            if hasattr(self, "_path_tool") else 0
        )
        return fill_n, border_n, hexside_n, path_n

    def _refresh_shared_commit_bar(self, _count: int = 0) -> None:
        """Aggregated Commit-bar refresh called from every tool's
        _staged_changed_cb.  Shows the bar when ANY tool has staged
        items; the button text shows a breakdown by tool."""
        if not hasattr(self, "_grunge_commit_bar"):
            return
        fill_n, border_n, hexside_n, path_n = self._staged_counts()
        total = fill_n + border_n + hexside_n + path_n
        if total <= 0:
            self._grunge_commit_bar.hide()
            self._canvas.update()
            return
        parts: list[str] = []
        if fill_n:
            parts.append(f"{fill_n} Fill")
        if border_n:
            parts.append(f"{border_n} Border")
        if hexside_n:
            parts.append(f"{hexside_n} Hexside")
        if path_n:
            parts.append(f"{path_n} Path")
        noun = "item" if total == 1 else "items"
        breakdown = ", ".join(parts)
        self._grunge_commit_btn.setText(
            f"Commit {total} staged {noun}  ({breakdown})"
        )
        self._grunge_commit_bar.show()
        self._position_grunge_commit_btn()
        self._grunge_commit_bar.raise_()
        self._canvas.update()

    # Backwards-compat alias — the Fill-tool callback still points here.
    _on_staged_grunges_changed = _refresh_shared_commit_bar

    def _on_commit_staged_grunges(self) -> None:
        """Commit every tool's staged batch in one go.  Each tool packs
        its own CompoundCommand, so Ctrl+Z after this undoes per-tool
        batches one at a time (Fill → Border → Hexside → Path order)."""
        if hasattr(self, "_fill_tool"):
            self._fill_tool.commit_staged_all()
        if hasattr(self, "_border_tool"):
            self._border_tool.commit_staged()
        if hasattr(self, "_hexside_tool"):
            self._hexside_tool.commit_staged()
        if hasattr(self, "_path_tool"):
            self._path_tool.commit_staged()
        self._canvas.update()

    def _on_abort_staged_grunges(self) -> None:
        """Discard every tool's staged batch without committing — same
        effect as Esc, triggered by the red Abort button in the floating
        commit bar."""
        if hasattr(self, "_fill_tool"):
            if self._fill_tool.has_staged_grunges():
                self._fill_tool.discard_staged_grunges()
            if self._fill_tool.has_staged_fills():
                self._fill_tool.discard_staged_fills()
        for tool_attr in ("_border_tool", "_hexside_tool", "_path_tool"):
            t = getattr(self, tool_attr, None)
            if t is not None and hasattr(t, "has_staged") and t.has_staged():
                t.discard_staged()
        # The staged-change callbacks fire during discard_* and refresh
        # the bar, but we still want a canvas repaint to erase the
        # preview overlays immediately.
        self._canvas.update()

    # ------------------------------------------------------------------
    # Committed Delete — floating red Commit button (Ctrl+RMB)
    # ------------------------------------------------------------------

    def _position_delete_commit_btn(self) -> None:
        """Dock the red Delete-Commit bar at top-centre of the canvas,
        stacked UNDERNEATH the placement commit bar if the latter is
        also visible so they don't overlap."""
        if not hasattr(self, "_delete_commit_bar"):
            return
        self._delete_commit_bar.adjustSize()
        bw = self._delete_commit_bar.width()
        cw = self._canvas.width()
        x = max(10, (cw - bw) // 2)
        y = 18
        if (hasattr(self, "_grunge_commit_bar")
                and self._grunge_commit_bar.isVisible()):
            y = 18 + self._grunge_commit_bar.height() + 10
        self._delete_commit_bar.move(x, y)

    def _on_staged_deletes_changed(self, count: int) -> None:
        """Callback from FillTool._staged_deletes_changed_cb."""
        if not hasattr(self, "_delete_commit_bar"):
            return
        if count <= 0:
            self._delete_commit_bar.hide()
        else:
            noun = "Deletion" if count == 1 else "Deletions"
            self._delete_commit_btn.setText(f"Commit {count} {noun}")
            self._delete_commit_bar.show()
            self._position_delete_commit_btn()
            self._delete_commit_bar.raise_()
        self._canvas.update()

    def _on_commit_staged_deletes(self) -> None:
        if not hasattr(self, "_fill_tool"):
            return
        self._fill_tool.commit_staged_deletes()
        self._canvas.update()

    # ------------------------------------------------------------------
    # Scatter Abort — floating red Abort bar (Draw tool, Scatter mode)
    # ------------------------------------------------------------------

    def _position_scatter_abort_bar(self) -> None:
        """Dock the Scatter Abort bar at the top-centre of the canvas.
        Stacks below the two Fill-tool Commit bars if those are visible."""
        if not hasattr(self, "_scatter_abort_bar"):
            return
        self._scatter_abort_bar.adjustSize()
        bw = self._scatter_abort_bar.width()
        cw = self._canvas.width()
        x = max(10, (cw - bw) // 2)
        y = 18
        if (hasattr(self, "_grunge_commit_bar")
                and self._grunge_commit_bar.isVisible()):
            y = max(y, self._grunge_commit_bar.y()
                       + self._grunge_commit_bar.height() + 10)
        if (hasattr(self, "_delete_commit_bar")
                and self._delete_commit_bar.isVisible()):
            y = max(y, self._delete_commit_bar.y()
                       + self._delete_commit_bar.height() + 10)
        self._scatter_abort_bar.move(x, y)

    def _active_scatter_tool(self):
        """Return the tool that currently has an active scatter region,
        preferring whichever of (Draw, Asset) actually has region data.
        Used by the shared floating Apply/Abort bar to route the clicks."""
        if (hasattr(self, "_draw_tool")
                and self._draw_tool.scatter_has_region()):
            return self._draw_tool
        if (hasattr(self, "_asset_tool")
                and self._asset_tool.scatter_has_region()):
            return self._asset_tool
        return None

    def _on_scatter_region_changed(self, has_region: bool) -> None:
        """Shared callback — either DrawTool or AssetTool can fire it.
        Show/hide + update the Apply/Abort bar text based on whichever
        tool actually has an active region."""
        if not hasattr(self, "_scatter_abort_bar"):
            return
        tool = self._active_scatter_tool()
        if tool is None:
            self._scatter_abort_bar.hide()
        else:
            # Hex-count label applies both to Scatter's hex sub-region AND
            # to the Asset tool's top-level Hex Mode.
            is_hex_tool_mode = (
                getattr(tool, "mode", None) == "hex"
            )
            is_scatter_hex_region = (
                getattr(tool, "scatter_region_mode", None) == "hex"
            )
            if is_hex_tool_mode or is_scatter_hex_region:
                n = len(tool._scatter_hexes)
                noun = "Hex" if n == 1 else "Hexes"
                self._scatter_abort_btn.setText(f"Abort ({n} {noun} selected)")
            else:
                self._scatter_abort_btn.setText("Abort")
            preview_n = len(tool._scatter_preview)
            if hasattr(self, "_scatter_apply_btn"):
                if preview_n > 0:
                    self._scatter_apply_btn.setText(
                        f"Apply ({preview_n} stamp{'s' if preview_n != 1 else ''})"
                    )
                else:
                    self._scatter_apply_btn.setText("Apply")
                self._scatter_apply_btn.setEnabled(preview_n > 0)
            self._scatter_abort_bar.show()
            self._position_scatter_abort_bar()
            self._scatter_abort_bar.raise_()
        self._canvas.update()

    def _on_scatter_abort(self) -> None:
        tool = self._active_scatter_tool()
        if tool is not None:
            tool.scatter_clear()
        self._canvas.update()

    def _on_scatter_apply(self) -> None:
        """Commit the active scatter tool's preview — scatter_commit()
        internally calls scatter_clear(), so the bar hides via callback."""
        tool = self._active_scatter_tool()
        if tool is not None:
            tool.scatter_commit()
        self._canvas.update()

    def eventFilter(self, obj, event) -> bool:
        if (obj is self._canvas
                and event.type() == QEvent.Type.Resize):
            if (hasattr(self, "_grunge_commit_bar")
                    and self._grunge_commit_bar.isVisible()):
                self._position_grunge_commit_btn()
            if (hasattr(self, "_delete_commit_bar")
                    and self._delete_commit_bar.isVisible()):
                self._position_delete_commit_btn()
            if (hasattr(self, "_scatter_abort_bar")
                    and self._scatter_abort_bar.isVisible()):
                self._position_scatter_abort_bar()
        return super().eventFilter(obj, event)

    def _create_menus(self):
        menubar = self.menuBar()

        # File menu
        file_menu = menubar.addMenu("&File")

        new_action = QAction("&New", self)
        new_action.setShortcut(QKeySequence("Ctrl+N"))
        new_action.triggered.connect(self._on_new)
        file_menu.addAction(new_action)

        open_action = QAction("&Open...", self)
        open_action.setShortcut(QKeySequence("Ctrl+O"))
        open_action.triggered.connect(self._on_open)
        file_menu.addAction(open_action)

        startup_action = QAction("Show &Startup Dialog...", self)
        startup_action.setShortcut(QKeySequence("Ctrl+Alt+N"))
        startup_action.setToolTip(
            "Re-open the startup dialog with the New Project / Load Project / "
            "Load Test Template tiles",
        )
        startup_action.triggered.connect(self._on_show_startup_dialog)
        file_menu.addAction(startup_action)

        file_menu.addSeparator()

        save_action = QAction("&Save", self)
        save_action.setShortcut(QKeySequence("Ctrl+S"))
        save_action.triggered.connect(self._on_save)
        file_menu.addAction(save_action)

        save_as_action = QAction("Save &As...", self)
        save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        save_as_action.triggered.connect(self._on_save_as)
        file_menu.addAction(save_as_action)

        # Autosave submenu
        autosave_menu = file_menu.addMenu("Autosave")
        autosave_group = QActionGroup(self)
        autosave_group.setExclusive(True)
        self._autosave_actions: dict[int, QAction] = {}
        for minutes, label in [(0, "Off"), (1, "1 Minute"), (2, "2 Minutes"),
                                (5, "5 Minutes"), (10, "10 Minutes")]:
            act = QAction(label, self, checkable=True)
            autosave_group.addAction(act)
            autosave_menu.addAction(act)
            act.triggered.connect(lambda checked, m=minutes: self._set_autosave_interval(m))
            self._autosave_actions[minutes] = act

        file_menu.addSeparator()

        export_action = QAction("&Export...", self)
        export_action.setShortcut(QKeySequence("Ctrl+Shift+E"))
        export_action.triggered.connect(self._on_export)
        file_menu.addAction(export_action)

        file_menu.addSeparator()

        # Project Bundle submenu — portable ZIP that bundles the project
        # with every referenced user asset (textures, brushes, palettes,
        # presets, user asset PNGs, background images).  Submenu keeps the
        # top-level File menu compact.
        bundle_menu = file_menu.addMenu("Project &Bundle")
        bundle_menu.setToolTip(
            "Export or open a portable .hexmap-bundle file that packages the "
            "project together with all referenced assets",
        )

        export_bundle_action = QAction("&Export...", self)
        export_bundle_action.setShortcut(QKeySequence("Ctrl+Alt+E"))
        export_bundle_action.setToolTip(
            "Export the whole project + all referenced textures, brushes, "
            "palettes, presets and user assets as a portable .hexmap-bundle",
        )
        export_bundle_action.triggered.connect(self._on_export_bundle)
        bundle_menu.addAction(export_bundle_action)

        import_bundle_action = QAction("&Open...", self)
        import_bundle_action.setShortcut(QKeySequence("Ctrl+Alt+O"))
        import_bundle_action.setToolTip(
            "Open a .hexmap-bundle file: installs any missing textures / "
            "brushes / palettes / presets, then loads the embedded project",
        )
        import_bundle_action.triggered.connect(self._on_open_bundle)
        bundle_menu.addAction(import_bundle_action)

        file_menu.addSeparator()

        exit_action = QAction("E&xit", self)
        exit_action.setShortcut(QKeySequence("Alt+F4"))
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        # Edit menu
        edit_menu = menubar.addMenu("&Edit")

        self._undo_action = QAction("&Undo", self)
        self._undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self._undo_action.triggered.connect(self._command_stack.undo)
        self._undo_action.setEnabled(False)
        edit_menu.addAction(self._undo_action)

        self._redo_action = QAction("&Redo", self)
        self._redo_action.setShortcut(QKeySequence("Ctrl+Y"))
        self._redo_action.triggered.connect(self._command_stack.redo)
        self._redo_action.setEnabled(False)
        edit_menu.addAction(self._redo_action)

        edit_menu.addSeparator()

        settings_action = QAction("Map &Settings...", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self._on_map_settings)
        edit_menu.addAction(settings_action)

        edit_menu.addSeparator()

        presets_action = QAction("Preset &Manager...", self)
        presets_action.setShortcut(QKeySequence("Ctrl+Alt+M"))
        presets_action.setToolTip(
            "Open the Preset Manager: browse, rename, duplicate, delete, "
            "import and export every custom preset across all layer types "
            "that support presets (Draw, Border, Paths, Hexside, Text)."
        )
        presets_action.triggered.connect(self._on_edit_presets)
        edit_menu.addAction(presets_action)

        edit_menu.addSeparator()

        assets_action = QAction("Edit &Assets...", self)
        # Note: Ctrl+Shift+A is claimed by the autosave-toggle hidden
        # shortcut (_sc_as) further down; using Ctrl+Alt+A here so the
        # menu item actually fires when the user presses the key chord.
        assets_action.setShortcut(QKeySequence("Ctrl+Alt+A"))
        assets_action.setToolTip(
            "Open the Asset Manager to add, rename, re-categorise or "
            "delete library assets — same dialog reached via the "
            "Asset tool's Manager… button."
        )
        assets_action.triggered.connect(self._on_edit_assets)
        edit_menu.addAction(assets_action)

        palettes_action = QAction("Edit &Palettes...", self)
        palettes_action.setShortcut(QKeySequence("Ctrl+P"))
        palettes_action.triggered.connect(self._on_edit_palettes)
        edit_menu.addAction(palettes_action)

        patterns_action = QAction("Edit &Patterns...", self)
        patterns_action.setShortcut(QKeySequence("Ctrl+Alt+T"))
        patterns_action.setToolTip(
            "Manage the Structure-effect pattern library "
            "(grayscale height/bump maps)"
        )
        patterns_action.triggered.connect(self._on_edit_patterns)
        edit_menu.addAction(patterns_action)

        textures_action = QAction("Edit &Textures...", self)
        textures_action.setShortcut(QKeySequence("Ctrl+T"))
        textures_action.triggered.connect(self._on_edit_textures)
        edit_menu.addAction(textures_action)

        edit_menu.addSeparator()

        terrain_overview_action = QAction("Create &Terrain Overview...", self)
        terrain_overview_action.setShortcut(QKeySequence("Ctrl+Shift+T"))
        terrain_overview_action.setToolTip(
            "Pick hexes on the map to build a labeled overview sheet "
            "(exports as PNG or PDF)"
        )
        terrain_overview_action.triggered.connect(self._on_create_terrain_overview)
        edit_menu.addAction(terrain_overview_action)

        self._random_map_action = QAction("Create Random &Map...", self)
        self._random_map_action.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self._random_map_action.setToolTip(
            "Generate a procedural random terrain map"
        )
        self._random_map_action.triggered.connect(self._on_create_random_map)
        edit_menu.addAction(self._random_map_action)

        edit_menu.addSeparator()

        calc_grid_action = QAction("&Calculate Grid...", self)
        calc_grid_action.setShortcut(QKeySequence("Ctrl+Shift+C"))
        calc_grid_action.setToolTip(
            "Calculate the required hex grid size for a real-world area"
        )
        calc_grid_action.triggered.connect(self._on_calculate_grid)
        edit_menu.addAction(calc_grid_action)

        edit_menu.addSeparator()

        render_layer_action = QAction("&Render Layer to Image...", self)
        render_layer_action.setShortcut(QKeySequence("Ctrl+Shift+R"))
        render_layer_action.setToolTip(
            "Render the active layer to a PNG image and replace it with an Image layer"
        )
        render_layer_action.triggered.connect(self._on_render_layer_to_image)
        edit_menu.addAction(render_layer_action)

        # View menu
        view_menu = menubar.addMenu("&View")

        zoom_fit_action = QAction("Zoom to &Fit", self)
        zoom_fit_action.setShortcut(QKeySequence("Ctrl+0"))
        zoom_fit_action.triggered.connect(self._canvas.zoom_to_fit)
        view_menu.addAction(zoom_fit_action)

        zoom_in_action = QAction("Zoom &In", self)
        zoom_in_action.setShortcut(QKeySequence("Ctrl+Shift+I"))
        zoom_in_action.triggered.connect(self._canvas.zoom_in)
        view_menu.addAction(zoom_in_action)

        zoom_out_action = QAction("Zoom &Out", self)
        zoom_out_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        zoom_out_action.triggered.connect(self._canvas.zoom_out)
        view_menu.addAction(zoom_out_action)

        view_menu.addSeparator()

        self._toggle_grid_action = QAction("Show &Grid", self)
        self._toggle_grid_action.setCheckable(True)
        self._toggle_grid_action.setChecked(self._project.grid_config.show_grid)
        self._toggle_grid_action.setShortcut(QKeySequence("Ctrl+Shift+G"))
        self._toggle_grid_action.triggered.connect(self._toggle_grid)
        view_menu.addAction(self._toggle_grid_action)

        self._toggle_grid_dots_action = QAction("Show Center &Dots", self)
        self._toggle_grid_dots_action.setCheckable(True)
        self._toggle_grid_dots_action.setChecked(self._project.grid_config.show_center_dots)
        self._toggle_grid_dots_action.setShortcut(QKeySequence("Ctrl+D"))
        self._toggle_grid_dots_action.triggered.connect(self._toggle_center_dots)
        view_menu.addAction(self._toggle_grid_dots_action)

        self._toggle_grid_coords_action = QAction("Show &Coordinates", self)
        self._toggle_grid_coords_action.setCheckable(True)
        self._toggle_grid_coords_action.setChecked(self._project.grid_config.show_coordinates)
        self._toggle_grid_coords_action.setShortcut(QKeySequence("Ctrl+K"))
        self._toggle_grid_coords_action.triggered.connect(self._toggle_coordinates)
        view_menu.addAction(self._toggle_grid_coords_action)

        self._toggle_megahexes_action = QAction("Show Mega&hexes", self)
        self._toggle_megahexes_action.setCheckable(True)
        self._toggle_megahexes_action.setChecked(self._project.grid_config.megahex_enabled)
        self._toggle_megahexes_action.setEnabled(self._project.grid_config.megahex_enabled)
        self._toggle_megahexes_action.setShortcut(QKeySequence("Ctrl+G"))
        self._toggle_megahexes_action.triggered.connect(self._toggle_megahexes)
        view_menu.addAction(self._toggle_megahexes_action)

        view_menu.addSeparator()

        self._toggle_minimap_action = QAction("Show &Minimap", self)
        self._toggle_minimap_action.setCheckable(True)
        self._toggle_minimap_action.setChecked(True)
        self._toggle_minimap_action.setShortcut(QKeySequence("Ctrl+M"))
        self._toggle_minimap_action.triggered.connect(self._toggle_minimap)
        view_menu.addAction(self._toggle_minimap_action)

        self._toggle_tool_preview_action = QAction("Show Tool &Preview", self)
        self._toggle_tool_preview_action.setCheckable(True)
        self._toggle_tool_preview_action.setChecked(True)
        self._toggle_tool_preview_action.setShortcut(QKeySequence("Ctrl+Shift+V"))
        self._toggle_tool_preview_action.triggered.connect(self._toggle_tool_preview)
        view_menu.addAction(self._toggle_tool_preview_action)

        view_menu.addSeparator()

        bg_color_action = QAction("Set Background &Color...", self)
        bg_color_action.setShortcut(QKeySequence("Ctrl+B"))
        bg_color_action.triggered.connect(self._on_set_bg_color)
        view_menu.addAction(bg_color_action)

        global_lighting_action = QAction("Global &Lighting...", self)
        global_lighting_action.setShortcut(QKeySequence("Ctrl+L"))
        global_lighting_action.triggered.connect(self._on_global_lighting)
        view_menu.addAction(global_lighting_action)

        view_menu.addSeparator()

        perf_action = QAction("&Performance...", self)
        perf_action.setShortcut(QKeySequence("Ctrl+Shift+P"))
        perf_action.triggered.connect(self._on_performance)
        view_menu.addAction(perf_action)
        self._perf_dlg: PerformanceDialog | None = None

        # Hidden shortcut actions for quick toggling without opening dialog
        _sc_rq = QAction(self)
        _sc_rq.setShortcut(QKeySequence("Ctrl+Shift+Q"))
        _sc_rq.triggered.connect(self._on_shortcut_toggle_render_quality)
        self.addAction(_sc_rq)

        _sc_cd = QAction(self)
        _sc_cd.setShortcut(QKeySequence("Ctrl+Shift+D"))
        _sc_cd.triggered.connect(self._on_shortcut_cycle_cache_delay)
        self.addAction(_sc_cd)

        _sc_zs = QAction(self)
        _sc_zs.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        _sc_zs.triggered.connect(self._on_shortcut_cycle_zoom_settle)
        self.addAction(_sc_zs)

        _sc_ps = QAction(self)
        _sc_ps.setShortcut(QKeySequence("Ctrl+Shift+N"))
        _sc_ps.triggered.connect(self._on_shortcut_cycle_pan_settle)
        self.addAction(_sc_ps)

        _sc_gfx = QAction(self)
        _sc_gfx.setShortcut(QKeySequence("Ctrl+E"))
        _sc_gfx.triggered.connect(self._on_shortcut_toggle_gfx_visible)
        self.addAction(_sc_gfx)

        _sc_sl = QAction(self)
        _sc_sl.setShortcut(QKeySequence("Ctrl+Shift+L"))
        _sc_sl.triggered.connect(self._on_shortcut_toggle_sharp_lines)
        self.addAction(_sc_sl)

        _sc_eb = QAction(self)
        _sc_eb.setShortcut(QKeySequence("Ctrl+Shift+B"))
        _sc_eb.triggered.connect(self._on_shortcut_toggle_edge_bleed_quality)
        self.addAction(_sc_eb)

        _sc_gp = QAction(self)
        _sc_gp.setShortcut(QKeySequence("Ctrl+Alt+G"))
        _sc_gp.triggered.connect(self._on_shortcut_toggle_grunge_placement)
        self.addAction(_sc_gp)

        _sc_dq = QAction(self)
        _sc_dq.setShortcut(QKeySequence("Ctrl+Shift+W"))
        _sc_dq.triggered.connect(self._on_shortcut_toggle_draw_quality)
        self.addAction(_sc_dq)

        # Toggle Autosave timer: cycles Off <-> last non-zero interval.
        _sc_as = QAction(self)
        _sc_as.setShortcut(QKeySequence("Ctrl+Shift+A"))
        _sc_as.triggered.connect(self._on_shortcut_toggle_autosave)
        self.addAction(_sc_as)

        # Toggle "Show mouse hover previews" (Performance dialog).
        _sc_hover = QAction(self)
        _sc_hover.setShortcut(QKeySequence("Ctrl+Shift+H"))
        _sc_hover.triggered.connect(self._on_shortcut_toggle_hover_effects)
        self.addAction(_sc_hover)

        # Per-tool placement cycles (quality <-> performance).
        _sc_bp = QAction(self)
        _sc_bp.setShortcut(QKeySequence("Ctrl+Alt+B"))
        _sc_bp.triggered.connect(self._on_shortcut_toggle_border_placement)
        self.addAction(_sc_bp)

        _sc_hp = QAction(self)
        _sc_hp.setShortcut(QKeySequence("Ctrl+Alt+H"))
        _sc_hp.triggered.connect(self._on_shortcut_toggle_hexside_placement)
        self.addAction(_sc_hp)

        _sc_pp = QAction(self)
        _sc_pp.setShortcut(QKeySequence("Ctrl+Alt+P"))
        _sc_pp.triggered.connect(self._on_shortcut_toggle_path_placement)
        self.addAction(_sc_pp)

        # Apply persisted settings (defaults)
        _settings = load_app_settings()

        self._render_quality: bool = _settings.get("render_quality", "performance") == "quality"
        set_fill_quality_mode(self._render_quality)

        self._cd_values = [0, 50, 100, 200, 500]
        self._cache_delay: int = _settings.get("cache_rebuild_delay", 200)
        if self._cache_delay not in self._cd_values:
            self._cache_delay = 200
        self._canvas.set_cache_rebuild_delay(self._cache_delay)

        self._zs_values = [50, 100, 200, 300, 500, 1000]
        self._zoom_settle: int = _settings.get("zoom_settle_delay", 200)
        if self._zoom_settle not in self._zs_values:
            self._zoom_settle = 200
        self._canvas.set_zoom_settle_delay(self._zoom_settle)

        self._ps_values = [0, 50, 100, 200, 300, 500, 1000]
        self._pan_settle: int = _settings.get("pan_settle_delay", 200)
        if self._pan_settle not in self._ps_values:
            self._pan_settle = 200
        self._canvas.set_pan_settle_delay(self._pan_settle)

        self._gfx_visible: bool = _settings.get("gfx_visible", True)
        Layer._gfx_effects_enabled = self._gfx_visible

        # Mouse-hover previews master switch — canvas gates every
        # tool.paint_overlay call on this flag.  Default True so first-
        # time users see the WYSIWYG previews; power users can switch
        # off for max per-mousemove-repaint performance.
        self._hover_effects_enabled: bool = bool(
            _settings.get("hover_effects_enabled", True)
        )
        self._canvas.set_hover_effects_enabled(self._hover_effects_enabled)

        self._sharp_lines: bool = _settings.get("sharp_lines", False)
        Layer._sharp_lines = self._sharp_lines

        from app.layers.draw_layer import set_edge_bleed_quality_mode
        self._edge_bleed_quality: bool = _settings.get("edge_bleed_quality", False)
        set_edge_bleed_quality_mode(self._edge_bleed_quality)

        from app.models.draw_object import set_draw_quality_mode
        self._draw_quality: bool = _settings.get("draw_quality", False)
        set_draw_quality_mode(self._draw_quality)

        # Placement mode: "quality" | "grunge" | "performance"
        # quality     = immediate render for both Hex and Grunge
        # grunge      = stage Grunge, immediate Hex
        # performance = stage both Hex and Grunge
        # Backward compat: an older "grunge_placement_quality" bool
        # maps to "quality" or "grunge" if the new key is absent.
        _legacy_quality = _settings.get("grunge_placement_quality", True)
        _default_mode = "quality" if _legacy_quality else "grunge"
        self._placement_mode: str = _settings.get(
            "placement_mode", _default_mode,
        )
        if self._placement_mode not in ("quality", "grunge", "performance"):
            self._placement_mode = "quality"
        if hasattr(self, "_fill_tool"):
            self._fill_tool.placement_mode = self._placement_mode
        # Legacy alias kept for shortcut toggle code.
        self._grunge_placement_quality: bool = (
            self._placement_mode == "quality"
        )

        # Per-tool placement modes for Border / Hexside / Path.  Each is
        # either "quality" (immediate render on click) or "performance"
        # (stage → commit via the shared Commit bar).  Default = quality.
        def _load_pm(key: str) -> str:
            v = _settings.get(key, "quality")
            return v if v in ("quality", "performance") else "quality"
        self._border_placement_mode: str = _load_pm("border_placement_mode")
        self._hexside_placement_mode: str = _load_pm("hexside_placement_mode")
        self._path_placement_mode: str = _load_pm("path_placement_mode")
        if hasattr(self, "_border_tool"):
            self._border_tool.placement_mode = self._border_placement_mode
        if hasattr(self, "_hexside_tool"):
            self._hexside_tool.placement_mode = self._hexside_placement_mode
        if hasattr(self, "_path_tool"):
            self._path_tool.placement_mode = self._path_placement_mode

        # Autosave: restore persisted interval (default 10 min)
        self._autosave_interval: int = _settings.get("autosave_interval", 10)
        if self._autosave_interval not in (0, 1, 2, 5, 10):
            self._autosave_interval = 10
        act = self._autosave_actions.get(self._autosave_interval)
        if act:
            act.setChecked(True)
        if self._autosave_interval > 0:
            self._autosave_timer.start(self._autosave_interval * 60_000)

        # Help menu
        help_menu = menubar.addMenu("&Help")

        docs_action = QAction("&Documentation...", self)
        docs_action.setShortcut(QKeySequence("F2"))
        docs_action.triggered.connect(self._on_documentation)
        help_menu.addAction(docs_action)

        help_menu.addSeparator()

        shortcuts_action = QAction("&Shortcuts...", self)
        shortcuts_action.setShortcut(QKeySequence("F1"))
        shortcuts_action.triggered.connect(self._on_shortcuts)
        help_menu.addAction(shortcuts_action)

        help_menu.addSeparator()

        about_action = QAction("&About...", self)
        about_action.triggered.connect(self._on_about)
        help_menu.addAction(about_action)

    # --- File operations ---

    def _on_new(self):
        if not self._check_unsaved_changes():
            return
        dialog = NewMapDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        config = dialog.get_config()
        fill_color = dialog.get_fill_color()
        self._apply_new_project(config, fill_color=fill_color)

    def _disconnect_project_signals(self) -> None:
        """Disconnect all signals from the current project's layer stack."""
        ls = self._project.layer_stack
        try:
            ls.layers_changed.disconnect(self._canvas.update)
        except RuntimeError:
            pass
        try:
            ls.layers_changed.disconnect(self._layer_panel._refresh_list)
        except RuntimeError:
            pass
        try:
            ls.layers_changed.disconnect(self._mark_dirty)
        except RuntimeError:
            pass
        try:
            ls.layers_changed.disconnect(self._update_random_map_action)
        except RuntimeError:
            pass
        try:
            ls.active_layer_changed.disconnect(self._on_active_layer_changed)
        except RuntimeError:
            pass
        try:
            ls.layer_added.disconnect(self._on_layer_added)
        except RuntimeError:
            pass

    def _show_loading_dialog(self, message: str) -> QProgressDialog:
        """Show a small modal 'please wait' window with an indeterminate
        progress bar.  Returns the dialog so the caller can close it when
        done (use try / finally).

        The marquee (busy) animation needs Qt's event loop to tick —
        callers who wrap a synchronous long-running operation should use
        ``_loading_progress_cb(pd)`` to feed periodic processEvents()
        ticks while the operation runs, or sprinkle their own
        ``QApplication.processEvents()`` calls into the hot loop.
        """
        pd = QProgressDialog(message, None, 0, 0, self)
        pd.setWindowTitle("Please wait")
        pd.setWindowModality(Qt.WindowModality.ApplicationModal)
        pd.setMinimumDuration(0)
        pd.setCancelButton(None)
        pd.setAutoClose(False)
        pd.setAutoReset(False)
        pd.show()
        QApplication.processEvents()
        return pd

    def _loading_progress_cb(self, pd: QProgressDialog):
        """Return a ``(current, total, msg)`` callback that upgrades the
        indeterminate marquee to a determinate bar, updates the label,
        and pumps the event loop so the dialog stays visually responsive
        during a synchronous long-running operation."""
        def cb(current: int, total: int, msg: str) -> None:
            if total > 0:
                # Switch to a determinate bar once we know the total —
                # gives the user a real "N of M" feedback instead of a
                # marquee that could mean anything.
                if pd.maximum() != total:
                    pd.setRange(0, total)
                pd.setValue(current)
            pd.setLabelText(msg)
            QApplication.processEvents()
        return cb

    def _apply_new_project(self, config=None, fill_color: QColor | None = None):
        loading = self._show_loading_dialog("Creating new map…")
        try:
            self._apply_new_project_impl(config, fill_color)
        finally:
            loading.close()

    def _apply_new_project_impl(self, config=None, fill_color: QColor | None = None):
        # Disconnect old project signals to avoid dangling connections
        self._disconnect_project_signals()
        # Clear stale tool callbacks that reference the about-to-be-deleted UI widgets
        self._draw_tool._params_changed_cb = None
        self._bg_tool._on_offset_changed = None
        if self._global_lighting_dlg:
            self._global_lighting_dlg.close()
            self._global_lighting_dlg = None
        if self._random_map_dlg is not None:
            try:
                self._random_map_dlg.close()
            except RuntimeError:
                pass  # C++ object already deleted by WA_DeleteOnClose
            self._random_map_dlg = None
        if self._terrain_overview_dlg is not None:
            try:
                self._terrain_overview_dlg.close()
            except RuntimeError:
                pass
            self._terrain_overview_dlg = None
        self._project = Project()
        if config is not None:
            self._project.grid_config = config
        self._canvas._project = self._project
        self._canvas.reset_caches()
        self._layer_panel._layer_stack = self._project.layer_stack
        self._tool_options_panel.invalidate_cache()
        # Rebuild current tool's options panel after cache was cleared
        active_tool = self._tool_manager.active_tool
        if active_tool:
            self._tool_options_panel._on_tool_changed(active_tool.name)
        self._project.layer_stack.layers_changed.connect(self._canvas.update)
        self._project.layer_stack.layers_changed.connect(self._layer_panel._refresh_list)
        self._project.layer_stack.layers_changed.connect(self._mark_dirty)
        self._project.layer_stack.layers_changed.connect(self._update_random_map_action)
        self._project.layer_stack.active_layer_changed.connect(
            self._on_active_layer_changed
        )
        self._project.layer_stack.layer_added.connect(self._on_layer_added)
        self._tool_options_panel.connect_layer_stack(self._project.layer_stack)
        self._bg_tool._project = self._project
        self._fill_tool._project = self._project
        self._asset_tool._project = self._project
        self._text_tool._project = self._project
        self._hexside_tool._project = self._project
        self._border_tool._project = self._project
        self._draw_tool._project = self._project
        self._path_tool._project = self._project
        self._freeform_path_tool._project = self._project
        self._sketch_tool._project = self._project
        self._shape_tool._project = self._project
        self._blueprint_tool._project = self._project
        self._command_stack.clear()

        # Create initial layers for new map.  On large maps the per-hex
        # fill loop below is the main source of apparent "freeze" — pump
        # events every ~1 k hexes so the loading-dialog marquee keeps
        # animating and the user sees progress.
        if fill_color is not None:
            self._suppress_new_layer_reset = True
            terrain = FillLayer("Terrain")
            hexes = list(self._project.grid_config.get_all_hexes())
            for i, h in enumerate(hexes):
                terrain.set_fill(h, fill_color)
                if (i & 1023) == 0:
                    QApplication.processEvents()
            self._project.layer_stack.add_layer(terrain)
            self._suppress_new_layer_reset = False
        QApplication.processEvents()

        self._layer_panel._refresh_list()
        self._layer_panel.update_minimap_project(self._project)
        self._canvas.zoom_to_fit()
        self._toggle_megahexes_action.setChecked(self._project.grid_config.megahex_enabled)
        self._toggle_megahexes_action.setEnabled(self._project.grid_config.megahex_enabled)
        self._toggle_grid_action.setChecked(self._project.grid_config.show_grid)
        self._toggle_grid_dots_action.setChecked(self._project.grid_config.show_center_dots)
        self._toggle_grid_coords_action.setChecked(self._project.grid_config.show_coordinates)
        self.setWindowTitle(f"Wargame Map Tool {VERSION}")
        self._on_active_layer_changed()
        self._project.dirty = False
        self._show_panels_after_load()

    def _on_show_startup_dialog(self) -> None:
        """Re-show the StartupDialog (same one that appears on app start).

        Lets the user jump between the New Project / Load Project / Load
        Test Template tiles from inside a running session.  Unsaved
        changes guard: a dirty project triggers the standard
        save-or-discard prompt before any choice is dispatched — a
        template load would otherwise silently replace the current work.
        """
        from app.panels.startup_dialog import (
            CHOICE_NEW,
            CHOICE_OPEN,
            CHOICE_TEMPLATE,
            StartupDialog,
        )
        from app.version import VERSION
        if not self._check_unsaved_changes():
            return
        dlg = StartupDialog(VERSION, self, has_loaded_project=True)
        dlg.adjustSize()
        parent_geom = self.frameGeometry()
        x = parent_geom.center().x() - dlg.width() // 2
        y = parent_geom.center().y() - dlg.height() // 2
        dlg.move(max(0, x), max(0, y))
        dlg.exec()
        choice = dlg.selected_choice
        if choice == CHOICE_TEMPLATE:
            self._canvas.hide()
            loading = self._show_loading_dialog("Loading Test Template…")
            try:
                self.apply_default_template()
            finally:
                loading.close()
                self._canvas.show()
            return
        if choice == CHOICE_NEW:
            self._on_new()
            return
        if choice == CHOICE_OPEN:
            from app.panels.recent_projects_dialog import RecentProjectsDialog
            rp = RecentProjectsDialog(self)
            rp.adjustSize()
            rx = parent_geom.center().x() - rp.width() // 2
            ry = parent_geom.center().y() - rp.height() // 2
            rp.move(max(0, rx), max(0, ry))
            rp.exec()
            if rp.selected_path:
                self._open_project_by_path(rp.selected_path)
            elif rp.locate_requested:
                self._on_open()

    def _on_open(self):
        if not self._check_unsaved_changes():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Project", "", "Hex Map Files (*.hexmap);;All Files (*)"
        )
        if not path:
            return
        loading = self._show_loading_dialog(
            f"Loading {os.path.basename(path)}…"
        )
        try:
            self._open_project_impl(path, loading)
        finally:
            loading.close()

    def _open_project_impl(self, path: str, loading: QProgressDialog | None = None):
        try:
            progress = self._loading_progress_cb(loading) if loading else None
            project = load_project(path, progress_cb=progress)
            # Disconnect old project signals to avoid dangling connections
            self._disconnect_project_signals()
            # Clear stale tool callbacks that reference the about-to-be-deleted UI widgets
            self._draw_tool._params_changed_cb = None
            self._bg_tool._on_offset_changed = None
            if self._global_lighting_dlg:
                self._global_lighting_dlg.close()
                self._global_lighting_dlg = None
            if self._random_map_dlg is not None:
                try:
                    self._random_map_dlg.close()
                except RuntimeError:
                    pass  # C++ object already deleted by WA_DeleteOnClose
                self._random_map_dlg = None
            self._project = project
            self._canvas._project = project
            self._layer_panel._layer_stack = project.layer_stack
            self._tool_options_panel.invalidate_cache()
            # Rebuild current tool's options panel after cache was cleared
            active_tool = self._tool_manager.active_tool
            if active_tool:
                self._tool_options_panel._on_tool_changed(active_tool.name)
            project.layer_stack.layers_changed.connect(self._canvas.update)
            project.layer_stack.layers_changed.connect(self._layer_panel._refresh_list)
            project.layer_stack.layers_changed.connect(self._mark_dirty)
            project.layer_stack.layers_changed.connect(self._update_random_map_action)
            project.layer_stack.active_layer_changed.connect(
                self._on_active_layer_changed
            )
            project.layer_stack.layer_added.connect(self._on_layer_added)
            self._tool_options_panel.connect_layer_stack(project.layer_stack)
            self._bg_tool._project = project
            self._fill_tool._project = project
            self._asset_tool._project = project
            self._text_tool._project = project
            self._hexside_tool._project = project
            self._border_tool._project = project
            self._draw_tool._project = project
            self._path_tool._project = project
            self._freeform_path_tool._project = project
            self._sketch_tool._project = project
            self._shape_tool._project = project
            self._blueprint_tool._project = project
            self._command_stack.clear()
            self._layer_panel._refresh_list()
            self._layer_panel.update_minimap_project(project)
            self._canvas.zoom_to_fit()
            self._toggle_megahexes_action.setChecked(project.grid_config.megahex_enabled)
            self._toggle_megahexes_action.setEnabled(project.grid_config.megahex_enabled)
            self._toggle_grid_action.setChecked(project.grid_config.show_grid)
            self._toggle_grid_dots_action.setChecked(project.grid_config.show_center_dots)
            self._toggle_grid_coords_action.setChecked(project.grid_config.show_coordinates)
            self.setWindowTitle(f"Wargame Map Tool {VERSION} – {os.path.basename(path)}")
            self._on_active_layer_changed()
            self._project.dirty = False
            self._show_panels_after_load()
            # Remember this project in the Recent list.
            try:
                from app.io.user_data import add_recent_project
                add_recent_project(path)
            except Exception:
                pass
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to open file:\n{e}")
            # Make sure the panels don't stay hidden if load fails
            # (would leave the UI unusable).
            self._show_panels_after_load()

    def _open_project_by_path(self, path: str) -> None:
        """Public entry point used by the Recent Projects dialog in the
        startup flow — wraps _open_project_impl with the standard
        loading dialog + unsaved-changes check."""
        if not self._check_unsaved_changes():
            return
        if not path or not os.path.isfile(path):
            return
        loading = self._show_loading_dialog(
            f"Loading {os.path.basename(path)}…"
        )
        try:
            self._open_project_impl(path, loading)
        finally:
            loading.close()

    def _on_save(self):
        if self._project.file_path:
            self._save_to(self._project.file_path)
        else:
            self._on_save_as()

    def _on_save_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Project", "", "Hex Map Files (*.hexmap);;All Files (*)"
        )
        if path:
            self._save_to(path)

    def _save_to(self, path: str):
        loading = self._show_loading_dialog(
            f"Saving {os.path.basename(path)}…"
        )
        try:
            try:
                save_project(
                    self._project, path,
                    progress_cb=self._loading_progress_cb(loading),
                )
                self.setWindowTitle(
                    f"Wargame Map Tool {VERSION} – {os.path.basename(path)}",
                )
                self._status_bar.showMessage(f"Saved: {os.path.basename(path)}", 3000)
                self._show_save_toast()
                # Remember this project in the Recent list and write a
                # sidecar thumbnail (grabbed from the canvas widget).
                try:
                    from app.io.user_data import (
                        add_recent_project, project_thumbnail_path,
                    )
                    add_recent_project(path)
                    thumb_path = project_thumbnail_path(path)
                    # CPU-raster render straight from the layer stack —
                    # does not depend on the canvas's rendering backend
                    # (GPU-backed QOpenGLWidget canvases often return a
                    # black ``grabFramebuffer()`` after swap, so canvas
                    # grabbing is unreliable).
                    pix = _render_project_thumbnail(
                        self._project, max_w=320, max_h=200,
                    )
                    if pix is not None and not pix.isNull():
                        pix.save(thumb_path, "PNG")
                except Exception:
                    pass
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to save:\n{e}")
        finally:
            loading.close()

    # ---- Autosave --------------------------------------------------------

    def _set_autosave_interval(self, minutes: int) -> None:
        self._autosave_interval = minutes
        if minutes > 0:
            self._autosave_timer.start(minutes * 60_000)
        else:
            self._autosave_timer.stop()
        # Remember the last non-zero interval so the Ctrl+Shift+A toggle
        # can restore it when flipping autosave back on.
        if minutes > 0:
            self._last_autosave_interval = minutes
        settings = load_app_settings()
        settings["autosave_interval"] = minutes
        save_app_settings(settings)

    # ------------------------------------------------------------------
    # Save-first gate for image-creating operations
    # ------------------------------------------------------------------

    def ensure_project_saved_for_image_op(self, op_name: str) -> bool:
        """Guard every operation that creates a NEW in-memory image on a
        BackgroundImageLayer (Edit Image, Merge Down, Bake Global
        Lighting, Bake Blend, Render Layer to Image).

        The resulting PNG is auto-saved next to the ``.hexmap`` file on
        the next ``save_project()`` call — which requires the project to
        already have a file path.  If it doesn't, the image sits in RAM
        and is lost when the app closes.

        Returns True when the calling operation may proceed; False when
        the user cancels.  "Save Project Now…" opens the Save-As dialog
        and returns True iff the user actually saved.  "Continue Anyway"
        proceeds without saving (user takes responsibility).
        """
        if self._project.file_path is not None:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(f"{op_name}: Save Project First")
        box.setText(
            f"<b>{op_name}</b> creates a new image that is stored next "
            f"to the <code>.hexmap</code> project file.<br><br>"
            f"Your project has not been saved yet — the image would only "
            f"live in memory until the app closes.<br><br>"
            f"Save the project now so the image is persisted to disk?"
        )
        save_btn = box.addButton(
            "Save Project Now…", QMessageBox.ButtonRole.AcceptRole,
        )
        cont_btn = box.addButton(
            "Continue Anyway", QMessageBox.ButtonRole.DestructiveRole,
        )
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(save_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_btn:
            self._on_save_as()
            return self._project.file_path is not None
        if clicked is cont_btn:
            return True
        return False

    def _on_shortcut_toggle_autosave(self) -> None:
        """Ctrl+Shift+A: cycle Autosave between Off and the last non-zero
        interval (defaulting to 10 minutes if none was remembered yet)."""
        if not hasattr(self, "_last_autosave_interval"):
            self._last_autosave_interval = 10
        if self._autosave_interval > 0:
            new_val = 0
        else:
            new_val = self._last_autosave_interval or 10
        self._set_autosave_interval(new_val)
        # Keep submenu radio in sync
        act = self._autosave_actions.get(new_val)
        if act:
            act.setChecked(True)
        label = "Off" if new_val == 0 else f"{new_val} min"
        self._show_setting_toast(f"Autosave: {label}")

    def _on_autosave_tick(self) -> None:
        if not self._project.file_path:
            return
        if not self._project.dirty:
            return
        # Use the SAME save path as a manual Save — shows the animated
        # "Please wait" progress dialog + commits via the standard
        # pipeline.  User explicitly asked for autosave to behave
        # exactly like a normal save (visibility of what's happening).
        self._save_to(self._project.file_path)
        # Status bar gets an "Autosaved" prefix so the user knows this
        # was unattended.  _save_to already set a generic "Saved" msg;
        # we overwrite it with the autosave label.
        self._status_bar.showMessage(
            f"Autosaved: {os.path.basename(self._project.file_path)}", 3000,
        )

    def _show_save_toast(self) -> None:
        """Briefly show a 'Saved' overlay on the canvas."""
        self._show_toast("Saved", "rgba(40, 180, 80, 210)")

    def _show_setting_toast(self, text: str) -> None:
        """Briefly show an orange setting-change overlay on the canvas."""
        self._show_toast(text, "rgba(220, 140, 20, 220)")

    def _show_toast(self, text: str, bg_color: str) -> None:
        """Show a brief toast notification on the canvas."""
        toast = QLabel(text, self._canvas)
        toast.setStyleSheet(
            f"background-color: {bg_color};"
            "color: white;"
            "font-weight: bold;"
            "font-size: 14px;"
            "border-radius: 6px;"
            "padding: 5px 16px;"
        )
        toast.adjustSize()
        toast.move((self._canvas.width() - toast.width()) // 2, 18)
        toast.show()
        toast.raise_()
        QTimer.singleShot(1400, toast.deleteLater)

    def _get_project_name(self) -> str:
        """Derive project name from file path or return 'Untitled'."""
        if self._project.file_path:
            return os.path.splitext(os.path.basename(self._project.file_path))[0]
        return "Untitled"

    # ------------------------------------------------------------------
    # Project bundle (full reproducible package)
    # ------------------------------------------------------------------

    def _on_export_bundle(self) -> None:
        """Export the current project + every referenced asset to a
        portable ``.hexmap-bundle`` ZIP so another PC can open it even
        without the source textures/brushes/palettes/presets installed."""
        default_name = self._get_project_name() + BUNDLE_EXTENSION
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Project Bundle",
            default_name,
            f"Hex Map Bundle (*{BUNDLE_EXTENSION});;All Files (*)",
        )
        if not path:
            return

        loading = self._show_loading_dialog("Packing bundle…")
        try:
            try:
                result = export_bundle(self._project, path)
            except Exception as e:
                QMessageBox.critical(
                    self, "Export Bundle Failed", f"Failed to write bundle:\n{e}",
                )
                return
        finally:
            loading.close()

        size_mb = result.total_bytes / (1024 * 1024)
        msg = (
            f"Bundle written to:\n{result.bundle_path}\n\n"
            f"{result.file_count} files, {size_mb:.1f} MB\n\n"
            f"  Textures: {result.texture_count}\n"
            f"  Patterns: {result.pattern_count}\n"
            f"  Brushes:  {result.brush_count}\n"
            f"  Palettes: {result.palette_count}\n"
            f"  Presets:  {result.preset_count}\n"
            f"  User assets: {result.user_asset_count}\n"
            f"  Backgrounds: {result.background_count}\n"
        )
        box = QMessageBox(self)
        box.setWindowTitle("Export Bundle")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(msg)
        if result.warnings:
            box.setDetailedText("\n".join(result.warnings))
        box.exec()

    def _on_open_bundle(self) -> None:
        """Open a ``.hexmap-bundle`` file: show summary + conflict-mode
        dialog, install bundled assets into AppData, then load the
        embedded project.hexmap."""
        if not self._check_unsaved_changes():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Project Bundle",
            "",
            f"Hex Map Bundle (*{BUNDLE_EXTENSION});;All Files (*)",
        )
        if not path:
            return

        dlg = BundleImportDialog(path, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        mode = dlg.conflict_mode()

        loading = self._show_loading_dialog("Installing bundle…")
        try:
            try:
                result = import_bundle(path, conflict_mode=mode)
            except Exception as e:
                QMessageBox.critical(
                    self, "Import Bundle Failed", f"Failed to import bundle:\n{e}",
                )
                return
        finally:
            loading.close()

        # Load the extracted project.hexmap via the normal pipeline —
        # show a fresh loading dialog so the per-layer progress animates.
        load_dlg = self._show_loading_dialog(
            "Loading project from bundle…",
        )
        try:
            self._open_project_impl(result.project_path, load_dlg)
        finally:
            load_dlg.close()

        # After load: file_path points inside the AppData temp dir, which
        # is NOT where the user wants to save back to.  Clear it so Save
        # prompts for a real location.
        self._project.file_path = None
        self.setWindowTitle(
            f"Wargame Map Tool {VERSION} – "
            f"{os.path.basename(result.project_path)} (bundle import)",
        )

        msg = (
            f"Imported {os.path.basename(path)}.\n\n"
            f"  Textures installed: {result.textures_installed}\n"
            f"  Patterns installed: {result.patterns_installed}\n"
            f"  Brushes installed:  {result.brushes_installed}\n"
            f"  Palettes installed: {result.palettes_installed}\n"
            f"  Presets installed:  {result.presets_installed}\n"
            f"  User assets:        {result.user_assets_installed}\n"
            f"  Backgrounds:        {result.backgrounds_installed}\n"
        )
        extras = []
        if result.skipped:
            extras.append(f"{result.skipped} existing file(s) skipped.")
        if result.renamed:
            extras.append(f"{result.renamed} file(s) renamed to avoid collision.")
        if extras:
            msg += "\n" + "\n".join(extras)
        box = QMessageBox(self)
        box.setWindowTitle("Import Bundle")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(msg)
        if result.warnings:
            box.setDetailedText("\n".join(result.warnings))
        box.exec()

    def _on_export(self):
        project_name = self._get_project_name()
        # Build layer list top-to-bottom (reversed stack order, matching layer panel)
        layers = [
            (layer.id, layer.name)
            for layer in reversed(list(self._project.layer_stack))
        ]
        dialog = ExportDialog(self._project.grid_config, project_name, layers, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        settings = dialog.get_settings()
        default_name = dialog.get_default_basename()

        # Build file filter from selected formats
        filters = []
        if "png" in settings.formats:
            filters.append("PNG Images (*.png)")
        if "pdf" in settings.formats:
            filters.append("PDF Files (*.pdf)")
        if "svg" in settings.formats:
            filters.append("SVG Images (*.svg)")
        if "hexmap" in settings.formats:
            filters.append("Hex Map Files (*.hexmap)")
        # Use "All Files" as the dialog filter — the base name determines the path
        file_filter = "All Files (*)"

        path, _ = QFileDialog.getSaveFileName(
            self, "Export Map", default_name, file_filter
        )
        if not path:
            return

        # Strip any known extension to get the base path
        base, ext = os.path.splitext(path)
        if ext.lower() in (".png", ".pdf", ".svg", ".hexmap"):
            path_base = base
        else:
            path_base = path

        # Determinate progress bar: one tick per selected format.
        format_steps = [
            fmt for fmt in ("png", "pdf", "svg", "hexmap")
            if fmt in settings.formats
        ]
        total = max(1, len(format_steps))
        progress = QProgressDialog(
            "Preparing export…", None, 0, total, self,
        )
        progress.setWindowTitle("Exporting")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        QApplication.processEvents()

        exported: list[str] = []
        failed = False

        def _advance(idx: int, fmt: str) -> None:
            progress.setLabelText(f"Rendering {fmt.upper()}…")
            progress.setValue(idx)
            QApplication.processEvents()

        # Per-layer progress callback so the dialog keeps moving while
        # a single format's render is in progress.  Falls back to a
        # simple processEvents tick when the format does not plumb the
        # callback (SVG / hexmap paths).
        def _render_progress(current: int, total: int, msg: str) -> None:
            progress.setLabelText(msg)
            QApplication.processEvents()

        total_dropped = 0
        total_downscaled = 0
        for idx, fmt in enumerate(format_steps):
            _advance(idx, fmt)
            out_path = path_base + "." + fmt
            if fmt == "png":
                ok, dropped, downscaled = export_png(
                    self._project, out_path, settings,
                    progress_cb=_render_progress,
                )
                total_dropped += dropped
                total_downscaled += downscaled
            elif fmt == "pdf":
                ok, dropped, downscaled = export_pdf(
                    self._project, out_path, settings,
                    progress_cb=_render_progress,
                )
                total_dropped += dropped
                total_downscaled += downscaled
            elif fmt == "svg":
                ok = export_svg(self._project, out_path, settings)
            else:  # hexmap
                ok = export_hexmap(self._project, out_path)
            if ok:
                exported.append(out_path)
            else:
                failed = True

        progress.setValue(total)
        progress.close()

        if exported:
            file_list = "\n".join(exported)
            self._status_bar.showMessage(f"Exported {len(exported)} file(s)", 5000)
            msg = f"Map exported successfully:\n\n{file_list}"
            if total_dropped > 0:
                msg += (
                    f"\n\n⚠ Warning: effects were SKIPPED on {total_dropped} "
                    "layer render pass(es) (allocation failure).  Enable "
                    "'Disk-cached rendering' in the Export dialog, lower the "
                    "DPI, or raise 'Max effect RAM' to avoid this."
                )
            if total_downscaled > 0:
                msg += (
                    f"\n\nNote: effects rendered at REDUCED resolution on "
                    f"{total_downscaled} layer render pass(es) (composite "
                    "exceeded the RAM cap — shadows slightly softer).  "
                    "Raise 'Max effect RAM' in the Export dialog or enable "
                    "'Disk-cached rendering' for pixel-perfect effects."
                )
            QMessageBox.information(self, "Export Successful", msg)
        if failed and not exported:
            QMessageBox.warning(self, "Export", "Export failed or map is empty.")

    # --- Edit operations ---

    def _update_undo_redo(self):
        self._undo_action.setEnabled(self._command_stack.can_undo)
        self._redo_action.setEnabled(self._command_stack.can_redo)

    def _on_map_settings(self):
        dialog = NewMapDialog(self, settings_only=True)
        dialog._apply_config(self._project.grid_config)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        new_config = dialog.get_config()
        config = self._project.grid_config

        # Copy visual fields (not structural: hex_size, orientation, first_row_offset)
        config.line_width = new_config.line_width
        config.edge_color = new_config.edge_color
        config.grid_style = new_config.grid_style
        config.show_center_dots = new_config.show_center_dots
        config.center_dot_size = new_config.center_dot_size
        config.center_dot_color = new_config.center_dot_color
        config.center_dot_outline = new_config.center_dot_outline
        config.center_dot_outline_width = new_config.center_dot_outline_width
        config.center_dot_outline_color = new_config.center_dot_outline_color
        config.grid_opacity = new_config.grid_opacity
        config.center_dot_opacity = new_config.center_dot_opacity
        config.coord_opacity = new_config.coord_opacity
        config.show_coordinates = new_config.show_coordinates
        config.coord_position = new_config.coord_position
        config.coord_format = new_config.coord_format
        config.coord_offset_y = new_config.coord_offset_y
        config.coord_offset_x = new_config.coord_offset_x
        config.coord_rotation = new_config.coord_rotation
        config.coord_font_scale = new_config.coord_font_scale
        config.coord_start_one = new_config.coord_start_one
        config.show_border = new_config.show_border
        config.border_color = new_config.border_color
        config.border_margin = new_config.border_margin
        config.border_fill = new_config.border_fill
        config.border_fill_color = new_config.border_fill_color
        # Border-fill paint mode (Color / Texture) and the texture params
        # — these were previously missing from the copy so switching from
        # Color to Texture in the dialog had no visible effect.
        config.border_fill_mode = new_config.border_fill_mode
        config.border_fill_texture_id = new_config.border_fill_texture_id
        config.border_fill_texture_zoom = new_config.border_fill_texture_zoom
        # Coordinate stroke (outline around glyph).
        config.coord_stroke_enabled = new_config.coord_stroke_enabled
        config.coord_stroke_color = new_config.coord_stroke_color
        config.coord_stroke_width = new_config.coord_stroke_width
        config.half_hexes = new_config.half_hexes
        config.megahex_opacity = new_config.megahex_opacity
        config.megahex_enabled = new_config.megahex_enabled
        config.megahex_radius = new_config.megahex_radius
        config.megahex_mode = new_config.megahex_mode
        config.megahex_color = new_config.megahex_color
        config.megahex_width = new_config.megahex_width
        config.megahex_offset_q = new_config.megahex_offset_q
        config.megahex_offset_r = new_config.megahex_offset_r
        self._toggle_megahexes_action.setChecked(config.megahex_enabled)
        self._toggle_megahexes_action.setEnabled(config.megahex_enabled)

        # Layout dimension change (rows/columns)
        old_w, old_h = config.width, config.height
        new_w, new_h = new_config.width, new_config.height
        if new_w != old_w or new_h != old_h:
            col_anchor, row_anchor = dialog.get_resize_anchor()
            # Snapshot the old grid config BEFORE mutating width/height so the
            # shifter can compute hex-to-pixel using both the old and new layouts.
            from dataclasses import replace as _replace
            old_cfg_snapshot = _replace(config, width=old_w, height=old_h)
            config.width = new_w
            config.height = new_h
            # Invalidate caches that depend on grid dimensions
            config._bounds_cache_key = None
            # Shift hex-keyed data and translate pixel-based objects when the
            # user picked a left/top anchor; also drops out-of-bounds data on
            # a shrink from any side.
            from app.io.map_resize import resize_map_data
            resize_map_data(
                self._project.layer_stack, old_cfg_snapshot, config,
                col_anchor, row_anchor,
            )
            new_bounds = config.get_map_pixel_bounds()
            # Resize masks that depend on map bounds
            from app.layers.asset_layer import AssetLayer
            from app.layers.draw_layer import DrawLayer

            for layer in self._project.layer_stack:
                if isinstance(layer, AssetLayer) and layer.mask_image is not None:
                    layer.resize_mask(new_bounds)
                elif isinstance(layer, DrawLayer):
                    for ch in layer.channels:
                        if ch.mask is not None:
                            ch.resize_mask(new_bounds)

        # Invalidate all layer caches (bounds may have changed)
        for layer in self._project.layer_stack:
            layer.mark_dirty()

        self._canvas.clear_screen_layer_caches()
        self._canvas.zoom_to_fit()
        self._layer_panel._minimap._schedule_render()

    def _on_edit_presets(self):
        """Open the central Preset Manager dialog (Edit > Preset Manager…).
        Lets the user browse / rename / duplicate / delete / import /
        export every custom preset across all preset-backed layer types."""
        from app.panels.preset_manager_dialog import PresetManagerDialog
        dlg = PresetManagerDialog(self)
        dlg.exec()
        # Refresh preset combos in every cached tool-options panel so
        # renamed / deleted / imported presets become visible.  Uses
        # lightweight per-tool refresh helpers rather than nuking the
        # entire cache (which would de-select the active layer / hide
        # the panel until the user clicks around).
        try:
            panel = self._tool_options_panel
            for attr in (
                "_path_options", "_freeform_path_options",
                "_hexside_options", "_border_options",
                "_text_options", "_draw_options",
            ):
                b = getattr(panel, attr, None)
                if b is None:
                    continue
                for method in (
                    "_pp_refresh_combo", "_fp_refresh_preset_combo",
                    "_hsp_refresh_combo", "_bsp_refresh_combo",
                    "_refresh_text_preset_combo", "_dp_refresh_combo",
                ):
                    fn = getattr(b, method, None)
                    if callable(fn):
                        try:
                            fn()
                        except Exception:
                            pass
        except Exception:
            pass

    def _on_edit_assets(self):
        """Open the Asset Manager dialog from Edit > Asset Manager…
        (same dialog as the Asset tool's Manager… button)."""
        from app.panels.asset_manager_dialog import AssetManagerDialog
        dialog = AssetManagerDialog(self)
        dialog.exec()
        # Refresh the Asset tool's browser so freshly-added/renamed
        # assets become visible immediately.
        try:
            self._tool_options_panel.invalidate_cache()
            active = self._tool_manager.active_tool
            if active:
                self._tool_options_panel._on_tool_changed(active.name)
        except Exception:
            pass

    def _on_edit_palettes(self):
        dialog = PaletteEditorDialog(self)
        dialog.catalog_changed.connect(self._tool_options_panel.refresh_palette_catalog)
        dialog.exec()

    def _on_edit_textures(self):
        from app.panels.texture_manager_dialog import TextureManagerDialog
        dialog = TextureManagerDialog(self)
        dialog.catalog_changed.connect(self._tool_options_panel.refresh_texture_catalog)
        dialog.exec()

    def _on_edit_patterns(self):
        from app.panels.pattern_manager_dialog import PatternManagerDialog
        dialog = PatternManagerDialog(self)
        # Nudge any open tool-options panel to re-read the pattern
        # catalog so new / renamed / deleted patterns show up in the
        # per-layer Structure picker immediately.
        try:
            dialog.catalog_changed.connect(
                self._tool_options_panel.refresh_pattern_catalog,
            )
        except AttributeError:
            pass  # tool-options panel doesn't expose the hook yet
        dialog.exec()

    def _on_calculate_grid(self):
        # Pre-select the current map's orientation so the formula matches.
        orient = getattr(self._project.grid_config, "orientation", "flat")
        dialog = CalculateGridDialog(orientation=orient, parent=self)
        dialog.exec()

    def _on_render_layer_to_image(self):
        """Render the active layer into a new Image layer.

        Same storage model as every other in-app image-creating operation
        (Edit Image / Bake Global Lighting / Merge Down / Bake Blend):
        the rendered pixels live in the new layer's ``_qimage`` and are
        auto-saved as ``{sanitized_name}_{id}.png`` next to the .hexmap
        on the next ``save_project()``.  No explicit file dialog — the
        project itself IS the storage.
        """
        stack = self._project.layer_stack
        layer = stack.active_layer
        if layer is None:
            QMessageBox.warning(self, "Render Layer", "No layer selected.")
            return
        if isinstance(layer, BackgroundImageLayer):
            QMessageBox.warning(
                self, "Render Layer",
                "Image layers cannot be rendered — they are already images.",
            )
            return

        # Save-first guard (same as every other image-creating op).
        if not self.ensure_project_saved_for_image_op("Render Layer to Image"):
            return

        layer_index = stack.active_index
        progress = QProgressDialog(
            "Rendering layer, please wait…", None, 0, 0, self,
        )
        progress.setWindowTitle("Rendering")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        QApplication.processEvents()

        # Render straight into a QImage via a temp file, then load back as
        # QImage + feed into a new BackgroundImageLayer with _has_edits=True.
        # The temp file is deleted immediately — the layer's _qimage is now
        # the canonical copy; serialize() writes it alongside the .hexmap
        # on the next project save under a human-readable filename.
        import tempfile
        from PySide6.QtGui import QImage
        tmp_path = os.path.join(
            tempfile.gettempdir(),
            f"wmt_render_{layer.id}_{os.getpid()}.png",
        )
        ok = render_layer_to_image(self._project, layer.id, tmp_path)
        progress.close()
        if not ok:
            QMessageBox.warning(
                self, "Render Layer",
                "Layer is empty or could not be rendered.",
            )
            return
        rendered = QImage(tmp_path)
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        if rendered.isNull():
            QMessageBox.warning(
                self, "Render Layer",
                "Rendered image could not be loaded.",
            )
            return

        # Create the new Image layer and inject the rendered pixels via
        # set_qimage() — this flips _has_edits=True so the normal save
        # pipeline writes a {name}_{id}.png next to the .hexmap.
        bounds = self._project.grid_config.get_effective_bounds()
        new_layer = BackgroundImageLayer(f"{layer.name} (rendered)")
        new_layer.set_qimage(
            rendered.convertToFormat(QImage.Format.Format_ARGB32),
        )
        new_layer.offset_x = bounds.x()
        new_layer.offset_y = bounds.y()
        # render_layer_to_image() renders at 192 DPI (= 2× native) by
        # default so the output matches the max Draw-mask resolution
        # and avoids bilinear upsample.  BackgroundImageLayer.scale is
        # "world units per image pixel", so we need
        # scale = bounds.width() / rendered.width() to make the hi-res
        # image appear at the same world size as the original layer.
        if rendered.width() > 0:
            new_layer.scale = bounds.width() / rendered.width()
        else:
            new_layer.scale = 1.0
        new_layer.clip_to_grid = True

        insert_index = layer_index + 1
        stack.add_layer(new_layer, insert_index)

        bg_tool = self._tool_manager.get_tool("Background")
        if bg_tool:
            bg_tool.locked = True

        layer.visible = False

        stack.layers_changed.emit()
        self._on_active_layer_changed()

        self._status_bar.showMessage(
            f"Layer '{layer.name}' rendered to a new Image layer "
            f"(will be saved next to the .hexmap on project save)",
            5000,
        )

    def _on_documentation(self):
        # Non-modal so the user can keep interacting with the main window
        # while the help is open (switch tools, try things out, etc.).
        # Reuse a single instance across opens so content position persists.
        if getattr(self, "_doc_dialog", None) is None:
            self._doc_dialog = DocumentationDialog(self)
        self._doc_dialog.show()
        self._doc_dialog.raise_()
        self._doc_dialog.activateWindow()

    def _on_shortcuts(self):
        dialog = ShortcutsDialog(self)
        dialog.exec()

    def _on_about(self):
        dialog = AboutDialog(self)
        dialog.exec()

    # --- View operations ---

    def _toggle_grid(self, checked: bool):
        self._project.grid_config.show_grid = checked
        self._canvas.update()

    def _toggle_center_dots(self, checked: bool):
        self._project.grid_config.show_center_dots = checked
        self._canvas.update()

    def _toggle_coordinates(self, checked: bool):
        self._project.grid_config.show_coordinates = checked
        self._canvas.update()

    def _toggle_megahexes(self, checked: bool):
        self._project.grid_config.megahex_enabled = checked
        self._canvas.update()

    def _toggle_tool_preview(self, checked: bool) -> None:
        self._layer_panel.set_tool_preview_visible(checked)

    def _toggle_minimap(self, checked: bool):
        self._layer_panel.set_minimap_visible(checked)

    def _on_set_bg_color(self):
        current = self._project.grid_config.canvas_bg_color
        color = QColorDialog.getColor(current, self, "Canvas Background Color")
        if color.isValid():
            self._project.grid_config.canvas_bg_color = color
            self._canvas.update()

    def _on_global_lighting(self) -> None:
        from app.panels.global_lighting_dialog import GlobalLightingDialog
        if self._global_lighting_dlg and self._global_lighting_dlg.isVisible():
            self._global_lighting_dlg.raise_()
            self._global_lighting_dlg.activateWindow()
            return
        self._global_lighting_dlg = GlobalLightingDialog(
            self._project, self._canvas, self,
            command_stack=self._command_stack,
        )
        self._global_lighting_dlg.show()

    def _on_create_random_map(self) -> None:
        from app.panels.random_map_dialog import RandomMapDialog
        if self._random_map_dlg is not None:
            try:
                if self._random_map_dlg.isVisible():
                    self._random_map_dlg.raise_()
                    self._random_map_dlg.activateWindow()
                    return
            except RuntimeError:
                self._random_map_dlg = None
        self._random_map_dlg = RandomMapDialog(
            self._project, self._command_stack, self
        )
        self._random_map_dlg.destroyed.connect(self._on_random_map_dlg_destroyed)
        self._random_map_dlg.show()

    def _on_random_map_dlg_destroyed(self) -> None:
        self._random_map_dlg = None

    def _on_create_terrain_overview(self) -> None:
        from app.panels.terrain_overview_dialog import TerrainOverviewDialog
        if self._terrain_overview_dlg is not None:
            try:
                if self._terrain_overview_dlg.isVisible():
                    self._terrain_overview_dlg.raise_()
                    self._terrain_overview_dlg.activateWindow()
                    return
            except RuntimeError:
                self._terrain_overview_dlg = None
        self._terrain_overview_dlg = TerrainOverviewDialog(
            self._project, self._canvas, self,
        )
        self._terrain_overview_dlg.destroyed.connect(
            self._on_terrain_overview_dlg_destroyed
        )
        self._terrain_overview_dlg.show()

    def _on_terrain_overview_dlg_destroyed(self) -> None:
        self._terrain_overview_dlg = None

    def _update_random_map_action(self) -> None:
        """Enable 'Create Random Map' only when exactly 1 FillLayer and no other layers."""
        stack = self._project.layer_stack
        enabled = (
            len(stack) == 1
            and isinstance(stack[0], FillLayer)
        )
        self._random_map_action.setEnabled(enabled)

    def _on_performance(self) -> None:
        if self._perf_dlg is not None and self._perf_dlg.isVisible():
            self._perf_dlg.raise_()
            self._perf_dlg.activateWindow()
            return
        dlg = PerformanceDialog(self)
        dlg.set_render_quality(self._render_quality)
        dlg.set_sharp_lines(self._sharp_lines)
        dlg.set_draw_quality(self._draw_quality)
        dlg.set_edge_bleed_quality(self._edge_bleed_quality)
        dlg.set_cache_delay(self._cache_delay)
        dlg.set_zoom_settle(self._zoom_settle)
        dlg.set_gfx_visible(self._gfx_visible)
        dlg.set_hover_effects(self._hover_effects_enabled)
        dlg.set_gpu_rendering(bool(load_app_settings().get("use_gpu_rendering", False)))
        dlg.render_quality_changed.connect(self._apply_render_quality)
        dlg.sharp_lines_changed.connect(self._apply_sharp_lines)
        dlg.draw_quality_changed.connect(self._apply_draw_quality)
        dlg.edge_bleed_quality_changed.connect(self._apply_edge_bleed_quality)
        dlg.cache_delay_changed.connect(self._apply_cache_delay)
        dlg.zoom_settle_changed.connect(self._apply_zoom_settle)
        dlg.pan_settle_changed.connect(self._apply_pan_settle)
        dlg.set_pan_settle(self._pan_settle)
        dlg.gfx_visible_changed.connect(self._apply_gfx_visible)
        dlg.hover_effects_changed.connect(self._apply_hover_effects)
        dlg.gpu_rendering_changed.connect(self._apply_gpu_rendering)
        dlg.placement_mode_changed.connect(self._apply_placement_mode)
        dlg.set_placement_mode(self._placement_mode)
        # Per-tool placement modes (Border / Hexside / Path)
        dlg.border_placement_mode_changed.connect(
            self._apply_border_placement_mode,
        )
        dlg.hexside_placement_mode_changed.connect(
            self._apply_hexside_placement_mode,
        )
        dlg.path_placement_mode_changed.connect(
            self._apply_path_placement_mode,
        )
        dlg.set_border_placement_mode(self._border_placement_mode)
        dlg.set_hexside_placement_mode(self._hexside_placement_mode)
        dlg.set_path_placement_mode(self._path_placement_mode)
        self._perf_dlg = dlg
        dlg.show()

    def _apply_placement_mode(self, mode: str) -> None:
        """Switch between the three placement modes.  Discards any
        pending stage that becomes obsolete under the new mode."""
        if mode not in ("quality", "grunge", "performance"):
            mode = "quality"
        self._placement_mode = mode
        self._grunge_placement_quality = (mode == "quality")
        if hasattr(self, "_fill_tool"):
            self._fill_tool.placement_mode = mode
            # When leaving a staging mode, discard any pending stage
            # that would no longer be committable under the new mode.
            if mode == "quality":
                if (self._fill_tool.has_staged_grunges()
                        or self._fill_tool.has_staged_fills()):
                    self._fill_tool.discard_staged_grunges()
                    self._fill_tool.discard_staged_fills()
                    self._canvas.update()
            elif mode == "grunge":
                if self._fill_tool.has_staged_fills():
                    self._fill_tool.discard_staged_fills()
                    self._canvas.update()
        settings = load_app_settings()
        settings["placement_mode"] = mode
        settings["grunge_placement_quality"] = (mode == "quality")
        save_app_settings(settings)
        label = {
            "quality": "Quality (immediate)",
            "grunge": "Grunge only (stage Grunge)",
            "performance": "Performance (stage Hex + Grunge)",
        }[mode]
        self._show_setting_toast(f"Placement: {label}")

    def _apply_grunge_placement_quality(self, quality: bool) -> None:
        """Legacy shim — forwarded to the new mode setter."""
        self._apply_placement_mode(
            "quality" if quality else "grunge"
        )

    def _apply_border_placement_mode(self, mode: str) -> None:
        self._apply_tool_placement_mode(
            "border", mode,
            tool_attr="_border_tool",
            setting_key="border_placement_mode",
            state_attr="_border_placement_mode",
        )

    def _apply_hexside_placement_mode(self, mode: str) -> None:
        self._apply_tool_placement_mode(
            "hexside", mode,
            tool_attr="_hexside_tool",
            setting_key="hexside_placement_mode",
            state_attr="_hexside_placement_mode",
        )

    def _apply_path_placement_mode(self, mode: str) -> None:
        self._apply_tool_placement_mode(
            "path", mode,
            tool_attr="_path_tool",
            setting_key="path_placement_mode",
            state_attr="_path_placement_mode",
        )

    def _apply_tool_placement_mode(
        self, label: str, mode: str,
        *, tool_attr: str, setting_key: str, state_attr: str,
    ) -> None:
        """Shared implementation for the per-tool (Border / Hexside /
        Path) placement toggles.  Updates the tool, discards its stage
        when leaving Performance, persists the setting, and shows a toast."""
        if mode not in ("quality", "performance"):
            mode = "quality"
        setattr(self, state_attr, mode)
        tool = getattr(self, tool_attr, None)
        if tool is not None:
            tool.placement_mode = mode
            # Switching back to Quality: discard any pending stage so the
            # user doesn't accidentally commit stale items.
            if mode == "quality" and tool.has_staged():
                tool.discard_staged()
                self._canvas.update()
        settings = load_app_settings()
        settings[setting_key] = mode
        save_app_settings(settings)
        pretty = {"quality": "Quality (immediate)",
                  "performance": "Performance (stage → commit)"}[mode]
        self._show_setting_toast(f"{label.capitalize()} Placement: {pretty}")

    # -- Apply helpers (shared between dialog and keyboard shortcuts) --

    def _apply_render_quality(self, quality: bool) -> None:
        self._render_quality = quality
        set_fill_quality_mode(quality)
        for layer in self._project.layer_stack._layers:
            if isinstance(layer, (FillLayer, HexsideLayer)):
                layer.mark_dirty()
        self._canvas.clear_screen_layer_caches()
        self._canvas.update()
        settings = load_app_settings()
        settings["render_quality"] = "quality" if quality else "performance"
        save_app_settings(settings)
        label = "Quality" if quality else "Performance"
        self._show_setting_toast(f"Render Quality: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_render_quality(quality)

    def _apply_cache_delay(self, ms: int) -> None:
        self._cache_delay = ms
        self._canvas.set_cache_rebuild_delay(ms)
        settings = load_app_settings()
        settings["cache_rebuild_delay"] = ms
        save_app_settings(settings)
        label = "None" if ms == 0 else f"{ms} ms"
        self._show_setting_toast(f"Cache Delay: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_cache_delay(ms)

    def _apply_gpu_rendering(self, enabled: bool) -> None:
        """Persist GPU rendering preference. Takes effect at next launch."""
        settings = load_app_settings()
        settings["use_gpu_rendering"] = bool(enabled)
        save_app_settings(settings)
        label = "GPU (OpenGL)" if enabled else "CPU (software raster)"
        self._show_setting_toast(
            f"Rendering Backend: {label} — restart required",
        )

    def _apply_zoom_settle(self, ms: int) -> None:
        self._zoom_settle = ms
        self._canvas.set_zoom_settle_delay(ms)
        settings = load_app_settings()
        settings["zoom_settle_delay"] = ms
        save_app_settings(settings)
        label = f"{ms} ms"
        self._show_setting_toast(f"Zoom Settle: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_zoom_settle(ms)

    def _apply_pan_settle(self, ms: int) -> None:
        self._pan_settle = ms
        self._canvas.set_pan_settle_delay(ms)
        settings = load_app_settings()
        settings["pan_settle_delay"] = ms
        save_app_settings(settings)
        label = "None" if ms == 0 else f"{ms} ms"
        self._show_setting_toast(f"Pan Settle: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_pan_settle(ms)

    def _on_shortcut_cycle_pan_settle(self) -> None:
        """Cycle through pan-settle values (same pattern as cache + zoom)."""
        try:
            idx = self._ps_values.index(self._pan_settle)
        except ValueError:
            idx = -1
        nxt = self._ps_values[(idx + 1) % len(self._ps_values)]
        self._apply_pan_settle(nxt)

    def _apply_hover_effects(self, enabled: bool) -> None:
        """Master switch for cursor-hover previews on the canvas."""
        self._hover_effects_enabled = bool(enabled)
        self._canvas.set_hover_effects_enabled(self._hover_effects_enabled)
        self._canvas.update()
        settings = load_app_settings()
        settings["hover_effects_enabled"] = self._hover_effects_enabled
        save_app_settings(settings)
        label = "ON" if enabled else "OFF"
        self._show_setting_toast(f"Mouse Hover Effects: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_hover_effects(enabled)

    def _apply_gfx_visible(self, visible: bool) -> None:
        self._gfx_visible = visible
        Layer._gfx_effects_enabled = visible
        for layer in self._project.layer_stack:
            layer.mark_dirty()
            if hasattr(layer, '_effects_cache_pixmap'):
                layer._effects_cache_pixmap = None
        self._canvas.update()
        settings = load_app_settings()
        settings["gfx_visible"] = visible
        save_app_settings(settings)
        label = "ON" if visible else "OFF"
        self._show_setting_toast(f"Visible GFX: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_gfx_visible(visible)

    def _apply_sharp_lines(self, sharp: bool) -> None:
        self._sharp_lines = sharp
        Layer._sharp_lines = sharp
        for layer in self._project.layer_stack:
            if isinstance(layer, (HexsideLayer, PathLayer, FreeformPathLayer, BorderLayer, ShapeLayer)):
                layer.mark_dirty()
        self._canvas.clear_screen_layer_caches()
        self._canvas.update()
        settings = load_app_settings()
        settings["sharp_lines"] = sharp
        save_app_settings(settings)
        label = "ON" if sharp else "OFF"
        self._show_setting_toast(f"Sharp Lines: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_sharp_lines(sharp)

    def _apply_draw_quality(self, quality: bool) -> None:
        from app.layers.draw_layer import DrawLayer
        from app.models.draw_object import set_draw_quality_mode, get_draw_quality_scale
        self._draw_quality = quality
        set_draw_quality_mode(quality)
        new_scale = get_draw_quality_scale()
        for layer in self._project.layer_stack._layers:
            if isinstance(layer, DrawLayer):
                for ch in layer.channels:
                    ch.rescale_mask(new_scale)
                layer._edge_bleed_cache.clear()
                layer.mark_dirty()
        self._canvas.update()
        settings = load_app_settings()
        settings["draw_quality"] = quality
        save_app_settings(settings)
        label = "Quality (2\u00d7)" if quality else "Performance (1\u00d7)"
        self._show_setting_toast(f"Draw Mask: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_draw_quality(quality)

    def _apply_edge_bleed_quality(self, quality: bool) -> None:
        from app.layers.draw_layer import DrawLayer, set_edge_bleed_quality_mode
        self._edge_bleed_quality = quality
        set_edge_bleed_quality_mode(quality)
        for layer in self._project.layer_stack._layers:
            if isinstance(layer, DrawLayer):
                layer._edge_bleed_cache.clear()
                layer.mark_dirty()
        self._canvas.update()
        settings = load_app_settings()
        settings["edge_bleed_quality"] = quality
        save_app_settings(settings)
        label = "Quality" if quality else "Performance"
        self._show_setting_toast(f"Edge Bleeding: {label}")
        if self._perf_dlg and self._perf_dlg.isVisible():
            self._perf_dlg.set_edge_bleed_quality(quality)

    # -- Keyboard shortcut handlers --

    def _on_shortcut_toggle_render_quality(self) -> None:
        self._apply_render_quality(not self._render_quality)

    def _on_shortcut_cycle_cache_delay(self) -> None:
        try:
            idx = self._cd_values.index(self._cache_delay)
        except ValueError:
            idx = 3
        ms = self._cd_values[(idx + 1) % len(self._cd_values)]
        self._apply_cache_delay(ms)

    def _on_shortcut_cycle_zoom_settle(self) -> None:
        try:
            idx = self._zs_values.index(self._zoom_settle)
        except ValueError:
            idx = 2
        ms = self._zs_values[(idx + 1) % len(self._zs_values)]
        self._apply_zoom_settle(ms)

    def _on_shortcut_toggle_gfx_visible(self) -> None:
        self._apply_gfx_visible(not self._gfx_visible)

    def _on_shortcut_toggle_sharp_lines(self) -> None:
        self._apply_sharp_lines(not self._sharp_lines)

    def _on_shortcut_toggle_draw_quality(self) -> None:
        self._apply_draw_quality(not self._draw_quality)

    def _on_shortcut_toggle_edge_bleed_quality(self) -> None:
        self._apply_edge_bleed_quality(not self._edge_bleed_quality)

    def _on_shortcut_toggle_grunge_placement(self) -> None:
        """Ctrl+Alt+G — cycle Placement mode: quality → grunge →
        performance → quality."""
        nxt = {
            "quality": "grunge",
            "grunge": "performance",
            "performance": "quality",
        }.get(self._placement_mode, "quality")
        self._apply_placement_mode(nxt)
        if self._perf_dlg is not None and self._perf_dlg.isVisible():
            self._perf_dlg.set_placement_mode(self._placement_mode)

    def _on_shortcut_toggle_hover_effects(self) -> None:
        """Ctrl+Shift+H — toggle 'Show mouse hover previews' and show a toast."""
        self._apply_hover_effects(not self._hover_effects_enabled)
        label = "ON" if self._hover_effects_enabled else "OFF"
        self._show_setting_toast(f"Hover previews: {label}")

    def _on_shortcut_toggle_border_placement(self) -> None:
        """Ctrl+Alt+B — cycle Border placement: quality ↔ performance."""
        cur = getattr(self, "_border_placement_mode", "quality")
        nxt = "performance" if cur == "quality" else "quality"
        self._apply_border_placement_mode(nxt)
        if self._perf_dlg is not None and self._perf_dlg.isVisible():
            self._perf_dlg.set_border_placement_mode(nxt)

    def _on_shortcut_toggle_hexside_placement(self) -> None:
        """Ctrl+Alt+H — cycle Hexside placement: quality ↔ performance."""
        cur = getattr(self, "_hexside_placement_mode", "quality")
        nxt = "performance" if cur == "quality" else "quality"
        self._apply_hexside_placement_mode(nxt)
        if self._perf_dlg is not None and self._perf_dlg.isVisible():
            self._perf_dlg.set_hexside_placement_mode(nxt)

    def _on_shortcut_toggle_path_placement(self) -> None:
        """Ctrl+Alt+P — cycle Path (Center) placement: quality ↔ performance."""
        cur = getattr(self, "_path_placement_mode", "quality")
        nxt = "performance" if cur == "quality" else "quality"
        self._apply_path_placement_mode(nxt)
        if self._perf_dlg is not None and self._perf_dlg.isVisible():
            self._perf_dlg.set_path_placement_mode(nxt)

    # --- Layer operations ---

    def _on_add_layer(self, layer_type: str, layer_name: str):
        # Insert above the active layer (or at top if none selected)
        active_idx = self._project.layer_stack.active_index
        insert_idx = active_idx + 1 if active_idx >= 0 else 0
        if layer_type == "Fill":
            layer = FillLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Asset":
            layer = AssetLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Text":
            layer = TextLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Hexside":
            layer = HexsideLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Border":
            layer = BorderLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Draw":
            layer = DrawLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Path (Center)":
            layer = PathLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Path (Freeform)":
            layer = FreeformPathLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type in ("Sketch", "Polygon"):
            # Both labels map to SketchLayer: "Sketch" is the historical
            # dropdown entry (kept for backward-compat), "Polygon" is the
            # new user-facing name.
            layer = SketchLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Shape":
            layer = ShapeLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Image":
            layer = BackgroundImageLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        elif layer_type == "Blueprint":
            layer = BlueprintLayer(layer_name)
            self._project.layer_stack.add_layer(layer, insert_idx)
        self._on_active_layer_changed()

    def _on_layer_added(self, index: int) -> None:
        """Reset tool settings when a new layer is added by the user."""
        if self._suppress_new_layer_reset:
            return
        try:
            layer = self._project.layer_stack[index]
        except (IndexError, KeyError):
            return
        tool = self._tool_for_layer(layer)
        if tool is None:
            return
        tool.reset_to_defaults()
        self._tool_options_panel.invalidate_tool_cache(tool.name)
        self._new_layer_just_added = True

    def _tool_for_layer(self, layer):
        """Return the tool instance that corresponds to a given layer type."""
        if isinstance(layer, FillLayer):
            return self._fill_tool
        if isinstance(layer, AssetLayer):
            return self._asset_tool
        if isinstance(layer, TextLayer):
            return self._text_tool
        if isinstance(layer, HexsideLayer):
            return self._hexside_tool
        if isinstance(layer, BorderLayer):
            return self._border_tool
        if isinstance(layer, DrawLayer):
            return self._draw_tool
        if isinstance(layer, PathLayer):
            return self._path_tool
        if isinstance(layer, FreeformPathLayer):
            return self._freeform_path_tool
        if isinstance(layer, SketchLayer):
            return self._sketch_tool
        if isinstance(layer, ShapeLayer):
            return self._shape_tool
        if isinstance(layer, BackgroundImageLayer):
            return self._bg_tool
        if isinstance(layer, BlueprintLayer):
            return self._blueprint_tool
        return None

    def _on_active_layer_changed(self):
        """Auto-switch tool to match the active layer type."""
        layer = self._project.layer_stack.active_layer
        if layer is None:
            # Layer panel deselected (e.g. click into empty area).  Empty
            # the Tool Options panel so the user sees "nothing selected".
            self._tool_manager.clear_active_tool()
            return

        if isinstance(layer, FillLayer):
            tool_name = "Fill"
        elif isinstance(layer, AssetLayer):
            tool_name = "Asset"
        elif isinstance(layer, TextLayer):
            tool_name = "Text"
        elif isinstance(layer, HexsideLayer):
            tool_name = "Hexside"
        elif isinstance(layer, BorderLayer):
            tool_name = "Border"
        elif isinstance(layer, DrawLayer):
            tool_name = "Draw"
        elif isinstance(layer, PathLayer):
            tool_name = "Path (Center)"
        elif isinstance(layer, FreeformPathLayer):
            tool_name = "Path (Freeform)"
        elif isinstance(layer, SketchLayer):
            tool_name = "Sketch"
        elif isinstance(layer, ShapeLayer):
            tool_name = "Shape"
        elif isinstance(layer, BlueprintLayer):
            tool_name = "Blueprint"
        else:
            tool_name = "Background"

        # If a new layer was just created, always force a full options rebuild
        # (even if it's the same tool type) so defaults are shown in the UI.
        force_rebuild = self._new_layer_just_added
        self._new_layer_just_added = False
        if not force_rebuild and self._tool_manager.active_tool and self._tool_manager.active_tool.name == tool_name:
            return
        self._tool_manager.set_active_tool(tool_name)

    def _mark_dirty(self) -> None:
        """Mark the project as having unsaved changes."""
        self._project.dirty = True

    def _check_unsaved_changes(self) -> bool:
        """Check for unsaved changes. Returns True if safe to proceed."""
        if not self._project.dirty:
            return True
        reply = QMessageBox.question(
            self,
            "Unsaved Changes",
            "You have unsaved changes. Do you want to save first?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Save:
            self._on_save()
            return not self._project.dirty
        elif reply == QMessageBox.StandardButton.Discard:
            return True
        return False

    def closeEvent(self, event):
        if self._check_unsaved_changes():
            super().closeEvent(event)
        else:
            event.ignore()

    def showEvent(self, event):
        super().showEvent(event)
        self._canvas.zoom_to_fit()
