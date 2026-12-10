# WargameMapTool - Hotkeys & Mouse Actions

## Global (all tools)

| Input | Action |
|---|---|
| B | Switch to Background Tool |
| F | Switch to Fill Tool |
| A | Switch to Asset Tool |
| T | Switch to Text Tool |
| H | Switch to Hexside Tool |
| O | Switch to Border Tool |
| P | Switch to Path (Center) Tool |
| R | Switch to Path (Freeform) Tool |
| S | Switch to Sketch Tool |
| G | Switch to Shape Tool |
| Mouse Wheel | Zoom (towards cursor) |
| Middle Mouse Button | Pan |
| Right-click + Drag | Pan (5px drag threshold) |
| Ctrl+0 | Zoom to Fit |
| Ctrl+Z | Undo |
| Ctrl+Y | Redo |
| Ctrl+N | New Project |
| Ctrl+O | Open Project |
| Ctrl+S | Save |
| Ctrl+Shift+S | Save As |
| Ctrl+Shift+E | Export Dialog |
| Ctrl+D | Toggle Center Dots visibility |
| Ctrl+K | Toggle Coordinates visibility |
| Ctrl+G | Toggle Grid visibility |
| Ctrl+M | Toggle Minimap visibility |
| Ctrl+, | Map Settings Dialog |
| Ctrl+E | Toggle Visible GFX (Shadow, Bevel, Structure) |
| Ctrl+Shift+Q | Toggle Render Quality (Performance / Quality) |
| Ctrl+Shift+L | Toggle Sharp Lines |
| Ctrl+Shift+W | Toggle Draw Mask Quality (1× / 2×) |
| Ctrl+Shift+B | Toggle Edge Bleeding Quality |
| Ctrl+Shift+D | Cycle Cache Rebuild Delay |
| Ctrl+Shift+Z | Cycle Zoom Settle Delay |

---

## Background Tool

### Image Mode

| Input | Action |
|---|---|
| Left-click + Drag | Move background image (when unlocked) |

### Define Hexgrid Mode (button-activated)

| Input | Action |
|---|---|
| Left-click on image (×3) | Pick 3 hex corner points; after the 3rd click, the image is auto-scaled and shifted so its hex size matches the app's grid and the clicked hex center snaps to the nearest grid hex center. |
| Escape | Cancel picking without changing the image. |

The circumscribed circle of the 3 clicked points determines the hex center and radius on the image. The 3 points can be any hex corners (adjacent or opposite); collinear points are rejected with a warning. The operation is undoable via Ctrl+Z.

**Snap image hex to map** (checkbox in Hexgrid group): when enabled, dragging the image no longer moves it freely — on mouse release the image is shifted (by less than one hex) so its stored hex-anchor pixel lands on the nearest map hex center. Requires **Define Hexgrid** first (the anchor pixel is set during that step). No vertical/horizontal drift: only the sub-hex correction is applied. Warning is shown if the image's hex orientation (flat vs pointy) differs from the map's.

### Erase Mode

| Input | Action |
|---|---|
| Left Drag | Erase pixels (paint transparent); erased areas shown in red |
| Shift + Left Drag | Restore erased pixels (paint backup back); green cursor |
| Ctrl + Left Drag (up/down) | Adjust erase brush size |

Tool Options: Mode (Image/Erase), Load Image, Cut at Edges, Edit Image, Eraser (Size slider, Restore Image), Zoom slider, Opacity slider, Lock Position & Zoom, Reset Position, Align Corner, Copy/Paste Transform.

---

## Fill Tool

### All Modes (Hex / Dot Color / Coord Color / Hex Edge / Stipple / Grunge)

| Input | Action |
|---|---|
| Left-click | Place fill in current mode (Grunge: single hex only, no radius) |
| Left-click + Drag | Fill multiple hexes (1 undo step) |
| Right-click (short) | Clear fill in current mode |

