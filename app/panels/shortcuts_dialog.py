"""Shortcuts reference dialog – lists all keyboard shortcuts and mouse gestures."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

# ---------------------------------------------------------------------------
# Data: (shortcut_text, description)
# ---------------------------------------------------------------------------

_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Canvas Navigation", [
        ("Scroll Wheel",            "Zoom in / out (anchored at cursor)"),
        ("Middle Mouse Drag",       "Pan canvas"),
        ("Right Mouse Drag (>5px)", "Pan canvas"),
        ("Ctrl+0",                  "Zoom to Fit"),
        ("Ctrl+Shift+I",            "Zoom In"),
        ("Ctrl+Shift+O",            "Zoom Out"),
    ]),
    ("Hold B (physical key)", [
        ("Hold B",    "Temporarily hide layer directly below the active layer"),
        ("Release B", "Restore hidden layer"),
    ]),
    ("File", [
        ("Ctrl+N",       "New Map"),
        ("Ctrl+O",       "Open"),
        ("Ctrl+Alt+N",   "Show Startup Dialog"),
        ("Ctrl+S",       "Save"),
        ("Ctrl+Shift+S", "Save As"),
        ("Ctrl+Shift+A", "Toggle Autosave Timer (Off / last interval)"),
        ("Ctrl+Shift+E", "Export"),
        ("Ctrl+Alt+E",   "Export Project Bundle"),
        ("Ctrl+Alt+O",   "Open Project Bundle"),
        ("Alt+F4",       "Exit"),
    ]),
    ("Edit", [
        ("Ctrl+Z",       "Undo"),
        ("Ctrl+Y",       "Redo"),
        ("Ctrl+,",       "Map Settings"),
        ("Ctrl+Alt+A",   "Edit Assets (Asset Manager)"),
        ("Ctrl+P",       "Edit Palettes"),
        ("Ctrl+T",       "Edit Textures"),
        ("Ctrl+Alt+T",   "Edit Patterns"),
        ("Ctrl+Shift+C", "Calculate Grid"),
        ("Ctrl+Shift+R", "Render Layer to Image"),
        ("Ctrl+Shift+T", "Create Terrain Overview"),
        ("Ctrl+Shift+M", "Create Random Map"),
        ("Ctrl+Alt+M",   "Open Preset Manager"),
    ]),
    ("View", [
        ("Ctrl+Shift+G", "Show / Hide Grid"),
        ("Ctrl+D",       "Show / Hide Center Dots"),
        ("Ctrl+K",       "Show / Hide Coordinates"),
        ("Ctrl+G",       "Show / Hide Megahexes"),
        ("Ctrl+M",       "Show / Hide Minimap"),
        ("Ctrl+Shift+V", "Show / Hide Tool Preview"),
        ("Ctrl+B",       "Set Background Color"),
        ("Ctrl+L",       "Global Lighting"),
        ("Ctrl+E",       "Toggle Visible GFX (Shadow, Bevel, Structure)"),
        ("Ctrl+Shift+Q", "Toggle Render Quality (Performance / Quality)"),
        ("Ctrl+Shift+D", "Cycle Cache Rebuild Delay"),
        ("Ctrl+Shift+Z", "Cycle Zoom Settle Delay"),
        ("Ctrl+Shift+N", "Cycle Pan Settle Delay"),
        ("F10",          "Toggle Performance HUD (per-frame + per-layer timing)"),
        ("Ctrl+Shift+L", "Toggle Sharp Lines (Screen-Resolution Cache for line layers)"),
        ("Ctrl+Shift+B", "Toggle Edge Bleeding Quality (Performance / Quality)"),
        ("Ctrl+Shift+W", "Toggle Draw Mask Quality (1\u00d7 / 2\u00d7)"),
        ("Ctrl+Shift+H", "Toggle Show-mouse-hover previews"),
        ("Ctrl+Alt+G",   "Cycle Fill Placement mode (Quality → Grunge only → Performance)"),
        ("Ctrl+Alt+B",   "Toggle Border Placement mode (Quality ↔ Performance)"),
        ("Ctrl+Alt+H",   "Toggle Hexside Placement mode (Quality ↔ Performance)"),
        ("Ctrl+Alt+P",   "Toggle Path (Center) Placement mode (Quality ↔ Performance)"),
        ("Ctrl+Shift+P", "Open Performance Dialog"),
    ]),
    ("Help", [
        ("F1", "Open Shortcuts Reference"),
        ("F2", "Open Documentation"),
        ("—",  "About (menu only)"),
    ]),
    ("Tool Activation (single key)", [
        ("B", "Background (Image) Tool"),
        ("D", "Draw Tool"),
        ("F", "Fill Tool"),
        ("A", "Asset Tool"),
        ("T", "Text Tool"),
        ("H", "Hexside Tool"),
        ("O", "Border Tool"),
        ("P", "Path Tool (Center-to-Center)"),
        ("R", "Path Tool (Freeform)"),
        ("S", "Polygon Tool"),
        ("G", "Shape Tool"),
    ]),
    ("Shared Select-Mode Shortcuts (object-based tools)", [
        ("V",                            "Toggle Select Mode on / off (returns to previous mode)"),
        ("Right Click",                  "Delete object under cursor"),
        ("Ctrl + C",                     "Copy selected object"),
        ("Ctrl + V",                     "Paste copied object (+15 px offset); repeat steps further"),
        ("Arrow keys",                   "Nudge selected object by 1 px"),
        ("Shift + Arrow keys",           "Nudge selected object by 10 px"),
        ("Delete",                       "Remove selected object"),
        ("Escape",                       "Deselect"),
    ]),
    ("Background Tool \u2013 Image Mode", [
        ("Left Drag",  "Move background image (when not locked)"),
        ("E",          "Toggle Erase Mode on / off"),
    ]),
    ("Background Tool \u2013 Erase Mode", [
        ("Left Drag",                    "Erase pixels (paint transparent)"),
        ("Shift + Left Drag",            "Restore erased pixels (paint backup back)"),
        ("Ctrl + Left Drag (up / down)", "Adjust erase brush size"),
        ("[  /  ]",                      "Shrink / grow erase brush size (Shift = larger step)"),
        ("E",                            "Return to previous mode"),
    ]),
    ("Fill Tool (Hex / Texture / Dot Color / Coord Color / Hex Edge / Stipple / Grunge / Hide Hex)", [
        ("Left Click / Drag",  "Fill hex(es) in brush radius"),
        ("Right Click / Drag", "Clear hex(es) in brush radius"),
        ("[  /  ]",            "Shrink / grow fill radius (0–10; ignored in Grunge / Hide Hex)"),
    ]),
    ("Asset Tool – Place Mode", [
        ("Left Click",                        "Place asset"),
        ("Right Click",                       "Delete asset under cursor"),
        ("Ctrl + Left Drag (up / down)",      "Adjust placement scale"),
        ("Alt + Left Drag (left / right)",    "Adjust placement rotation"),
        ("V",                                 "Switch to Select Mode"),
        ("E",                                 "Switch to Erase Mode"),
    ]),
    ("Asset Tool – Select Mode", [
        ("Left Click",               "Select asset"),
        ("Drag body",                "Move asset"),
        ("Drag corner handle",       "Scale asset"),
        ("Drag green circle handle", "Rotate asset"),
        ("Right Click",              "Delete asset under cursor"),
        ("Ctrl + C / Ctrl + V",      "Copy / paste selected asset (+15 px offset)"),
        ("Arrow keys / Shift+Arrow", "Nudge selected asset (1 px / 10 px)"),
        ("Delete",                   "Remove selected asset"),
        ("Escape",                   "Deselect"),
        ("V",                        "Return to previous mode"),
    ]),
    ("Asset Tool – Erase Mode", [
        ("Left Drag",                    "Erase (paint transparent into mask)"),
        ("Shift + Left Drag",            "Restore (paint erased areas back)"),
        ("Ctrl + Left Drag (up / down)", "Adjust erase brush size"),
        ("[  /  ]",                      "Shrink / grow erase brush size (Shift = larger step)"),
        ("E",                            "Return to previous mode"),
    ]),
    ("Asset Tool – Scatter Mode", [
        ("Left Click",  "Add point to lasso / hex-select / path region"),
        ("Left Drag",   "Append points continuously to the region"),
        ("Right Click", "Remove last point from the region"),
        ("Enter",       "Commit: apply scatter to the region"),
        ("Escape",      "Discard the staged region"),
    ]),
    ("Asset Tool – Hex Mode", [
        ("Left Click",  "Add / toggle hex in selection"),
        ("Left Drag",   "Append hexes to the selection"),
        ("Right Click", "Remove hex from selection"),
        ("Enter",       "Commit: paint the selected hexes"),
        ("Escape",      "Discard the staged hex selection"),
    ]),
    ("Asset Tool – Auto-Text Follow", [
        ("Mouse Move",  "Text label follows the cursor (post-dialog)"),
        ("Left Click",  "Confirm position (undoable), back to asset placement"),
        ("Right Click", "Cancel reposition, back to asset placement"),
        ("Enter",       "Confirm at current cursor position"),
        ("Escape",      "Cancel reposition"),
    ]),
    ("Text Tool – Place Mode", [
        ("Left Click",  "Open text input dialog and place text"),
        ("Right Click", "Delete text under cursor"),
        ("V",           "Switch to Select Mode"),
    ]),
    ("Text Tool – Select Mode", [
        ("Left Click",               "Select text"),
        ("Double Click",             "Edit text content"),
        ("Drag body",                "Move text"),
        ("Drag corner handle",       "Scale text (font size)"),
        ("Drag green circle handle", "Rotate text"),
        ("Right Click",              "Delete text under cursor"),
        ("Ctrl + C / Ctrl + V",      "Copy / paste selected text (+15 px offset)"),
        ("Arrow keys / Shift+Arrow", "Nudge selected text (1 px / 10 px)"),
        ("F4",                       "Edit text content"),
        ("Delete",                   "Remove selected text"),
        ("Escape",                   "Deselect"),
        ("V",                        "Return to previous mode"),
    ]),
    ("Hexside Tool – Place Mode", [
        ("Left Drag",  "Paint hexside edges"),
        ("Right Click","Delete hexside under cursor"),
        ("V",          "Switch to Select Mode"),
    ]),
    ("Hexside Tool – Falloff Mode", [
        ("Left Click/Drag", "Apply falloff gradient band"),
        ("Right Click",     "Remove falloff from hexside"),
        ("V",               "Switch to Select Mode"),
    ]),
    ("Hexside Tool – Teeth Mode", [
        ("Left Click/Drag", "Place teeth along hex edges"),
        ("Right Click",     "Remove teeth from hexside"),
        ("V",               "Switch to Select Mode"),
    ]),
    ("Hexside Tool – Select Mode", [
        ("Left Click",               "Select hexside"),
        ("Drag control point",       "Move control point / endpoint"),
        ("Right Click",              "Delete hexside under cursor"),
        ("Delete",                   "Remove selected hexside"),
        ("Escape",                   "Deselect"),
        ("V",                        "Return to previous mode"),
    ]),
    ("Border Tool – Place Mode", [
        ("Left Drag",   "Paint border edges"),
        ("Right Click", "Delete border under cursor"),
        ("V",           "Switch to Select Mode"),
    ]),
    ("Border Tool – Select Mode", [
        ("Left Click",  "Select border"),
        ("Right Click", "Delete border under cursor"),
        ("Delete",      "Remove selected border"),
        ("Escape",      "Deselect"),
        ("V",           "Return to previous mode"),
    ]),
    ("Path Tool (Center) – Place Mode", [
        ("Left Drag",   "Paint center-to-center paths"),
        ("Right Click", "Delete path under cursor"),
        ("V",           "Switch to Select Mode"),
    ]),
    ("Path Tool (Center) – Select Mode", [
        ("Left Click",         "Select path"),
        ("Drag control point", "Move control point / endpoint"),
        ("Right Click",        "Delete path under cursor"),
        ("Delete",             "Remove selected path"),
        ("Escape",             "Deselect"),
        ("V",                  "Return to previous mode"),
    ]),
    ("Freeform Path Tool – Draw Mode", [
        ("Left Drag",                    "Draw freeform path"),
        ("Shift + Left Click",           "Add waypoint to straight-line polyline"),
        ("Hold Shift during Left Drag",  "Pause sampling and extend the current stroke with a straight-line segment to the cursor until Shift is released"),
        ("Left Click (during polyline)", "Add final point and commit polyline"),
        ("Enter / Return",               "Commit pending polyline"),
        ("Escape (during polyline)",     "Cancel pending polyline"),
        ("Right Click (during polyline)","Cancel pending polyline"),
        ("Right Click",                  "Delete path under cursor"),
        ("Ctrl + release",               "Invert 'Snap to endpoints' for this stroke"),
        ("V",                            "Switch to Select Mode"),
    ]),
    ("Freeform Path Tool – Select Mode", [
        ("Left Click",                "Select path"),
        ("Drag waypoint",             "Move waypoint"),
        ("Right Click",               "Delete path under cursor"),
        ("Ctrl + C / Ctrl + V",       "Copy / paste selected path (+15 px offset)"),
        ("Arrow keys / Shift+Arrow",  "Nudge whole path (1 px / 10 px)"),
        ("Delete",                    "Remove selected path"),
        ("Escape",                    "Deselect"),
        ("V",                         "Return to previous mode"),
    ]),
    ("Blueprint Tool – Hex Mode", [
        ("Left Click",                "Toggle hex mark in current colour"),
        ("Left Drag",                 "Paint-in hexes with the current colour"),
        ("Right Click",               "Clear the hex mark under the cursor"),
        ("V",                         "Switch to Select Mode"),
    ]),
    ("Blueprint Tool – Freeform Mode", [
        ("Left Drag",                 "Draw a freeform path"),
        ("Right Click",               "Delete path under cursor"),
        ("V",                         "Switch to Select Mode"),
    ]),
    ("Blueprint Tool – Text Mode", [
        ("Left Click",                "Open a text prompt + place the label"),
        ("Right Click",               "Delete text under cursor"),
        ("V",                         "Switch to Select Mode"),
    ]),
    ("Blueprint Tool – Select Mode", [
        ("Left Click",                "Select text or path (text takes priority)"),
        ("Left Drag",                 "Move the selected text / path"),
        ("Double Click (text)",       "Edit text content"),
        ("Right Click",               "Delete text / path / marked hex under cursor"),
        ("Arrow keys / Shift+Arrow",  "Nudge selection (1 px / 10 px)"),
        ("Delete",                    "Remove selection"),
        ("Escape",                    "Deselect"),
        ("V",                         "Return to previous mode"),
    ]),
    ("Shape Tool – Draw Mode", [
        ("Left Drag",        "Draw filled shape (freehand)"),
        ("Enter / Return",   "Commit current freehand stroke"),
        ("Right Click",      "Delete shape under cursor"),
        ("Escape",           "Cancel current stroke"),
        ("V",                "Switch to Select Mode"),
    ]),
    ("Shape Tool – Select Mode", [
        ("Left Click",               "Select shape"),
        ("Drag body",                "Move shape"),
        ("Right Click",              "Delete shape under cursor"),
        ("Ctrl + C / Ctrl + V",      "Copy / paste selected shape (+15 px offset)"),
        ("Arrow keys / Shift+Arrow", "Nudge selected shape (1 px / 10 px)"),
        ("Delete",                   "Remove selected shape"),
        ("Escape",                   "Deselect"),
        ("V",                        "Return to previous mode"),
    ]),
    ("Polygon Tool – Draw Mode", [
        ("Left Drag",                 "Draw shape"),
        ("Shift + Drag (rect)",       "Constrain to a square"),
        ("Shift + Drag (ellipse)",    "Constrain to a circle"),
        ("Shift + Drag (line)",       "Snap to 15° angle increments"),
        ("Enter / Return",            "Commit current in-progress draw"),
        ("Escape",                    "Cancel current freehand drawing"),
        ("Right Click",               "Delete shape under cursor"),
        ("V",                         "Switch to Select Mode"),
    ]),
    ("Polygon Tool – Select Mode", [
        ("Left Click",               "Select object"),
        ("Drag body",                "Move object"),
        ("Drag corner handle",       "Resize object"),
        ("Drag green circle handle", "Rotate object"),
        ("Right Click",              "Delete object under cursor"),
        ("Ctrl + C",                 "Copy selected object"),
        ("Ctrl + V",                 "Paste copied object (+15 px offset)"),
        ("Arrow keys / Shift+Arrow", "Nudge selected object (1 px / 10 px)"),
        ("Delete",                   "Remove selected object"),
        ("Escape",                   "Deselect"),
        ("V",                        "Return to previous mode"),
    ]),
    ("Draw Tool", [
        ("Left Drag",                     "Paint brush stroke"),
        ("Shift + Left Click",            "Draw straight line from last stroke endpoint"),
        ("Hold Shift during Left Drag",   "Pause stamping and extend the current stroke with a straight-line brush segment to the cursor until Shift is released"),
        ("Ctrl + Left Drag (up / down)",  "Adjust brush size"),
        ("Alt + Left Drag (up / down)",   "Adjust brush hardness"),
        ("Shift + Left Drag (up / down)", "Adjust brush flow"),
        ("[  /  ]",                       "Shrink / grow brush size (Shift = larger step)"),
        ("E",                             "Toggle draw / erase mode"),
    ]),
    ("Draw Tool – Scatter Mode", [
        ("Left Click",  "Add point to lasso / hex-select / path region"),
        ("Left Drag",   "Append points continuously to the region"),
        ("Right Click", "Remove last point from the region"),
        ("Enter",       "Commit: paint brush stamps across the region"),
        ("Escape",      "Discard the staged region"),
    ]),
    ("Draw Tool – Fill Mode", [
        ("Left Click",  "Flood-fill the active channel's mask under cursor"),
        ("Right Click", "Flood-erase the active channel's mask under cursor"),
    ]),
    ("Edit Image Dialog – Navigation", [
        ("Scroll Wheel",                  "Zoom in / out"),
        ("Right-click Drag",              "Pan the canvas"),
    ]),
    ("Edit Image Dialog – Paint Brush / Eraser", [
        ("Left Click / Drag",             "Paint or erase pixels"),
        ("Ctrl + Left Drag (up / down)",  "Adjust brush size"),
        ("Ctrl+Z",                        "Undo last operation"),
    ]),
    ("Edit Image Dialog – Overlays", [
        ("Show Grid checkbox",            "Toggle hex grid overlay on the image"),
        ("Show Layers checkbox",          "Toggle composite of all other visible layers"),
        ("Opacity sliders",               "Adjust overlay transparency (0–100%)"),
    ]),
]


def _make_key_label(text: str) -> QLabel:
    lbl = QLabel(text)
    font = QFont("Consolas", 9)
    lbl.setFont(font)
    lbl.setStyleSheet("border: 1px solid palette(mid); border-radius: 3px; padding: 1px 5px;")
    lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return lbl


def _make_desc_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    return lbl


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts & Mouse Gestures")
        self.setMinimumWidth(620)
        self.resize(680, 700)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root_layout.addWidget(scroll)

        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(4, 4, 4, 4)
        container_layout.setSpacing(10)
        scroll.setWidget(container)

        for section_title, rows in _SECTIONS:
            group = QGroupBox(section_title)
            gl = QGridLayout(group)
            gl.setContentsMargins(8, 6, 8, 6)
            gl.setHorizontalSpacing(12)
            gl.setVerticalSpacing(4)
            gl.setColumnStretch(0, 0)
            gl.setColumnStretch(1, 1)
            for row_idx, (shortcut, description) in enumerate(rows):
                gl.addWidget(_make_key_label(shortcut),  row_idx, 0)
                gl.addWidget(_make_desc_label(description), row_idx, 1)
            container_layout.addWidget(group)

        container_layout.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root_layout.addWidget(buttons)
