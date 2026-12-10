"""Central map canvas widget with zoom, pan, and layer rendering."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QImage, QMouseEvent, QPainter, QPainterPath, QPaintEvent,
    QPen, QPixmap, QPolygonF, QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from app.hex.hex_math import Hex, hex_corners, pixel_to_hex
from app.layers.asset_layer import AssetLayer
from app.layers.background_layer import BackgroundImageLayer
from app.layers.fill_layer import FillLayer
from app.layers.hexside_layer import HexsideLayer
from app.layers.sketch_layer import SketchLayer
from app.layers.text_layer import TextLayer
from app.models.project import Project

# Minimum pixel distance before right-click drag becomes a pan
_RIGHT_DRAG_THRESHOLD = 5.0


# ---------------------------------------------------------------------------
# Draw-Layer performance diagnostic
# ---------------------------------------------------------------------------
# Toggle True to log every DrawLayer paint call: which code path it hits
# (Managed-PM / Effects-Cache-Hit / Effects-Cache-Interacting / Direct-Fallback)
# plus elapsed milliseconds and the key cache state at the time of the call.
# Prints go through stdout → captured by debug_log.py and show up in the
# Help > About > Debug dialog with the [stdout] prefix.
#
# Pan at 60 fps × N visible Draw layers can produce a lot of log entries —
# flip OFF (False) once diagnosis is done.
_DL_PERF_DEBUG = False


def _dl_perf_log(msg: str) -> None:
    if _DL_PERF_DEBUG:
        try:
            print(f"[DL-PERF] {msg}")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Perf-HUD helpers — populated by paintEvent when self._perf_hud_enabled.
# ---------------------------------------------------------------------------
_PERF_ROLLING_WINDOW = 60  # frames kept for the moving averages


# ---------------------------------------------------------------------------
# Rendering backend selection
# ---------------------------------------------------------------------------
# Users can opt into GPU-accelerated rendering via the Performance Dialog
# (saved to app_settings as "use_gpu_rendering"). When enabled, the canvas
# is backed by a QOpenGLWidget instead of the plain QWidget so QPainter
# issues its paint commands through the OpenGL pipeline. Requires a restart
# so the base class is picked up at import time.
#
# The setting is read once when this module is first imported. Changing it
# mid-session has no effect until the next launch — this is called out in the
# Performance Dialog UI.

try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget as _QOpenGLWidget  # type: ignore
    _HAS_QT_OPENGL = True
except Exception:  # pragma: no cover
    _QOpenGLWidget = None  # type: ignore
    _HAS_QT_OPENGL = False


def _select_canvas_base():
    """Pick the base widget class for the canvas based on user settings."""
    if _HAS_QT_OPENGL:
        try:
            from app.io.user_data import load_app_settings
            if bool(load_app_settings().get("use_gpu_rendering", False)):
                return _QOpenGLWidget
        except Exception:
            pass
    return QWidget


_CanvasBase = _select_canvas_base()


class CanvasWidget(_CanvasBase):
    ZOOM_MIN = 0.05
    ZOOM_MAX = 10.0
    ZOOM_FACTOR = 1.15

    viewport_changed = Signal()
    # Emitted when the user clicks a hex while overview selection mode is active.
    # Args: (hex_coord, mouse_button_int, keyboard_modifiers_int)
    overview_hex_clicked = Signal(object, int, int)

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self._project = project
        self._tool_manager = None

        # Viewport state
        self._scale: float = 1.0
        self._pan_offset = QPointF(0, 0)
        self._is_panning: bool = False
        self._last_pan_pos = QPointF()
        self._hover_hex: Hex | None = None
        # Master switch: when False, tool.paint_overlay is skipped so
        # all hover previews disappear.  Default ON; toggled via the
        # Performance dialog's "Mouse Hover Effects" checkbox.
        self._hover_effects_enabled: bool = True

        # Right-click pan state
        self._right_press_pos: QPointF | None = None
        self._right_is_panning: bool = False

        # B-key peek: layer temporarily hidden while B is held
        self._peek_hidden_layer = None

        # ---- Temporary Performance HUD (toggle with F10) ------------
        # Wraps every layer-paint call with perf_counter timing, keeps a
        # 60-frame rolling buffer, and renders a top-right overlay that
        # shows per-frame totals + the 5 slowest layers.  Zero cost when
        # disabled (hot paths just skip a bool check).  Intended as a
        # diagnostic for "project feels laggy" complaints — toggle off
        # and strip when done profiling.
        self._perf_hud_enabled: bool = False
        self._perf_frame_times: list[float] = []           # ms per frame
        self._perf_layer_times_frame: list[tuple[str, float]] = []  # current frame
        self._perf_layer_rollup: dict[str, list[float]] = {}  # label -> ms samples
        self._perf_other_time_ms: float = 0.0  # non-layer work (grid, bg, overlay)
        self._perf_frame_start: float = 0.0

        # Fill context cache: rebuilt only when a FillLayer's data/visibility changes.
        # Key = tuple of (id, visible, _cache_dirty) for each FillLayer in stack order.
        self._fill_context_key: tuple = ()
        self._cached_fill_colors: dict[tuple[int, int], str] = {}
        self._cached_fill_textures: dict = {}
        self._cached_dot_overrides: dict = {}
        self._cached_coord_overrides: dict = {}
        self._cached_hidden_hexes: set = set()
        self._cached_hidden_coord_hexes: set = set()
        # Incremented only when _cached_dot_overrides or _cached_coord_overrides
        # actually change.  The grid cache key uses this version instead of the
        # full _fill_context_key so that ordinary fill edits (hex colours) don't
        # invalidate the grid cache.
        self._dot_overrides_version: int = 0

        # Grid pixmap cache: rebuilt when config fields or fill context change.
        self._grid_cache_pixmap: QPixmap | None = None
        self._grid_cache_key: tuple = ()

        # Screen-resolution pixmap cache for layers that cannot use the world-res path:
        #   • cacheable=False layers (AssetLayer, DrawLayer*), and
        #   • cacheable=True layers when world area > 90 M px (can_cache=False).
        # Maps layer_id -> (pixmap, scale_rounded).  Invalidated via _cache_dirty flag.
        # (*DrawLayer has _managed_cache_pixmap and bypasses this dict.)
        self._screen_layer_caches: dict[str, tuple[QPixmap, float]] = {}

        # During active zooming, skip all screen-resolution cache rebuilds and render
        # directly.  The timer fires 300 ms after the last wheel event to trigger a
        # single rebuild of the grid and all screen-res layer caches.
        self._grid_zoom_active: bool = False
        self._grid_zoom_timer = QTimer(self)
        self._grid_zoom_timer.setSingleShot(True)
        self._grid_zoom_timer.setInterval(200)
        self._grid_zoom_timer.timeout.connect(self._on_grid_zoom_settled)

        # Deferred layer cache rebuild: when a layer is marked dirty, render it
        # directly (viewport-culled, screen-bounded → fast) instead of immediately
        # rebuilding the full-map pixmap cache.  A 200 ms debounce timer triggers
        # the actual cache rebuild once editing pauses.  This eliminates the
        # perceived lag after each object placement on large maps because direct
        # rendering is bounded by screen pixels (~2M) while the full-map cache
        # can be 10-15M+ pixels.
        self._layer_cache_deferred: bool = False
        self._layer_cache_timer = QTimer(self)
        self._layer_cache_timer.setSingleShot(True)
        self._layer_cache_timer.setInterval(200)
        self._layer_cache_timer.timeout.connect(self._on_layer_cache_settled)

        # Pan settle timer: mirrors the zoom-settle pattern (same default
        # interval, same configurability via Performance dialog).  While
        # the user is actively panning, _pan_settle_active is True so the
        # effects-cache path keeps serving stale-blit instead of
        # rebuilding every frame (= cheap scrolling).  200 ms after the
        # last mouseMove event the timer fires _on_pan_settled which
        # clears the flag and triggers ONE clean rebuild.  Set interval
        # to 0 to disable (every frame rebuilds immediately, same as
        # pre-settle behaviour).
        self._pan_settle_active: bool = False
        self._pan_settle_timer = QTimer(self)
        self._pan_settle_timer.setSingleShot(True)
        self._pan_settle_timer.setInterval(200)
        self._pan_settle_timer.timeout.connect(self._on_pan_settled)

        # Cached Layout object — rebuilt only when grid config changes.
        self._cached_layout = None
        self._cached_layout_key: tuple = ()

        # Terrain Overview selection mode.  When active, left/right clicks
        # emit overview_hex_clicked instead of forwarding to the active tool,
        # and _overview_slots is drawn as an overlay (list of slots, each
        # slot = list of 1 or 2 Hex).
        self._overview_mode: bool = False
        self._overview_slots: list[list[Hex]] = []

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 300)

    def set_tool_manager(self, tool_manager):
        self._tool_manager = tool_manager
        tool_manager.cursor_changed.connect(self._restore_cursor)

    # --- Terrain Overview selection mode ---

    def set_overview_mode(self, enabled: bool) -> None:
        """Enable/disable overview hex-selection mode."""
        self._overview_mode = enabled
        if enabled:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self._restore_cursor()
        self.update()

    def is_overview_mode(self) -> bool:
        return self._overview_mode

    def set_overview_slots(self, slots: list[list[Hex]]) -> None:
        """Set the current overview slot list (drawn as overlay)."""
        self._overview_slots = list(slots)
        self.update()

    def set_cache_rebuild_delay(self, ms: int) -> None:
        """Set the deferred cache rebuild delay in milliseconds.

        0 disables deferral (always rebuild immediately).
        """
        self._layer_cache_timer.setInterval(max(0, ms))

    def set_zoom_settle_delay(self, ms: int) -> None:
        """Set the debounce delay after zoom events in milliseconds."""
        self._grid_zoom_timer.setInterval(max(50, ms))

    def set_pan_settle_delay(self, ms: int) -> None:
        """Set the debounce delay after pan mouse-move events (ms).  0
        disables the pan-settle fast-path (every frame rebuilds)."""
        self._pan_settle_timer.setInterval(max(0, ms))

    def _on_pan_settled(self) -> None:
        """Fires 200 ms after the last pan mouseMove.  Clears the
        'actively panning' flag so the next paintEvent builds the full
        effects-cache and the Draw-layer managed cache cleanly at the
        new viewport."""
        if self._pan_settle_active:
            self._pan_settle_active = False
            self.update()

    def _kick_cache_timer(self) -> None:
        """Start/restart the layer-cache debounce timer."""
        self._layer_cache_timer.start()

    def _kick_zoom_settle_timer(self) -> None:
        """Start/restart the zoom-settle timer.  Marks _grid_zoom_active
        so the paintEvent serves stale tiles; the timer fires once the
        user stops scrolling and triggers the full rebuild."""
        self._grid_zoom_active = True
        self._grid_zoom_timer.start()

    def _kick_pan_settle_timer(self) -> None:
        """Start/restart the pan-settle debounce.  Called from pan
        mouseMove handlers.  Interval 0 disables the fast-path so every
        frame rebuilds (same as pre-settle behaviour)."""
        if self._pan_settle_timer.interval() <= 0:
            return
        self._pan_settle_active = True
        self._pan_settle_timer.start()

    def set_hover_effects_enabled(self, enabled: bool) -> None:
        """Master toggle for cursor-hover previews: when False, every
        tool's paint_overlay is skipped on the canvas.  Staged items
        and selection handles are still drawn separately."""
        self._hover_effects_enabled = bool(enabled)

    def clear_screen_layer_caches(self) -> None:
        """Clear screen-resolution layer caches (e.g. after cache mode change)."""
        self._screen_layer_caches.clear()

    def reset_caches(self) -> None:
        """Clear all render caches. Call after loading a new project."""
        self._fill_context_key = ()
        self._cached_fill_colors = {}
        self._cached_fill_textures = {}
        self._cached_dot_overrides = {}
        self._cached_coord_overrides = {}
        self._cached_hidden_hexes = set()
        self._cached_hidden_coord_hexes = set()
        self._grid_cache_pixmap = None
        self._grid_cache_key = ()
        self._screen_layer_caches.clear()
        self._layer_cache_deferred = False
        self._layer_cache_timer.stop()
        self._cached_layout = None
        self._cached_layout_key = ()

    # --- Coordinate transforms ---

    def screen_to_world(self, screen_pos: QPointF) -> QPointF:
        return (screen_pos - self._pan_offset) / self._scale

    def world_to_screen(self, world_pos: QPointF) -> QPointF:
        return world_pos * self._scale + self._pan_offset

    def get_visible_world_rect(self) -> QRectF:
        top_left = self.screen_to_world(QPointF(0, 0))
        bottom_right = self.screen_to_world(QPointF(self.width(), self.height()))
        return QRectF(top_left, bottom_right)

    def _get_layout(self):
        """Return a cached Layout, rebuilt only when grid config changes."""
        key = self._project.grid_config._bounds_key()
        if self._cached_layout is None or self._cached_layout_key != key:
            self._cached_layout = self._project.grid_config.create_layout()
            self._cached_layout_key = key
        return self._cached_layout

    def _world_hex(self, world_pos: QPointF) -> Hex:
        layout = self._get_layout()
        return pixel_to_hex(layout, world_pos.x(), world_pos.y())

    # --- Zoom helpers ---

    def zoom_in(self):
        """Zoom in by one step, anchored at screen center."""
        center = QPointF(self.width() / 2, self.height() / 2)
        old_world = self.screen_to_world(center)
        new_scale = min(self.ZOOM_MAX, self._scale * self.ZOOM_FACTOR)
        if new_scale != self._scale:
            self._scale = new_scale
            new_world = self.screen_to_world(center)
            self._pan_offset += (new_world - old_world) * self._scale
            self._kick_zoom_settle_timer()
            self.update()

    def zoom_out(self):
        """Zoom out by one step, anchored at screen center."""
        center = QPointF(self.width() / 2, self.height() / 2)
        old_world = self.screen_to_world(center)
        new_scale = max(self.ZOOM_MIN, self._scale / self.ZOOM_FACTOR)
        if new_scale != self._scale:
            self._scale = new_scale
            new_world = self.screen_to_world(center)
            self._pan_offset += (new_world - old_world) * self._scale
            self._kick_zoom_settle_timer()
            self.update()

    def zoom_to_fit(self):
        """Zoom and pan so the entire map is visible."""
        bounds = self._project.grid_config.get_effective_bounds()
        if bounds.isEmpty():
            return

        margin = 40
        available_w = self.width() - margin * 2
        available_h = self.height() - margin * 2

        if available_w <= 0 or available_h <= 0:
            return

        scale_x = available_w / bounds.width()
        scale_y = available_h / bounds.height()
        self._scale = min(scale_x, scale_y)
        self._scale = max(self.ZOOM_MIN, min(self.ZOOM_MAX, self._scale))

        center = bounds.center()
        screen_center = QPointF(self.width() / 2, self.height() / 2)
        self._pan_offset = screen_center - center * self._scale

        self.update()

    def center_on_world(self, world_x: float, world_y: float):
        """Pan so the given world coordinate is centered on screen."""
        screen_center = QPointF(self.width() / 2, self.height() / 2)
        self._pan_offset = screen_center - QPointF(world_x, world_y) * self._scale
        self.update()

    # --- Paint ---

    def _make_grid_key(self, config, map_bounds: QRectF) -> tuple:
        """Build a cache key that captures all grid renderer visual parameters."""
        return (
            round(self._scale, 3),            # cache is screen-resolution; must rebuild on zoom
            self._dot_overrides_version,      # only changes when center-dot colours change
            config.show_grid,
            config.show_center_dots,
            config.show_coordinates,
            config.line_width,
            config.grid_style,
            config.edge_color.rgba(),
            config.center_dot_color.rgba(),
            config.center_dot_size,
            config.center_dot_outline,
            config.center_dot_outline_width,
            config.center_dot_outline_color.rgba(),
            config.coord_format,
            config.coord_position,
            config.coord_font_scale,
            config.coord_offset_y,
            config.coord_offset_x,
            config.coord_rotation,
            config.coord_start_one,
            config.show_border,
            config.border_color.rgba(),
            config.megahex_enabled,
            config.megahex_radius,
            config.megahex_mode,
            config.megahex_color.rgba(),
            config.megahex_width,
            config.megahex_offset_q,
            config.megahex_offset_r,
            int(map_bounds.x()),
            int(map_bounds.y()),
            int(map_bounds.width()),
            int(map_bounds.height()),
        )

    @staticmethod
    def _bake_color_adjustment_pm(layer, pm: QPixmap) -> QPixmap:
        """Return ``pm`` with the layer's colour adjustment baked in.

        ZERO cost when the layer has no active adjustment — returns the
        input pixmap unchanged (no QImage conversion, no numpy pass).
        This is the guard that keeps the "identity sliders == old
        behaviour, period" guarantee.
        """
        if not layer.has_color_adjustment() or pm is None or pm.isNull():
            return pm
        img = pm.toImage()
        adjusted = layer.apply_color_adjustment(img)
        return QPixmap.fromImage(adjusted)

    def _draw_layer_direct(
        self, painter: QPainter, layer, viewport: QRectF, layout,
        grid_clip: QPainterPath | None,
    ) -> None:
        """Direct render helper used by every ``layer.paint(painter,...)``
        call-site that can't go through a cache.  Handles the colour
        adjustment via a viewport-sized offscreen when needed.

        ZERO extra cost when the layer has no active adjustment (just a
        thin wrapper around the original painter.save / layer.paint /
        painter.restore sequence).
        """
        if not layer.has_color_adjustment():
            painter.save()
            painter.setOpacity(layer.opacity)
            if grid_clip is not None:
                painter.setClipPath(grid_clip)
            layer.paint(painter, viewport, layout)
            painter.restore()
            return
        off_w = max(1, int(self.width()))
        off_h = max(1, int(self.height()))
        off_img = QImage(off_w, off_h, QImage.Format.Format_ARGB32_Premultiplied)
        off_img.fill(Qt.GlobalColor.transparent)
        off_p = QPainter(off_img)
        off_p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        off_p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        off_p.setWorldTransform(painter.worldTransform())
        if grid_clip is not None:
            off_p.setClipPath(grid_clip)
        try:
            layer.paint(off_p, viewport, layout)
        finally:
            off_p.end()
        adjusted = layer.apply_color_adjustment(off_img)
        painter.save()
        painter.setOpacity(layer.opacity)
        painter.resetTransform()
        painter.drawImage(0, 0, adjusted)
        painter.restore()

    def _perf_time_layer(self, layer, fn) -> None:
        """Wrap ``fn()`` with perf_counter timing when the Perf HUD is
        enabled; otherwise just call ``fn()`` with no overhead beyond a
        bool check.  The elapsed time is accumulated under the layer's
        display name for the current frame."""
        if not self._perf_hud_enabled:
            fn()
            return
        import time as _time
        t0 = _time.perf_counter()
        try:
            fn()
        finally:
            dt_ms = (_time.perf_counter() - t0) * 1000.0
            lname = f"{type(layer).__name__}: {getattr(layer, 'name', '?')}"
            self._perf_layer_times_frame.append((lname, dt_ms))

    def _estimate_layer_memory(self, layer) -> int:
        """Rough estimate of a layer's in-RAM footprint in bytes.

        Walks the layer's attributes for the common cache / mask / buffer
        objects (QImage, QPixmap, DrawLayer channel masks + tiled tiles,
        AssetLayer composite / shadow silhouette caches, Background
        _qimage + _pixmap).  Only used by the Perf HUD — correctness
        matters more than completeness.
        """
        from PySide6.QtGui import QImage as _QImage, QPixmap as _QPixmap
        total = 0

        def _img_bytes(obj) -> int:
            if obj is None:
                return 0
            if isinstance(obj, _QImage):
                if obj.isNull():
                    return 0
                try:
                    return int(obj.sizeInBytes())
                except Exception:
                    return int(obj.byteCount())
            if isinstance(obj, _QPixmap):
                if obj.isNull():
                    return 0
                return int(obj.width()) * int(obj.height()) * 4
            return 0

        # Base-layer + every per-layer cache attribute we know about.
        # Union across FillLayer, AssetLayer, DrawLayer, Background, etc.
        for attr in (
            "_cache_pixmap", "_cache_image", "_cached_image", "_cached_pixmap",
            "_managed_pm", "_composite_image", "_shadow_image",
            "_pixmap", "_qimage",                         # BackgroundImageLayer
            "_composite_cache", "_shadow_sil_cache",      # AssetLayer
            "_shadow_cache",                              # DrawLayer
            "_color_buffer", "_tex_buffer",               # FillLayer batched
        ):
            total += _img_bytes(getattr(layer, attr, None))

        # DrawLayer: per-channel TiledMask tiles (+ optional composites).
        channels = getattr(layer, "channels", None)
        if channels:
            for ch in channels:
                total += _img_bytes(getattr(ch, "_cached_composite", None))
                mask = getattr(ch, "mask", None)
                if mask is not None:
                    tiles = getattr(mask, "_tiles", None)
                    if isinstance(tiles, dict):
                        for tile in tiles.values():
                            total += _img_bytes(tile)

        return total

    def _format_bytes(self, n: int) -> str:
        """Human-readable byte formatter (MB / KB)."""
        if n >= 1024 * 1024:
            return f"{n / (1024 * 1024):.1f} MB"
        if n >= 1024:
            return f"{n / 1024:.1f} KB"
        return f"{n} B"

    def _process_rss_bytes(self) -> int:
        """Current process working-set size in bytes.  Uses the
        ``K32GetProcessMemoryInfo`` export from kernel32 (always present
        on Vista+) so no psapi.dll load is required.  Returns 0 on
        non-Windows platforms or on failure."""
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
                ]

            kernel32 = ctypes.windll.kernel32
            get_meminfo = getattr(kernel32, "K32GetProcessMemoryInfo", None)
            if get_meminfo is None:
                # Fall back to the psapi.dll export on very old systems.
                try:
                    get_meminfo = ctypes.windll.psapi.GetProcessMemoryInfo
                except Exception:
                    return 0
            get_meminfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_PMC),
                wintypes.DWORD,
            ]
            get_meminfo.restype = wintypes.BOOL

            h = kernel32.GetCurrentProcess()
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            ok = get_meminfo(h, ctypes.byref(pmc), pmc.cb)
            if not ok:
                return 0
            return int(pmc.WorkingSetSize)
        except Exception:
            return 0

    def _paint_perf_hud(self, painter: QPainter) -> None:
        """Render the temporary top-right performance HUD.  Shows total
        frame time, 60-frame moving average, process + per-layer RAM
        usage, top 5 slowest layers, and non-layer ("other") time.
        Toggle via F10."""
        import time as _time
        from PySide6.QtCore import QRectF, Qt as _Qt
        from PySide6.QtGui import QColor as _QColor, QFont as _QFont

        total_ms = (_time.perf_counter() - self._perf_frame_start) * 1000.0
        layer_sum_ms = sum(ms for _, ms in self._perf_layer_times_frame)
        other_ms = max(0.0, total_ms - layer_sum_ms)

        # Push to rolling buffers
        self._perf_frame_times.append(total_ms)
        if len(self._perf_frame_times) > _PERF_ROLLING_WINDOW:
            self._perf_frame_times = self._perf_frame_times[-_PERF_ROLLING_WINDOW:]
        for lname, ms in self._perf_layer_times_frame:
            samples = self._perf_layer_rollup.setdefault(lname, [])
            samples.append(ms)
            if len(samples) > _PERF_ROLLING_WINDOW:
                del samples[: len(samples) - _PERF_ROLLING_WINDOW]

        avg_frame_ms = sum(self._perf_frame_times) / max(1, len(self._perf_frame_times))
        fps_avg = (1000.0 / avg_frame_ms) if avg_frame_ms > 0 else 0.0

        # RAM: walk all layers in the project, estimate per-layer footprint,
        # map by display name so the ranked table below can show a MB column
        # next to the ms column.  Also compute total and the process RSS.
        layer_ram: dict[str, int] = {}
        total_layer_ram = 0
        proj = getattr(self, "_project", None)
        stack = getattr(proj, "layer_stack", None) if proj is not None else None
        # LayerStack is iterable (defines __iter__), so list() works even
        # though the backing list is the private attribute `_layers`.
        try:
            layers = list(stack) if stack is not None else []
        except Exception:
            layers = []
        for ly in layers:
            try:
                bytes_used = self._estimate_layer_memory(ly)
            except Exception:
                bytes_used = 0
            key = f"{type(ly).__name__}: {getattr(ly, 'name', '?')}"
            layer_ram[key] = bytes_used
            total_layer_ram += bytes_used
        proc_rss = self._process_rss_bytes()

        # Rank layers by current-frame time (most useful for live diagnosis),
        # but also show their rolling average in parentheses.
        ranked = sorted(self._perf_layer_times_frame, key=lambda t: -t[1])[:6]

        lines: list[str] = []
        lines.append("PERF HUD  [F10 to toggle]")
        lines.append(f"frame: {total_ms:6.1f} ms   avg{len(self._perf_frame_times)}: {avg_frame_ms:5.1f} ms  ({fps_avg:4.1f} fps)")
        lines.append(f"other: {other_ms:6.1f} ms   layers: {len(self._perf_layer_times_frame)}")
        if proc_rss > 0:
            lines.append(
                f"RAM: {self._format_bytes(proc_rss)} proc / "
                f"{self._format_bytes(total_layer_ram)} layers"
            )
        else:
            lines.append(f"RAM: {self._format_bytes(total_layer_ram)} layers")
        lines.append("-" * 54)
        if not ranked and not layer_ram:
            lines.append("(no layer activity this frame)")
        else:
            # Build a unified row list: any layer with activity OR any
            # layer with RAM shows up.  Sort by (frame ms desc, ram desc)
            # so the hottest / heaviest layers rise to the top.
            seen: set[str] = set()
            rows: list[tuple[str, float, float, int]] = []
            for lname, ms in ranked:
                avg = sum(self._perf_layer_rollup.get(lname, [ms])) / max(
                    1, len(self._perf_layer_rollup.get(lname, [ms]))
                )
                rows.append((lname, ms, avg, layer_ram.get(lname, 0)))
                seen.add(lname)
            # Also list the top-3 RAM hogs that didn't draw this frame
            # (e.g. invisible but allocated layers).
            ram_only = sorted(
                ((k, v) for k, v in layer_ram.items() if k not in seen),
                key=lambda t: -t[1],
            )[:3]
            for k, v in ram_only:
                rows.append((k, 0.0, 0.0, v))
            for lname, ms, avg, ram in rows:
                short = lname if len(lname) <= 30 else lname[:27] + "..."
                time_str = f"{ms:5.1f} ({avg:4.1f})" if ms > 0 else "    -       "
                ram_str = self._format_bytes(ram) if ram > 0 else "   -  "
                lines.append(f"{short:<30} {time_str}  {ram_str:>8}")

        # Render in screen space
        painter.save()
        painter.resetTransform()
        painter.setClipping(False)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        font = _QFont("Consolas")
        if not font.exactMatch():
            font = _QFont("Courier New")
        font.setPixelSize(12)
        painter.setFont(font)
        fm = painter.fontMetrics()
        line_h = fm.height()
        pad = 8
        w = max(fm.horizontalAdvance(s) for s in lines) + pad * 2
        h = line_h * len(lines) + pad * 2

        x = self.width() - w - 12
        y = 12
        bg_rect = QRectF(x, y, w, h)
        painter.fillRect(bg_rect, _QColor(0, 0, 0, 200))
        painter.setPen(_QColor(90, 180, 255))
        painter.drawRect(bg_rect)
        painter.setPen(_QColor(230, 230, 230))
        ty = y + pad + fm.ascent()
        for i, s in enumerate(lines):
            if i == 0:
                painter.setPen(_QColor(255, 220, 90))
            elif i == 3:
                painter.setPen(_QColor(120, 120, 120))
            elif i < 3:
                painter.setPen(_QColor(200, 230, 255))
            else:
                painter.setPen(_QColor(230, 230, 230))
            painter.drawText(int(x + pad), int(ty), s)
            ty += line_h
        painter.restore()

    def _paint_layer(
        self, painter: QPainter, layer, map_bounds: QRectF,
        viewport: QRectF, layout, can_cache: bool,
        grid_clip: QPainterPath | None = None,
    ) -> None:
        """Paint a single layer with pixmap caching.

        Cacheable layers use a world-resolution cache (zoom-invariant, fast for pan).
        Non-cacheable layers (e.g. AssetLayer) get a screen-resolution cache that
        stays sharp at any zoom level, invalidated only when data or scale changes.
        Direct render is the final fallback when both cache types exceed their limits.
        """
        MAX_CACHE_PIXELS = 100_000_000
        # Screen-res cache limit is lower: during build, shadow layers may allocate
        # up to 3× this in QImage memory at the same time.
        MAX_SCREEN_CACHE_PIXELS = 25_000_000

        # ---- Draw-layer perf diagnostic: time the whole _paint_layer call
        _dl_t0 = None
        _dl_is_draw = type(layer).__name__ == "DrawLayer"
        if _DL_PERF_DEBUG and _dl_is_draw:
            import time as _time
            _dl_t0 = _time.perf_counter()

        # Fast-path for layers that manage their own full QPixmap cache
        # (e.g. DrawLayer after a stroke completes). Bypasses the standard
        # cache rebuild and renders instantly during pan/zoom.
        _gfx = getattr(layer, '_gfx_effects_enabled', True)
        managed_pm = getattr(layer, '_managed_cache_pixmap', None)
        if managed_pm is not None:
            # The managed cache contains only the raw channel composite — layer
            # effects (outline/shadow) are NOT baked in.  Skip the fast-path
            # when effects are active so paint() → _draw_composite_screen()
            # can render them correctly.
            #
            # EXCEPTION: during active zoom / pan (viewport interaction), we
            # PREFER the raw managed-pm blit over the full effects rebuild
            # because the latter runs full composite + outline + shadow +
            # bevel baking every frame (100-500 ms on large layers) → stutter.
            # Outline/Shadow/Bevel flicker off during the gesture but return
            # as soon as the settle timers fire (_on_grid_zoom_settled /
            # _on_pan_settled) and rebuild the effects cache.
            has_effects = (getattr(layer, 'outline_enabled', False)
                          or (_gfx and getattr(layer, 'shadow_enabled', False)))
            is_viewport_interacting = (
                self._grid_zoom_active
                or self._is_panning
                or self._right_is_panning
                or self._pan_settle_active
            )
            if has_effects and not is_viewport_interacting:
                managed_pm = None
            else:
                managed_bounds = getattr(layer, '_managed_cache_bounds', None)
                # The managed cache now covers the painted union of all
                # channels (not just the viewport slice), so pan stays
                # inside the cached region and can just blit.  We only
                # invalidate when the cache is entirely OFF-screen — at
                # that point the next paint will render directly and
                # eventually rebuild the cache via build_full_cache.
                if (managed_bounds is not None
                        and not managed_bounds.isEmpty()
                        and not managed_bounds.intersects(viewport)):
                    # Cache is entirely outside the viewport — safe to
                    # keep (pan back and it's a free blit again).  Fall
                    # through so the current frame renders directly.
                    managed_pm = None
            if managed_pm is not None:
                painter.save()
                painter.setOpacity(layer.opacity)
                # Compute screen-space destination rect from world bounds.
                xf = painter.worldTransform()
                # Keep _last_paint_zoom current even when paint() is bypassed
                # by the managed-cache fast path.  Otherwise build_full_cache()
                # (called from draw_tool on Shift+click lines) would use a
                # stale zoom and produce a blurry cache.
                if hasattr(layer, '_last_paint_zoom'):
                    layer._last_paint_zoom = (
                        round(max(0.01, abs(xf.m11())), 4),
                        round(max(0.01, abs(xf.m22())), 4),
                    )
                managed_bounds = getattr(layer, '_managed_cache_bounds', None)
                if managed_bounds is None:
                    painter.restore()
                    return
                sx = managed_bounds.x() * xf.m11() + xf.dx()
                sy = managed_bounds.y() * xf.m22() + xf.dy()
                dst_w = managed_bounds.width() * abs(xf.m11())
                dst_h = managed_bounds.height() * abs(xf.m22())
                # Set clip with world transform active so Qt bakes it into device
                # coordinates; it stays correct after resetTransform() below.
                if grid_clip is not None:
                    painter.setClipPath(grid_clip)
                painter.resetTransform()
                # When managed pixmap is at native screen resolution, draw
                # pixel-aligned (no bilinear sub-pixel softening from
                # SmoothPixmapTransform).  Matches _draw_composite_screen()'s
                # native=True path to keep hard brush strokes crisp.
                if (abs(managed_pm.width() - dst_w) < 1.5
                        and abs(managed_pm.height() - dst_h) < 1.5):
                    painter.drawPixmap(round(sx), round(sy), managed_pm)
                else:
                    painter.drawPixmap(
                        QRectF(sx, sy, dst_w, dst_h), managed_pm, QRectF(managed_pm.rect()),
                    )
                painter.restore()
                if _DL_PERF_DEBUG and _dl_is_draw:
                    import time as _time
                    _dl_perf_log(
                        f"'{layer.name}' A=ManagedPM "
                        f"pm={managed_pm.width()}x{managed_pm.height()} "
                        f"dst={int(dst_w)}x{int(dst_h)} "
                        f"elapsed={1000*(_time.perf_counter()-_dl_t0):.1f}ms"
                    )
                return

        # Effects cache fast-path: DrawLayer with outline/shadow active.
        # The managed cache is bypassed when effects are enabled (it contains only
        # the raw composite, not the baked outline/shadow).  Instead we use a
        # full-layer screen-res pixmap with effects baked in so panning is O(1).
        has_layer_effects = (getattr(layer, 'outline_enabled', False)
                             or (_gfx and getattr(layer, 'shadow_enabled', False)))
        if has_layer_effects and hasattr(layer, '_managed_cache_pixmap'):
            effects_pm = getattr(layer, '_effects_cache_pixmap', None)
            current_scale = round(self._scale, 3)

            # Interactive state: any of these active means the user is still
            # driving the viewport or still mid-stroke.  Rebuilding the
            # full-layer effects pixmap every frame produces multi-second
            # lag with outlines on; instead we prefer the stale cache (if
            # any) and let the settle timer kick off a single rebuild when
            # interaction ends.
            #
            # For pan/zoom we gate on the explicit interaction flags
            # (self._is_panning etc.) which are cleared on mouse release.
            # For editing we gate on the debounce timer being ACTIVE — once
            # the timer fires (last edit was ≥ 200 ms ago) we drop out of
            # this branch and let the real rebuild happen exactly once.
            is_interacting = (
                self._grid_zoom_active
                or self._is_panning
                or self._right_is_panning
                or self._pan_settle_active
                or (layer._cache_dirty
                    and self._layer_cache_timer.isActive())
            )

            if is_interacting:
                # 1) Stale cache available → scale/blit it at the current
                #    viewport position.  Cheap O(1) GPU op, works for both
                #    pan (identity scale) and zoom (non-identity scale).
                if effects_pm is not None:
                    eff_bounds = layer._effects_cache_bounds
                    screen_tl = self.world_to_screen(eff_bounds.topLeft())
                    dst_w = eff_bounds.width() * self._scale
                    dst_h = eff_bounds.height() * self._scale
                    painter.save()
                    painter.setOpacity(layer.opacity)
                    if grid_clip is not None:
                        painter.setClipPath(grid_clip)
                    painter.resetTransform()
                    painter.drawPixmap(
                        QRectF(screen_tl.x(), screen_tl.y(), dst_w, dst_h),
                        effects_pm,
                        QRectF(effects_pm.rect()),
                    )
                    painter.restore()
                    # Non-zoom interactions use the layer-cache debounce timer;
                    # zoom has its own grid-zoom settle timer that triggers the
                    # rebuild in _on_grid_zoom_settled.
                    if (self._layer_cache_timer.interval() > 0
                            and not self._grid_zoom_active):
                        if not self._layer_cache_timer.isActive():
                            self._layer_cache_deferred = True
                        self._kick_cache_timer()
                    if _DL_PERF_DEBUG and _dl_is_draw:
                        import time as _time
                        _dl_perf_log(
                            f"'{layer.name}' B1=EffectsCache-Interact-Stale-Blit "
                            f"pm={effects_pm.width()}x{effects_pm.height()} "
                            f"scale={current_scale} "
                            f"pan={self._is_panning} zoom_active={self._grid_zoom_active} "
                            f"right_pan={self._right_is_panning} "
                            f"elapsed={1000*(_time.perf_counter()-_dl_t0):.1f}ms"
                        )
                    return

                # 2) No cache yet (first interaction frame on a fresh layer
                #    or after a mask-wide invalidation).  Direct viewport
                #    render — cheaper than a full-layer rebuild because the
                #    viewport is bounded by screen pixels regardless of map
                #    size — and arm the timer so the rebuild happens once
                #    interaction stops.
                if (self._layer_cache_timer.interval() > 0
                        and not self._grid_zoom_active):
                    if not self._layer_cache_timer.isActive():
                        self._layer_cache_deferred = True
                    self._kick_cache_timer()
                self._draw_layer_direct(painter, layer, viewport, layout, grid_clip)
                if _DL_PERF_DEBUG and _dl_is_draw:
                    import time as _time
                    _dl_perf_log(
                        f"'{layer.name}' B2=EffectsCache-Interact-NoCache-Direct "
                        f"pan={self._is_panning} zoom_active={self._grid_zoom_active} "
                        f"right_pan={self._right_is_panning} "
                        f"cache_dirty={layer._cache_dirty} "
                        f"elapsed={1000*(_time.perf_counter()-_dl_t0):.1f}ms"
                    )
                return

            cache_hit = (
                effects_pm is not None
                and layer._effects_cache_scale == current_scale
                and not layer._cache_dirty
            )

            _b3_build_attempted = False
            _b3_build_succeeded = False
            _b3_sw = _b3_sh = 0
            if not cache_hit and not self._grid_zoom_active:
                calc_bounds = getattr(layer, '_calculate_bounds', None)
                if calc_bounds is not None:
                    eff_layer_bounds = calc_bounds()
                    if not eff_layer_bounds.isEmpty():
                        sw = max(1, int(eff_layer_bounds.width() * current_scale))
                        sh = max(1, int(eff_layer_bounds.height() * current_scale))
                        _b3_sw, _b3_sh = sw, sh
                        _b3_build_attempted = True
                        if sw * sh <= MAX_SCREEN_CACHE_PIXELS:
                            eff_pm = QPixmap(sw, sh)
                            if not eff_pm.isNull():
                                eff_pm.fill(Qt.GlobalColor.transparent)
                                cp = QPainter(eff_pm)
                                cp.setRenderHint(QPainter.RenderHint.Antialiasing)
                                cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                                cp.scale(current_scale, current_scale)
                                cp.translate(-eff_layer_bounds.x(), -eff_layer_bounds.y())
                                if grid_clip is not None:
                                    cp.setClipPath(grid_clip)
                                layer.paint(cp, eff_layer_bounds, layout)
                                cp.end()
                                # Bake colour adjustment into the cache (no-op
                                # when sliders are at identity defaults).
                                eff_pm = self._bake_color_adjustment_pm(layer, eff_pm)
                                layer._effects_cache_pixmap = eff_pm
                                layer._effects_cache_bounds = eff_layer_bounds
                                layer._effects_cache_scale = current_scale
                                layer._cache_dirty = False
                                effects_pm = eff_pm
                                cache_hit = True
                                _b3_build_succeeded = True

            if cache_hit and effects_pm is not None:
                eff_bounds = layer._effects_cache_bounds
                screen_tl = self.world_to_screen(eff_bounds.topLeft())
                painter.save()
                painter.setOpacity(layer.opacity)
                if grid_clip is not None:
                    painter.setClipPath(grid_clip)
                painter.resetTransform()
                painter.drawPixmap(screen_tl, effects_pm)
                painter.restore()
                if _DL_PERF_DEBUG and _dl_is_draw:
                    import time as _time
                    _dl_perf_log(
                        f"'{layer.name}' B3=EffectsCache-"
                        f"{'Built+Blit' if _b3_build_succeeded else 'Hit-Blit'} "
                        f"pm={effects_pm.width()}x{effects_pm.height()} "
                        f"scale={current_scale} "
                        f"elapsed={1000*(_time.perf_counter()-_dl_t0):.1f}ms"
                    )
                return
            # Fall through to direct render (layer is dirty and we are
            # deferring, or the layer is too large to cache).
            if _DL_PERF_DEBUG and _dl_is_draw:
                reason = ("too-big" if _b3_build_attempted and not _b3_build_succeeded
                          else ("zoom-settling" if self._grid_zoom_active
                                else "cache-dirty-no-rebuild"))
                _dl_perf_log(
                    f"'{layer.name}' B4=EffectsCache-FallThrough-to-Direct "
                    f"reason={reason} "
                    f"would_be_pm={_b3_sw}x{_b3_sh} "
                    f"max_allowed={MAX_SCREEN_CACHE_PIXELS} "
                    f"cache_dirty={layer._cache_dirty}"
                )

        # Some layers (e.g. AssetLayer) set cacheable=False to opt out of
        # world-resolution caching (which would blur raster images on zoom-in).
        cache_eligible = can_cache and getattr(layer, 'cacheable', True)

        # World-resolution cache hit: valid as long as data hasn't changed.
        cache_valid = (
            cache_eligible
            and not layer._cache_dirty
            and layer._cache_pixmap is not None
        )

        if cache_valid:
            painter.save()
            painter.setOpacity(layer.opacity)
            painter.drawPixmap(layer._cache_bounds.topLeft(), layer._cache_pixmap)
            painter.restore()
            return

        # ── Deferred cache rebuild ────────────────────────────────────
        # When a layer is dirty, render directly (viewport-culled, bounded
        # by screen pixels) instead of rebuilding the full-map pixmap cache
        # right away.  A debounce timer triggers the real rebuild once the
        # user pauses editing.  Disabled when interval is 0.
        if (layer._cache_dirty
                and not self._grid_zoom_active
                and self._layer_cache_timer.interval() > 0):
            if self._layer_cache_timer.isActive():
                # Still deferring — render directly, restart debounce.
                # _draw_layer_direct applies the colour adjustment when
                # active so the deferred preview matches the final cached
                # render (no "unadjusted flash" during slider drag).
                self._kick_cache_timer()
                self._draw_layer_direct(painter, layer, viewport, layout, grid_clip)
                return
            if self._layer_cache_deferred:
                # Timer just fired — fall through to rebuild caches below
                pass
            else:
                # First dirty encounter — enter deferred mode
                self._layer_cache_deferred = True
                self._kick_cache_timer()
                self._draw_layer_direct(painter, layer, viewport, layout, grid_clip)
                return

        # World-resolution cache build.
        if cache_eligible:
            w = max(1, int(map_bounds.width()))
            h = max(1, int(map_bounds.height()))
            if w * h <= MAX_CACHE_PIXELS:
                cache_pm = QPixmap(w, h)
                if not cache_pm.isNull():
                    cache_pm.fill(Qt.GlobalColor.transparent)
                    cp = QPainter(cache_pm)
                    cp.setRenderHint(QPainter.RenderHint.Antialiasing)
                    cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    cp.translate(-map_bounds.x(), -map_bounds.y())
                    if grid_clip is not None:
                        cp.setClipPath(grid_clip)
                    layer.paint(cp, map_bounds, layout)
                    cp.end()

                    # Bake colour adjustment into the cache (no-op when
                    # the layer has no active adjustment — the helper
                    # short-circuits via has_color_adjustment()).
                    cache_pm = self._bake_color_adjustment_pm(layer, cache_pm)
                    layer._cache_pixmap = cache_pm
                    layer._cache_bounds = QRectF(map_bounds)
                    layer._cache_dirty = False

                    painter.save()
                    painter.setOpacity(layer.opacity)
                    painter.drawPixmap(map_bounds.topLeft(), cache_pm)
                    painter.restore()
                    return
                # Null pixmap (GPU memory exhausted): fall through to screen-res.

        # Screen-resolution cache for layers that cannot use the world-res path:
        #  • cacheable=False layers (e.g. AssetLayer): always use screen-res
        #  • cacheable=True layers when can_cache=False (e.g. FillLayer on large
        #    maps with hex_size ≥ ~28 mm where world area > 90 M px): world-res
        #    pixmap would exceed memory budget, so fall back to screen-res which
        #    is bounded by the physical screen size (≈ screen_w × screen_h px²).
        # DrawLayer is excluded: it manages its own _managed_cache_pixmap and
        # uses a viewport-only render during active strokes (handled above).
        #
        # The full-map screen-res pixmap means pan never requires a rebuild.
        # During active zoom the stale cache is drawn scaled to the new zoom
        # (O(1) GPU op), identical to the grid stale-cache technique; the cache
        # is rebuilt once after zooming stops (_on_grid_zoom_settled).
        if not hasattr(layer, '_managed_cache_pixmap'):
            current_scale = round(self._scale, 3)
            cached = self._screen_layer_caches.get(layer.id)
            cache_hit = (
                cached is not None
                and cached[1] == current_scale
                and not layer._cache_dirty
            )

            # During zoom animation: scale the stale cache to the current zoom.
            # This avoids per-hex Python rendering on every wheel tick at any
            # map/hex size, matching the behaviour of the grid stale-cache path.
            if self._grid_zoom_active and cached is not None and not layer._cache_dirty:
                screen_tl = self.world_to_screen(map_bounds.topLeft())
                dst_w = map_bounds.width() * self._scale
                dst_h = map_bounds.height() * self._scale
                painter.save()
                painter.resetTransform()
                painter.setOpacity(layer.opacity)
                painter.drawPixmap(
                    QRectF(screen_tl.x(), screen_tl.y(), dst_w, dst_h),
                    cached[0],
                    QRectF(cached[0].rect()),
                )
                painter.restore()
                return

            if not cache_hit and not self._grid_zoom_active:
                sw = max(1, int(map_bounds.width() * current_scale))
                sh = max(1, int(map_bounds.height() * current_scale))
                if sw * sh <= MAX_SCREEN_CACHE_PIXELS:
                    screen_pm = QPixmap(sw, sh)
                    if not screen_pm.isNull():
                        screen_pm.fill(Qt.GlobalColor.transparent)
                        cp = QPainter(screen_pm)
                        cp.setRenderHint(QPainter.RenderHint.Antialiasing)
                        cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                        cp.scale(current_scale, current_scale)
                        cp.translate(-map_bounds.x(), -map_bounds.y())
                        if grid_clip is not None:
                            cp.setClipPath(grid_clip)
                        layer.paint(cp, map_bounds, layout)
                        cp.end()
                        # Bake colour adjustment (no-op when inactive).
                        screen_pm = self._bake_color_adjustment_pm(layer, screen_pm)
                        self._screen_layer_caches[layer.id] = (screen_pm, current_scale)
                        layer._cache_dirty = False
                        cached = self._screen_layer_caches[layer.id]
                        cache_hit = True

            if cache_hit and cached is not None:
                screen_tl = self.world_to_screen(map_bounds.topLeft())
                painter.save()
                painter.resetTransform()
                painter.setOpacity(layer.opacity)
                painter.drawPixmap(screen_tl, cached[0])
                painter.restore()
                return

        # No cache (map too large at current zoom) – render directly with
        # viewport culling.  The helper handles colour adjustment when
        # active (offscreen + numpy pass + blit) and short-circuits
        # otherwise.
        self._draw_layer_direct(painter, layer, viewport, layout, grid_clip)
        if _DL_PERF_DEBUG and _dl_is_draw:
            import time as _time
            _dl_perf_log(
                f"'{layer.name}' C=Direct-Render (full layer.paint, no cache) "
                f"viewport={int(viewport.width())}x{int(viewport.height())} "
                f"elapsed={1000*(_time.perf_counter()-_dl_t0):.1f}ms"
            )

    def _paint_overview_overlay(self, painter: QPainter, layout) -> None:
        """Paint the terrain-overview selection overlay: slot polygons + slot numbers."""
        if not self._overview_slots:
            # Draw hover hint when nothing selected yet
            if self._hover_hex is not None:
                corners = hex_corners(layout, self._hover_hex)
                poly = QPolygonF([QPointF(x, y) for x, y in corners])
                painter.save()
                painter.setBrush(QColor(80, 160, 255, 60))
                painter.setPen(QPen(QColor(30, 90, 220, 200), 2.0))
                painter.drawPolygon(poly)
                painter.restore()
            return

        # Uniform highlight color for all selected hexes
        fill = QColor(80, 160, 255, 90)
        outline = QColor(30, 90, 220)

        for i, slot in enumerate(self._overview_slots):
            union = QPainterPath()
            union.setFillRule(Qt.FillRule.WindingFill)
            cx = cy = 0.0
            for h in slot:
                corners = hex_corners(layout, h)
                poly = QPolygonF([QPointF(x, y) for x, y in corners])
                union.addPolygon(poly)
                hx, hy = 0.0, 0.0
                for x, y in corners:
                    hx += x
                    hy += y
                cx += hx / 6.0
                cy += hy / 6.0
            cx /= max(1, len(slot))
            cy /= max(1, len(slot))

            painter.save()
            painter.setBrush(fill)
            painter.setPen(QPen(outline, 2.5))
            painter.drawPath(union)
            painter.restore()

            # Slot number badge in the centroid
            painter.save()
            label = str(i + 1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 180))
            hex_size = self._project.grid_config.hex_size
            radius = hex_size * 0.35
            painter.drawEllipse(QPointF(cx, cy), radius, radius)
            font = QFont()
            font.setBold(True)
            font.setPixelSize(max(10, int(hex_size * 0.55)))
            painter.setFont(font)
            painter.setPen(QColor(255, 255, 255))
            metrics = painter.fontMetrics()
            tw = metrics.horizontalAdvance(label)
            th = metrics.ascent() - metrics.descent()
            painter.drawText(
                QPointF(cx - tw / 2.0, cy + th / 2.0), label
            )
            painter.restore()

        # Also highlight current hover hex if not already selected
        if self._hover_hex is not None:
            already = any(self._hover_hex in slot for slot in self._overview_slots)
            if not already:
                corners = hex_corners(layout, self._hover_hex)
                poly = QPolygonF([QPointF(x, y) for x, y in corners])
                painter.save()
                painter.setBrush(QColor(255, 255, 255, 40))
                painter.setPen(QPen(QColor(255, 255, 255, 200), 1.5, Qt.PenStyle.DashLine))
                painter.drawPolygon(poly)
                painter.restore()

    def _paint_global_lighting(self, painter: QPainter, config) -> None:
        """Draw a semi-transparent color tint over the hex area (not the border zone)."""
        if not config.global_lighting_enabled or config.global_lighting_opacity <= 0:
            return
        color = QColor(config.global_lighting_color)
        color.setAlpha(config.global_lighting_opacity)
        hex_path = config.get_grid_clip_path()
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPath(hex_path)
        painter.restore()

    def _paint_grain(self, painter: QPainter, config) -> None:
        """Tile the noise grain texture over the hex area using Overlay blend mode."""
        if not config.grain_enabled or config.grain_intensity <= 0:
            return
        tile = config.get_grain_tile()
        if tile is None or tile.isNull():
            return
        hex_path = config.get_grid_clip_path()
        bounds = config.get_map_pixel_bounds()
        painter.save()
        painter.setClipPath(hex_path)
        painter.setOpacity(config.grain_intensity / 100.0)
        painter.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_Overlay
        )
        painter.drawTiledPixmap(bounds.toAlignedRect(), QPixmap.fromImage(tile))
        painter.restore()

    def paintEvent(self, event: QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        # Perf HUD: start wall-clock timer for the whole frame; per-layer
        # samples are collected by _perf_time_layer and summed at the end.
        if self._perf_hud_enabled:
            import time as _pt
            self._perf_frame_start = _pt.perf_counter()
            self._perf_layer_times_frame = []

        # Per-frame marker: lets the user see how many frames fire per
        # pan/zoom action and which interaction flags are active.
        if _DL_PERF_DEBUG:
            import time as _time
            self._dl_perf_frame_t0 = _time.perf_counter()
            _dl_perf_log(
                f"--- FRAME paint start zoom={round(self._scale,3)} "
                f"pan={self._is_panning} right_pan={self._right_is_panning} "
                f"grid_zoom={self._grid_zoom_active} "
                f"cache_deferred={self._layer_cache_deferred}"
            )

        # Signal to per-object / per-group soft-caches (hardness feather
        # bitmaps for Hexside, Path, FreeformPath and the Grunge union
        # silhouettes) whether we are inside a deferred-rebuild window.
        # While True, those caches reuse the last rendered image even if
        # the cache key no longer matches (stale frame rather than the
        # expensive offscreen pass).  Flipped False once both timers have
        # fired, which allows the next paint to rebuild cleanly.
        from app.layers.base_layer import Layer as _BaseLayer
        _BaseLayer._cache_defer_active = (
            self._layer_cache_deferred
            or self._grid_zoom_active
        )

        # 1. Background
        painter.fillRect(self.rect(), self._project.grid_config.canvas_bg_color)

        # Empty-project state (startup, before the user picks from the
        # StartupDialog): skip EVERYTHING below so the canvas stays a
        # clean background — no default-config grid, no border fill,
        # no tool overlay.  The moment any layer is added, the full
        # pipeline runs again.
        if len(list(self._project.layer_stack)) == 0:
            painter.end()
            return

        # 2. Apply world transform
        painter.translate(self._pan_offset)
        painter.scale(self._scale, self._scale)

        viewport = self.get_visible_world_rect()
        layout = self._get_layout()
        config = self._project.grid_config

        # 3. Grid clip path (applied selectively per layer, not globally)
        grid_clip = config.get_grid_clip_path()

        # In half-hex mode, hard-clip the entire canvas to the boundary rectangle so
        # that partial edge hexes, grid lines, and all layers are invisible outside it.
        if config.half_hexes:
            painter.setClipPath(grid_clip)

        # 4. Border fill (before layers so hex fills aren't covered)
        self._project.grid_renderer.paint_border_fill(painter, layout, config)

        # 5. Paint layers bottom to top (with pixmap caching)
        map_bounds = config.get_effective_bounds()
        max_cache_pixels = 100_000_000
        can_cache = (map_bounds.width() * map_bounds.height()) <= max_cache_pixels

        # Fill context cache: only rebuild when a FillLayer's data or visibility changes.
        # Key captures (id, visible, dirty) for every FillLayer – cheap O(n_layers) check.
        fill_key = tuple(
            (l.id, l.visible, l._cache_dirty, l._overrides_version)
            for l in self._project.layer_stack
            if isinstance(l, FillLayer)
        )
        if fill_key != self._fill_context_key:
            self._fill_context_key = fill_key
            fill_colors: dict[tuple[int, int], str] = {}
            fill_textures: dict[tuple[int, int], "FillLayer.HexTexture"] = {}
            for layer in self._project.layer_stack:
                if layer.visible and isinstance(layer, FillLayer):
                    for h, color in layer.fills.items():
                        fill_colors[(h.q, h.r)] = color.name()
                    for h, tex in layer.textures.items():
                        fill_textures[(h.q, h.r)] = tex
            self._cached_fill_colors = fill_colors
            self._cached_fill_textures = fill_textures
            # Dot overrides: recompute and bump version only when they actually change.
            # This keeps the grid cache stable during ordinary fill edits (hex colours).
            new_dot_overrides: dict = {}
            new_coord_overrides: dict = {}
            new_hidden: set = set()
            new_hidden_coord: set = set()
            for layer in self._project.layer_stack:
                if layer.visible and hasattr(layer, 'dot_colors'):
                    new_dot_overrides.update(layer.dot_colors)
                if layer.visible and hasattr(layer, 'coord_colors'):
                    new_coord_overrides.update(layer.coord_colors)
                if layer.visible and hasattr(layer, 'hidden_hexes'):
                    new_hidden |= layer.hidden_hexes
                if layer.visible and hasattr(layer, 'hidden_coord_hexes'):
                    new_hidden_coord |= layer.hidden_coord_hexes
            if (new_dot_overrides != self._cached_dot_overrides
                    or new_coord_overrides != self._cached_coord_overrides
                    or new_hidden != self._cached_hidden_hexes
                    or new_hidden_coord != self._cached_hidden_coord_hexes):
                self._dot_overrides_version += 1
            self._cached_dot_overrides = new_dot_overrides
            self._cached_coord_overrides = new_coord_overrides
            self._cached_hidden_hexes = new_hidden
            self._cached_hidden_coord_hexes = new_hidden_coord
            # Propagate fill context to HexsideLayers so their next paint is correct
            for layer in self._project.layer_stack:
                if isinstance(layer, HexsideLayer):
                    layer.set_fill_context(
                        self._cached_fill_colors, self._cached_fill_textures
                    )
                    layer.set_hidden_hexes(self._cached_hidden_hexes)
            # Supply the map-boundary predicate to FillLayers so Grunge's
            # extend-at-edge option knows which neighbours lie off the map.
            grid_cfg = self._project.grid_config
            for layer in self._project.layer_stack:
                if isinstance(layer, FillLayer):
                    layer.set_valid_hex_predicate(grid_cfg.is_valid_hex)

        over_grid_layers: list = []
        for layer in self._project.layer_stack:
            if not layer.visible:
                continue
            # Sketch / Text / Asset layers with over-grid objects need split rendering
            if isinstance(layer, (SketchLayer, TextLayer, AssetLayer)) and layer.has_over_grid_objects:
                over_grid_layers.append(layer)
                # Paint only below-grid objects (no pixmap cache for split layers)
                painter.save()
                painter.setOpacity(layer.opacity)
                if layer.clip_to_grid:
                    painter.setClipPath(grid_clip)
                self._perf_time_layer(
                    layer,
                    lambda l=layer: l.paint_filtered(painter, viewport, layout, over_grid=False),
                )
                painter.restore()
                continue
            # TextLayer: always render directly on the scaled painter so vector text stays crisp.
            # The pixmap cache renders at world scale then upsamples as a raster image, blurring text.
            if isinstance(layer, TextLayer):
                painter.save()
                painter.setOpacity(layer.opacity)
                self._perf_time_layer(
                    layer,
                    lambda l=layer: l.paint(painter, viewport, layout),
                )
                painter.restore()
                continue
            # BackgroundImageLayer: always render directly on the scaled
            # painter so the source pixmap is resampled in a single pass
            # (sharp at any zoom).  Cache paths would clip to map_bounds
            # and introduce double-interpolation blur.
            if isinstance(layer, BackgroundImageLayer):
                painter.save()
                painter.setOpacity(layer.opacity)
                if layer.clip_to_grid:
                    # Fast path: pre-masked pixmap cache (see
                    # BackgroundImageLayer.paint_with_grid_clip) — avoids
                    # the per-pixel point-in-polygon test against the full
                    # hex-union clip path on every repaint.
                    self._perf_time_layer(
                        layer,
                        lambda l=layer: l.paint_with_grid_clip(
                            painter, viewport, layout,
                            grid_clip, config._clip_path_key(),
                        ),
                    )
                else:
                    # Remove the global half-hex clip (if active) so the
                    # image can extend beyond the grid boundary.
                    painter.setClipping(False)
                    self._perf_time_layer(
                        layer,
                        lambda l=layer: l.paint(painter, viewport, layout),
                    )
                painter.restore()
                continue
            layer_clip = grid_clip if layer.clip_to_grid else None
            self._perf_time_layer(
                layer,
                lambda l=layer, lc=layer_clip: self._paint_layer(
                    painter, l, map_bounds, viewport, layout, can_cache, lc
                ),
            )

        # 6. Global lighting tint (over layers, under grid)
        self._paint_global_lighting(painter, config)

        # 6b. Grain overlay (after lighting tint, before grid)
        self._paint_grain(painter, config)

        # 7. Paint hex grid on top (cached as a screen-resolution QPixmap).
        # Screen-resolution is critical: cosmetic pens (1px regardless of zoom) are
        # pre-rendered at the correct device-pixel size, so lines stay crisp at any
        # zoom level.
        # During active zooming (_grid_zoom_active) the stale cache is drawn scaled
        # to the current zoom (O(1) GPU op) instead of triggering expensive per-hex
        # Python rendering.  The cache is rebuilt once 300 ms after the last zoom
        # event (_on_grid_zoom_settled).
        if config.show_grid:
            if self._grid_zoom_active:
                if self._grid_cache_pixmap is not None:
                    # Scale the stale cache to the current zoom level.
                    # GPU-accelerated O(1) operation: no per-hex Python cost at any
                    # map size.  Slightly interpolated during the gesture; rebuilt
                    # pixel-sharp once zoom settles.
                    screen_tl = self.world_to_screen(map_bounds.topLeft())
                    dst_w = map_bounds.width() * self._scale
                    dst_h = map_bounds.height() * self._scale
                    painter.save()
                    painter.resetTransform()
                    painter.drawPixmap(
                        QRectF(screen_tl.x(), screen_tl.y(), dst_w, dst_h),
                        self._grid_cache_pixmap,
                        QRectF(self._grid_cache_pixmap.rect()),
                    )
                    painter.restore()
                else:
                    # No cache yet (first zoom ever): fall back to direct render.
                    self._project.grid_renderer.paint(
                        painter, viewport, layout, config, self._cached_dot_overrides,
                        self._cached_coord_overrides, self._cached_hidden_hexes,
                        self._cached_hidden_coord_hexes,
                    )
            else:
                # Normal path: use/build screen-resolution cache
                grid_key = self._make_grid_key(config, map_bounds)
                if grid_key != self._grid_cache_key or self._grid_cache_pixmap is None:
                    self._grid_cache_key = grid_key
                    # Build at screen-pixel resolution so cosmetic pens render correctly.
                    # 16M px limit keeps the pixmap small enough to allocate quickly and
                    # draw without stressing GPU memory.  Above the limit the fallback
                    # direct-render path uses viewport culling (only visible hexes),
                    # which is fast because few hexes are on screen at high zoom.
                    w = max(1, int(map_bounds.width() * self._scale))
                    h = max(1, int(map_bounds.height() * self._scale))
                    if w * h <= 16_000_000:
                        grid_pm = QPixmap(w, h)
                        grid_pm.fill(Qt.GlobalColor.transparent)
                        gp = QPainter(grid_pm)
                        gp.setRenderHint(QPainter.RenderHint.Antialiasing)
                        gp.scale(self._scale, self._scale)
                        gp.translate(-map_bounds.x(), -map_bounds.y())
                        self._project.grid_renderer.paint(
                            gp, map_bounds, layout, config, self._cached_dot_overrides,
                            self._cached_coord_overrides, self._cached_hidden_hexes,
                            self._cached_hidden_coord_hexes,
                        )
                        gp.end()
                        self._grid_cache_pixmap = grid_pm
                    else:
                        self._grid_cache_pixmap = None

                if self._grid_cache_pixmap is not None:
                    # Draw at screen position without world transform.
                    # Device-space clip (half-hex etc.) is preserved across resetTransform().
                    screen_tl = self.world_to_screen(map_bounds.topLeft())
                    painter.save()
                    painter.resetTransform()
                    painter.drawPixmap(screen_tl, self._grid_cache_pixmap)
                    painter.restore()
                else:
                    # Too large to cache at this zoom: direct render with viewport culling.
                    # At zoom levels where the cache exceeds 16M px, the viewport shows
                    # only a small fraction of the map, so visible_hexes is small → fast.
                    self._project.grid_renderer.paint(
                        painter, viewport, layout, config, self._cached_dot_overrides,
                        self._cached_coord_overrides, self._cached_hidden_hexes,
                        self._cached_hidden_coord_hexes,
                    )

        # 8. Paint over-grid objects (above grid)
        for layer in over_grid_layers:
            painter.save()
            painter.setOpacity(layer.opacity)
            if layer.clip_to_grid:
                painter.setClipPath(grid_clip)
            self._perf_time_layer(
                layer,
                lambda l=layer: l.paint_filtered(painter, viewport, layout, over_grid=True),
            )
            painter.restore()

        # 9. Paint tool overlay (suppressed while in overview selection
        # mode OR when the "Mouse Hover Effects" master toggle is off —
        # gives power users a one-click way to silence every tool's
        # hover preview for per-mousemove-repaint performance).
        if (self._tool_manager and self._tool_manager.active_tool
                and not self._overview_mode
                and self._hover_effects_enabled):
            # Always recompute hover_hex from the current cursor position
            # just before the overlay paints — the mouse_move event isn't
            # guaranteed to fire for every viewport change (keyboard zoom,
            # programmatic pan, animated fit-to-map, etc.), and stale
            # hover_hex causes the Fill-hex hover highlight to stick.
            # Only overrides when the cursor is actually inside the widget.
            from PySide6.QtGui import QCursor
            cursor_widget_pos = self.mapFromGlobal(QCursor.pos())
            if (0 <= cursor_widget_pos.x() < self.width()
                    and 0 <= cursor_widget_pos.y() < self.height()):
                self._refresh_hover_from_screen_pos(
                    QPointF(cursor_widget_pos),
                )
            self._tool_manager.active_tool.paint_overlay(
                painter, viewport, layout, self._hover_hex
            )

        # 9b. Overview selection overlay
        if self._overview_mode:
            self._paint_overview_overlay(painter, layout)

        # 9c. Perf HUD (temporary diagnostic overlay, toggle F10)
        if self._perf_hud_enabled:
            self._paint_perf_hud(painter)

        painter.end()

        # Reset deferred-rebuild flag after all layers had the chance to rebuild.
        if self._layer_cache_deferred and not self._layer_cache_timer.isActive():
            self._layer_cache_deferred = False

        # M10: defer emission to avoid re-entrant repaint if a handler calls update().
        # Only emit when the viewport actually changed (pan/zoom/resize) to avoid
        # unnecessary minimap redraws during pure hover updates.
        current_vp = (round(viewport.x(), 1), round(viewport.y(), 1),
                      round(viewport.width(), 1), round(viewport.height(), 1))
        if current_vp != getattr(self, '_last_emitted_vp', None):
            self._last_emitted_vp = current_vp
            QTimer.singleShot(0, self.viewport_changed.emit)

        if _DL_PERF_DEBUG and hasattr(self, "_dl_perf_frame_t0"):
            import time as _time
            _dl_perf_log(
                f"--- FRAME paint end total={1000*(_time.perf_counter()-self._dl_perf_frame_t0):.1f}ms"
            )

    # --- Mouse handling ---

    def mousePressEvent(self, event: QMouseEvent):
        # Middle mouse: pan
        if event.button() == Qt.MouseButton.MiddleButton:
            self._is_panning = True
            self._last_pan_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        # Right mouse: defer decision (click vs drag-pan)
        if event.button() == Qt.MouseButton.RightButton:
            self._right_press_pos = event.position()
            self._right_is_panning = False
            return

        # Left mouse: forward to tool (or overview mode)
        world_pos = self.screen_to_world(event.position())
        hex_coord = self._world_hex(world_pos)

        if self._overview_mode:
            if self._project.grid_config.is_valid_hex(hex_coord):
                self.overview_hex_clicked.emit(
                    hex_coord,
                    int(event.button().value),
                    int(event.modifiers().value),
                )
            return

        if self._tool_manager and self._tool_manager.active_tool:
            self._tool_manager.active_tool.mouse_press(event, world_pos, hex_coord)
        self.update()

    def _refresh_hover_from_screen_pos(self, screen_pos: QPointF) -> None:
        """Recompute _hover_hex from the current screen-space mouse
        position.  Needed after pan/zoom — those operations change the
        world → screen mapping but don't fire mouse_move events, so the
        hover hex would otherwise stay stuck at the pre-pan hex until
        the user nudges the mouse."""
        world_pos = self.screen_to_world(screen_pos)
        hex_coord = self._world_hex(world_pos)
        cfg = self._project.grid_config
        new_hover = hex_coord if cfg.is_valid_hex(hex_coord) else None
        if new_hover != self._hover_hex:
            self._hover_hex = new_hover

    def mouseMoveEvent(self, event: QMouseEvent):
        # Middle mouse panning
        if self._is_panning:
            delta = event.position() - self._last_pan_pos
            self._pan_offset += delta
            self._last_pan_pos = event.position()
            # Keep hover hex current so highlighted Fill-hex moves with
            # the map instead of lagging behind until the next move.
            self._refresh_hover_from_screen_pos(event.position())
            self._kick_pan_settle_timer()
            self.update()
            return

        # Right mouse: check if drag threshold exceeded -> start panning
        if (event.buttons() & Qt.MouseButton.RightButton) and self._right_press_pos is not None:
            if not self._right_is_panning:
                delta = event.position() - self._right_press_pos
                dist = (delta.x() ** 2 + delta.y() ** 2) ** 0.5
                if dist > _RIGHT_DRAG_THRESHOLD:
                    self._right_is_panning = True
                    self._last_pan_pos = event.position()
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._right_is_panning:
                delta = event.position() - self._last_pan_pos
                self._pan_offset += delta
                self._last_pan_pos = event.position()
                self._refresh_hover_from_screen_pos(event.position())
                self._kick_pan_settle_timer()
                self.update()
                return

        # Normal move: update hover + forward to tool
        world_pos = self.screen_to_world(event.position())
        hex_coord = self._world_hex(world_pos)
        # Only highlight a hover hex when the mouse is inside the grid bounds.
        cfg = self._project.grid_config
        new_hover = hex_coord if cfg.is_valid_hex(hex_coord) else None
        hover_changed = (new_hover != self._hover_hex)
        self._hover_hex = new_hover

        tool_needs_repaint: bool | None = None
        if self._tool_manager and self._tool_manager.active_tool:
            tool_needs_repaint = self._tool_manager.active_tool.mouse_move(
                event, world_pos, hex_coord
            )

        # Repaint when: hover hex changed, tool requests it, or tool uses
        # the legacy None return (backward-compat: always repaint).
        if hover_changed or tool_needs_repaint is not False:
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent):
        # Middle mouse: stop panning
        if event.button() == Qt.MouseButton.MiddleButton and self._is_panning:
            self._is_panning = False
            self._restore_cursor()
            # Trigger a repaint so the effects-cache rebuild path runs now
            # that is_interacting is no longer True — otherwise the stale
            # cache sticks around until the next unrelated repaint.
            self.update()
            return

        # Right mouse: if was panning, stop; if was click, forward to tool
        if event.button() == Qt.MouseButton.RightButton:
            if self._right_is_panning:
                # Was dragging to pan - just stop
                self._right_is_panning = False
                self._right_press_pos = None
                self._restore_cursor()
                self.update()
                return
            if self._right_press_pos is not None:
                # Was a short click - forward to tool as right-click
                world_pos = self.screen_to_world(self._right_press_pos)
                hex_coord = self._world_hex(world_pos)
                if self._overview_mode:
                    if self._project.grid_config.is_valid_hex(hex_coord):
                        self.overview_hex_clicked.emit(
                            hex_coord,
                            int(Qt.MouseButton.RightButton.value),
                            int(event.modifiers().value),
                        )
                    self._right_press_pos = None
                    self.update()
                    return
                if self._tool_manager and self._tool_manager.active_tool:
                    self._tool_manager.active_tool.mouse_press(event, world_pos, hex_coord)
                    self._tool_manager.active_tool.mouse_release(event, world_pos, hex_coord)
                self._right_press_pos = None
                self.update()
                return

        # Left mouse: forward to tool
        world_pos = self.screen_to_world(event.position())
        hex_coord = self._world_hex(world_pos)

        if self._tool_manager and self._tool_manager.active_tool:
            self._tool_manager.active_tool.mouse_release(event, world_pos, hex_coord)
        self.update()

    def _restore_cursor(self):
        if self._is_panning or self._right_is_panning:
            return
        if self._tool_manager and self._tool_manager.active_tool:
            self.setCursor(self._tool_manager.active_tool.cursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._restore_cursor()

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            world_pos = self.screen_to_world(event.position())
            hex_coord = self._world_hex(world_pos)
            if self._tool_manager and self._tool_manager.active_tool:
                self._tool_manager.active_tool.mouse_double_click(event, world_pos, hex_coord)
            self.update()

    def wheelEvent(self, event: QWheelEvent):
        old_world_pos = self.screen_to_world(event.position())

        if event.angleDelta().y() > 0:
            factor = self.ZOOM_FACTOR
        else:
            factor = 1.0 / self.ZOOM_FACTOR

        new_scale = self._scale * factor
        new_scale = max(self.ZOOM_MIN, min(self.ZOOM_MAX, new_scale))

        if new_scale != self._scale:
            self._scale = new_scale
            new_world_pos = self.screen_to_world(event.position())
            delta = new_world_pos - old_world_pos
            self._pan_offset += delta * self._scale
            # Mark grid cache as stale during zoom; rebuild after scrolling stops
            self._kick_zoom_settle_timer()  # restarts if already running
            # Zoom centred on cursor keeps that world pixel fixed under
            # the cursor — so the hover hex at the cursor position may
            # change (e.g. when zoom crosses a hex boundary).  Refresh
            # so the Fill-hover highlight stays under the mouse.
            self._refresh_hover_from_screen_pos(event.position())
            self.update()

    def keyPressEvent(self, event):
        # Perf HUD toggle (temporary diagnostic)
        if event.key() == Qt.Key.Key_F10 and not event.isAutoRepeat():
            self._perf_hud_enabled = not self._perf_hud_enabled
            if not self._perf_hud_enabled:
                # Reset state so a re-enable starts clean.
                self._perf_frame_times.clear()
                self._perf_layer_rollup.clear()
                self._perf_layer_times_frame = []
                self._perf_other_time_ms = 0.0
            self.update()
            return
        if event.key() == Qt.Key.Key_B and not event.isAutoRepeat():
            ls = self._project.layer_stack
            active_idx = ls.active_index
            if active_idx > 0:
                below = ls[active_idx - 1]
                if below.visible:
                    below.visible = False
                    self._peek_hidden_layer = below
                    self.update()
        if self._tool_manager and self._tool_manager.active_tool:
            self._tool_manager.active_tool.key_press(event)
            self._restore_cursor()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_B and not event.isAutoRepeat():
            self._restore_peek_layer()
        if self._tool_manager and self._tool_manager.active_tool:
            self._tool_manager.active_tool.key_release(event)
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self._restore_peek_layer()
        super().focusOutEvent(event)

    def _restore_peek_layer(self):
        if self._peek_hidden_layer is not None:
            self._peek_hidden_layer.visible = True
            self._peek_hidden_layer = None
            self.update()

    def _on_layer_cache_settled(self):
        """Called 200 ms after the last layer dirty event.  Triggers cache rebuild."""
        # _layer_cache_deferred stays True as a signal for _paint_layer:
        # "timer fired → rebuild caches now instead of rendering directly."
        self.update()

    def _on_grid_zoom_settled(self):
        """Called 200 ms after the last zoom event. Triggers one clean cache rebuild."""
        self._grid_zoom_active = False
        self._grid_cache_key = ()       # force grid rebuild at the new scale
        self._screen_layer_caches.clear()  # force screen-res layer cache rebuild
        # Clear managed + effects caches (DrawLayer) so they rebuild at the new scale.
        for layer in self._project.layer_stack:
            if getattr(layer, '_managed_cache_pixmap', None) is not None:
                layer._managed_cache_pixmap = None
            if hasattr(layer, '_effects_cache_pixmap'):
                layer._effects_cache_pixmap = None
        self.update()
