"""Startup dialog — shown ONCE on app launch.

Lets the user pick between three entry points instead of immediately
loading the former 11-layer "test template".  Each choice has a big
button with a hand-drawn hex-grid preview so the purpose is obvious at
a glance.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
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
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


# Choice IDs returned via ``selected_choice``.
CHOICE_NEW = "new"
CHOICE_OPEN = "open"
CHOICE_TEMPLATE = "template"


# -------- Hex-preview helpers --------------------------------------------

_PREVIEW_W = 180
_PREVIEW_H = 110


def _flat_hex_corners(cx: float, cy: float, r: float) -> list[QPointF]:
    """Return the 6 corners of a FLAT-TOP hex centred at (cx, cy)."""
    pts: list[QPointF] = []
    for i in range(6):
        angle = math.radians(60.0 * i)
        pts.append(QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return pts


def _hex_grid_positions(cols: int, rows: int, r: float, x0: float, y0: float):
    """Yield (cx, cy) centres of a flat-top hex grid, offset rows shifted."""
    dx = r * 1.5
    dy = r * math.sqrt(3)
    for row in range(rows):
        for col in range(cols):
            cx = x0 + col * dx
            cy = y0 + row * dy + (dy * 0.5 if col % 2 == 1 else 0.0)
            yield cx, cy


def _render_preview_pixmap(variant: str) -> QPixmap:
    """Return a 180×110 QPixmap drawing a small hex grid with content
    appropriate for the chosen variant.

    * ``"new"``      — empty hexes with just the outline (a blank map).
    * ``"open"``     — mixed-colour hexes + a diagonal path line, to
                       suggest a prior project with lots of content.
    * ``"template"`` — all-green hexes with the Classic Ground_Open
                       colour, matching the former startup template.
    """
    pm = QPixmap(_PREVIEW_W, _PREVIEW_H)
    pm.fill(QColor("#2b2b2b"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    r = 14
    outline = QPen(QColor("#555"), 1.2)

    # Center the hex grid inside the pixmap by probing its bounding box
    # with a trial x0/y0, then shifting so the drawing is pixel-centred.
    # The trial origin is (0, 0); we collect every corner, compute the
    # min/max, then shift so the grid centre lands at the pixmap centre.
    trial_cells = list(_hex_grid_positions(4, 3, r, 0.0, 0.0))
    all_corners = []
    for cx, cy in trial_cells:
        all_corners.extend(_flat_hex_corners(cx, cy, r))
    xs = [p_.x() for p_ in all_corners]
    ys = [p_.y() for p_ in all_corners]
    grid_min_x, grid_max_x = min(xs), max(xs)
    grid_min_y, grid_max_y = min(ys), max(ys)
    x0 = (_PREVIEW_W - (grid_max_x - grid_min_x)) * 0.5 - grid_min_x
    y0 = (_PREVIEW_H - (grid_max_y - grid_min_y)) * 0.5 - grid_min_y

    # Collect the (cx, cy) once so we can reference specific hexes below.
    cells = list(_hex_grid_positions(4, 3, r, x0, y0))

    if variant == "new":
        # Empty outlined hexes with a light fill.
        p.setPen(outline)
        p.setBrush(QColor("#f4f4ee"))
        for cx, cy in cells:
            p.drawPolygon(QPolygonF(_flat_hex_corners(cx, cy, r)))
    elif variant == "open":
        # Mixed terrain-ish palette + one diagonal path to hint at a
        # saved project with lots of content.
        palette = [
            "#94ae5c", "#c88256", "#5ad7e2", "#dccd7b",
            "#94ae5c", "#52622e", "#94ae5c", "#c88256",
            "#94ae5c", "#94ae5c", "#94ae5c", "#5ad7e2",
        ]
        p.setPen(outline)
        for (cx, cy), colour in zip(cells, palette):
            p.setBrush(QColor(colour))
            p.drawPolygon(QPolygonF(_flat_hex_corners(cx, cy, r)))
        # Diagonal "path" across a few hex centres.
        if len(cells) >= 8:
            path = QPainterPath()
            path.moveTo(cells[0][0], cells[0][1])
            path.lineTo(cells[5][0], cells[5][1])
            path.lineTo(cells[10][0], cells[10][1])
            p.setPen(QPen(QColor("#444"), 3.0, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        # One hexside on the top-left group (thick dark border).
        if len(cells) >= 2:
            c0 = _flat_hex_corners(cells[1][0], cells[1][1], r)
            p.setPen(QPen(QColor("#222"), 2.5))
            p.drawLine(c0[2], c0[3])
    else:  # template
        p.setPen(outline)
        p.setBrush(QColor("#c3d89b"))
        for cx, cy in cells:
            p.drawPolygon(QPolygonF(_flat_hex_corners(cx, cy, r)))

    p.end()
    return pm


# -------- Dialog -----------------------------------------------------------


class StartupDialog(QDialog):
    """Modal dialog shown once at launch when no project is loaded.

    Call ``exec()``; then read ``selected_choice`` which is one of
    ``CHOICE_NEW`` / ``CHOICE_OPEN`` / ``CHOICE_TEMPLATE``, or ``None``
    when the user closed the dialog without picking.
    """

    def __init__(
        self,
        app_version: str,
        parent=None,
        *,
        has_loaded_project: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Wargame Map Tool")
        self.setModal(True)
        # Just big enough for the three big tiles side-by-side.  No stretch
        # below — the dialog hugs its content height so there is no empty
        # band under the buttons.
        self.setMinimumWidth(720)

        self.selected_choice: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        header = QLabel(f"Wargame Map Tool {app_version}")
        head_font = QFont()
        head_font.setPointSize(16)
        head_font.setBold(True)
        header.setFont(head_font)
        header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(header)

        subtitle = QLabel("How would you like to start?")
        sub_font = QFont()
        sub_font.setPointSize(10)
        subtitle.setFont(sub_font)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color: #aaa;")
        root.addWidget(subtitle)

        row = QHBoxLayout()
        row.setSpacing(16)
        row.addStretch(1)
        row.addWidget(self._build_choice_button(
            CHOICE_NEW,
            "Start New Project",
            "Open the New Map dialog to pick grid size, hex size and style.",
            "new",
        ))
        row.addWidget(self._build_choice_button(
            CHOICE_OPEN,
            "Load User Project",
            "Open a .hexmap file you already saved.",
            "open",
        ))
        row.addWidget(self._build_choice_button(
            CHOICE_TEMPLATE,
            "Load Test Template",
            "Open a sample map with one of each layers — ready to experiment with.",
            "template",
        ))
        row.addStretch(1)
        root.addLayout(row)

        # Close link — dismiss without picking.  Text swaps on whether a
        # project is currently loaded: "keep empty project" (startup
        # path) vs. "keep current project" (File > Show Startup Dialog
        # from inside the app) so the user knows which fallback kicks
        # in.
        close_label = (
            "Close (keep current project)"
            if has_loaded_project
            else "Close (keep empty project)"
        )
        close_btn = QToolButton()
        close_btn.setText(close_label)
        close_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setAutoRaise(True)
        close_btn.setStyleSheet(
            "QToolButton { color: #aaa; background: transparent; "
            "border: none; padding: 2px 6px; text-decoration: underline; }"
            "QToolButton:hover { color: #00aaff; }"
        )
        close_btn.clicked.connect(self.reject)
        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_row.addWidget(close_btn)
        close_row.addStretch(1)
        root.addLayout(close_row)

    def _build_choice_button(
        self, choice_id: str, label: str, tooltip: str, variant: str,
    ) -> QWidget:
        """Build one of the three big choice tiles — a QToolButton with
        a hex-grid preview icon on top and the label underneath."""
        btn = QToolButton()
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        btn.setIcon(QIcon(_render_preview_pixmap(variant)))
        btn.setIconSize(QSize(_PREVIEW_W, _PREVIEW_H))
        btn.setText(label)
        btn.setToolTip(tooltip)
        # Fixed size so the icon + label land in the EXACT geometric
        # centre of the button — QToolButton horizontally centres icon
        # and text inside its content rect, so the only way to make them
        # look visually centred is to keep the content rect snug around
        # the preview pixmap.
        btn.setFixedSize(_PREVIEW_W + 24, _PREVIEW_H + 52)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        f = QFont()
        f.setPointSize(10)
        f.setBold(True)
        btn.setFont(f)
        btn.setStyleSheet(
            "QToolButton { "
            "  border: 1px solid #555;"
            "  border-radius: 6px;"
            "  padding: 10px;"
            "  background-color: #3a3a3a;"
            "  color: #e8e8e8;"
            "} "
            "QToolButton:hover { "
            "  border: 1px solid #00aaff;"
            "  background-color: #404656;"
            "}"
        )
        btn.clicked.connect(lambda: self._pick(choice_id))
        return btn

    def _pick(self, choice: str) -> None:
        self.selected_choice = choice
        self.accept()
