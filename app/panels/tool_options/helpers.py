"""Shared helpers for tool options panel modules."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# Maximum columns for the color grid
PALETTE_GRID_COLS = 4


def make_texture_scope_combo(parent, on_change) -> QComboBox:
    """Build a `Scope:` combo used by every texture picker UI.

    The widget lets the user restrict the texture grid to user-imported
    (incl. edited) textures OR show everything (built-in + user +
    edited).  Default: All.  The combo re-uses the same
    ``currentTextChanged`` signal pattern as the Game / Category combos
    so callers can wire it to their existing filter handler without any
    extra plumbing.
    """
    from app.io.texture_library import TEX_SCOPES, TEX_SCOPE_ALL

    combo = QComboBox(parent)
    combo.setMinimumWidth(80)
    combo.setToolTip(
        "Show All textures (built-in + user + edited) or only the "
        "User-imported + edited ones.  Default: All."
    )
    for s in TEX_SCOPES:
        combo.addItem(s)
    combo.setCurrentText(TEX_SCOPE_ALL)
    if on_change is not None:
        combo.currentTextChanged.connect(on_change)
    return combo


def copy_object_style_to_tool(obj, tool, *, exclude: set[str] | None = None) -> None:
    """Mirror every dataclass field of ``obj`` onto ``tool`` iff
    ``tool`` has an attribute of the same name.

    Used as a SAFETY NET at the top of each ``_sync_widgets_from_object``
    so new model fields are propagated to the tool automatically — the
    hand-coded ``tool.foo = obj.foo`` assignments can silently miss
    fields when a new one is added to the model later, which is the
    classic "new style option only takes effect after switching tools"
    bug.  After calling this the existing widget-sync code still runs
    so every slider / combo / checkbox gets its visual update.

    Fields in ``exclude`` are skipped (identity / position fields like
    ``id``, ``hex_a_q``, ``hex_b_q``, ``points`` …).  A safe default
    exclusion set is applied automatically on top of the caller's
    additions so common identity names are never accidentally copied.
    """
    try:
        from dataclasses import fields, is_dataclass
    except Exception:
        return
    if not is_dataclass(obj):
        return
    default_exclude = {
        "id", "uuid", "points", "waypoints",
        "hex_a_q", "hex_a_r", "hex_b_q", "hex_b_r",
        "q", "r", "x", "y", "position",
        "_last_points", "_last_seg_visible",
    }
    skip = default_exclude | (exclude or set())
    for f in fields(obj):
        name = f.name
        if name in skip or name.startswith("_"):
            continue
        if not hasattr(tool, name):
            continue
        try:
            setattr(tool, name, getattr(obj, name))
        except Exception:
            pass

# Widget types that should ignore mouse wheel when unfocused
SCROLL_GUARD_TYPES = (QSpinBox, QDoubleSpinBox, QSlider, QComboBox)


class NoScrollFilter(QObject):
    """Event filter that blocks mouse-wheel events on every installed input
    widget, focused or not.  The user explicitly does not want wheel-scroll
    to change slider / spinbox / combobox values — it is far too easy to
    nudge the wrong setting while scrolling the tool options panel."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return False


def update_color_btn(btn: QPushButton, color: QColor) -> None:
    """Style a color button with the given QColor background."""
    btn.setStyleSheet(
        f"background-color: {color.name()}; border: 1px solid #555;"
    )


# ---------------------------------------------------------------------------
# Palette swatch (coloured icon + name under it, QToolButton-based).
# ---------------------------------------------------------------------------

# Sizing of the palette swatch button.  The width is deliberately tight
# so the 4-column grid (PALETTE_GRID_COLS = 4) stays comfortably inside
# the tool-options dock's 320-px minimum width without triggering a
# horizontal scrollbar.  Width budget inside the Color sub-group:
#   320 (dock min) - 20 (margins) - 15 (vertical scroll) - 30 (QGroupBox
#   padding ×2) ≈ 255 px available.  4 swatches × 48 + 3 × 3 spacing
#   = 201 px — fits with ~50 px head-room for text labels.
PALETTE_SWATCH_ICON = 28
PALETTE_SWATCH_W = 48
PALETTE_SWATCH_H = 54


def _make_solid_pixmap(hex_color: str, size: int = PALETTE_SWATCH_ICON) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(QColor(hex_color))
    return pm


def make_palette_swatch(name: str, color_hex: str) -> QToolButton:
    """Return a QToolButton styled as a palette swatch with the colour
    shown as its icon and the colour's *name* under the icon.

    The button is deliberately styled to match the texture thumb buttons
    used in Tool Options (QToolButton, ToolButtonTextUnderIcon, fixed
    square-ish size) so the two picker types look consistent.
    """
    btn = QToolButton()
    btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    btn.setFixedSize(PALETTE_SWATCH_W, PALETTE_SWATCH_H)
    btn.setIcon(QIcon(_make_solid_pixmap(color_hex)))
    btn.setIconSize(QSize(PALETTE_SWATCH_ICON, PALETTE_SWATCH_ICON))
    # Truncate long names so the label doesn't blow the fixed width.
    short = name if len(name) <= 8 else (name[:7] + "…")
    btn.setText(short)
    btn.setToolTip(f"{name}\n{color_hex}")
    style_palette_swatch(btn, color_hex, selected=False)
    return btn


def style_palette_swatch(btn: QToolButton, color_hex: str, selected: bool) -> None:
    """Re-style a palette swatch created with make_palette_swatch()."""
    border = "2px solid #00aaff" if selected else "1px solid #555"
    btn.setStyleSheet(
        f"QToolButton {{ padding: 1px; border: {border}; }}"
    )
    # Re-paint the icon in case the colour changed (e.g. Edit…).
    btn.setIcon(QIcon(_make_solid_pixmap(color_hex)))
    btn.setIconSize(QSize(PALETTE_SWATCH_ICON, PALETTE_SWATCH_ICON))