**Grunge mode** (HexDraw "Automatic Boundaries"): paints an inset contour that merges with adjacent hexes of the exact same colour (RGBA) or texture (texture_id). Rendered on top of the normal Hex fill. Sliders (slider + spin for each):
- Distance (edge inset), In Shift (2-of-3 corner pull), Out Shift (1-of-3 corner push), Points (intermediate samples per edge), Jitter (stable seeded perturbation)
- Outline: enable + Color/Texture + Scale/Rotation sliders (texture) + Line width slider

Tool Options:
- **Mode combo**: Hex Fill, Dot Color, Texture, Hex Edge, Grunge
- **Color group** (Hex Fill / Dot Color / Hex Edge): Color picker + Palette (Save/Del, color grid, +Add/-Remove)
- **Texture group** (Texture mode): Game/Category/Search filter, thumbnail browser, Manager dialog, Zoom/Offset X/Offset Y/Rotation controls
- **Edge Width group** (Hex Edge mode): Width spinner (0.5-10mm) + preset buttons (0.5, 1, 2, 3, 5), Outline checkbox + color picker + width spinner (0.1-5mm)

---

## Asset Tool

### Place Mode

| Input | Action |
|---|---|
| Left-click | Place asset at cursor (snaps to hex if enabled) |
| Right-click (short) | Delete asset under cursor |
| Ctrl (hold) | Freeze preview position |
| Ctrl + Left-click + Drag vertical | Adjust placement scale (up = bigger, down = smaller) |
| Ctrl release | Stops active scale drag |
| Alt (hold) | Freeze preview position |
| Alt + Left-click + Drag horizontal | Adjust placement rotation (1° per pixel) |
| Alt release | Stops active rotation drag |
| Escape | Cancel pending asset (clear selection) |

### Select Mode

| Input | Action |
|---|---|
| Left-click on asset | Select asset (handles appear) |
| Left-click + Drag on asset body | Move asset |
| Left-click + Drag on corner handle | Scale asset |
| Left-click + Drag on green circle | Rotate asset |
| Left-click on empty space | Deselect asset |
| Delete | Delete selected asset |
| Escape | Deselect asset |

### Rotation preset buttons (both modes)
- Click a rotation button (0°, 45°, 60°, 90°, etc.) to set placement rotation
- In Select Mode: also applies rotation to the currently selected asset

### Draw over Grid (per asset)
- Checkbox in Mode group. When enabled, the asset renders above the hex grid, coordinates and center dots (inside its footprint); layers above the asset layer still cover it.
- Place mode: sets default for new placements. Select mode: toggles the flag on the selected asset (undoable).

---

## Text Tool

### Place Mode

| Input | Action |
|---|---|
| Left-click | Place text at cursor position |
| Right-click (short) | Delete text under cursor |

### Select Mode

| Input | Action |
|---|---|
| Left-click on text | Select text (handles appear) |
| Left-click + Drag on text body | Move text |
| Left-click + Drag on corner handle | Scale text (changes font size) |
| Left-click + Drag on green circle | Rotate text |
| Left-click on empty space | Deselect text |
| Double-click on text | Edit text content (input dialog) |
| F2 | Edit selected text content (input dialog) |
| Delete | Delete selected text |
| Escape | Deselect text |

Tool Options:
- **Mode**: Place / Select toggle buttons
- **Text group**: Text input, Font family, Font size (1-200pt), Bold, Italic
- **Style group**: Color picker, Alignment (Left/Center/Right), Opacity slider, Rotation spinner + presets
- **Outline group**: Enable checkbox, Color picker, Width spinner (0.1-10mm)

---

## Hexside Tool

### Place Mode

| Input | Action |
|---|---|
| Left-click | Place hexside on nearest edge |
| Left-click + Drag | Place hexsides on multiple edges (1 undo step) |
| Right-click (short) | Delete hexside on nearest edge |

### Select Mode

| Input | Action |
|---|---|
| Left-click on hexside | Select hexside (control point handles appear) |
| Left-click + Drag on control point | Bend hexside (perpendicular offset) |
| Left-click on empty space | Deselect hexside |
| Delete | Delete selected hexside |
| Escape | Deselect hexside |

