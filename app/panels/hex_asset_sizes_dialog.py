"""Dialog for assigning per-asset base scale + variance in Hex Mode.

Each row in the left list represents one asset (from the active single
asset or the Randomize pool).  The right side shows a live preview of
one project hex at exact grid settings with the currently-selected
asset rendered inside, so the user has a direct visual relation
between the asset size and the hex.
"""

from __future__ import annotations

import os
from typing import Dict, List, Tuple

from PySide6.QtCore import Qt, QPointF, QRectF, QSize
from PySide6.QtGui import (
    QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from app.hex.hex_math import FLAT_TOP, Hex, Layout, hex_corners


_DEFAULT_SCALE = 1.0
_DEFAULT_VAR_PCT = 0.0
_PREVIEW_PX = 280  # square preview canvas size (screen pixels)


def _asset_label_from_path(path: str) -> str:
    name = os.path.basename(path)
    stem, _ext = os.path.splitext(name)
    return stem or path


def _load_pixmap(path: str) -> QPixmap | None:
    if not path:
        return None
    pm = QPixmap(path)
    if pm.isNull():
        return None
    return pm


class _HexAssetPreview(QWidget):
    """Draws one hex at the project's size+orientation with the selected
    asset rendered inside at the current scale.  No zoom / pan — fits
    the hex to the widget.  Uses the live base-scale + variance so the
    user sees the range (min / typical / max) at a glance."""

    def __init__(
        self, parent: QWidget,
        layout: Layout,
        canvas_bg: QColor | None = None,
    ) -> None:
        super().__init__(parent)
        self._layout = layout
        self._canvas_bg = QColor(canvas_bg) if canvas_bg else QColor("#2b2b2b")
        self._asset_pixmap: QPixmap | None = None
        self._base_scale: float = 1.0
        self._var_minus_pct: float = 0.0
        self._var_plus_pct: float = 0.0
        # Per-colour cache of the tinted silhouette pixmap, invalidated
        # whenever the active asset changes.
        self._tint_cache: dict[tuple, QPixmap] = {}
        self.setFixedSize(_PREVIEW_PX, _PREVIEW_PX)

    def set_asset(self, pm: QPixmap | None) -> None:
        self._asset_pixmap = pm
        self._tint_cache.clear()
        self.update()

    def _tinted_pixmap(self, color: QColor) -> QPixmap | None:
        """Return a cached silhouette of the current asset recoloured
        with ``color``.  Uses alpha-channel preserving SourceIn blend —
        transparent regions stay transparent, opaque pixels become the
        tint colour.  Returns None when no asset is set."""
        pm = self._asset_pixmap
        if pm is None or pm.isNull():
            return None
        key = (color.red(), color.green(), color.blue(), color.alpha())
        if key in self._tint_cache:
            return self._tint_cache[key]
        tinted = QPixmap(pm.size())
        tinted.fill(Qt.GlobalColor.transparent)
        p = QPainter(tinted)
        p.drawPixmap(0, 0, pm)
        p.setCompositionMode(
            QPainter.CompositionMode.CompositionMode_SourceIn,
        )
        p.fillRect(tinted.rect(), color)
        p.end()
        self._tint_cache[key] = tinted
        return tinted

    def set_sizes(
        self, base_scale: float,
        var_minus_pct: float, var_plus_pct: float,
    ) -> None:
        self._base_scale = max(0.01, float(base_scale))
        self._var_minus_pct = max(0.0, float(var_minus_pct))
        self._var_plus_pct = max(0.0, float(var_plus_pct))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        painter.fillRect(self.rect(), self._canvas_bg)

        # Compute the hex polygon in widget coordinates.  Centre it in
        # the widget and scale so the hex (plus a small margin) fits.
        hex_w = self._layout.size_x * 2.0
        hex_h = self._layout.size_y * 2.0
        margin = 20.0
        avail_w = self.width() - 2 * margin
        avail_h = self.height() - 2 * margin
        fit_scale = min(avail_w / hex_w, avail_h / hex_h)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        painter.save()
        painter.translate(cx, cy)
        painter.scale(fit_scale, fit_scale)

        # Hex polygon at the origin using the project's layout.  We
        # temporarily translate the painter by (−origin.x, −origin.y)
        # so corner (q=0, r=0) computed via the real layout lands on
        # the widget's centre.
        origin_corners = hex_corners(self._layout, Hex(0, 0))
        # hex_corners returns world-coords of hex (0,0); hex_to_pixel
        # for (0,0) equals (layout.origin_x, layout.origin_y).  Shift
        # the corner coords so the hex is centred at (0, 0) here.
        ox = self._layout.origin_x
        oy = self._layout.origin_y
        poly = QPolygonF([
            QPointF(x - ox, y - oy) for x, y in origin_corners
        ])
        painter.setPen(QPen(QColor(200, 200, 200, 220), 1.5 / fit_scale))
        painter.setBrush(QColor(255, 255, 255, 20))
        painter.drawPolygon(poly)

        # Asset at centre with the current base scale.  Also draw a
        # faint "max-variance" outline to show the upper-bound size.
        if self._asset_pixmap is not None and not self._asset_pixmap.isNull():
            # Draw max-variance silhouette FIRST (biggest, in the back)
            # so the base asset sits on top of it and is always visible.
            if self._var_plus_pct > 0.0:
                upper = self._base_scale * (1.0 + self._var_plus_pct / 100.0)
                self._draw_asset_tint(
                    painter, upper, QColor(0, 180, 220), opacity=0.55,
                )
            # Base asset at full opacity in the middle layer.
            self._draw_asset(painter, self._base_scale, opacity=1.0)
            # Min-variance silhouette LAST (smallest, sits on top of
            # base so the tint stays visible even with opaque assets).
            if self._var_minus_pct > 0.0:
                lower = max(
                    0.01,
                    self._base_scale * (1.0 - self._var_minus_pct / 100.0),
                )
                self._draw_asset_tint(
                    painter, lower, QColor(220, 120, 0), opacity=0.75,
                )
        else:
            # Placeholder when no asset has been picked.
            painter.setPen(QColor(180, 180, 180, 180))
            painter.drawText(
                QRectF(-40, -8, 80, 16),
                int(Qt.AlignmentFlag.AlignCenter),
                "(no asset)",
            )

        painter.restore()

        # Legend
        if self._asset_pixmap is not None and not self._asset_pixmap.isNull():
            painter.setPen(QColor(220, 220, 220))
            painter.drawText(
                10, self.height() - 30, "Cyan silhouette = max variance",
            )
            painter.drawText(
                10, self.height() - 14, "Orange silhouette = min variance",
            )
        painter.end()

    def _draw_asset(self, painter: QPainter, scale: float, opacity: float) -> None:
        pm = self._asset_pixmap
        if pm is None or pm.isNull():
            return
        w = pm.width() * scale
        h = pm.height() * scale
        painter.save()
        painter.setOpacity(opacity)
        painter.drawPixmap(
            QRectF(-w / 2.0, -h / 2.0, w, h),
            pm,
            QRectF(0, 0, pm.width(), pm.height()),
        )
        painter.restore()

    def _draw_asset_tint(
        self, painter: QPainter, scale: float, color: QColor,
        opacity: float = 0.6,
    ) -> None:
        """Draw a tinted silhouette of the asset at the given scale.
        Replaces the old bounding-box outline so the user sees what the
        min/max asset actually looks like at that size."""
        tinted = self._tinted_pixmap(color)
        if tinted is None or tinted.isNull():
            return
        w = tinted.width() * scale
        h = tinted.height() * scale
        painter.save()
        painter.setOpacity(opacity)
        painter.drawPixmap(
            QRectF(-w / 2.0, -h / 2.0, w, h),
            tinted,
            QRectF(0, 0, tinted.width(), tinted.height()),
        )
        painter.restore()


class HexAssetSizesDialog(QDialog):
    """Modal dialog.  Returns per-asset sizes and roles after accept:

      * ``result_sizes()`` → dict[path -> (base, var_minus_pct, var_plus_pct)]
      * ``result_roles()`` → dict[path -> "base"|"addition"|"both"]

    Asymmetric +/− variance lets the user bias the random roll (e.g.
    mostly shrink, rarely grow).  Per-asset role controls which "slot"
    of the per-hex count the asset is eligible for."""

    ROLES = (("Base", "base"), ("Addition", "addition"), ("Both", "both"))
    DEFAULT_ROLE = "both"

    def __init__(
        self,
        parent: QWidget | None,
        asset_paths: List[str],
        existing: Dict[str, Tuple[float, float, float]],
        layout: Layout | None = None,
        canvas_bg: QColor | None = None,
        default_base_scale: float = _DEFAULT_SCALE,
        existing_roles: Dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Per-Asset Sizes — Hex Mode")
        self.setModal(True)

        # Pick up the project's grid layout from the main window if not
        # supplied — the dialog is normally opened from asset_options
        # which doesn't pass a layout explicitly.
        if layout is None:
            layout = self._infer_layout_from_parent(parent)
        self._layout: Layout = layout
        self._default_base_scale: float = max(0.05, float(default_base_scale))

        # State: {path -> (base, var_minus_pct, var_plus_pct)}.  Legacy
        # 2-tuple entries (base, var_pct) are migrated to symmetric
        # variance on load so projects don't lose data when the dialog
        # format evolves.  Unlisted assets fall back to the tool's live
        # placement_scale (default_base_scale) so the dialog respects
        # what the user has set in the Scale group.
        self._state: Dict[str, Tuple[float, float, float]] = {}
        for p in asset_paths:
            entry = existing.get(p)
            if entry is None:
                base, vm, vp = (
                    self._default_base_scale,
                    _DEFAULT_VAR_PCT, _DEFAULT_VAR_PCT,
                )
            elif len(entry) == 2:
                base, var = entry
                vm, vp = float(var), float(var)
            else:
                base, vm, vp = entry[0], entry[1], entry[2]
            self._state[p] = (float(base), float(vm), float(vp))

        # Per-asset role state.  {path -> "base" | "addition" | "both"}.
        self._roles: Dict[str, str] = {}
        existing_roles = existing_roles or {}
        for p in asset_paths:
            self._roles[p] = str(existing_roles.get(p, self.DEFAULT_ROLE))

        # Build the UI: left = asset list + per-row spins, right =
        # live preview synced to the selected row.
        root = QHBoxLayout(self)

        left = QVBoxLayout()
        left.addWidget(QLabel("Assets:"))
        self._list = QListWidget()
        self._list.setMinimumWidth(280)
        self._list.setMinimumHeight(260)
        for p in asset_paths:
            item = QListWidgetItem(self._format_item_label(p))
            item.setData(Qt.ItemDataRole.UserRole, p)
            thumb = _load_pixmap(p)
            if thumb is not None:
                item.setIcon(thumb.scaled(
                    32, 32,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
            self._list.addItem(item)
        self._list.currentRowChanged.connect(self._on_row_changed)
        left.addWidget(self._list, 1)

        # Per-asset spins live on the right pane with the preview, but
        # we also expose quick buttons to apply "all same" / "reset".
        bulk_row = QHBoxLayout()
        reset_btn = QPushButton("Reset Row")
        reset_btn.setToolTip(
            "Reset the selected row's scale to 1.0× and variance to 0 %."
        )
        reset_btn.clicked.connect(self._on_reset_row)
        bulk_row.addWidget(reset_btn)
        apply_all_btn = QPushButton("Apply to All")
        apply_all_btn.setToolTip(
            "Copy the current row's scale + variance onto every other "
            "asset in the list."
        )
        apply_all_btn.clicked.connect(self._on_apply_all)
        bulk_row.addWidget(apply_all_btn)
        left.addLayout(bulk_row)

        root.addLayout(left, 0)

        right = QVBoxLayout()
        right.addWidget(QLabel("Preview (hex at project scale):"))
        self._preview = _HexAssetPreview(self, self._layout, canvas_bg)
        right.addWidget(self._preview, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        sizes_box = QGroupBox("Selected Asset")
        _sb_layout = QVBoxLayout(sizes_box)

        # Base Scale — slider (0.05×..10.0× stored as int 5..1000) + spin.
        self._scale_slider, self._scale_spin = self._make_scale_row(
            _sb_layout, "Base Scale:", _DEFAULT_SCALE,
            self._on_scale_slider, self._on_scale_spin,
        )

        # Variance − (how much SMALLER the random roll may go, in % of base).
        self._var_minus_slider, self._var_minus_spin = self._make_var_row(
            _sb_layout, "Variance −:", _DEFAULT_VAR_PCT,
            self._on_var_minus_slider, self._on_var_minus_spin,
        )

        # Variance + (how much LARGER the random roll may go, in % of base).
        self._var_plus_slider, self._var_plus_spin = self._make_var_row(
            _sb_layout, "Variance +:", _DEFAULT_VAR_PCT,
            self._on_var_plus_slider, self._on_var_plus_spin,
        )

        self._range_hint = QLabel()
        self._range_hint.setWordWrap(True)
        self._range_hint.setStyleSheet("color: #666; font-size: 11px;")
        _sb_layout.addWidget(self._range_hint)

        # Role row: Base / Addition / Both — controls which count-slot
        # this asset is eligible for at placement time.
        role_row = QHBoxLayout()
        role_row.addWidget(QLabel("Role:"))
        self._role_group = QButtonGroup(self)
        self._role_group.setExclusive(True)
        self._role_buttons: dict[str, QPushButton] = {}
        for idx, (label, role_id) in enumerate(self.ROLES):
            btn = QPushButton(label)
            btn.setCheckable(True)
            if role_id == "base":
                btn.setToolTip(
                    "Asset is eligible ONLY for the fixed 'Assets per "
                    "Hex' slots (never spawned by the +N variance)."
                )
            elif role_id == "addition":
                btn.setToolTip(
                    "Asset is eligible ONLY for the +N variance extras "
                    "(never counts toward the fixed base count)."
                )
            else:
                btn.setToolTip(
                    "Asset is eligible for BOTH slots — treated normally."
                )
            btn.clicked.connect(
                lambda _c, r=role_id: self._on_role_clicked(r),
            )
            self._role_group.addButton(btn, idx)
            self._role_buttons[role_id] = btn
            role_row.addWidget(btn)
        _sb_layout.addLayout(role_row)

        role_hint = QLabel(
            "Empty role pools produce fewer assets (no cross-role "
            "fallback)."
        )
        role_hint.setWordWrap(True)
        role_hint.setStyleSheet("color: #666; font-size: 11px;")
        _sb_layout.addWidget(role_hint)

        right.addWidget(sizes_box)
        right.addStretch(1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        right.addWidget(btns)

        root.addLayout(right, 1)

        # Pick the first row as default selection.
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    # ------------------------------------------------------------------

    @staticmethod
    def _infer_layout_from_parent(parent: QWidget | None) -> Layout:
        """Walk up the parent chain to find the MainWindow and read
        project.grid_config.layout.  Falls back to a sensible default."""
        w = parent
        while w is not None:
            if hasattr(w, "_project") and getattr(w, "_project", None) is not None:
                try:
                    return w._project.grid_config.layout
                except Exception:
                    break
            w = w.parent()
        # Default: flat-top hex, size 40.
        return Layout(FLAT_TOP, 40.0, 40.0, 0.0, 0.0)

    def result_sizes(self) -> Dict[str, Tuple[float, float, float]]:
        """Return the finalised
        {path -> (base, var_minus_pct, var_plus_pct)} dict."""
        return dict(self._state)

    def result_roles(self) -> Dict[str, str]:
        """Return the finalised {path -> 'base'|'addition'|'both'} dict."""
        return dict(self._roles)

    # ------------------------------------------------------------------

    @staticmethod
    def _role_short(role: str) -> str:
        return {"base": "B", "addition": "A", "both": "B+A"}.get(role, "B+A")

    def _format_item_label(self, path: str) -> str:
        role = self._roles.get(path, self.DEFAULT_ROLE)
        return f"{_asset_label_from_path(path)}   [{self._role_short(role)}]"

    def _refresh_current_item_label(self) -> None:
        path = self._current_path()
        if path is None:
            return
        item = self._list.currentItem()
        if item is None:
            return
        item.setText(self._format_item_label(path))

    # ------------------------------------------------------------------
    # Row builders
    # ------------------------------------------------------------------

    @staticmethod
    def _make_scale_row(
        parent_layout, label_text: str, initial: float,
        slider_cb, spin_cb,
    ):
        row = QHBoxLayout()
        row.addWidget(QLabel(label_text))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(5, 1000)  # stores scale × 100 — 0.05× .. 10.0×
        slider.setValue(int(round(initial * 100)))
        slider.setToolTip("Base scale multiplier (0.05× .. 10.0×)")
        slider.valueChanged.connect(slider_cb)
        row.addWidget(slider, 1)
        spin = QDoubleSpinBox()
        spin.setRange(0.05, 10.0)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setSuffix("×")
        spin.setValue(initial)
        spin.valueChanged.connect(spin_cb)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return slider, spin

    @staticmethod
    def _make_var_row(
        parent_layout, label_text: str, initial: float,
        slider_cb, spin_cb,
    ):
        row = QHBoxLayout()
        row.addWidget(QLabel(label_text))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 90)  # 0 % .. 90 %
        slider.setValue(int(round(initial)))
        slider.setToolTip("Variance in percent of base scale (0 % .. 90 %)")
        slider.valueChanged.connect(slider_cb)
        row.addWidget(slider, 1)
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 90.0)
        spin.setSingleStep(5.0)
        spin.setDecimals(1)
        spin.setSuffix(" %")
        spin.setValue(initial)
        spin.valueChanged.connect(spin_cb)
        row.addWidget(spin)
        parent_layout.addLayout(row)
        return slider, spin

    # ------------------------------------------------------------------
    # Row / spin / button handlers
    # ------------------------------------------------------------------

    def _current_path(self) -> str | None:
        item = self._list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _current_entry(self) -> Tuple[float, float, float]:
        path = self._current_path()
        if path is None:
            return (_DEFAULT_SCALE, _DEFAULT_VAR_PCT, _DEFAULT_VAR_PCT)
        return self._state.get(
            path, (_DEFAULT_SCALE, _DEFAULT_VAR_PCT, _DEFAULT_VAR_PCT),
        )

    def _sync_widgets_to_entry(
        self, base: float, vm: float, vp: float,
    ) -> None:
        for w in (
            self._scale_slider, self._scale_spin,
            self._var_minus_slider, self._var_minus_spin,
            self._var_plus_slider, self._var_plus_spin,
        ):
            w.blockSignals(True)
        self._scale_slider.setValue(int(round(base * 100)))
        self._scale_spin.setValue(base)
        self._var_minus_slider.setValue(int(round(vm)))
        self._var_minus_spin.setValue(vm)
        self._var_plus_slider.setValue(int(round(vp)))
        self._var_plus_spin.setValue(vp)
        for w in (
            self._scale_slider, self._scale_spin,
            self._var_minus_slider, self._var_minus_spin,
            self._var_plus_slider, self._var_plus_spin,
        ):
            w.blockSignals(False)
        self._preview.set_sizes(base, vm, vp)
        # Live range hint: show the effective [min×, max×] range so the
        # user sees that Variance −/+ work RELATIVE to the current Base
        # Scale slider value (multiplicative, not absolute).
        lo = max(0.01, base * (1.0 - vm / 100.0))
        hi = base * (1.0 + vp / 100.0)
        if vm == 0.0 and vp == 0.0:
            self._range_hint.setText(
                f"Fixed scale: {base:.2f}×   (no variance — every "
                "stamp uses the Base Scale)"
            )
        else:
            self._range_hint.setText(
                f"Rolls uniformly in [{lo:.2f}× … {hi:.2f}×]   "
                f"(base {base:.2f}×  −{vm:.0f} %  +{vp:.0f} %)"
            )

    def _on_row_changed(self, _row: int) -> None:
        path = self._current_path()
        if path is None:
            return
        base, vm, vp = self._current_entry()
        self._preview.set_asset(_load_pixmap(path))
        self._sync_widgets_to_entry(base, vm, vp)
        # Sync the role-toggle to this row's state.
        role = self._roles.get(path, self.DEFAULT_ROLE)
        btn = self._role_buttons.get(role)
        if btn is not None:
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)

    def _on_role_clicked(self, role_id: str) -> None:
        path = self._current_path()
        if path is None:
            return
        self._roles[path] = role_id
        self._refresh_current_item_label()

    # ---- Base scale ----

    def _on_scale_slider(self, val: int) -> None:
        self._apply_scale_change(float(val) / 100.0)

    def _on_scale_spin(self, val: float) -> None:
        self._apply_scale_change(float(val))

    def _apply_scale_change(self, base: float) -> None:
        path = self._current_path()
        if path is None:
            return
        _b, vm, vp = self._current_entry()
        self._state[path] = (float(base), float(vm), float(vp))
        self._sync_widgets_to_entry(base, vm, vp)

    # ---- Variance − ----

    def _on_var_minus_slider(self, val: int) -> None:
        self._apply_var_minus_change(float(val))

    def _on_var_minus_spin(self, val: float) -> None:
        self._apply_var_minus_change(float(val))

    def _apply_var_minus_change(self, vm: float) -> None:
        path = self._current_path()
        if path is None:
            return
        base, _vm, vp = self._current_entry()
        self._state[path] = (float(base), float(vm), float(vp))
        self._sync_widgets_to_entry(base, vm, vp)

    # ---- Variance + ----

    def _on_var_plus_slider(self, val: int) -> None:
        self._apply_var_plus_change(float(val))

    def _on_var_plus_spin(self, val: float) -> None:
        self._apply_var_plus_change(float(val))

    def _apply_var_plus_change(self, vp: float) -> None:
        path = self._current_path()
        if path is None:
            return
        base, vm, _vp = self._current_entry()
        self._state[path] = (float(base), float(vm), float(vp))
        self._sync_widgets_to_entry(base, vm, vp)

    # ---- Bulk buttons ----

    def _on_reset_row(self) -> None:
        path = self._current_path()
        if path is None:
            return
        self._state[path] = (
            self._default_base_scale, _DEFAULT_VAR_PCT, _DEFAULT_VAR_PCT,
        )
        self._roles[path] = self.DEFAULT_ROLE
        self._sync_widgets_to_entry(
            self._default_base_scale, _DEFAULT_VAR_PCT, _DEFAULT_VAR_PCT,
        )
        btn = self._role_buttons.get(self.DEFAULT_ROLE)
        if btn is not None:
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)
        self._refresh_current_item_label()

    def _on_apply_all(self) -> None:
        path = self._current_path()
        if path is None:
            return
        base, vm, vp = self._current_entry()
        role = self._roles.get(path, self.DEFAULT_ROLE)
        for p in list(self._state.keys()):
            self._state[p] = (float(base), float(vm), float(vp))
            self._roles[p] = role
        # Refresh ALL list labels so the role suffixes update at once.
        for i in range(self._list.count()):
            item = self._list.item(i)
            p = item.data(Qt.ItemDataRole.UserRole)
            item.setText(self._format_item_label(p))