# ---------------------------------------------------------------------------
# Texture preview helpers
# ---------------------------------------------------------------------------


class TextureFullViewDialog(QDialog):
    """Modal dialog that displays a texture at its native resolution (or
    scaled to fit screen if the image is huge).  Opened via double-click
    on any texture thumbnail or preview throughout the app.
    """

    def __init__(self, image_path: str, title: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or "Texture Preview")
        self.setModal(True)

        from PySide6.QtGui import QGuiApplication, QImage

        img = QImage(image_path)
        if img.isNull():
            # Show a stub label; dialog still needs to be dismissible.
            layout = QVBoxLayout(self)
            layout.addWidget(QLabel(f"Cannot load image:\n{image_path}"))
            close_btn = QPushButton("Close")
            close_btn.clicked.connect(self.accept)
            layout.addWidget(close_btn)
            return

        # Cap the on-screen size at ~80% of the available screen so very
        # large source textures stay viewable.
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            max_w = int(avail.width() * 0.8)
            max_h = int(avail.height() * 0.8)
        else:
            max_w, max_h = 1600, 1000
        iw, ih = img.width(), img.height()
        if iw > max_w or ih > max_h:
            display_img = img.scaled(
                max_w, max_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            display_img = img

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        lbl = QLabel()
        lbl.setPixmap(QPixmap.fromImage(display_img))
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # Allow dismissing via click anywhere on the image.
        lbl.mousePressEvent = lambda _e: self.accept()
        layout.addWidget(lbl, 1)

        info_row = QHBoxLayout()
        info_row.addWidget(QLabel(
            f"{title or 'Texture'}   {iw}×{ih} px"
        ))
        info_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        info_row.addWidget(close_btn)
        layout.addLayout(info_row)


def install_texture_doubleclick(btn: QWidget, image_path_getter, title_getter=None) -> None:
    """Hook a double-click handler on any widget so the texture at the
    path returned by *image_path_getter* opens in a full-size preview
    dialog.  Works with QPushButton, QToolButton, QLabel, etc.

    *image_path_getter* and *title_getter* are callables (so the path can
    be re-resolved lazily if the underlying texture reference changes).
    """
    def _handler(event):
        try:
            path = image_path_getter()
        except Exception:
            return
        if not path:
            return
        title = ""
        if title_getter is not None:
            try:
                title = title_getter() or ""
            except Exception:
                title = ""
        dlg = TextureFullViewDialog(path, title=title, parent=btn.window())
        dlg.exec()

    btn.mouseDoubleClickEvent = _handler


class AddColorDialog(QDialog):
    """Small dialog for adding a named color to a palette."""

    def __init__(self, initial_color: QColor, parent=None, initial_name: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Add Color")
        self.setMinimumWidth(250)

        layout = QFormLayout(self)

        # Name input
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Color name...")
        if initial_name:
            self._name_edit.setText(initial_name)
        layout.addRow("Name:", self._name_edit)

        # Color button
        self._color = QColor(initial_color)
        self._color_btn = QPushButton()
        self._color_btn.setFixedSize(40, 25)
        self._update_btn_style()
        self._color_btn.clicked.connect(self._pick_color)
        layout.addRow("Color:", self._color_btn)

        # OK / Cancel
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def _update_btn_style(self):
        self._color_btn.setStyleSheet(
            f"background-color: {self._color.name()}; border: 1px solid #555;"
        )

    def _pick_color(self):
        color = QColorDialog.getColor(self._color, self, "Pick Color")
        if color.isValid():
            self._color = color
            self._update_btn_style()

    def _on_accept(self):
        if not self._name_edit.text().strip():
            QMessageBox.warning(self, "Add Color", "Please enter a color name.")
            return
        self.accept()

    def color_name(self) -> str:
        return self._name_edit.text().strip()

    def color_value(self) -> QColor:
        return QColor(self._color)


def open_palette_manager(parent_widget: QWidget) -> None:
    """Open the global PaletteEditorDialog and refresh all tool-option
    panels in the parent window when the catalog changes.

    *parent_widget* is any widget inside the ToolOptionsPanel (usually the
    builder's ``self.dock``).  Resolves the main window to find the shared
    ToolOptionsPanel for a global refresh — otherwise only the currently
    visible panel would see the new palettes.
    """
    from app.panels.palette_editor_dialog import PaletteEditorDialog
    win = parent_widget.window() if parent_widget is not None else None
    dlg = PaletteEditorDialog(win or parent_widget)
    try:
        dock = getattr(win, "_tool_options_panel", None)
        if dock is not None and hasattr(dock, "refresh_palette_catalog"):
            dlg.catalog_changed.connect(dock.refresh_palette_catalog)
    except Exception:
        pass
    dlg.exec()


def make_palette_row(combo: QComboBox, parent_widget: QWidget) -> QHBoxLayout:
    """Return a horizontal layout that puts *combo* next to a small
    "Manager..." button which opens the Palette Editor.

    Mirrors the existing Texture "Manager..." button idiom so palette
    selectors get a matching entry point to the editor.
    """
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    row.addWidget(combo, 1)
    btn = QPushButton("Manager...")
    btn.setToolTip("Open the Palette Editor to add, remove, or edit palettes")
    btn.clicked.connect(lambda: open_palette_manager(parent_widget))
    row.addWidget(btn)
    return row