### Teeth Mode

| Input | Action |
|---|---|
| Left Click/Drag | Place triangular teeth along hex edges |
| Right Click | Remove teeth from a hexside |

Tool Options:
- **Mode**: Place / Falloff / Teeth / Select toggle buttons
- **Color group**: Color picker button
- **Width group**: Width spinner (0.5-20.0, step 0.5)
- **Outline group**: Enable checkbox, Color picker, Width spinner (0.5-10.0)
- **Shift group**: Slider + Spinner synced (-15.0 to +15.0), perpendicular displacement
- **Random group**: Enable checkbox, Amplitude spinner (0.5-10.0)

---

## Border Tool

### Place Mode

| Input | Action |
|---|---|
| Left-click | Place border on nearest edge |
| Left-click + Drag | Place borders on multiple edges (1 undo step) |
| Right-click (short) | Delete border on nearest edge |

### Select Mode

| Input | Action |
|---|---|
| Left-click on border | Select border |
| Left-click on empty space | Deselect border |
| Delete | Delete selected border |
| Escape | Deselect border |

Tool Options:
- **Presets**: Combo + preview + Expand sidebar + Load/Save/Delete
- **Mode**: Place / Select toggle buttons
- **Color group**: Color picker + Palette (color grid)
- **Width group**: Width spinner (0.5-40.0)
- **Line Type group**: Combo (Solid/Dotted/Lined), Element Size spinner, Gap Size spinner
- **Outline group**: Enable checkbox, Color picker, Width spinner (0.5-20.0)
- **Offset group**: Slider + Spinner synced (-15.0 to +15.0), perpendicular displacement

---

## Path Tool (Center-to-Center)

### Place Mode

| Input | Action |
|---|---|
| Left-click | Place path on nearest center-to-center link |
| Left-click + Drag | Place paths on multiple links (1 undo step) |
| Right-click (short) | Delete path on nearest link |

### Select Mode

| Input | Action |
|---|---|
| Left-click on path | Select path (control point handles appear) |
| Left-click + Drag on control point | Bend path (perpendicular offset) |
| Left-click on empty space | Deselect path |
| Delete | Delete selected path |
| Escape | Deselect path |

Tool Options:
- **Presets**: Combo + preview + Expand sidebar + Load/Save/Delete
- **Mode**: Place / Select toggle buttons
- **Color group**: Color picker + Palette (color grid, +Add/-Remove)
- **Width group**: Width spinner (0.5-40.0)
- **Opacity**: Opacity slider + spin (0-100%)
- **Draw on Bottom**: Checkbox — new paths are placed below existing paths
- **Line Type group**: Combo (Solid/Dashed/Dotted), Dash Length spinner, Gap Length spinner
- **Background Path group**: Enable checkbox, Color picker, Width spinner, Line Type combo + Dash/Gap spinners
- **Random group**: Enable checkbox, Amplitude slider+spin (0.0-10.0), Endpoint slider+spin (0.0-10.0)

---

## Path Tool (Freeform)

### Draw Mode

| Input | Action |
|---|---|
| Left-click + Drag | Draw freehand path (release to place) |
| Right-click (short) | Delete path under cursor |

### Select Mode

| Input | Action |
|---|---|
| Left-click on path | Select path (waypoint handles appear) |
| Left-click + Drag on waypoint | Move waypoint position |
| Left-click on empty space | Deselect path |
| Delete | Delete selected path |
| Escape | Deselect path |

Tool Options:
- **Presets**: Combo + preview + Expand sidebar + Load/Save/Delete
- **Mode**: Draw / Select toggle buttons
- **Smoothness group**: Slider + Spinner synced (0.00-1.00), controls Douglas-Peucker simplification
- **Color group**: Color picker + Palette (color grid, +Add/-Remove)
- **Width group**: Width spinner (0.5-40.0)
- **Opacity**: Opacity slider + spin (0-100%)
- **Draw on Bottom**: Checkbox — new paths are placed below existing paths
- **Line Type group**: Combo (Solid/Dashed/Dotted), Dash Length spinner, Gap Length spinner
- **Background Path group**: Enable checkbox, Color picker, Width spinner, Line Type combo + Dash/Gap spinners

