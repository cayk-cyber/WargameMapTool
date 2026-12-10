"""Performance settings dialog with sidebar navigation."""

from __future__ import annotations

from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


class PerformanceDialog(QDialog):
    """Non-modal dialog for configuring performance-related settings."""

    render_quality_changed = Signal(bool)    # True = quality mode
    sharp_lines_changed = Signal(bool)       # True = sharp line rendering
    draw_quality_changed = Signal(bool)      # True = 4× mask resolution
    edge_bleed_quality_changed = Signal(bool)  # True = quality mode
    cache_delay_changed = Signal(int)        # delay in ms
    zoom_settle_changed = Signal(int)        # delay in ms
    pan_settle_changed = Signal(int)         # delay in ms
    gfx_visible_changed = Signal(bool)       # True = effects visible
    hover_effects_changed = Signal(bool)     # True = mouse-hover previews on
    gpu_rendering_changed = Signal(bool)     # True = QOpenGLWidget base (restart needed)
    # Placement mode: "quality" | "grunge" | "performance"
    # quality     = immediate render on click for BOTH Hex & Grunge
    # grunge      = stage→commit only for Grunge, Hex immediate
    # performance = stage→commit for BOTH Hex & Grunge
    placement_mode_changed = Signal(str)
    # Legacy alias for compatibility — some callers still use the old
    # boolean quality signal.  Emits True iff mode == "quality".
    grunge_placement_quality_changed = Signal(bool)
    # Per-tool placement modes for the other place-on-click tools.
    # Each emits "quality" or "performance" when changed.  Staging only
    # applies to each tool's PLACE sub-mode — other sub-modes (Border
    # Select, Hexside Falloff/Teeth/Select, Path Select) bypass the
    # stage path entirely.
    border_placement_mode_changed = Signal(str)
    hexside_placement_mode_changed = Signal(str)
    path_placement_mode_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Performance Settings")
        self.setMinimumSize(580, 520)
        self.resize(620, 580)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        body = QHBoxLayout()
        body.setSpacing(8)
        root.addLayout(body, stretch=1)

        # -- Sidebar --
        self._list = QListWidget()
        self._list.setFixedWidth(140)
        self._list.setSpacing(2)
        self._list.addItem("Timers")
        self._list.addItem("Render Quality")
        self._list.addItem("Placement")
        self._list.addItem("Visible GFX")
        self._list.addItem("Rendering Backend")
        self._list.currentRowChanged.connect(self._on_page_changed)
        body.addWidget(self._list)

        # -- Pages --
        self._stack = QStackedWidget()
        body.addWidget(self._stack, stretch=1)

        self._stack.addWidget(self._scrollable(self._build_cache_delay_page()))
        self._stack.addWidget(self._scrollable(self._build_render_quality_page()))
        self._stack.addWidget(self._scrollable(self._build_placement_page()))
        self._stack.addWidget(self._scrollable(self._build_visible_gfx_page()))
        self._stack.addWidget(self._scrollable(self._build_backend_page()))

        # -- Buttons --
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        root.addWidget(buttons)

        self._list.setCurrentRow(0)

    # -----------------------------------------------------------------
    # Page builders
    # -----------------------------------------------------------------

    def _build_cache_delay_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        # -- Cache Rebuild Delay --
        cd_sc = self._shortcut_label("Ctrl+Shift+D")
        layout.addWidget(cd_sc)

        group = QGroupBox("Cache Rebuild Delay")
        gl = QVBoxLayout(group)

        desc = QLabel(
            "How long to wait after an edit before rebuilding\n"
            "the layer cache. Longer delays feel smoother\n"
            "during rapid editing on large maps."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #888; margin-bottom: 6px;")
        gl.addWidget(desc)

        self._cd_radios: dict[int, QRadioButton] = {}
        for ms, label in [
            (0, "None  (always rebuild immediately)"),
            (50, "50 ms"),
            (100, "100 ms"),
            (200, "200 ms  (Default)"),
            (500, "500 ms"),
        ]:
            rb = QRadioButton(label)
            rb.setProperty("ms", ms)
            rb.toggled.connect(self._on_cd_toggled)
            gl.addWidget(rb)
            self._cd_radios[ms] = rb

        layout.addWidget(group)

        # -- Zoom Settle Delay --
        zs_sc = self._shortcut_label("Ctrl+Shift+Z")
        layout.addWidget(zs_sc)

        zs_group = QGroupBox("Zoom Settle Delay")
        zl = QVBoxLayout(zs_group)

        zs_desc = QLabel(
            "How long to wait after zooming before rebuilding\n"
            "the layer cache. Longer delays avoid repeated\n"
            "cache rebuilds during rapid zoom in/out."
        )
        zs_desc.setWordWrap(True)
        zs_desc.setStyleSheet("color: #888; margin-bottom: 6px;")
        zl.addWidget(zs_desc)

        self._zs_radios: dict[int, QRadioButton] = {}
        for ms, label in [
            (50, "50 ms"),
            (100, "100 ms"),
            (200, "200 ms  (Default)"),
            (300, "300 ms"),
            (500, "500 ms"),
            (1000, "1000 ms"),
        ]:
            rb = QRadioButton(label)
            rb.setProperty("ms", ms)
            rb.toggled.connect(self._on_zs_toggled)
            zl.addWidget(rb)
            self._zs_radios[ms] = rb

        layout.addWidget(zs_group)

        # -- Pan Settle Delay --
        ps_sc = self._shortcut_label("Ctrl+Shift+N")
        layout.addWidget(ps_sc)

        ps_group = QGroupBox("Pan Settle Delay")
        pl = QVBoxLayout(ps_group)

        ps_desc = QLabel(
            "How long to wait after the last pan move before\n"
            "rebuilding the layer cache. Longer delays avoid\n"
            "repeated full rebuilds while the user keeps dragging\n"
            "the map."
        )
        ps_desc.setWordWrap(True)
        ps_desc.setStyleSheet("color: #888; margin-bottom: 6px;")
        pl.addWidget(ps_desc)

        self._ps_radios: dict[int, QRadioButton] = {}
        for ms, label in [
            (0, "None  (always rebuild immediately)"),
            (50, "50 ms"),
            (100, "100 ms"),
            (200, "200 ms  (Default)"),
            (300, "300 ms"),
            (500, "500 ms"),
            (1000, "1000 ms"),
        ]:
            rb = QRadioButton(label)
            rb.setProperty("ms", ms)
            rb.toggled.connect(self._on_ps_toggled)
            pl.addWidget(rb)
            self._ps_radios[ms] = rb

        layout.addWidget(ps_group)
        layout.addStretch()
        return page

    def _build_render_quality_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        shortcut_label = self._shortcut_label("Ctrl+Shift+Q")
        layout.addWidget(shortcut_label)

        group = QGroupBox("Texture Rendering")
        gl = QVBoxLayout(group)

        self._rq_performance = QRadioButton("Performance  (World-Resolution Cache)")
        self._rq_quality = QRadioButton("Quality  (Screen-Resolution Cache, sharp at zoom)")

        desc_perf = QLabel("Faster, slightly less sharp when zoomed in.")
        desc_perf.setStyleSheet("color: #888; margin-left: 20px; margin-bottom: 6px;")
        desc_qual = QLabel("Sharp at every zoom level, rebuilds caches on zoom changes.")
        desc_qual.setStyleSheet("color: #888; margin-left: 20px;")

        gl.addWidget(self._rq_performance)
        gl.addWidget(desc_perf)
        gl.addWidget(self._rq_quality)
        gl.addWidget(desc_qual)

        self._rq_performance.toggled.connect(self._on_rq_toggled)

        layout.addWidget(group)

        # -- Sharp Lines --
        sc_row = QHBoxLayout()
        sc_row.setSpacing(6)
        sc_row.addWidget(self._shortcut_label("Ctrl+Shift+L"))
        sc_row.addStretch()
        layout.addLayout(sc_row)

        sl_group = QGroupBox("Line Rendering  (Hexside, Path, Border)")
        sl_layout = QVBoxLayout(sl_group)

        self._sl_cb = QCheckBox("Sharp Lines  (Screen-Resolution Cache)")
        self._sl_cb.toggled.connect(self._on_sl_toggled)
        sl_layout.addWidget(self._sl_cb)

        sl_desc = QLabel(
            "When enabled, vector line layers (Hexside, Path,\n"
            "Freeform Path, Border) use a screen-resolution cache\n"
            "that stays sharp at every zoom level.\n\n"
            "Costs more memory and rebuilds on zoom changes.\n"
            "Disable for better performance on large maps."
        )
        sl_desc.setWordWrap(True)
        sl_desc.setStyleSheet("color: #888; margin-top: 6px;")
        sl_layout.addWidget(sl_desc)

        layout.addWidget(sl_group)

        # -- Draw Mask Quality --
        dm_sc = self._shortcut_label("Ctrl+Shift+W")
        layout.addWidget(dm_sc)

        dm_group = QGroupBox("Draw Mask  (Draw Layer)")
        dm_layout = QVBoxLayout(dm_group)

        self._dm_perf = QRadioButton("Performance  (1\u00d7 World-Resolution Mask)")
        self._dm_quality = QRadioButton("Quality  (2\u00d7 World-Resolution Mask)")

        dm_desc_perf = QLabel("Faster, uses less memory. Brush strokes may\nlook blocky when zoomed in.")
        dm_desc_perf.setStyleSheet("color: #888; margin-left: 20px; margin-bottom: 6px;")
        dm_desc_qual = QLabel("Sharp brush strokes at all zoom levels.\nUses ~4\u00d7 more memory per channel mask.")
        dm_desc_qual.setStyleSheet("color: #888; margin-left: 20px;")

        dm_layout.addWidget(self._dm_perf)
        dm_layout.addWidget(dm_desc_perf)
        dm_layout.addWidget(self._dm_quality)
        dm_layout.addWidget(dm_desc_qual)

        dm_note = QLabel(
            "Changing this rescales existing masks. New strokes\n"
            "painted in Quality mode will be sharp; previously\n"
            "painted strokes keep their original detail level."
        )
        dm_note.setWordWrap(True)
        dm_note.setStyleSheet("color: #888; font-style: italic; margin-top: 6px;")
        dm_layout.addWidget(dm_note)

        self._dm_perf.toggled.connect(self._on_dm_toggled)

        layout.addWidget(dm_group)

        # -- Edge Bleeding Quality --
        eb_sc = self._shortcut_label("Ctrl+Shift+B")
        layout.addWidget(eb_sc)

        eb_group = QGroupBox("Edge Bleeding  (Draw Layer)")
        eb_layout = QVBoxLayout(eb_group)

        self._eb_perf = QRadioButton("Performance  (Downsampled Distance Field)")
        self._eb_quality = QRadioButton("Quality  (Full-Resolution Distance Field)")

        eb_desc_perf = QLabel("Much faster, slightly softer transition edges.")
        eb_desc_perf.setStyleSheet("color: #888; margin-left: 20px; margin-bottom: 6px;")
        eb_desc_qual = QLabel("Sharp transitions, slower after each stroke.")
        eb_desc_qual.setStyleSheet("color: #888; margin-left: 20px;")

        eb_layout.addWidget(self._eb_perf)
        eb_layout.addWidget(eb_desc_perf)
        eb_layout.addWidget(self._eb_quality)
        eb_layout.addWidget(eb_desc_qual)

        eb_note = QLabel("Exports always use Quality mode regardless of this setting.")
        eb_note.setWordWrap(True)
        eb_note.setStyleSheet("color: #888; font-style: italic; margin-top: 6px;")
        eb_layout.addWidget(eb_note)

        self._eb_perf.toggled.connect(self._on_eb_toggled)

        layout.addWidget(eb_group)

        layout.addStretch()
        return page

    def _build_placement_page(self) -> QWidget:
        """Placement mode page — stage-then-commit workflow controls for
        the Fill tool.  Three options: Quality (immediate render for
        both Hex and Grunge), Grunge only (stage Grunge, immediate for
        Hex), Performance (stage both Hex and Grunge)."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        sc = self._shortcut_label("Ctrl+Alt+G")
        layout.addWidget(sc)

        group = QGroupBox("Fill-tool Placement")
        gl = QVBoxLayout(group)

        intro = QLabel(
            "Controls whether Fill-tool clicks render immediately "
            "or get STAGED first and baked only when the user "
            "clicks the Commit bar that appears over the canvas.\n\n"
            "Right-click on a staged hex removes it from the stage. "
            "Esc discards the whole stage, Enter commits."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #888; margin-bottom: 8px;")
        gl.addWidget(intro)

        self._pm_quality = QRadioButton(
            "Quality  (Render on Click — both Hex and Grunge)"
        )
        self._pm_grunge = QRadioButton(
            "Grunge only  (Stage → Commit for Grunge, immediate for Hex)"
        )
        self._pm_performance = QRadioButton(
            "Performance  (Stage → Commit for BOTH Hex and Grunge)"
        )

        pm_q_desc = QLabel(
            "Every click renders immediately.  Smoothest feedback on "
            "small maps."
        )
        pm_q_desc.setWordWrap(True)
        pm_q_desc.setStyleSheet(
            "color: #888; margin-left: 20px; margin-bottom: 6px;"
        )
        pm_g_desc = QLabel(
            "Grunge clicks get staged (coloured overlay + Commit bar), "
            "Hex clicks render immediately.  Big win on large maps "
            "where each grunge triggers a full merged-blob rebuild."
        )
        pm_g_desc.setWordWrap(True)
        pm_g_desc.setStyleSheet(
            "color: #888; margin-left: 20px; margin-bottom: 6px;"
        )
        pm_p_desc = QLabel(
            "Both Hex paint-mode fills (colour / texture) AND Grunge "
            "clicks stage.  Maximum responsiveness on very large maps "
            "with heavy fill content."
        )
        pm_p_desc.setWordWrap(True)
        pm_p_desc.setStyleSheet("color: #888; margin-left: 20px;")

        gl.addWidget(self._pm_quality)
        gl.addWidget(pm_q_desc)
        gl.addWidget(self._pm_grunge)
        gl.addWidget(pm_g_desc)
        gl.addWidget(self._pm_performance)
        gl.addWidget(pm_p_desc)

        self._pm_quality.toggled.connect(self._on_pm_toggled)
        self._pm_grunge.toggled.connect(self._on_pm_toggled)
        self._pm_performance.toggled.connect(self._on_pm_toggled)

        layout.addWidget(group)

        # Additional per-tool Quality / Performance toggle groups.  Each
        # builds its own small QGroupBox with just two radios.  Staging
        # for these tools ONLY applies to their Place sub-mode; Select /
        # Falloff / Teeth are untouched.
        for title, attr, signal_name, hint, shortcut in (
            (
                "Border-tool Placement  (Place mode only)",
                "border",
                "border_placement_mode_changed",
                "Place-mode Border clicks either render immediately "
                "(Quality) or get STAGED into the shared Commit bar "
                "(Performance).  Big win on large maps where each "
                "border triggers an outline-ring + miter-trim rebuild.",
                "Ctrl+Alt+B",
            ),
            (
                "Hexside-tool Placement  (Place mode only)",
                "hexside",
                "hexside_placement_mode_changed",
                "Place-mode Hexside clicks either render immediately or "
                "stage.  Falloff, Teeth and Select ALWAYS run immediately "
                "regardless of this setting.",
                "Ctrl+Alt+H",
            ),
            (
                "Path-tool Placement  (Center-to-Center Place mode only)",
                "path",
                "path_placement_mode_changed",
                "Place-mode Path clicks either render immediately or "
                "stage.  Select mode is unaffected.",
                "Ctrl+Alt+P",
            ),
        ):
            layout.addWidget(self._build_simple_placement_group(
                title, attr, signal_name, hint, shortcut,
            ))

        layout.addStretch()
        return page

    def _build_simple_placement_group(
        self, title: str, attr: str, signal_name: str, hint: str,
        shortcut: str | None = None,
    ) -> QGroupBox:
        """Build a reusable 2-radio Quality/Performance group for the
        Border / Hexside / Path tools.  Attr is used to name the stored
        radio-button attributes (``_{attr}_pm_q`` and ``_{attr}_pm_p``)
        so set_<attr>_placement_mode can later sync them back."""
        group = QGroupBox(title)
        gl = QVBoxLayout(group)
        if shortcut:
            gl.addWidget(self._shortcut_label(shortcut))
        intro = QLabel(hint)
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #888; margin-bottom: 6px;")
        gl.addWidget(intro)
        rb_q = QRadioButton("Quality  (Render on Click)")
        rb_p = QRadioButton("Performance  (Stage → Commit)")
        gl.addWidget(rb_q)
        gl.addWidget(rb_p)
        setattr(self, f"_{attr}_pm_q", rb_q)
        setattr(self, f"_{attr}_pm_p", rb_p)
        sig = getattr(self, signal_name)

        def _on_tog(checked: bool, rb_q=rb_q, rb_p=rb_p, sig=sig) -> None:
            if not checked:
                return
            sig.emit("quality" if rb_q.isChecked() else "performance")

        rb_q.toggled.connect(_on_tog)
        rb_p.toggled.connect(_on_tog)
        return group

    def _set_tool_placement_mode(self, attr: str, mode: str) -> None:
        """Internal helper used by the three per-tool setters below."""
        if mode not in ("quality", "performance"):
            mode = "quality"
        rb_q = getattr(self, f"_{attr}_pm_q", None)
        rb_p = getattr(self, f"_{attr}_pm_p", None)
        if rb_q is None or rb_p is None:
            return
        for rb in (rb_q, rb_p):
            rb.blockSignals(True)
        rb_q.setChecked(mode == "quality")
        rb_p.setChecked(mode == "performance")
        for rb in (rb_q, rb_p):
            rb.blockSignals(False)

    def set_border_placement_mode(self, mode: str) -> None:
        self._set_tool_placement_mode("border", mode)

    def set_hexside_placement_mode(self, mode: str) -> None:
        self._set_tool_placement_mode("hexside", mode)

    def set_path_placement_mode(self, mode: str) -> None:
        self._set_tool_placement_mode("path", mode)

    def _on_pm_toggled(self, checked: bool) -> None:
        if not checked:
            return
        if self._pm_quality.isChecked():
            mode = "quality"
        elif self._pm_grunge.isChecked():
            mode = "grunge"
        else:
            mode = "performance"
        self.placement_mode_changed.emit(mode)
        self.grunge_placement_quality_changed.emit(mode == "quality")

    def set_placement_mode(self, mode: str) -> None:
        """Programmatically sync the Placement radios."""
        if mode not in ("quality", "grunge", "performance"):
            mode = "quality"
        if not hasattr(self, "_pm_quality"):
            return
        for rb in (self._pm_quality, self._pm_grunge, self._pm_performance):
            rb.blockSignals(True)
        self._pm_quality.setChecked(mode == "quality")
        self._pm_grunge.setChecked(mode == "grunge")
        self._pm_performance.setChecked(mode == "performance")
        for rb in (self._pm_quality, self._pm_grunge, self._pm_performance):
            rb.blockSignals(False)

    def set_grunge_placement_quality(self, quality: bool) -> None:
        """Legacy compatibility shim — maps old quality-boolean to the
        new tri-mode (quality=True → "quality", False → "grunge")."""
        self.set_placement_mode("quality" if quality else "grunge")

    def _build_backend_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        group = QGroupBox("Rendering Backend")
        gl = QVBoxLayout(group)

        self._gpu_cb = QCheckBox("Use GPU Rendering  (QOpenGLWidget)")
        self._gpu_cb.toggled.connect(self._on_gpu_toggled)
        gl.addWidget(self._gpu_cb)

        desc = QLabel(
            "When enabled, the canvas is backed by an OpenGL widget so\n"
            "QPainter issues its paint commands through the GPU pipeline\n"
            "instead of the software raster.\n\n"
            "CPU (default) is the most compatible path. GPU rendering can\n"
            "be noticeably faster on large maps with many layers, pan/zoom\n"
            "transitions and effect-heavy scenes — but behaviour depends on\n"
            "the graphics driver. If the canvas looks wrong or flickers,\n"
            "switch back to CPU.\n\n"
            "Changes take effect on the next application start."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #888; margin-top: 6px;")
        gl.addWidget(desc)

        layout.addWidget(group)
        layout.addStretch()
        return page

    def _build_visible_gfx_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        shortcut_label = self._shortcut_label("Ctrl+E")
        layout.addWidget(shortcut_label)

        group = QGroupBox("Visible GFX")
        gl = QVBoxLayout(group)

        self._gfx_cb = QCheckBox("Show Shadow, Bevel, Structure && Edge Bleeding effects")
        self._gfx_cb.toggled.connect(self._on_gfx_toggled)
        gl.addWidget(self._gfx_cb)

        desc = QLabel(
            "When unchecked, Shadow, Bevel & Emboss, Structure, and\n"
            "Edge Bleeding (Draw Layer) effects are hidden on all layers.\n"
            "Outline (Draw Layer) is not affected. Useful to reduce lag\n"
            "when many layers have expensive effects enabled.\n\n"
            "Exports always include all effects regardless of this setting."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #888; margin-top: 6px;")
        gl.addWidget(desc)

        layout.addWidget(group)

        # --- Mouse Hover Effects group ---
        hover_group = QGroupBox("Mouse Hover Effects")
        hgl = QVBoxLayout(hover_group)
        hgl.addWidget(self._shortcut_label("Ctrl+Shift+H"))
        self._hover_effects_cb = QCheckBox("Show mouse-hover previews")
        self._hover_effects_cb.setChecked(True)
        self._hover_effects_cb.toggled.connect(self._on_hover_effects_toggled)
        hgl.addWidget(self._hover_effects_cb)
        hover_desc = QLabel(
            "When unchecked, every tool's cursor-hover preview is hidden "
            "on the canvas — including the Fill-hex highlight, Border /"
            " Hexside / Path edge-style previews, Draw brush stamp ghost, "
            "Asset placement pixmap, Grunge contour, Scatter preview "
            "dots, etc.  Useful on slow systems where the WYSIWYG "
            "previews cause per-mouse-move repaint lag.\n\n"
            "Staged-item overlays (Fill-tool stage + Scatter stage) are "
            "NOT affected — those represent pending commits, not hover "
            "previews.  Selection handles and move/drag overlays are "
            "also unaffected."
        )
        hover_desc.setWordWrap(True)
        hover_desc.setStyleSheet("color: #888; margin-top: 6px;")
        hgl.addWidget(hover_desc)
        layout.addWidget(hover_group)

        layout.addStretch()
        return page

    def _on_hover_effects_toggled(self, checked: bool) -> None:
        self.hover_effects_changed.emit(bool(checked))

    def set_hover_effects(self, enabled: bool) -> None:
        if hasattr(self, "_hover_effects_cb"):
            self._hover_effects_cb.blockSignals(True)
            self._hover_effects_cb.setChecked(bool(enabled))
            self._hover_effects_cb.blockSignals(False)

    # -----------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------

    @staticmethod
    def _scrollable(page: QWidget) -> QScrollArea:
        """Wrap a page widget in a scroll area."""
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QScrollArea.Shape.NoFrame)
        sa.setWidget(page)
        return sa

    @staticmethod
    def _shortcut_label(shortcut: str) -> QLabel:
        lbl = QLabel(f"Shortcut:  {shortcut}")
        font = QFont()
        font.setBold(True)
        lbl.setFont(font)
        lbl.setStyleSheet(
            "background: #3a3a3a; color: #ccc; padding: 4px 8px;"
            "border-radius: 4px; margin-bottom: 4px;"
        )
        return lbl

    # -----------------------------------------------------------------
    # Public: set state from outside (main_window applies persisted values)
    # -----------------------------------------------------------------

    def set_cache_delay(self, ms: int) -> None:
        rb = self._cd_radios.get(ms)
        if rb:
            rb.blockSignals(True)
            rb.setChecked(True)
            rb.blockSignals(False)

    def set_render_quality(self, quality: bool) -> None:
        self._rq_quality.blockSignals(True)
        self._rq_performance.blockSignals(True)
        if quality:
            self._rq_quality.setChecked(True)
        else:
            self._rq_performance.setChecked(True)
        self._rq_quality.blockSignals(False)
        self._rq_performance.blockSignals(False)

    def set_zoom_settle(self, ms: int) -> None:
        rb = self._zs_radios.get(ms)
        if rb:
            rb.blockSignals(True)
            rb.setChecked(True)
            rb.blockSignals(False)

    def set_pan_settle(self, ms: int) -> None:
        rb = self._ps_radios.get(ms)
        if rb:
            rb.blockSignals(True)
            rb.setChecked(True)
            rb.blockSignals(False)

    def set_gfx_visible(self, visible: bool) -> None:
        self._gfx_cb.blockSignals(True)
        self._gfx_cb.setChecked(visible)
        self._gfx_cb.blockSignals(False)

    def set_gpu_rendering(self, enabled: bool) -> None:
        self._gpu_cb.blockSignals(True)
        self._gpu_cb.setChecked(enabled)
        self._gpu_cb.blockSignals(False)

    def set_sharp_lines(self, sharp: bool) -> None:
        self._sl_cb.blockSignals(True)
        self._sl_cb.setChecked(sharp)
        self._sl_cb.blockSignals(False)

    def set_draw_quality(self, quality: bool) -> None:
        self._dm_quality.blockSignals(True)
        self._dm_perf.blockSignals(True)
        if quality:
            self._dm_quality.setChecked(True)
        else:
            self._dm_perf.setChecked(True)
        self._dm_quality.blockSignals(False)
        self._dm_perf.blockSignals(False)

    def set_edge_bleed_quality(self, quality: bool) -> None:
        self._eb_quality.blockSignals(True)
        self._eb_perf.blockSignals(True)
        if quality:
            self._eb_quality.setChecked(True)
        else:
            self._eb_perf.setChecked(True)
        self._eb_quality.blockSignals(False)
        self._eb_perf.blockSignals(False)

    # -----------------------------------------------------------------
    # Internal slots
    # -----------------------------------------------------------------

    def _on_page_changed(self, row: int) -> None:
        self._stack.setCurrentIndex(row)

    def _on_cd_toggled(self, checked: bool) -> None:
        if not checked:
            return
        rb = self.sender()
        ms = rb.property("ms")
        self.cache_delay_changed.emit(ms)

    def _on_zs_toggled(self, checked: bool) -> None:
        if not checked:
            return
        rb = self.sender()
        ms = rb.property("ms")
        self.zoom_settle_changed.emit(ms)

    def _on_ps_toggled(self, checked: bool) -> None:
        if not checked:
            return
        rb = self.sender()
        ms = rb.property("ms")
        self.pan_settle_changed.emit(ms)

    def _on_rq_toggled(self, perf_checked: bool) -> None:
        # perf_checked = True means Performance radio is checked → quality=False
        self.render_quality_changed.emit(not perf_checked)

    def _on_sl_toggled(self, checked: bool) -> None:
        self.sharp_lines_changed.emit(checked)

    def _on_dm_toggled(self, perf_checked: bool) -> None:
        self.draw_quality_changed.emit(not perf_checked)

    def _on_eb_toggled(self, perf_checked: bool) -> None:
        self.edge_bleed_quality_changed.emit(not perf_checked)

    def _on_gfx_toggled(self, checked: bool) -> None:
        self.gfx_visible_changed.emit(checked)

    def _on_gpu_toggled(self, checked: bool) -> None:
        self.gpu_rendering_changed.emit(checked)
