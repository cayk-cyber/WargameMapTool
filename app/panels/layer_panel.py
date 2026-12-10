"""Layer panel - list of layers with controls."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import math as _math

from app.layers.asset_layer import AssetLayer
from app.layers.background_layer import BackgroundImageLayer
from app.layers.base_layer import Layer
from app.layers.blueprint_layer import BlueprintLayer
from app.layers.border_layer import BorderLayer
from app.layers.draw_layer import DrawLayer
from app.layers.fill_layer import FillLayer
from app.layers.freeform_path_layer import FreeformPathLayer
from app.layers.hexside_layer import HexsideLayer
from app.layers.layer_stack import LayerStack
from app.layers.path_layer import PathLayer
from app.layers.shape_layer import ShapeLayer
from app.layers.sketch_layer import SketchLayer
from app.layers.text_layer import TextLayer


def _make_color_tag_pixmap(color_hex: str, size: int = 16) -> QPixmap:
    """Build a small coloured-stripe icon for the layer list.  Shown
    next to the type-label prefix when the user has assigned a colour
    tag via the right-click menu."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    col = QColor(color_hex) if color_hex else QColor("#999999")
    p.setPen(QPen(QColor("#1a1a1a"), 1))
    p.setBrush(col)
    stripe_w = max(4, int(size * 0.35))
    p.drawRoundedRect(
        int((size - stripe_w) // 2), 1,
        stripe_w, size - 2, 2, 2,
    )
    p.end()
    return pm


def _layer_type_label(layer: Layer) -> str:
    """Return a short type label for display."""
    if isinstance(layer, FillLayer):
        return "Fill"
    if isinstance(layer, AssetLayer):
        return "Asset"
    if isinstance(layer, BackgroundImageLayer):
        return "Image"
    if isinstance(layer, BorderLayer):
        return "Border"
    if isinstance(layer, DrawLayer):
        return "Draw"
    if isinstance(layer, TextLayer):
        return "Text"
    if isinstance(layer, HexsideLayer):
        return "Hexside"
    if isinstance(layer, PathLayer):
        return "Path (Center)"
    if isinstance(layer, FreeformPathLayer):
        return "Path (Freeform)"
    if isinstance(layer, SketchLayer):
        # Display name only — the internal class / layer-type key is still
        # "Sketch" throughout the codebase, but users see it as "Polygon".
        return "Polygon"
    if isinstance(layer, ShapeLayer):
        return "Shape"
    if isinstance(layer, BlueprintLayer):
        return "Blueprint"
    return "Layer"


class LayerPanel(QDockWidget):
    layer_add_requested = Signal(str, str)  # (layer_type, layer_name)
    # Emitted when the user picks "Render Layer to Image" from a layer's
    # context menu.  main_window listens and reuses its existing
    # Edit-menu handler (the layer has already been made active).
    render_layer_requested = Signal()

    def __init__(self, layer_stack: LayerStack, parent=None):
        super().__init__("Layers", parent)
        self._layer_stack = layer_stack

        # Let BackgroundImageLayer poke us so the "⚠ GPU blend unsupported"
        # suffix appears/disappears when the GL paint engine rejects an
        # advanced blend shader.
        try:
            from app.layers.background_layer import (
                register_layer_panel_refresh_hook,
            )
            register_layer_panel_refresh_hook(self._refresh_list)
        except Exception:
            pass
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self.setMinimumWidth(200)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 4)

        # Layer list
        self._list_widget = QListWidget()
        self._list_widget.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._list_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list_widget.currentRowChanged.connect(self._on_selection_changed)
        self._list_widget.itemChanged.connect(self._on_item_changed)
        self._list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        self._list_widget.model().rowsMoved.connect(self._on_rows_moved)
        # Right-click → Rename / Adjust Colors menu.
        self._list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list_widget.customContextMenuRequested.connect(self._on_context_menu)
        # Event filter: left-click into empty area of the list → deselect
        # the active layer so the Tool Options panel becomes empty.  Qt's
        # QListWidget doesn't normally clear the selection on background
        # clicks; we intercept the viewport's mouse press to do it.
        self._list_widget.viewport().installEventFilter(self)
        # Keep a reference to any open Adjust-Colors dialog so switching
        # layers closes the previous instance.
        self._color_dialog = None
        layout.addWidget(self._list_widget)

        # Available layer types — entries are display names shown in the
        # "Add Layer" dropdown.  "Polygon" maps to the internal SketchLayer
        # (kept as "Sketch" throughout the code; only the UI label changes).
        self._layer_types = ["Asset", "Blueprint", "Border", "Draw", "Fill", "Hexside", "Image", "Path (Center)", "Path (Freeform)", "Polygon", "Shape", "Text"]

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(1)
        btn_layout.setContentsMargins(0, 0, 0, 0)

        add_btn = QPushButton("Add")
        add_btn.setToolTip("Add a new layer")
        add_btn.clicked.connect(self._on_add_clicked)
        btn_layout.addWidget(add_btn, stretch=1)

        remove_btn = QPushButton("Delete")
        remove_btn.setToolTip("Remove selected layer")
        remove_btn.clicked.connect(self._on_remove_clicked)
        btn_layout.addWidget(remove_btn, stretch=1)

        up_btn = QPushButton("Up")
        up_btn.setToolTip("Move layer up")
        up_btn.clicked.connect(self._on_move_up)
        btn_layout.addWidget(up_btn, stretch=1)

        down_btn = QPushButton("Down")
        down_btn.setToolTip("Move layer down")
        down_btn.clicked.connect(self._on_move_down)
        btn_layout.addWidget(down_btn, stretch=1)

        layout.addLayout(btn_layout)

        # Tool-preview + Minimap placeholders (created later via
        # setup_minimap once the canvas + tool manager exist).
        self._tool_preview: object | None = None
        self._minimap: MinimapWidget | None = None
        self._minimap_container = layout

        self.setWidget(container)

        # Connect signals
        self._layer_stack.layers_changed.connect(self._refresh_list)
        self._layer_stack.active_layer_changed.connect(self._sync_selection)

        self._refreshing = False

    def setup_minimap(self, project, canvas, tool_manager=None):
        """Create the tool-preview + minimap widgets.  Call after canvas
        and tool manager are available."""
        # Tool preview sits ABOVE the minimap so it stays at eye-level
        # near the tool-options panel.
        from app.panels.tool_preview_widget import ToolPreviewWidget
        self._tool_preview = ToolPreviewWidget(self)
        self._tool_preview.set_context(project, tool_manager)
        self._minimap_container.addWidget(self._tool_preview)

        from app.panels.minimap_widget import MinimapWidget
        self._minimap = MinimapWidget(project, canvas, self)
        self._minimap.navigate_requested.connect(canvas.center_on_world)
        canvas.viewport_changed.connect(self._minimap.update)
        self._minimap_container.addWidget(self._minimap)
        self._minimap.setVisible(True)

    def set_tool_preview_visible(self, visible: bool) -> None:
        """Show or hide the tool preview widget."""
        if self._tool_preview is not None:
            self._tool_preview.setVisible(visible)

    def update_tool_preview_project(self, project) -> None:
        """Rebind the tool-preview to a new project (after New / Open)."""
        if self._tool_preview is not None and hasattr(self._tool_preview, "set_context"):
            self._tool_preview.set_context(project, self._tool_preview._tool_manager)

    def set_minimap_visible(self, visible: bool):
        """Show or hide the minimap."""
        if self._minimap:
            self._minimap.setVisible(visible)
            if visible:
                self._minimap._mark_dirty()

    def update_minimap_project(self, project):
        """Update minimap + tool-preview project reference after new/open."""
        if self._minimap:
            self._minimap.set_project(project)
        if self._tool_preview is not None and hasattr(self._tool_preview, "set_context"):
            tm = getattr(self._tool_preview, "_tool_manager", None)
            self._tool_preview.set_context(project, tm)

    def add_layer_type(self, name: str):
        """Add a layer type to the available types."""
        if name not in self._layer_types:
            self._layer_types.append(name)

    def _stack_to_row(self, stack_idx: int) -> int:
        """Convert layer stack index to list row (reversed display)."""
        return len(self._layer_stack) - 1 - stack_idx

    def _row_to_stack(self, row: int) -> int:
        """Convert list row to layer stack index (reversed display)."""
        return len(self._layer_stack) - 1 - row

    def _refresh_list(self):
        self._refreshing = True
        self._list_widget.clear()
        # Display in reverse: top of list = top of render (last in stack)
        layers = list(self._layer_stack)
        for row, layer in enumerate(reversed(layers)):
            stack_idx = len(layers) - 1 - row
            item = QListWidgetItem()
            type_label = _layer_type_label(layer)
            # Append "(adjusted)" suffix when any colour-adjustment slider
            # is off its identity default, so the panel makes it obvious
            # that this layer is not displaying its raw content.
            name = layer.name
            if layer.has_color_adjustment():
                name = f"{name} (adjusted)"
            # Image Layer with advanced blend + GPU driver can't compile
            # Qt's KHR advanced-blend shader → layer is intentionally
            # skipped in paint() so the user knows why they see nothing.
            if getattr(layer, "gl_blend_unsupported", False):
                name = f"{name}  ⚠ GPU blend unsupported"
            item.setText(f"[{type_label}] {name}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked
            )
            item.setData(Qt.ItemDataRole.UserRole, stack_idx)
            tag = getattr(layer, "color_tag", "")
            if tag:
                item.setIcon(QIcon(_make_color_tag_pixmap(tag)))
            self._list_widget.addItem(item)

        if self._layer_stack.active_index >= 0:
            self._list_widget.setCurrentRow(
                self._stack_to_row(self._layer_stack.active_index)
            )
        self._refreshing = False

    def _sync_selection(self):
        if not self._refreshing:
            idx = self._layer_stack.active_index
            if 0 <= idx < len(self._layer_stack):
                self._list_widget.setCurrentRow(self._stack_to_row(idx))

    def _on_selection_changed(self, row: int):
        if self._refreshing:
            return
        if row >= 0:
            self._layer_stack.active_index = self._row_to_stack(row)
        else:
            # Empty-area click (see eventFilter) cleared the selection →
            # push the deselection to the layer stack so MainWindow can
            # empty the Tool Options panel.
            self._layer_stack.active_index = -1

    def eventFilter(self, obj, event):
        """Deselect the active layer when the user clicks inside the
        list widget's viewport but NOT on an item.  Qt doesn't do this
        by default for QListWidget.SingleSelection."""
        from PySide6.QtCore import QEvent
        if (obj is self._list_widget.viewport()
                and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton):
            item = self._list_widget.itemAt(event.position().toPoint())
            if item is None:
                # Click into empty space → drop selection + fire callback.
                self._list_widget.clearSelection()
                self._list_widget.setCurrentRow(-1)
                return True  # consume the event so Qt doesn't re-select
        return super().eventFilter(obj, event)

    def _on_item_changed(self, item: QListWidgetItem):
        if self._refreshing:
            return
        layer_idx = item.data(Qt.ItemDataRole.UserRole)
        if layer_idx is not None and layer_idx < len(self._layer_stack):
            layer = self._layer_stack[layer_idx]
            checked = item.checkState() == Qt.CheckState.Checked
            if layer.visible != checked:
                layer.visible = checked
                self._layer_stack.layers_changed.emit()

    def _on_item_double_clicked(self, item: QListWidgetItem):
        layer_idx = item.data(Qt.ItemDataRole.UserRole)
        if layer_idx is None or layer_idx >= len(self._layer_stack):
            return
        self._rename_layer(self._layer_stack[layer_idx])

    def _rename_layer(self, layer) -> None:
        """Prompt for a new name and apply it to ``layer``.  Used by both
        the double-click shortcut and the Rename context-menu entry."""
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(
            self, "Rename Layer", "Layer name:", text=layer.name,
        )
        if ok and name.strip():
            layer.name = name.strip()
            self._layer_stack.layers_changed.emit()

    def _on_context_menu(self, pos) -> None:
        """Right-click menu on a layer row."""
        from PySide6.QtWidgets import QMenu
        item = self._list_widget.itemAt(pos)
        if item is None:
            return
        layer_idx = item.data(Qt.ItemDataRole.UserRole)
        if layer_idx is None or layer_idx >= len(self._layer_stack):
            return
        layer = self._layer_stack[layer_idx]

        menu = QMenu(self)
        rename_act = menu.addAction("Rename…")
        rename_act.setToolTip("Rename this layer (same as double-click on the name).")
        adjust_act = menu.addAction("Adjust Colors…")
        adjust_act.setToolTip(
            "Edit per-layer Hue / Saturation / Brightness / Contrast — "
            "affects only this layer.  Use the Reset button in the dialog "
            "to clear the adjustment."
        )
        tag_act = menu.addAction("Change color tag…")
        tag_act.setToolTip(
            "Add or change a thin coloured stripe next to this layer's "
            "row in the Layer Panel.  Purely cosmetic — a visual "
            "shortcut to group related layers (e.g. all terrain layers "
            "tagged green)."
        )
        clear_tag_act = None
        if getattr(layer, "color_tag", ""):
            clear_tag_act = menu.addAction("Clear color tag")
            clear_tag_act.setToolTip("Remove the coloured stripe from this layer.")
        # "Render Layer to Image" is disabled for Image layers — they are
        # already images, so there is nothing to render.
        from app.layers.background_layer import BackgroundImageLayer
        render_act = menu.addAction("Render Layer to Image…")
        render_act.setToolTip(
            "Flatten this layer into a PNG and replace it with an Image layer "
            "(same as Edit > Render Layer to Image)."
        )
        if isinstance(layer, BackgroundImageLayer):
            render_act.setEnabled(False)
            render_act.setToolTip("Image layers are already images — nothing to render.")

        chosen = menu.exec(self._list_widget.mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is rename_act:
            self._rename_layer(layer)
        elif chosen is adjust_act:
            self._open_color_adjust_dialog(layer)
        elif chosen is tag_act:
            self._pick_color_tag(layer)
        elif clear_tag_act is not None and chosen is clear_tag_act:
            layer.color_tag = ""
            self._refresh_list()
        elif chosen is render_act:
            # Make the right-clicked layer the active one so the shared
            # Edit-menu handler operates on it, then fire the signal.
            self._layer_stack.active_index = layer_idx
            self.render_layer_requested.emit()

    def _pick_color_tag(self, layer) -> None:
        """Open a QColorDialog so the user can set / change the layer's
        colour tag stripe.  Cancel = no change."""
        from PySide6.QtWidgets import QColorDialog
        current = QColor(layer.color_tag) if layer.color_tag else QColor("#4a90e2")
        new = QColorDialog.getColor(current, self, "Pick a layer color tag")
        if not new.isValid():
            return
        layer.color_tag = new.name()
        self._refresh_list()

    def _open_color_adjust_dialog(self, layer) -> None:
        from app.panels.layer_color_dialog import LayerColorAdjustDialog
        # Close any previously open dialog so the sliders always target
        # the currently-chosen layer.
        if self._color_dialog is not None:
            try:
                self._color_dialog.close()
            except Exception:
                pass
            self._color_dialog = None
        dlg = LayerColorAdjustDialog(
            layer,
            on_change=lambda: self._layer_stack.layers_changed.emit(),
            parent=self,
        )
        self._color_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _on_add_clicked(self):
        dialog = _AddLayerDialog(self._layer_types, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.layer_add_requested.emit(dialog.layer_type(), dialog.layer_name())

    def _on_remove_clicked(self):
        idx = self._layer_stack.active_index
        if idx < 0:
            return
        layer = self._layer_stack[idx]
        reply = QMessageBox.question(
            self, "Remove Layer",
            f"Remove layer '{layer.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._layer_stack.remove_layer(idx)

    def _on_move_up(self):
        """Move layer up in display = higher stack index (rendered later = on top)."""
        idx = self._layer_stack.active_index
        if idx < len(self._layer_stack) - 1:
            self._layer_stack.move_layer(idx, idx + 1)

    def _on_move_down(self):
        """Move layer down in display = lower stack index (rendered earlier = below)."""
        idx = self._layer_stack.active_index
        if idx > 0:
            self._layer_stack.move_layer(idx, idx - 1)

    def _on_rows_moved(self):
        """Sync layer stack after drag-and-drop reorder in QListWidget."""
        if self._refreshing:
            return
        count = self._list_widget.count()
        if count != len(self._layer_stack):
            return
        # Read new desired order from list items (each stores old stack_idx)
        # Row 0 = top of display = highest stack index, so reverse
        new_order = []
        for row in range(count):
            item = self._list_widget.item(row)
            old_stack_idx = item.data(Qt.ItemDataRole.UserRole)
            new_order.append(self._layer_stack[old_stack_idx])
        new_order.reverse()  # row 0 -> last in stack, row N -> first in stack
        self._layer_stack.reorder_layers(new_order)


def _make_layer_thumbnail(layer_type: str, size: int = 64) -> QPixmap:
    """Render a small iconic preview for the given layer type.  Icons are
    drawn programmatically (no asset files) using simple hex / line /
    shape primitives that evoke the layer's purpose at a glance."""
    pm = QPixmap(size, size)
    pm.fill(QColor("#2b2b2b"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    cx = size / 2
    cy = size / 2
    r = size * 0.38
    # Build a flat-topped hex centred on (cx, cy).
    hex_pts = [
        QPointF(cx + r * _math.cos(_math.radians(60 * i)),
                cy + r * _math.sin(_math.radians(60 * i)))
        for i in range(6)
    ]
    hex_poly = QPolygonF(hex_pts)

    type_colors = {
        "Asset":           "#f4a261",
        "Blueprint":       "#1e88e5",
        "Border":          "#e76f51",
        "Draw":            "#e9c46a",
        "Fill":            "#83b76a",
        "Hexside":         "#38b6ff",
        "Image":           "#9e8aff",
        "Path (Center)":   "#f6b26b",
        "Path (Freeform)": "#ffb0b0",
        "Polygon":         "#a0d8b3",
        "Shape":           "#b4a7d6",
        "Text":            "#d9d9d9",
    }
    fg = QColor(type_colors.get(layer_type, "#aaaaaa"))

    # Always draw the hex outline lightly so the icon sits "on a hex".
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#5a5a5a"), 1))
    p.drawPolygon(hex_poly)

    if layer_type == "Fill":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        p.drawPolygon(hex_poly)
    elif layer_type == "Border":
        p.setPen(QPen(fg, 5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(hex_poly)
    elif layer_type == "Hexside":
        p.setPen(QPen(fg, 5, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.FlatCap))
        p.drawLine(hex_pts[0], hex_pts[1])
        p.drawLine(hex_pts[2], hex_pts[3])
    elif layer_type == "Path (Center)":
        p.setPen(QPen(fg, 4, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(size * 0.15, cy), QPointF(size * 0.85, cy))
        p.setBrush(fg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(size * 0.15, cy), 4, 4)
        p.drawEllipse(QPointF(size * 0.85, cy), 4, 4)
        p.drawEllipse(QPointF(cx, cy), 4, 4)
    elif layer_type == "Path (Freeform)":
        p.setPen(QPen(fg, 4, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.moveTo(size * 0.15, size * 0.70)
        path.cubicTo(size * 0.30, size * 0.20,
                     size * 0.60, size * 0.80,
                     size * 0.85, size * 0.30)
        p.drawPath(path)
    elif layer_type == "Blueprint":
        # Semi-transparent hex fill + solid outline + letter "B"
        fill_c = QColor(fg)
        fill_c.setAlpha(110)
        p.setBrush(fill_c)
        p.setPen(QPen(QColor(fg), 2))
        p.drawPolygon(hex_poly)
        # Overlay a small sketched line to signal "sketching"
        pen = QPen(QColor(fg), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        bp = QPainterPath()
        bp.moveTo(size * 0.25, size * 0.55)
        bp.cubicTo(size * 0.40, size * 0.30,
                   size * 0.60, size * 0.75,
                   size * 0.75, size * 0.45)
        p.drawPath(bp)
    elif layer_type == "Draw":
        # Curved brush stroke + small brush icon at the tip
        pen = QPen(fg, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        stroke = QPainterPath()
        stroke.moveTo(size * 0.17, size * 0.72)
        stroke.cubicTo(
            size * 0.28, size * 0.30,
            size * 0.55, size * 0.80,
            size * 0.72, size * 0.34,
        )
        p.drawPath(stroke)
        # Small brush at the end of the stroke: a round ferrule (handle)
        # with a tiny brush tip sitting on the stroke end-point.
        tip = QPointF(size * 0.72, size * 0.34)
        p.setPen(QPen(QColor("#2b2b2b"), 1))
        p.setBrush(QColor("#c9a165"))  # wooden handle
        handle_rect = QRectF(
            tip.x() + size * 0.00, tip.y() - size * 0.26,
            size * 0.22, size * 0.10,
        )
        p.save()
        p.translate(handle_rect.center())
        p.rotate(-35)
        p.translate(-handle_rect.center())
        p.drawRoundedRect(handle_rect, 3, 3)
        # Metal ferrule
        p.setBrush(QColor("#8a8a8a"))
        ferrule_rect = QRectF(
            handle_rect.left() - size * 0.06, handle_rect.top(),
            size * 0.07, handle_rect.height(),
        )
        p.drawRect(ferrule_rect)
        # Brush tip (pointed)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fg)
        tip_poly = QPolygonF([
            QPointF(ferrule_rect.left(), ferrule_rect.top() + 1),
            QPointF(ferrule_rect.left() - size * 0.09,
                    ferrule_rect.center().y()),
            QPointF(ferrule_rect.left(), ferrule_rect.bottom() - 1),
        ])
        p.drawPolygon(tip_poly)
        p.restore()
    elif layer_type == "Asset":
        # Little stylised tree
        p.setBrush(QColor("#5c3a1e"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(int(cx - 3), int(cy + 4), 6, 14)
        p.setBrush(fg)
        tri = QPolygonF([
            QPointF(cx, cy - 18),
            QPointF(cx - 14, cy + 6),
            QPointF(cx + 14, cy + 6),
        ])
        p.drawPolygon(tri)
    elif layer_type == "Image":
        img_rect = QRectF(size * 0.18, size * 0.22,
                          size * 0.64, size * 0.56)
        p.setBrush(QColor("#4a90a4"))
        p.setPen(QPen(fg, 2))
        p.drawRect(img_rect)
        # "mountains"
        p.setBrush(fg)
        p.setPen(Qt.PenStyle.NoPen)
        mt = QPolygonF([
            QPointF(img_rect.left() + 4, img_rect.bottom() - 4),
            QPointF(img_rect.center().x() - 6, img_rect.top() + 12),
            QPointF(img_rect.center().x() + 10, img_rect.bottom() - 4),
        ])
        p.drawPolygon(mt)
        p.setBrush(QColor("#ffd766"))
        p.drawEllipse(QPointF(img_rect.right() - 10,
                              img_rect.top() + 10), 4, 4)
    elif layer_type == "Text":
        p.setPen(QPen(fg, 2))
        f = QFont()
        f.setBold(True)
        f.setPointSize(int(size * 0.45))
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "T")
    elif layer_type == "Polygon":
        p.setBrush(fg)
        p.setPen(QPen(QColor("#2b5a3a"), 2))
        poly = QPolygonF([
            QPointF(cx, cy - r + 4),
            QPointF(cx + r - 4, cy - 4),
            QPointF(cx + r - 10, cy + r - 6),
            QPointF(cx - r + 4, cy + r - 4),
            QPointF(cx - r + 2, cy + 2),
        ])
        p.drawPolygon(poly)
    elif layer_type == "Shape":
        # Irregular closed blob — rough organic outline so the icon
        # reads as "an arbitrary shape" rather than a plain rectangle.
        blob = QPainterPath()
        blob_pts = [
            QPointF(cx - r * 0.85, cy - r * 0.10),
            QPointF(cx - r * 0.50, cy - r * 0.75),
            QPointF(cx + r * 0.20, cy - r * 0.65),
            QPointF(cx + r * 0.80, cy - r * 0.15),
            QPointF(cx + r * 0.70, cy + r * 0.55),
            QPointF(cx + r * 0.05, cy + r * 0.85),
            QPointF(cx - r * 0.70, cy + r * 0.50),
            QPointF(cx - r * 0.95, cy + r * 0.10),
        ]
        blob.moveTo(blob_pts[0])
        for i in range(len(blob_pts)):
            p0 = blob_pts[i]
            p1 = blob_pts[(i + 1) % len(blob_pts)]
            mid = QPointF((p0.x() + p1.x()) / 2,
                          (p0.y() + p1.y()) / 2)
            blob.quadTo(p0, mid)
        blob.closeSubpath()
        p.setBrush(fg)
        p.setPen(QPen(QColor("#4a3a6a"), 2))
        p.drawPath(blob)
    else:
        # Fallback: coloured dot
        p.setBrush(fg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), r * 0.6, r * 0.6)

    p.end()
    return pm


class _AddLayerDialog(QDialog):
    """Dialog for adding a new layer with name and type.

    Primary UI is a grid of large thumbnail buttons — one per layer
    type — plus a name field.  A classic drop-down is still provided
    below as an alternative selection mechanism (also binds to the
    thumbnail selection for consistency)."""

    def __init__(self, layer_types: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Layer")
        self.setMinimumWidth(480)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        root.addWidget(QLabel("Pick a layer type:"))

        # ---- Thumbnail grid ------------------------------------------------
        grid_wrapper = QFrame()
        grid_wrapper.setFrameShape(QFrame.Shape.StyledPanel)
        grid = QGridLayout(grid_wrapper)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(4)

        self._type_buttons: dict[str, QToolButton] = {}
        cols = 4
        for i, lt in enumerate(layer_types):
            btn = QToolButton()
            btn.setText(lt)
            btn.setIcon(QIcon(_make_layer_thumbnail(lt, 64)))
            btn.setIconSize(QSize(64, 64))
            btn.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
            )
            btn.setCheckable(True)
            btn.setAutoExclusive(True)
            btn.setFixedSize(QSize(100, 100))
            btn.setToolTip(f"Create a new {lt} layer")
            btn.clicked.connect(
                lambda _checked=False, t=lt: self._on_type_picked(t),
            )
            # Double-click a thumbnail = pick AND accept — saves the
            # round trip via the OK button for quick layer creation.
            btn.installEventFilter(self)
            grid.addWidget(btn, i // cols, i % cols)
            self._type_buttons[lt] = btn

        root.addWidget(grid_wrapper)

        # ---- Name field ---------------------------------------------------
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Name:"))
        self._name_edit = QLineEdit()
        name_row.addWidget(self._name_edit, stretch=1)
        root.addLayout(name_row)

        # ---- Secondary drop-down ------------------------------------------
        combo_row = QHBoxLayout()
        combo_row.addWidget(QLabel("Or pick from list:"))
        self._type_combo = QComboBox()
        self._type_combo.addItems(layer_types)
        self._type_combo.setMaxVisibleItems(15)
        self._type_combo.setStyleSheet(
            "QComboBox { combobox-popup: 0; }",
        )
        self._type_combo.currentTextChanged.connect(self._on_combo_changed)
        combo_row.addWidget(self._type_combo, stretch=1)
        root.addLayout(combo_row)

        # ---- OK / Cancel --------------------------------------------------
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        # Default selection: first type.
        if layer_types:
            self._selected_type = layer_types[0]
            self._type_buttons[layer_types[0]].setChecked(True)
            self._name_edit.setPlaceholderText(layer_types[0])
        else:
            self._selected_type = ""

    def eventFilter(self, obj, event):  # noqa: N802 (Qt override)
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Type.MouseButtonDblClick:
            for type_name, btn in self._type_buttons.items():
                if btn is obj:
                    self._on_type_picked(type_name)
                    self.accept()
                    return True
        return super().eventFilter(obj, event)

    def _on_type_picked(self, type_name: str) -> None:
        self._selected_type = type_name
        self._name_edit.setPlaceholderText(type_name)
        self._type_combo.blockSignals(True)
        idx = self._type_combo.findText(type_name)
        if idx >= 0:
            self._type_combo.setCurrentIndex(idx)
        self._type_combo.blockSignals(False)

    def _on_combo_changed(self, type_name: str) -> None:
        self._selected_type = type_name
        self._name_edit.setPlaceholderText(type_name)
        btn = self._type_buttons.get(type_name)
        if btn is not None:
            btn.setChecked(True)

    def _on_accept(self):
        self.accept()

    def layer_type(self) -> str:
        return self._selected_type

    def layer_name(self) -> str:
        name = self._name_edit.text().strip()
        return name if name else self._selected_type