---

## Sketch Tool

### Draw Mode

| Input | Action |
|---|---|
| Left-click + Drag | Draw shape (Line/Rect/Polygon/Ellipse: start to end; Freehand: collect points) |
| Right-click (short) | Delete sketch object under cursor |

### Select Mode

| Input | Action |
|---|---|
| Left-click on shape | Select shape (handles appear) |
| Left-click + Drag on shape body | Move shape |
| Left-click + Drag on corner handle | Resize shape |
| Left-click + Drag on green circle | Rotate shape |
| Left-click on empty space | Deselect shape |
| Delete | Delete selected shape |
| Escape | Deselect shape |

Tool Options:
- **Mode**: Draw / Select toggle buttons
- **Shape group**: Type combo (Line/Rectangle/Polygon/Ellipse/Freehand), Polygon Sides spinner (3-12), Close Path checkbox (freehand), Snap to Grid checkbox
- **Stroke group**: Color picker, Width slider+spinner (0.5-40.0)
- **Fill group**: Enable checkbox, Color picker, Opacity slider+spinner (0.0-1.0)
- **Shadow group**: Enable checkbox, Color picker, Opacity slider+spinner (0.0-1.0), Offset X/Y sliders (-50 to 50), Blur slider+spinner (0.0-30.0)
- **Rotation group**: Slider (0-359°) + spinner, Preset buttons (0°, 45°, 90°, 180°, 270°)

---

## Terrain Overview (Edit > Create Terrain Overview)

When the overview dialog is open and "Pick Hexes on Map" is active:

| Input | Action |
|---|---|
| Left-click on hex | Add hex as new slot |
| Right-click on selected hex | Remove that hex from selection |
| Escape | Stop picking (dialog reappears) |

Slot editor: Drag rows in the slot list to reorder. Buttons: Pair with Next (combine two adjacent single-hex slots into one), Split (break paired slot back into two), Move Up/Down, Remove.

Layout: Columns (1-10), Hex size (0.1×-4×, 1.0× = true map mm size), toggles for Labels / Descriptions / Slot numbers.

Page format: Native (single image sized to content) or A4 / A3 / US Letter / US Legal (multi-page, split at row boundaries). Orientation + margin. At hex size 1.0× the hex is at its real physical mm size — a warning appears if content overflows the page width.

Export: PDF (multi-page single file) or PNG (single file if Native, else one file per page: name_page01.png, name_page02.png, …).

Persistence: All slots, labels, descriptions and layout/page settings are saved in the .hexmap project file so the overview can be reopened and continued after restart.

---

## Shape Tool (G)

### Draw Mode

| Input | Action |
|---|---|
| Left-click + Drag | Draw freehand filled shape (release to close and place) |
| Right-click | Delete shape under cursor |
| Escape | Cancel current stroke |

### Select Mode

| Input | Action |
|---|---|
| Left-click on shape | Select shape (bounding box highlight appears) |
| Left-click + Drag on selected shape | Move shape |
| Left-click on empty space | Deselect shape |
| Delete | Delete selected shape |
| Escape | Deselect shape |

Tool Options:
- **Mode**: Draw / Select toggle buttons
- **Smoothness group**: Slider + Spinner synced (0.00-1.00), controls Douglas-Peucker simplification of freehand stroke
- **Opacity group**: Overall shape opacity (0-100%)
- **Fill group**: Paint Mode (Color/Texture), Color picker, Texture browser (Game/Category/Search filter, thumbnails, Zoom/Rotation, Manager, Expand sidebar), Fill Opacity slider (0-100%)
- **Outline group**: Enable checkbox, Paint Mode (Color/Texture), Color picker, Texture browser, Width slider+spinner (0.5-100.0)
