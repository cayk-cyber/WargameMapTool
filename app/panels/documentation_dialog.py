"""In-app documentation / wiki dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

# ---------------------------------------------------------------------------
# CSS applied to all pages
# ---------------------------------------------------------------------------
_CSS = """
body  { font-family: 'Segoe UI', sans-serif; font-size: 13px; margin: 10px 14px; }
h2    { font-size: 15px; margin-bottom: 2px; }
h3    { font-size: 13px; font-weight: bold; margin-top: 14px; margin-bottom: 3px; }
h4    { font-size: 12px; font-weight: bold; margin-top: 10px; margin-bottom: 2px; }
code  { font-family: Consolas, monospace; font-size: 12px; }
table { border-collapse: collapse; width: 100%; margin-top: 6px; }
th    { padding: 4px 8px; text-align: left; }
td    { padding: 3px 8px; vertical-align: top; }
ul    { margin-top: 3px; margin-bottom: 4px; padding-left: 18px; }
li    { margin-bottom: 2px; }
"""


def _page(title: str, body: str) -> str:
    return f"<h2>{title}</h2>{body}"


_DOCS: dict[str, str] = {}

# ═══════════════════════════════════════════════════════════════════════════
# GETTING STARTED
# ═══════════════════════════════════════════════════════════════════════════

_DOCS["overview"] = _page("Overview", """
<p><b>Wargame Map Tool</b> is a modular hex-map editor designed for
board-wargames.  Instead of rigid game-specific templates, every map
is built from a stack of independent <b>layers</b>, each edited with
its own tool.  You combine terrain fills, hexsides, borders, roads,
text labels, assets, freehand painting and anything else you need in
any order.</p>

<h3>Typical Workflow</h3>
<ol>
  <li>Create a new map via <b>File &gt; New</b> or open an existing
      <code>.hexmap</code> file.</li>
  <li>Add layers via the Layer Panel on the right.</li>
  <li>Select a layer — the matching tool and its options appear on
      the left; the Tool Preview above the Minimap shows a live sample.</li>
  <li>Paint on the canvas with the left mouse button; right-click to
      delete or erase.  Many object-based tools have a Select mode
      reached with <code>V</code>.</li>
  <li>The <b>cursor hover preview</b> is full-WYSIWYG everywhere —
      every tool's hover under the mouse mirrors the real rendering
      that the next click would produce, including dashed/dotted/hatched
      line styles, outlines, fill textures, opacity &amp; hardness
      overrides, random size &amp; rotation, bg/bg2 underlays, organic
      brush silhouettes etc.  No more guessing before you click.</li>
  <li>Save the project; export the map as PNG or PDF via <b>File
      &gt; Export</b>.</li>
</ol>

<h3>Key Concepts</h3>

<h4>Layers</h4>
<p>Layers are rendered bottom-to-top — the topmost layer in the panel
paints over everything below it.  Each layer has:</p>
<ul>
  <li><b>A type</b> — determines which tool edits it and which objects
      it stores.</li>
  <li><b>A visibility toggle</b> — show or hide without deleting.</li>
  <li><b>An opacity</b> — applied to the whole composited layer.</li>
  <li><b>An optional lock</b> — prevents accidental edits while still
      rendering.</li>
  <li><b>A name and optional colour tag</b>.</li>
</ul>
<p>Many layer types additionally carry <b>layer-level effects</b>
(Shadow, Bevel &amp; Emboss, Structure).  These are applied to the
combined composite of every object on that layer, not per object — see
the <b>Effects Reference</b> page.  You can stack several layers of the
same type to separate variants or effect groups.</p>

<h4>The Hex Grid</h4>
<p>The grid is the foundation every tool orients against.  You pick
Flat-Top or Pointy-Top orientation and the first-row offset
independently.  A <b>staggered edge</b> option adds one hex to every
other column (flat-top) or row (pointy-top) for the classic wargame
outline.  Optional extras: rectangular border with fillable margin,
megahex overlay, half-hex clipping for tileable prints, global lighting
tint plus film-grain overlay.</p>

<h4>Presets</h4>
<p>Hexside, Border, Path, Freeform Path, Text and Grid tools support
named presets.  A preset captures <b>every</b> tool parameter and the
layer-level effects — load it back with one click.  Built-in presets
ship with the app and are read-only; user presets live next to them
and can be renamed or deleted.</p>

<h4>Textures &amp; Brushes</h4>
<p>Textures, brushes, palettes and presets live in central libraries.
User-added items sit in <code>%APPDATA%\\WargameMapTool\\</code>;
built-ins ship with the app.  Changes in the Manager dialogs are
picked up by every tool without a restart.</p>

<h4>Undo</h4>
<p>Every drawing operation pushes a single compound command, so one
<code>Ctrl+Z</code> reverts a full brushstroke or multi-hex drag fill.
Redo is <code>Ctrl+Y</code>.  The stack holds up to 20 steps.</p>

<h4>Save / Open / Export</h4>
<p>Projects are <code>.hexmap</code> JSON files that bundle the grid
configuration, every layer and every object.  Asset/texture references
are stored as stable ids (built-ins) or project-relative paths (user
files).  Export is a separate operation that always renders at
maximum quality regardless of the live-view performance settings.</p>
""")

_DOCS["new_map"] = _page("New Map Dialog", """
<p>Opens via <b>File &gt; New</b> (creates a fresh project) or via
<b>Edit &gt; Map Settings</b> (edits the current map, with
grid-geometry fields locked so existing content isn't invalidated).  A
live preview on the right reflects every change; nothing is committed
until you press OK.</p>

<h3>Paper Format</h3>
<p>Dropdown that pre-fills Columns / Rows so the grid fits a chosen
paper at the selected orientation and margin.  Useful when planning to
print at 1:1 scale.  Choose "Custom" to enter dimensions directly.</p>
<ul>
  <li><b>Format</b> — A3, A4, Letter, Legal, Custom.</li>
  <li><b>Orientation</b> — Portrait or Landscape.</li>
  <li><b>Margin</b> — Millimetres of white space kept around the grid
      when fitting to the paper.</li>
</ul>

<h3>Grid</h3>
<ul>
  <li><b>Hex Size</b> — Flat-to-flat distance of a single hex in world
      units.  All layer widths and brush sizes use the same world
      scale, so changing this rescales everything proportionally if
      you ever change it (not possible in Map Settings).</li>
  <li><b>Columns / Rows</b> — Grid dimensions.  In Map Settings mode,
      changing these resizes the map; existing content stays attached
      to the same visual hexes based on the Side anchor below.</li>
  <li><b>Orientation</b> — Flat-Top (hex points left-right, flat top
      and bottom) or Pointy-Top (hex points top-bottom, flat left and
      right).</li>
  <li><b>First Row</b> — Offset Up (odd column / row pushed half a hex
      up) or Offset Down (even column / row pushed half a hex down).
      Determines which column/row is pushed half a hex relative to its
      neighbours.</li>
  <li><b>Staggered edge</b> — Checkbox.  When on, every other column
      (flat-top) or row (pointy-top) gains one extra hex at its end,
      producing the classic wargame "brick-edge" outline:
      <ul>
        <li>Flat-Top + Offset Up → columns 1, 3, 5, … get the extra hex</li>
        <li>Flat-Top + Offset Down → columns 2, 4, 6, …</li>
        <li>Pointy-Top + Offset Up → rows 1, 3, 5, …</li>
        <li>Pointy-Top + Offset Down → rows 2, 4, 6, …</li>
      </ul>
  </li>
  <li><b>Column Side</b> (Map Settings only, flat-top) — Choose which
      side gets the added or removed columns on a width change: Right
      or Left.</li>
  <li><b>Row Side</b> (Map Settings only, pointy-top) — Same for the
      vertical dimension: Bottom or Top.</li>
  <li><b>Calculate Grid</b> button — Opens a helper dialog that
      computes missing dimensions from a known one (see Calculate Grid
      dialog).</li>
</ul>

<h3>Lines (Hex Grid Overlay)</h3>
<ul>
  <li><b>Style</b> — Full Lines (complete hex outlines) or Crossings
      Only (short tick marks at each hex corner, useful for sparse
      overlays).</li>
  <li><b>Line Width</b> — Thickness of the grid lines in world units.</li>
  <li><b>Edge Color</b> — Colour picker for the grid lines.</li>
  <li><b>Opacity</b> — Overall alpha of the grid overlay (0–100 %).
      0 % hides the grid entirely (equivalent to turning Show Grid
      off via the menu, if present).</li>
</ul>

<h3>Center Dots</h3>
<ul>
  <li><b>Show Center Dots</b> — Master toggle that draws a small dot
      at each hex centre.  Can also be toggled live via
      <b>View &gt; Show Center Dots</b> (<code>Ctrl+D</code>).  Fill
      layer "Dot Color" mode overrides the colour per hex.</li>
  <li><b>Dot Size</b> — Diameter of the centre dot in world units.</li>
  <li><b>Dot Color</b> — Default colour (Fill overrides take
      priority).</li>
  <li><b>Dot Outline</b> — Checkbox for a ring around each dot.
      Reveals <b>Outline Color</b> and <b>Outline Width</b>.</li>
  <li><b>Opacity</b> — Alpha of dots + outlines combined (0–100 %).</li>
</ul>

<h3>Coordinates</h3>
<ul>
  <li><b>Show Coordinates</b> — Master toggle for hex coordinate
      labels.  Toggle live via <b>View &gt; Show Coordinates</b>
      (<code>Ctrl+K</code>).  Fill "Coord Color" mode overrides the
      colour per hex.</li>
  <li><b>Format</b> — Numbering scheme:
      <ul>
        <li><b>Numeric</b> — "0203" style (column + row concatenated).</li>
        <li><b>Numeric.dot</b> — "02.03" with a dot separator.</li>
        <li><b>Letter</b> — Columns use letters A, B, C, …, Z, AA, AB
            (spreadsheet style).  Rows stay numeric.</li>
        <li><b>Letter-rep</b> — Same but repeated: A..Z, AA..ZZ,
            AAA..ZZZ.  Each letter repeated per group.</li>
        <li><b>Plain</b> — Rows only, no column prefix.  Useful for
            narrow strip maps.</li>
      </ul>
  </li>
  <li><b>Position</b> — Top or Bottom of the hex.</li>
  <li><b>Offset X / Y</b> — Pixel offset applied to the label after
      positioning.  Negative = left / up.</li>
  <li><b>Rotation</b> — Preset buttons: 0 / 90 / −90 / 180°.</li>
  <li><b>Font Scale</b> — Multiplier applied to the automatic font
      size (which is derived from the hex size).  1.0 = default.</li>
  <li><b>Start at 1</b> — Checkbox.  On: numbering starts at 1 instead
      of 0 (so the top-left hex becomes 0101 instead of 0000).</li>
  <li><b>Stroke</b> — Checkbox for an outline around every glyph.
      Reveals <b>Stroke Color</b> and <b>Stroke Width</b>.  Essential
      when labels sit on busy backgrounds.</li>
  <li><b>Opacity</b> — Alpha of labels (0–100 %).</li>
</ul>

<h3>Border (Rectangular Frame)</h3>
<ul>
  <li><b>Show Border</b> — Master toggle that draws a rectangular
      border around the hex area.  Mutually exclusive with Half
      Hexes.</li>
  <li><b>Border Margin</b> — Distance between the outer hex row /
      column and the border rectangle, in world units.</li>
  <li><b>Border Color</b> — Colour picker for the border line itself.</li>
  <li><b>Border Fill</b> group:
      <ul>
        <li><b>Fill Mode</b> — None, Color, or Texture.  Fills the
            margin zone between the hexes and the border.</li>
        <li><b>Color</b> — Picker (Color mode).</li>
        <li><b>Texture</b> — Thumbnail + Zoom slider (Texture mode).</li>
      </ul>
  </li>
</ul>

<h3>Half Hexes (tileable prints)</h3>
<p>Crops the outer ring to half-hexes for seamless tile prints on A4
grids.  Mutually exclusive with the Border option.  A single checkbox
drives this mode.</p>

<h3>Megahex Overlay</h3>
<p>Overlays a secondary hex grid at a larger scale on top of the main
grid.  Classic wargame "area maps" use this for operational zones.
Live toggle via <b>View &gt; Show Megahexes</b> (<code>Ctrl+G</code>).</p>
<ul>
  <li><b>Show Megahexes</b> — Master toggle.</li>
  <li><b>Radius</b> — Edge length of a megahex measured in regular
      hexes.  Radius 2 = a megahex covers 7 hexes (1 centre + 6
      neighbours).</li>
  <li><b>Mode</b> — <b>Hex Edges</b> draws the megahex outline along
      actual hex edges (jagged); <b>Geometric</b> draws a straight
      hexagonal outline (smooth).</li>
  <li><b>Color</b>, <b>Width</b> — Megahex line appearance.</li>
  <li><b>Offset Q / R</b> — Shifts the megahex grid origin in axial
      hex steps.</li>
  <li><b>Opacity</b> — Alpha of the megahex overlay.</li>
</ul>

<h3>Fill Color (New Map only)</h3>
<p>Initial per-hex fill applied to every hex on the first Fill layer of
the fresh project.  Pick a colour from the picker or leave the default
(transparent).  Only appears in New Map mode; not available when
editing an existing project.</p>
""")

_DOCS["navigation"] = _page("Canvas &amp; Navigation", """
<p>The central canvas shows the current map at the current zoom.
Zoom and pan are decoupled from drawing so you never paint while
navigating.</p>

<h3>Mouse</h3>
<table>
  <tr><th>Input</th><th>Action</th></tr>
  <tr><td>Mouse Wheel</td><td>Zoom in / out around the cursor
      position</td></tr>
  <tr><td>Middle Drag</td><td>Pan the view</td></tr>
  <tr><td>Space + Left Drag</td><td>Pan the view (alternative when a
      middle button is unavailable)</td></tr>
  <tr><td>Left Click / Drag</td><td>Tool-specific primary action
      (paint, place, select, drag…)</td></tr>
  <tr><td>Right Click</td><td>Tool-specific delete / erase action.
      In most Select modes it deletes the object under the cursor.</td></tr>
</table>

<h3>Keyboard</h3>
<table>
  <tr><th>Key</th><th>Action</th></tr>
  <tr><td><code>Ctrl + 0</code></td><td>Fit the map into the current
      window</td></tr>
  <tr><td><code>Ctrl + +</code></td><td>Zoom in one step</td></tr>
  <tr><td><code>Ctrl + −</code></td><td>Zoom out one step</td></tr>
  <tr><td><code>Ctrl + Z / Y</code></td><td>Undo / Redo</td></tr>
  <tr><td><code>Escape</code></td><td>Cancel the current interaction
      (abort placement, deselect, abort Define Hexgrid, abort pending
      polyline / freehand, …)</td></tr>
</table>

<p>Tool shortcuts (<code>B D F A T H O P R S G</code>) auto-activate
the matching layer type when such a layer exists — see the
<b>Shortcuts Cheat Sheet</b> for the full reference.</p>
""")

_DOCS["shortcuts_cheat"] = _page("Shortcuts Cheat Sheet", """
<p>Complete keyboard and mouse reference.  Also available via
<b>Help &gt; Shortcuts</b>.</p>

<h3>File &amp; Edit</h3>
<table>
<tr><td><code>Ctrl + N</code></td><td>New map</td></tr>
<tr><td><code>Ctrl + O</code></td><td>Open map</td></tr>
<tr><td><code>Ctrl + S</code></td><td>Save</td></tr>
<tr><td><code>Ctrl + Shift + S</code></td><td>Save As</td></tr>
<tr><td><code>Ctrl + Shift + E</code></td><td>Export</td></tr>
<tr><td><code>Ctrl + Alt + E</code></td><td>Export Project Bundle</td></tr>
<tr><td><code>Ctrl + Alt + O</code></td><td>Open Project Bundle</td></tr>
<tr><td><code>Ctrl + Z / Y</code></td><td>Undo / Redo</td></tr>
<tr><td><code>Ctrl + C / V</code></td><td>Copy / Paste selected object</td></tr>
<tr><td><code>Delete</code></td><td>Delete selected object</td></tr>
<tr><td><code>Ctrl + ,</code></td><td>Map Settings</td></tr>
<tr><td><code>Ctrl + P</code></td><td>Open Palette Editor</td></tr>
<tr><td><code>Ctrl + T</code></td><td>Open Texture Manager</td></tr>
<tr><td><code>Ctrl + Alt + T</code></td><td>Open Pattern Manager (Structure effect)</td></tr>
<tr><td><code>Ctrl + Shift + T</code></td><td>Create Terrain Overview</td></tr>
<tr><td><code>Ctrl + Shift + M</code></td><td>Create Random Map</td></tr>
<tr><td><code>Ctrl + Shift + C</code></td><td>Calculate Grid helper</td></tr>
<tr><td><code>Ctrl + Shift + R</code></td><td>Render Active Layer to Image</td></tr>
<tr><td><code>Ctrl + Alt + M</code></td><td>Open Preset Manager</td></tr>
<tr><td><code>Ctrl + Shift + P</code></td><td>Performance Dialog</td></tr>
<tr><td><code>Ctrl + Shift + D</code></td><td>Cycle Cache Rebuild Delay</td></tr>
<tr><td><code>Ctrl + Shift + Z</code></td><td>Cycle Zoom Settle Delay</td></tr>
<tr><td><code>Ctrl + Shift + N</code></td><td>Cycle Pan Settle Delay</td></tr>
<tr><td><code>F10</code></td><td>Toggle Performance HUD (per-frame + per-layer timing)</td></tr>
<tr><td><code>Ctrl + Shift + H</code></td><td>Toggle "Show mouse-hover previews"</td></tr>
<tr><td><code>Ctrl + Alt + G</code></td><td>Cycle Fill Placement mode (Quality → Grunge only → Performance)</td></tr>
<tr><td><code>Ctrl + Alt + B</code></td><td>Toggle Border Placement mode (Quality ↔ Performance)</td></tr>
<tr><td><code>Ctrl + Alt + H</code></td><td>Toggle Hexside Placement mode (Quality ↔ Performance)</td></tr>
<tr><td><code>Ctrl + Alt + P</code></td><td>Toggle Path (Center) Placement mode (Quality ↔ Performance)</td></tr>
<tr><td><code>Ctrl + Shift + A</code></td><td>Toggle Autosave on / off</td></tr>
</table>

<h3>View</h3>
<table>
<tr><td><code>Ctrl + 0</code></td><td>Fit map to window</td></tr>
<tr><td><code>Ctrl + Shift + I / O</code></td><td>Zoom in / out</td></tr>
<tr><td><code>Ctrl + Shift + G</code></td><td>Show Grid</td></tr>
<tr><td><code>Ctrl + D</code></td><td>Show Center Dots</td></tr>
<tr><td><code>Ctrl + K</code></td><td>Show Coordinates</td></tr>
<tr><td><code>Ctrl + G</code></td><td>Show Megahexes</td></tr>
<tr><td><code>Ctrl + M</code></td><td>Show Minimap</td></tr>
<tr><td><code>Ctrl + Shift + V</code></td><td>Show Tool Preview</td></tr>
<tr><td><code>Ctrl + B</code></td><td>Set Background Color</td></tr>
<tr><td><code>Ctrl + L</code></td><td>Global Lighting</td></tr>
</table>

<h3>Help</h3>
<table>
<tr><td><code>F1</code></td><td>Shortcuts</td></tr>
<tr><td><code>F2</code></td><td>Documentation</td></tr>
</table>

<h3>Tools (auto-switches to existing layer)</h3>
<table>
<tr><td><code>B</code></td><td>Image (Background) layer</td></tr>
<tr><td><code>D</code></td><td>Draw layer</td></tr>
<tr><td><code>F</code></td><td>Fill layer</td></tr>
<tr><td><code>A</code></td><td>Asset layer</td></tr>
<tr><td><code>T</code></td><td>Text layer</td></tr>
<tr><td><code>H</code></td><td>Hexside layer</td></tr>
<tr><td><code>O</code></td><td>Border layer</td></tr>
<tr><td><code>P</code></td><td>Path (Center-to-Center)</td></tr>
<tr><td><code>R</code></td><td>Path (Freeform)</td></tr>
<tr><td><code>S</code></td><td>Polygon layer</td></tr>
<tr><td><code>G</code></td><td>Shape layer</td></tr>
</table>

<h3>Object-based tools (Select mode)</h3>
<p>Applies to Asset, Text, Polygon, Shape, Hexside, Border, Path
Center, Freeform Path.</p>
<table>
<tr><td><code>V</code></td><td>Toggle Select Mode</td></tr>
<tr><td><code>Arrow keys</code></td><td>Nudge selected object</td></tr>
<tr><td><code>Shift + Arrow</code></td><td>Nudge in larger steps</td></tr>
<tr><td><code>Ctrl + C / V</code></td><td>Copy / paste the selection</td></tr>
<tr><td><code>Right Click</code></td><td>Delete object under cursor</td></tr>
<tr><td><code>Enter / Return</code></td><td>Commit in-progress object
    (Polygon, Shape, Freeform polyline)</td></tr>
</table>

<h3>Tool-specific</h3>
<table>
<tr><td><code>[</code> / <code>]</code></td><td>Shrink / grow brush
    radius (Fill, Draw, Asset Erase, Background Erase).  Shift for
    a larger step.</td></tr>
<tr><td><code>Ctrl + Left Drag</code></td><td>Resize brush — vertical
    drag (Draw)</td></tr>
<tr><td><code>Alt + Left Drag</code></td><td>Rotate brush — horizontal
    drag, 1° per pixel (Draw).  Ignored while Random Rotation is on.</td></tr>
<tr><td><code>Ctrl + Alt + Left Drag</code></td><td>Adjust hardness —
    vertical drag (Draw).  Moved here from plain Alt so the Alt
    modifier is free for the rotation gesture.</td></tr>
<tr><td><code>Shift + Left Drag</code></td><td>Adjust flow (Draw)</td></tr>
<tr><td><code>Shift + Drag</code> (Polygon)</td><td>Constrain to
    square / circle / 15° angles</td></tr>
<tr><td><code>Shift + Click</code> (Freeform)</td><td>Add waypoint to
    straight-line polyline</td></tr>
<tr><td><code>Ctrl + release</code> (Freeform)</td><td>Invert "Snap
    to endpoints" for this stroke</td></tr>
<tr><td><code>E</code></td><td>Toggle Erase mode (Asset,
    Background)</td></tr>
</table>
""")

_DOCS["common_effects"] = _page("Effects Reference (Shadow / Bevel / Structure)", """
<p>Every layer that supports layer-level effects uses the same groups
with identical parameters.  This page documents each parameter once so
the individual layer pages can stay focused.</p>

<h3>Shadow group</h3>
<p>Drop or inner shadow applied to the composited layer.  Rendered in
an offscreen buffer and composited behind (Outer) or inside (Inner) the
layer content.</p>
<ul>
  <li><b>Enable Shadow</b> — Master checkbox.  All other parameters
      below are disabled while this is off.</li>
  <li><b>Type</b> — Combo:
      <ul>
        <li><b>Outer</b> — Classic drop shadow.  Expands outward from
            the layer's silhouette.</li>
        <li><b>Inner</b> — Carved shadow inside the silhouette.
            Produces an engraved look.</li>
      </ul>
  </li>
  <li><b>Color</b> — Picker for the shadow colour.  Default black.</li>
  <li><b>Opacity</b> — Alpha of the shadow (0.0–1.0).  Use the slider
      for coarse control or the spinbox for exact values.</li>
  <li><b>Angle</b> — Direction (0–360°) in which the shadow is offset
      from the layer.  0° = right, 90° = up (screen-space).</li>
  <li><b>Distance</b> — How far the shadow is pushed in the Angle
      direction, in world units.  Set to 0 for a centred glow.</li>
  <li><b>Spread</b> — Pre-blur erosion / dilation (0–100 %).  Positive
      values expand the shadow mask before blurring, giving a harder
      edge.  Useful when distance is small and you still want a solid
      halo.</li>
  <li><b>Size</b> — Blur radius in world units (0–50).  0 = sharp
      shadow (no blur), higher = softer.</li>
</ul>

<h3>Bevel &amp; Emboss group</h3>
<p>Simulated 3-D lighting on the layer silhouette.  Produces a
highlight along the lit edges and a shadow along the dark edges.</p>
<ul>
  <li><b>Enable Bevel</b> — Master checkbox.</li>
  <li><b>Type</b> — Combo:
      <ul>
        <li><b>Inner</b> — Highlights inside the silhouette (default,
            raised look).</li>
        <li><b>Outer</b> — Highlights outside the silhouette (recessed
            look, like a stamped border).</li>
      </ul>
  </li>
  <li><b>Angle</b> — Light-source direction (0–360°).  Same convention
      as Shadow angle.</li>
  <li><b>Size</b> — Width of the bevel ramp in world units.  Wider =
      softer, more gradual highlight / shadow transition.</li>
  <li><b>Depth</b> — Strength of the bevel (0.0–1.0).  1.0 = full
      highlight / shadow opacity.</li>
  <li><b>Highlight Color</b> — Colour of the lit side of the bevel.
      Default white.</li>
  <li><b>Highlight Opacity</b> — Alpha of the highlight (0.0–1.0).</li>
  <li><b>Shadow Color</b> — Colour of the dark side.  Default black.</li>
  <li><b>Shadow Opacity</b> — Alpha of the shadow side (0.0–1.0).</li>
</ul>

<h4>Structure (pattern-based bump map)</h4>
<p>Sub-group inside Bevel &amp; Emboss.  Uses a grayscale <b>Pattern</b>
as a bump / height map to modulate the bevel, giving the layer a
textured surface instead of a flat lit shape.</p>

<p><b>Patterns are a dedicated library</b>, separate from Textures.
Managed via <b>Edit &gt; Edit Patterns…</b> (the Pattern Manager
dialog).  Keeping Structure on its own catalog has two benefits:
you can't accidentally pick a colour tile as a height map, and the
Structure picker stays a short, flat list instead of hundreds of
textures.  Built-in: the <b>Walls</b> pattern ships with the app.
Import your own greyscale PNGs via the Pattern Manager.</p>

<ul>
  <li><b>Enable Structure</b> — Master checkbox.  Only takes effect
      when Bevel is also enabled; the Bevel angle drives the structure
      lighting direction.</li>
  <li><b>Pattern</b> — Combo of available patterns (from the Pattern
      library).  The pattern's luminance becomes the bump height
      (bright = raised, dark = sunken; invert to swap).</li>
  <li><b>Scale</b> — Scale factor for pattern tiling (0.1–10.0).
      Small = larger pattern; large = fine detail.  <b>Zoom-stable:</b>
      the pattern size is interpreted in world coordinates, so zooming
      in / out scales the pattern WITH the map.</li>
  <li><b>Depth</b> — How strongly the pattern modulates the bevel
      lighting (0–100).</li>
  <li><b>Invert</b> — Checkbox that inverts the bump map so valleys
      become ridges and vice versa.</li>
</ul>

<h3>Outline interaction</h3>
<p>Several layers also expose a <b>Draw Outline Above Shadow / Bevel</b>
checkbox in their Outline group.  When on, the outline is drawn last so
Shadow and Bevel never blur or desaturate it.  Use this to keep crisp
contour lines visible on top of soft effects.</p>

<h3>Performance</h3>
<p>Effects are relatively expensive.  Live-view quality is controlled
by the <b>Graphic effects</b> and related toggles in the Performance
dialog.  Export always renders at full quality regardless.</p>
""")

_DOCS["common_building_blocks"] = _page("Common Tool-Options Patterns", """
<p>Most tool-options panels reuse the same sub-groups.  Once you've
learned one, the others feel familiar.  Each layer page lists only its
tool-specific widgets and refers back here for the shared idioms.</p>

<h3>Presets group</h3>
<ul>
  <li><b>Preset preview strip</b> — Mini-render of the currently
      selected preset at the top of the group.  Reflects every
      parameter including the layer-level effects.</li>
  <li><b>Preset combo</b> — Dropdown of all available presets
      (built-in + user).</li>
  <li><b>Load</b> button — Applies the selected preset to the tool
      and the active layer (effects too).  Undoable.</li>
  <li><b>Save</b> button — Captures the current tool settings and
      layer effects into a new preset or overwrites an existing one.
      Prompts for the name.</li>
  <li><b>Del</b> button — Deletes the selected preset.  Disabled for
      built-in presets.</li>
  <li><b>Expand</b> button — Opens a sidebar listing every preset
      with a larger rendered preview.  Click any card to apply.</li>
</ul>

<h3>Paint Mode subgroup</h3>
<p>Two mutually exclusive buttons that choose between <b>Color</b> and
<b>Texture</b> mode.  Swaps the sub-groups below so only the controls
relevant to the active mode are visible.</p>

<h3>Color subgroup</h3>
<ul>
  <li><b>Colour picker button</b> — Big colour button at the top of
      the sub-group.  Click to open the system colour dialog.</li>
  <li><b>Palette combo</b> — Dropdown of palettes.  Changing it
      rebuilds the swatch grid below.</li>
  <li><b>Manager…</b> button — Shortcut to the Palette Editor.</li>
  <li><b>Swatch grid</b> — Buttons showing each colour of the current
      palette.  The colour name sits beneath the swatch.  Click to
      apply.</li>
</ul>

<h3>Texture subgroup</h3>
<ul>
  <li><b>Game combo</b> — Filter by game association (e.g. ASL, Next
      War, OST, or built-in).</li>
  <li><b>Category combo</b> — Filter by category (woods, grass,
      water, …).</li>
  <li><b>Search</b> field — Filter by name.</li>
  <li><b>Thumbnail grid</b> — Textures matching the filters.
      Double-click any thumbnail for a native-resolution preview
      window.</li>
  <li><b>Manager…</b> button — Shortcut to the Texture Manager.</li>
  <li><b>Expand</b> button — Opens a wider sidebar with the same
      filters and a bigger grid.</li>
  <li><b>Zoom slider / spinbox</b> — Scale of the texture tile.</li>
  <li><b>Rotation slider / spinbox</b> — Rotation of the texture tile
      in degrees.  Quick-rotation buttons: 0 / 60 / 90 / 120 / 180 /
      270°.</li>
  <li><b>Offset X / Y sliders</b> — Shift the texture tile pattern
      horizontally / vertically (−500…+500 px).  Useful for aligning
      the pattern across multiple hexes.</li>
</ul>

<h3>Outline subgroup</h3>
<ul>
  <li><b>Enable Outline</b> checkbox.</li>
  <li><b>Paint Mode</b> — Some outlines are colour-only, others
      support Color + Texture (like Hexside, Fill Grunge, Draw).</li>
  <li><b>Color</b> (Color mode) — Colour picker + palette + swatch
      grid as in the main Color subgroup.</li>
  <li><b>Texture</b> (Texture mode) — Texture grid + Zoom +
      Rotation.</li>
  <li><b>Width</b> — Outline thickness in world units.</li>
  <li><b>Opacity</b> — Alpha of the outline (0.0–1.0).</li>
  <li><b>Draw Outline Above Shadow / Bevel</b> (where supported) —
      Renders the outline above the layer-level effects so it stays
      crisp even behind heavy shadows or bevels.</li>
</ul>
""")

# ═══════════════════════════════════════════════════════════════════════════
# MENUS
# ═══════════════════════════════════════════════════════════════════════════

_DOCS["menu_file"] = _page("File Menu", """
<ul>
  <li><b>New</b> (<code>Ctrl+N</code>) — Prompts to save unsaved
      changes, then opens the New Map dialog so you can configure the
      grid and other defaults for a fresh project.</li>
  <li><b>Open…</b> (<code>Ctrl+O</code>) — Load a <code>.hexmap</code>
      project.  A loading-progress dialog appears while the map is
      being parsed and rebuilt.</li>
  <li><b>Recent Files</b> — Sub-menu of the last projects opened.
      Click to reopen one directly (also prompts to save changes
      first).</li>
  <li><b>Save</b> (<code>Ctrl+S</code>) — Writes to the current project
      file.  Atomic save: writes to a temp file and renames, so an
      interrupted save never corrupts your work.  Prompts for a path
      on first save.</li>
  <li><b>Save As…</b> (<code>Ctrl+Shift+S</code>) — Save to a new
      path.  The new path becomes the current project path.</li>
  <li><b>Export…</b> (<code>Ctrl+Shift+E</code>) — Opens the Export
      dialog for PNG or PDF output.  Always uses the highest-quality
      render settings.</li>
  <li><b>Project Bundle</b> — Submenu:
      <ul>
        <li><b>Export…</b> (<code>Ctrl+Alt+E</code>) — Writes a portable
            <code>.hexmap-bundle</code> ZIP that contains the project
            JSON PLUS every user-side asset the map references:
            textures, brushes, palettes, every user preset (grid /
            hexside / border / path / text), user-asset PNGs and
            background images.  Built-in assets (shipped with the app)
            are NOT bundled — the recipient already has them.  Use this
            when sending a map to a collaborator so they can open it
            even on a bare install.</li>
        <li><b>Open…</b> (<code>Ctrl+Alt+O</code>) — Opens a
            <code>.hexmap-bundle</code>: shows a summary dialog with
            the bundle's content counts and a conflict-resolution
            choice ("Rename imported copies" / "Skip existing" /
            "Overwrite existing") for cases where a file of the same
            name already lives in your AppData.  Installs the assets
            and then loads the embedded project.  The newly-loaded map
            has no file path yet — Save prompts for a target
            location.</li>
      </ul>
  </li>
  <li><b>Autosave</b> — Sub-menu that sets an autosave interval.
      Writes a <code>.autosave</code> sibling file every N minutes.
      Choose "Off" to disable or a specific interval.
      <code>Ctrl+Shift+A</code> toggles between Off and the last
      non-zero interval with a toast.</li>
  <li><b>Exit</b> — Prompts to save unsaved changes, then closes the
      application.</li>
</ul>
""")

_DOCS["menu_edit"] = _page("Edit Menu", """
<ul>
  <li><b>Undo</b> (<code>Ctrl+Z</code>) — Reverts the last compound
      action (one <code>Ctrl+Z</code> undoes a whole brushstroke or
      multi-hex fill).  Stack holds up to 20 steps.</li>
  <li><b>Redo</b> (<code>Ctrl+Y</code>) — Re-apply the last undone
      action.</li>
  <li><b>Map Settings…</b> (<code>Ctrl+,</code>) — Opens the New Map
      dialog in Settings mode: grid geometry (Hex Size, Orientation,
      First Row) is locked, but Columns / Rows and every visual setting
      is editable.  Resizing columns / rows uses the Column Side / Row
      Side anchors to decide which side grows or shrinks; content stays
      attached to the same visual hexes.</li>
  <li><b>Edit Assets…</b> (<code>Ctrl+Shift+A</code>) — Opens the
      global Asset Manager: add new assets, rename, re-tag by Game /
      Category, delete.  Same dialog reached via the Asset tool's
      <b>Manager…</b> button.  Closing the dialog refreshes the Asset
      tool's picker so newly-added entries become selectable
      immediately.</li>
  <li><b>Palettes…</b> (<code>Ctrl+P</code>) — Opens the Palette
      Editor.</li>
  <li><b>Textures…</b> (<code>Ctrl+T</code>) — Opens the global
      Texture Manager.</li>
  <li><b>Create Terrain Overview…</b> (<code>Ctrl+Shift+T</code>) —
      Opens the Terrain Overview dialog for a labelled reference
      sheet of selected hexes.</li>
  <li><b>Create Random Map…</b> (<code>Ctrl+Shift+M</code>) — Opens
      the Random Map generator.</li>
  <li><b>Calculate Grid…</b> (<code>Ctrl+Shift+C</code>) — Helper to
      compute hex size / columns / rows from a chosen paper format.</li>
  <li><b>Render Active Layer to Image…</b>
      (<code>Ctrl+Shift+R</code>) — Writes only the active layer to a
      PNG at 1:1 world scale, with a transparent background and no
      grid overlay.</li>
</ul>
""")

_DOCS["menu_view"] = _page("View Menu", """
<ul>
  <li><b>Fit to Window</b> (<code>Ctrl+0</code>) — Reset zoom and pan
      so the whole map fits in the viewport.</li>
  <li><b>Zoom In</b> (<code>Ctrl+Shift+I</code>) — Step zoom in.</li>
  <li><b>Zoom Out</b> (<code>Ctrl+Shift+O</code>) — Step zoom out.</li>
  <li><b>Show Grid</b> (<code>Ctrl+Shift+G</code>) — Toggles the hex
      grid outline overlay.</li>
  <li><b>Show Center Dots</b> (<code>Ctrl+D</code>) — Toggles the
      grid-level centre markers.  Per-hex colour overrides from a
      Fill layer's Dot Color mode still apply.</li>
  <li><b>Show Coordinates</b> (<code>Ctrl+K</code>) — Toggles the
      grid-level coordinate labels.  Per-hex colour overrides from
      Fill's Coord Color mode apply.</li>
  <li><b>Show Megahexes</b> (<code>Ctrl+G</code>) — Toggles the
      megahex overlay configured in the Grid settings.</li>
  <li><b>Show Minimap</b> (<code>Ctrl+M</code>) — Toggles the small
      overview dock on the bottom-right.</li>
  <li><b>Show Tool Preview</b> (<code>Ctrl+Shift+V</code>) — Toggles
      the live tool preview above the Minimap.</li>
  <li><b>Set Background Color…</b> (<code>Ctrl+B</code>) — Colour
      picker for the canvas background (the area outside the hex grid).
      Saved with the project.</li>
  <li><b>Global Lighting…</b> (<code>Ctrl+L</code>) — Opens the Global
      Lighting dialog (map-wide tint + grain overlay with optional bake
      to a layer).</li>
  <li><b>Performance…</b> (<code>Ctrl+Shift+P</code>) — Opens the
      Performance dialog.  Toggles quality vs. speed for live editing
      only; export is unaffected.</li>
</ul>
""")

_DOCS["menu_help"] = _page("Help Menu", """
<ul>
  <li><b>Documentation</b> — Opens this dialog.  Each page in the
      left tree documents one part of the application in detail.</li>
  <li><b>Shortcuts</b> — Opens a compact keyboard-reference window.
      The same content is also available in the Shortcuts Cheat Sheet
      page of this documentation.</li>
  <li><b>About</b> — Dialog with the application logo, name, version
      number and copyright notice.  The <b>Debug…</b> button opens the
      bug log (see below).</li>
</ul>

<h3>Debug Log</h3>
<p>The application writes uncaught exceptions, stderr output and Qt
warnings to <code>%APPDATA%/WargameMapTool/bug_log.txt</code>.
Open <b>Help &gt; About &gt; Debug…</b> to view the log.  Buttons:
<b>Refresh</b> re-reads the file, <b>Copy to Clipboard</b> copies the
full contents (useful when reporting an issue), <b>Clear Log</b>
deletes it.  The file is automatically truncated once it exceeds
2 MB.</p>

<h3>Status-bar Memory + CPU Read-outs</h3>
<p>The right-hand side of the status bar shows two live resource
indicators, both refreshed every 5 seconds:</p>
<ul>
  <li><b>Mem: &lt;value&gt; MB</b> — current process working-set size
      (RAM held by the application plus the loaded project data).
      Spot runaway memory usage when loading large projects, baking
      heavy composites (Draw + Shadow/Bevel + Structure), or working
      with many assets.</li>
  <li><b>CPU: &lt;value&gt; %</b> — system-wide CPU usage across all
      logical cores, sampled via Windows <code>GetSystemTimes</code>.
      Note that this is system-wide, not just this application — it
      helps you tell "map is rendering slowly because my CPU is already
      busy with something else" apart from "map is rendering slowly
      because of its own paint load."</li>
</ul>
<p>Windows only — both labels show <code>n/a</code> if the ctypes
call fails.</p>
""")

# ═══════════════════════════════════════════════════════════════════════════
# UI PANELS
# ═══════════════════════════════════════════════════════════════════════════

_DOCS["panel_layers"] = _page("Layer Panel", """
<p>Right-dock panel listing every layer of the current map.  The
topmost item renders on top.  The panel is the hub for selection,
visibility, re-ordering, renaming, duplication and deletion.</p>

<h3>Per-layer controls</h3>
<ul>
  <li><b>Visibility checkbox</b> — Show or hide the layer.  Hidden
      layers are not rendered on the canvas and are not included in
      exports by default.</li>
  <li><b>Layer-type icon</b> — Single letter in a coloured square.
      See the letter legend below.</li>
  <li><b>Colour tag</b> — Optional thin coloured stripe shown next
      to the layer's row.  Set via right-click &gt; <b>Change color
      tag…</b>, clear via <b>Clear color tag</b>.  Serialized with
      the project (round-trips through save/load).</li>
  <li><b>Name label</b> — Double-click to rename inline.  Press Enter
      to commit or Escape to cancel.</li>
  <li><b>Opacity slider</b> — Layer-level transparency (0–100 %).
      Composited after effects.</li>
  <li><b>Lock icon</b> — Toggles edit-lock.  Locked layers still
      render but ignore mouse input, preventing accidental edits.</li>
  <li><b>Right-click menu</b>:
      <ul>
        <li><b>Rename</b> — Same as double-clicking the name.</li>
        <li><b>Adjust Colors…</b> — Opens the per-layer Hue /
            Saturation / Brightness / Contrast dialog.</li>
        <li><b>Change color tag…</b> — Opens the colour-picker and
            attaches a small coloured stripe next to the layer's row
            in the list.  Purely cosmetic — useful for grouping
            related layers visually (e.g. all terrain layers tagged
            green, all overlay text tagged red).  Saved with the
            project.</li>
        <li><b>Clear color tag</b> — Only visible when the layer
            already has a tag.  Removes the stripe.</li>
        <li><b>Render Layer to Image…</b> — Shortcut to writing the
            active layer out as a transparent PNG (same as
            <b>Edit &gt; Render Active Layer to Image</b>,
            <code>Ctrl+Shift+R</code>).</li>
      </ul>
  </li>
</ul>

<h3>Panel buttons</h3>
<ul>
  <li><b>Add layer</b> — Opens the <b>Add Layer</b> dialog.
      <ul>
        <li>Primary UI: a grid of large <b>thumbnail buttons</b>, one
            per layer type — click to select, <b>double-click</b> to
            select AND create immediately (skips the OK button).</li>
        <li><b>Name</b> text field — Optional custom layer name.
            Leaving it empty uses the type name as default.</li>
        <li>Secondary <b>drop-down</b> list of types, kept for
            keyboard-only workflows.  Stays in sync with the
            thumbnail selection.</li>
        <li>OK inserts the new layer above the currently selected
            layer and makes it active immediately.</li>
      </ul>
  </li>
  <li><b>Remove</b> — Deletes the active layer (undoable).</li>
  <li><b>Up / Down</b> — Reorders the active layer in the stack.</li>
</ul>

<h3>Layer type letters</h3>
<p>Each layer type shows a distinct letter icon:</p>
<ul>
  <li><b>B</b> — Image (Background)</li>
  <li><b>F</b> — Fill</li>
  <li><b>A</b> — Asset</li>
  <li><b>T</b> — Text</li>
  <li><b>H</b> — Hexside</li>
  <li><b>O</b> — Border</li>
  <li><b>P</b> — Path (Center-to-Center)</li>
  <li><b>R</b> — Freeform Path</li>
  <li><b>S</b> — Polygon</li>
  <li><b>G</b> — Shape</li>
  <li><b>D</b> — Draw</li>
</ul>

<p>Selecting a layer automatically activates the matching tool and
opens its options panel on the left.</p>
""")

_DOCS["panel_options"] = _page("Tool Options Panel", """
<p>Left-side dockable panel that shows the options of the currently
active tool, driven by the active layer.  Its contents change
automatically on layer switch.  The panel is scrollable — some tools
(Hexside, Path, Draw) have many groups that extend beyond the window
height.</p>

<p>The groups vary per tool but a core set of patterns repeats
everywhere; see the <b>Common Tool-Options Patterns</b> page for the
Presets, Paint Mode, Color, Texture and Outline sub-groups that most
tools share.</p>

<p>Layer-level effect groups (Shadow, Bevel &amp; Emboss, Structure)
also follow a shared template — see the <b>Effects Reference</b>
page.</p>

<p>The individual layer pages under <b>Layer Types</b> document every
remaining tool-specific widget.</p>
""")

_DOCS["panel_tool_preview"] = _page("Tool Preview", """
<p>Live preview above the Minimap.  Shows what the current tool would
draw with its present settings — colour, texture, width, outline,
shadow, bevel, structure, random variation.</p>

<ul>
  <li>Toggle via <b>View &gt; Show Tool Preview</b>
      (<code>Ctrl+Shift+V</code>).</li>
  <li>Width matches the Minimap; height is fixed.</li>
  <li><b>Double-click</b> opens a resizable pop-up window with the
      same preview at larger size.</li>
</ul>

<p>Every preview shows two adjacent hexes so cross-boundary behaviour
is visible.  Hex-based layers inherit the project's orientation, hex
size, offset and staggered-edge setting.  Centre dots and coordinate
labels follow the View menu toggles.</p>

<p>The preview has no influence on main-canvas performance — it
renders asynchronously and is invalidated only when a tool option
actually changes.</p>
""")

_DOCS["panel_minimap"] = _page("Minimap", """
<p>Small overview at the bottom of the right dock.  Shows the whole
map area with a rectangle marking the current viewport.</p>
<ul>
  <li><b>Click anywhere</b> to centre the main canvas on that position.</li>
  <li><b>Drag</b> to pan continuously — the main canvas follows.</li>
  <li><b>Toggle</b> via <b>View &gt; Show Minimap</b>
      (<code>Ctrl+M</code>).</li>
</ul>
<p>The minimap is purely a navigation aid; no drawing happens on it.
On large maps the render is downsampled aggressively for speed.</p>
""")

_DOCS["panel_statusbar"] = _page("Status Bar", """
<p>Bottom strip of the main window.  Shows transient action messages
on the left (saved file name, export result, autosave feedback …) and
two permanent live resource widgets on the right:</p>

<h3>Memory read-out</h3>
<p><b>Mem: &lt;value&gt; MB</b> — current process memory usage (working
set).  Reflects the RAM the application plus the currently loaded
project is holding at that moment.  Updated automatically every 5
seconds.</p>
<ul>
  <li>Spikes when loading large projects, baking heavy Draw-layer
      composites, or working with many Asset layers.</li>
  <li>Stays flat during idle periods — a steadily rising number
      between actions can hint at a memory leak worth reporting.</li>
  <li>Windows-only: on other platforms the label reads
      <i>Mem: n/a</i>.</li>
</ul>

<h3>CPU read-out</h3>
<p><b>CPU: &lt;value&gt; %</b> — system-wide CPU utilisation across all
logical cores, sampled via Windows <code>GetSystemTimes</code>.  Also
refreshed every 5 seconds (same cadence as the memory indicator).</p>
<ul>
  <li>This is SYSTEM-wide — it includes other running applications,
      not just this one.  Useful for telling "my CPU is already busy
      with something else" apart from "this app is doing heavy work".</li>
  <li>The first reading right after startup shows <i>CPU: … %</i> for
      a few seconds while the baseline sample is being collected.</li>
  <li>Windows-only: on other platforms the label reads
      <i>CPU: n/a</i>.</li>
</ul>
""")

# ═══════════════════════════════════════════════════════════════════════════
# LAYER TYPES
# ═══════════════════════════════════════════════════════════════════════════

_DOCS["layer_background"] = _page("Background (Image) Layer", """
<p>An imported bitmap image placed in world coordinates.  Typical
uses: scanned reference maps, pre-made terrain textures, photographic
backdrops.  Shown as <b>Image</b> in the Layer Panel.</p>
<p><b>Hotkey:</b> <code>B</code></p>

<h3>Mode group</h3>
<p>Mutually exclusive mode buttons that change what the mouse does:</p>
<ul>
  <li><b>Image</b> — Standard move / resize mode.  Click + drag the
      image body to move; drag any of the eight edge / corner handles
      to resize; drag the green handle above the image to rotate.</li>
  <li><b>Morph Corners</b> — Projective warp mode.  Each of the four
      image corners becomes an independently draggable handle, so you
      can distort the image for perspective correction or match it to
      a non-rectangular reference.</li>
  <li><b>Erase</b> (<code>E</code>) — Brush-erase pixels into a
      per-layer alpha mask.  The underlying image bitmap is untouched;
      the mask lives next to it.  The <b>Eraser</b> group below
      exposes the standard controls shared across Image / Asset / Draw
      layers: <b>Size</b>, <b>Hardness</b> (soft radial fade below
      100 %) and a <b>Restore Erase Mask</b> button that undoes every
      erase stroke in one click by reloading the original file from
      disk.  <b>While Erase is active the Image, Edit, Merge, Blend,
      Zoom, Opacity, Position and Hexgrid groups are hidden</b> so the
      panel stays focused on just the eraser controls.</li>
</ul>

<p><b>Erase mask coordinate system:</b> the erase mask lives in
<i>world coordinates</i> — pixel positions on the <b>map</b>, not on
the source image.  Dragging the image afterward keeps the erased
spots where they were on the map.  Critical for <b>Tile</b> mode:
erasing on one tile does NOT replicate the hole across every repeat
of the pattern — you cut a specific hole in the map-space composite.
If you want the old image-local behaviour (erase moves with the
image), use the Edit Image dialog's paint tool with full-transparent
brush instead.</p>

<h3>Image group</h3>
<ul>
  <li><b>Load Image…</b> — Opens a file picker.  PNG, JPG and similar
      formats are supported.  The chosen path is remembered and used
      by the <b>Restore Erase Mask</b> button in the Eraser group.</li>
  <li><b>Restore Erase Mask</b> (Eraser group, Erase mode) — Reloads
      the original file from disk, discarding every erase stroke (and
      any non-saved edits made through Edit Image).  Non-destructive
      alternative to undoing stamps one by one.</li>
  <li><b>Reset</b> — Clears the erase mask and any other working
      state so the image is shown exactly as loaded.</li>
</ul>

<h3>Edit group</h3>
<ul>
  <li><b>Edit Image…</b> — Opens the Edit Image dialog with paint,
      posterize, colour-select, outline and selection tools.  Modifies
      the underlying pixel data; the result is persisted as a PNG next
      to the <code>.hexmap</code> file on save.</li>
  <li><b>Adjust Image…</b> — Opens a non-destructive <b>Hue /
      Saturation / Brightness / Contrast</b> dialog (identical to the
      right-click <i>Adjust Colors</i> entry in the Layer Panel).  The
      values are stored on the layer as
      <code>color_hue / color_saturation / color_brightness /
      color_contrast</code> and applied at paint time only — the actual
      image pixels are left untouched.  Works with Tile mode too (the
      HSL transform is baked into the cached render pixmap BEFORE
      tiling).  Reset the sliders to defaults (0° / 1.0 / 1.0 / 1.0)
      to revert.</li>
  <li><b>Tile</b> checkbox — Repeats the image across the whole map
      area in both X and Y.  One "tile" is the current scaled image
      size (<code>image_width × scale</code> by
      <code>image_height × scale</code>), so adjusting the
      <b>Size / Zoom</b> slider — or re-scaling via <b>Define
      Hexgrid</b> — resizes every tile.  Morph Corners are ignored
      while Tile is on (tiling a non-rectangular warped quad doesn't
      produce seamless repeats).  <b>Requires Cut at Edges</b> so the
      infinite repeat is clipped to the map footprint; toggling Tile
      on auto-enables Cut at Edges AND greys out that checkbox so the
      invariant can't be broken mid-session.  Toggling Tile off
      unlocks Cut at Edges again.  Great for turning a small seamless
      pattern (noise, grunge, paper, snow) into a full-map base.
      <br><br>
      <b>World-anchored tiling:</b> each tile is drawn at the absolute
      world coordinate
      <code>(offset_x + i × scaled_w, offset_y + j × scaled_h)</code>.
      That means:
      <ul>
        <li><b>Panning</b> the map does NOT shift the pattern — tiles
            stay anchored to the map as the user scrolls the canvas
            view.  Only which tile indices are visible changes.</li>
        <li><b>Zooming</b> the map scales the whole render transform;
            tiles zoom WITH the map.  The pattern seams never
            drift.</li>
        <li><b>Dragging the image</b> updates <code>offset_x</code> /
            <code>offset_y</code> and the whole tile grid shifts with
            the cursor — perfect for fine-tuning where the seams fall
            on the map.</li>
      </ul>
      Internal safety cap: if a configuration would require more
      than ~2000 tiles to cover the viewport (tiny image + extreme
      zoom-out), the renderer silently skips to avoid frame-rate
      collapse.
  </li>
</ul>

<h3>Hexgrid group</h3>
<ul>
  <li><b>Define Hexgrid</b> — Click three hex corners on the image;
      the tool auto-scales the image so the detected hex size matches
      the app's hex size and snaps the detected centre to the nearest
      map hex centre.  Also records a flat/pointy orientation guess
      from the click angles.  Press <code>Escape</code> to cancel.</li>
  <li><b>Snap image hex to map</b> — When on, dragging the image shifts
      the offset so that the hex-anchor identified by Define Hexgrid
      lands on the nearest map hex centre.  Needs Define Hexgrid to
      have been run at least once.  A toast warns if the image hex
      orientation does not match the map (flat vs. pointy).</li>
</ul>

<h3>Position group</h3>
<ul>
  <li><b>Lock Position &amp; Zoom</b> — Checkbox that disables mouse
      dragging / resizing / rotating so you cannot accidentally move
      the image while editing other layers.  Still permits Erase mode
      and the Position-group buttons.</li>
  <li><b>Cut at Edges</b> — Checkbox that clips the image to the hex
      grid boundary.  Pre-masks into a cached pixmap so panning stays
      fast even on very large images.  <b>Locked ON (grey, non-
      clickable) while Tile is active</b> — the tiled pattern would
      spill beyond the map polygon without a clip, so the UI enforces
      the invariant.  Disable Tile first to unlock the checkbox.</li>
  <li><b>Reset Position</b> — Button.  Snaps the image back to its
      default placement (centred on the grid at 100 % zoom).</li>
  <li><b>Copy Transform</b> — Button.  Copies the current offset +
      scale AND the morph-corner positions (if the layer has custom
      morph corners) to an internal clipboard.</li>
  <li><b>Paste Transform</b> — Button.  Applies the clipboard
      transform to the current image layer: offset, scale AND morph
      corners are all overwritten.  If the source had no custom
      morph, the target's custom morph is cleared (snaps back to its
      own default rectangle derived from the just-applied offset +
      scale).  Useful for aligning several images identically — one
      copy from a correctly-placed reference image, one paste per
      sibling image.</li>
  <li><b>Align Corner to Grid</b> — Row of four buttons (TL / TR /
      BL / BR).  Each snaps the corresponding image corner to the
      corresponding grid corner.</li>
  <li><b>Size</b> / <b>Zoom</b> slider — Uniform scale of the image.
      Slider + spinbox; linked.</li>
</ul>

<h3>Opacity group</h3>
<p>Slider for the layer opacity (0–100 %).  Same value as the Layer
Panel's slider, exposed here for convenience.</p>

<h3>Merge group</h3>
<ul>
  <li><b>Merge Down</b> — Composites this layer onto the Image layer
      directly below it.  The top layer is deleted and the bottom
      layer's bitmap now contains both.  Useful for flattening before
      Edit Image.  <b>Asks for confirmation first</b> (lists both
      layer names) to prevent accidental destructive merges.  Default
      button is <i>No</i>.  Undoable.  Enabled only when an Image
      layer exists directly below the active one.</li>
</ul>

<h3>Affect Layer Below group</h3>
<p>Photoshop-style blend mode.  Combines this Image layer with
everything already drawn under it at render time — useful for e.g.
dropping a grunge PNG and setting <b>Multiply</b> so it darkens the
terrain below without touching the terrain layer's data.</p>
<ul>
  <li><b>Blend</b> combo — pick one of <b>Normal</b>, <b>Multiply</b>,
      <b>Screen</b>, <b>Overlay</b>, <b>Darken</b>, <b>Lighten</b>,
      <b>Color Dodge</b>, <b>Color Burn</b>, <b>Hard Light</b>,
      <b>Soft Light</b>, <b>Difference</b>, <b>Exclusion</b>,
      <b>Plus (Add)</b>.  <b>Normal</b> disables the effect.</li>
  <li><b>Strength</b> slider / spinbox (0 – 100 %) — Scales how
      strongly the blend formula is applied.  0 % = the image is
      invisible (destination unchanged); 100 % = full blend as
      described by the chosen mode.  Independent of the layer-level
      opacity slider.</li>
  <li><b>Blend If — Dark Cutoff</b> slider / spinbox (0 – 100 %) —
      Pixels DARKER than this luma threshold become transparent
      before the blend formula runs.  0 % keeps every pixel down to
      pure black (no dark exclusion).  Raising it clips the dark end
      of the histogram out of the blend result.</li>
  <li><b>Blend If — Light Cutoff</b> slider / spinbox (0 – 100 %) —
      Mirror of the above for the bright end: pixels BRIGHTER than
      this cutoff become transparent.  100 % keeps everything up to
      pure white.  Lowering it clips the highlights.</li>
  <li><b>Blend If — Softness</b> slider / spinbox (0 – 100 %) — Soft
      falloff width around BOTH cutoffs.  0 % = hard edge
      (step function).  Higher values smooth the transition from
      excluded to fully blended, which avoids posterised-looking
      edges on grunge / dirt overlays.</li>
  <li><b>Use cases</b>: Dark Cutoff 0 / Light Cutoff 40 / Softness
      10 leaves only the shadows (e.g. drop in a grunge streak PNG
      and have ONLY the dark streaks darken the map).  Dark 70 /
      Light 100 / Softness 10 keeps only the highlights (good for
      snow / dust overlays).  Dark 20 / Light 80 / Softness 5
      isolates the midtones.  Blend If is only active while blend
      mode is non-Normal; the luma mask is cached per layer and
      rebuilt only when a slider actually moves, so moving them
      around is cheap.</li>
  <li><b>Bake Blend to New Layer</b> button — Flattens the current
      live blend into a new Image Layer placed directly above this one.
      The baked layer carries only the pixels the source image actually
      covered (its alpha footprint) pre-composited with the current
      composite below.  The baked layer has <code>blend_mode = Normal</code>
      so it renders as a plain overlay; the <b>source layer is hidden</b>
      (not deleted) so you can re-enable or re-bake it later.  Undoable.
      Enabled only when the blend mode is non-Normal AND at least one
      visible layer exists below.</li>
</ul>
<p><b>Important:</b> the layer below is <i>never</i> modified in any
way — neither its model data nor its pixel buffer.  The blend is
re-computed on every frame against the live composite of the layers
underneath, so moving / toggling / editing any lower layer updates
the result immediately.  The image file loaded into this layer is also
untouched — the blend is a pure render-time compositing step driven by
Qt's <code>QPainter.CompositionMode</code>.  Undoable.</p>

<p><b>⚠ GPU rendering caveat:</b> When <b>Use GPU Rendering</b> is
enabled in the Performance dialog, seven of the thirteen blend modes
rely on the <code>GL_KHR_blend_equation_advanced</code> OpenGL
extension:
<b>Soft Light</b>, <b>Overlay</b>, <b>Hard Light</b>,
<b>Color Dodge</b>, <b>Color Burn</b>, <b>Darken</b>,
<b>Lighten</b>.  Several GPU drivers advertise the extension but fail
to compile Qt's generated fragment shader, which causes the Image
layer to disappear entirely in the live canvas.  You will see the
affected layer flagged with a <b>⚠ GPU blend unsupported</b> suffix
in the right-hand Layer panel.<br>
Normal, Multiply, Screen, Plus, Difference and Exclusion go through
OpenGL's fixed-function blending and always work on GPU.<br><br>
<b>Workarounds (the invisible layer is a canvas-only issue):</b>
<ul>
  <li><b>PNG / PDF export</b> is <i>unaffected</i> — Qt's raster
      engine always executes the blend correctly, so your export
      contains the blend result even when the live canvas does
      not.</li>
  <li>Use the <b>Bake Blend to New Layer</b> button (below) to
      flatten the blend into a plain image that renders fine on
      GPU.</li>
  <li>Or disable <b>Use GPU Rendering</b> in Performance → Rendering
      Backend (requires an app restart) — the raster engine handles
      every blend mode on any hardware.</li>
</ul></p>

<p><b>When to bake?</b>  Live blend is essentially free (one
<code>setCompositionMode</code> + <code>drawPixmap</code> call per
frame) — stick with it while you are iterating.  Bake when you want to
freeze the result so you can delete the source grunge image, export a
smaller .hexmap-bundle, or edit the result further with the Edit Image
dialog.  Baking loses the live reaction to lower-layer edits.</p>

<h3>Eraser group (Erase mode)</h3>
<p>Unified across Image / Asset / Draw layers — same layout, same
three controls.</p>
<ul>
  <li><b>Size</b> slider / spinbox — Eraser brush diameter in world
      units.  Also adjustable via <code>[</code> and <code>]</code>
      (Shift for a larger step) or <code>Ctrl + Drag</code> on the
      canvas.</li>
  <li><b>Hardness</b> slider / spinbox (0 – 100 %) — Edge softness of
      the eraser brush.  100 % = sharp circular edge.  Lower values
      fade the alpha with a radial soft-falloff, so the erase blends
      into the surroundings instead of leaving a visible stamp
      outline.  Honoured only by the world-mask erase path (Tile
      mode).  The legacy image-pixel path always behaves like 100 %.</li>
  <li><b>Restore Erase Mask</b> button — Reloads the original image
      from disk, undoing every erase in a single step.  Cannot be
      undone.</li>
</ul>

<h3>Erase: image-pixel vs world-space masks</h3>
<p>The eraser uses one of two different strategies depending on
whether <b>Tile</b> is active on the layer:</p>
<ul>
  <li><b>Non-Tile layers</b> — Erase strokes modify the image's own
      pixels (sets them transparent).  Erased holes travel with the
      image when you drag / scale / morph it — convenient when the
      eraser is meant as part of the image itself.</li>
  <li><b>Tile layers</b> — Erase strokes write into a separate
      world-space mask that covers the whole map area.  A stroke at
      world coord (x, y) only affects THAT location on the map, NOT
      the matching pixel on every tile.  The mask is persisted next
      to the project as
      <code>{layer_name}_{id}_erase.png</code> and re-anchored on
      load.  The Hardness slider only affects this path; strokes in
      the legacy path always use full hardness.</li>
</ul>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Image</td><td>Left Drag on body</td><td>Move the image.</td></tr>
<tr><td>Image</td><td>Left Drag on edge / corner handle</td><td>Resize
    the image.  Shift-drag keeps the aspect ratio when supported.</td></tr>
<tr><td>Image</td><td>Left Drag on green rotation handle</td><td>Rotate
    the image.</td></tr>
<tr><td>Image</td><td>Mouse Wheel over the image</td><td>Zooms the
    canvas (standard navigation).  Hold <code>Ctrl</code> is not
    required — the image zoom is set via the Size / Zoom slider in the
    Position group.</td></tr>
<tr><td>Morph Corners</td><td>Left Drag on a corner handle</td><td>
    Moves that image corner independently — projective warp.</td></tr>
<tr><td>Erase</td><td>Left Drag</td><td>Carves the per-layer alpha
    mask under the brush.</td></tr>
<tr><td>Erase</td><td><code>Ctrl</code> + Left Click &amp; Drag</td><td>
    Live-resize the eraser.  Vertical mouse movement scales the
    diameter; no erasing happens during the drag.</td></tr>
<tr><td>Erase</td><td><code>Shift</code> + Left Drag</td><td>Restore
    stroke — paints the original pixels back under the brush
    (inverse erase).  Requires a prior backup (automatically kept
    when erasing started).</td></tr>
<tr><td>Erase</td><td><code>[</code> / <code>]</code></td><td>Shrink
    / grow eraser radius.  Shift for a larger step.</td></tr>
<tr><td>Any</td><td><code>E</code></td><td>Toggles Erase mode.</td></tr>
<tr><td>Define Hexgrid active</td><td>Left Click on image</td><td>
    Picks a hex corner.  Three clicks define the hex geometry; the
    image then auto-scales and snaps.</td></tr>
<tr><td>Define Hexgrid active</td><td><code>Escape</code></td><td>
    Cancels the picking and unchecks the button.</td></tr>
</table>
""")

_DOCS["layer_fill"] = _page("Fill Layer", """
<p>Per-hex colour / texture / edge / stipple / grunge fills plus
per-hex dot and coordinate colour overrides and Hide-Hex marks.
Multiple Fill layers can stack.</p>
<p><b>Hotkey:</b> <code>F</code></p>

<h3>Mode group</h3>
<p>A grid of mutually exclusive buttons selects what the tool produces
on click/drag.  The groups below change based on the active mode.</p>
<ul>
  <li><b>Hex</b> — Solid-colour or texture fill of the whole hex.
      Which of the two is used is selected in the Paint Mode sub-group
      inside the Hex group.</li>
  <li><b>Dot Color</b> — Overrides the grid's centre-dot colour for a
      single hex (visible only when View &gt; Show Center Dots is on).
      Right-click removes the override and restores the global
      colour.</li>
  <li><b>Coord Color</b> — Overrides the coordinate label colour for a
      single hex.  Right-click removes the override.</li>
  <li><b>Hex Edge</b> — Accent line along one specific edge of a hex.
      Click near an edge to drop the accent.  Right-click near an edge
      removes it.</li>
  <li><b>Stipple</b> — Noise-modulated gradient band along the outer
      edges of the hex, fading into neighbouring hexes.  Use for
      terrain transitions where hex edges should blur.</li>
  <li><b>Grunge</b> — HexDraw-style organic blob inside the hex with
      optional outline.  Adjacent hexes with identical paint + colour
      or texture merge at their shared edge, so you can paint
      continuous rough boundaries across several hexes.</li>
  <li><b>Hide Hex</b> — Suppresses hex decorators.  A <b>Hide Target</b>
      group appears beneath the Mode group with two buttons:
      <ul>
        <li><b>Full Hex</b> (default) — suppresses the center dot,
            the coordinate label AND every hexside / border decorator
            touching the hex.  Does not affect fills, assets, text,
            paths, etc. drawn by other layers.</li>
        <li><b>Coordinates</b> — suppresses ONLY the coordinate label.
            Center dot, grid line and hexsides stay visible.  Useful
            when you want a few hexes to look identical to their
            neighbours but still appear on the grid.</li>
      </ul>
      Left-click sets the chosen hide mark; right-click removes the
      MATCHING mark (Full Hex target clears a full-hide; Coordinates
      target clears a coord-hide).  The two mark types are independent
      and persist separately in the project file.</li>
  <li><b>Select</b> — PICKUP mode: left-click a hex to copy its
      style onto the tool so the next paint stroke matches
      pixel-perfectly.  A new <b>Selection</b> group appears beneath
      the Mode group with two buttons:
      <ul>
        <li><b>Hex</b> — picks up the hex's Color or Texture fill
            PLUS its per-hex Opacity / Hardness / Extend-past-map-edge
            overlay settings, then switches the tool back to the
            matching paint mode (hex_fill or texture).</li>
        <li><b>Grunge</b> — picks up the hex's Grunge body —
            paint_mode, colour or texture, distance, in/out-shift,
            points, jitter, hardness, erode, opacity, extend, AND
            every outline setting — then switches the tool back to
            Grunge paint mode.</li>
      </ul>
      After pickup the entire tool-options panel refreshes to show
      the picked-up values so you can continue drawing immediately
      with an identical look.</li>
</ul>

<p><b>Right-click during staging</b> (when Placement is set to
"Grunge only" or "Performance" in the Performance dialog): if the
right-clicked hex is currently in the stage, that hex is REMOVED
from the stage instead of being cleared from the layer.  Only
hexes NOT in the stage follow the normal per-mode right-click
clear behaviour above.</p>

<h4>Committed Delete (Ctrl + Right-click)</h4>
<p>In <b>Hex mode</b> (Color / Texture) and <b>Grunge mode</b>, you can
mirror the Committed Placement workflow in reverse by holding
<code>Ctrl</code> while right-clicking:</p>
<ul>
  <li><b>Ctrl + Right-click</b> on a hex — stages a deletion.  The
      hex is highlighted with a semi-opaque RED patch instead of being
      erased immediately.  Keep Ctrl-clicking to accumulate a batch of
      staged deletions (can mix Hex-fill, Hex-texture and Grunge hexes
      in one batch).</li>
  <li>A floating <b>red "Commit N Deletion(s)" bar</b> appears at the
      top-centre of the canvas (stacked below the cyan placement-commit
      bar if that is also visible).  Clicking it erases every red-
      highlighted hex in ONE undoable step.</li>
  <li><b>Ctrl + Right-click again</b> on an already-staged hex — un-
      stages it (= removes the red highlight without deleting anything).</li>
  <li><b>Esc</b> — discards the entire delete stage without erasing.</li>
  <li><b>Enter</b> — commits the delete stage (same as the red button).</li>
  <li>Committed Delete works <b>regardless</b> of the Performance dialog
      Placement setting (Quality / Grunge / Performance).  Ctrl+RMB
      ALWAYS stages; plain RMB behaves normally (immediate clear or
      un-stage an already-staged placement).</li>
</ul>

<h3>Hex group (Hex mode)</h3>
<p>Visible when Mode = Hex.  Contains the shared Paint Mode + Color +
Texture sub-groups.  See the <b>Common Tool-Options Patterns</b> page
for details.</p>

<p>At the BOTTOM of the Hex group are two per-hex overlay sliders that
apply to NEW strokes (existing hexes keep whatever opacity / hardness
they were painted with):</p>
<ul>
  <li><b>Opacity</b> slider / spinbox (0 – 100 %) — Per-hex opacity.
      0 % = invisible, 100 % = fully opaque.  Stored on the hex, so
      different hexes can carry different opacities.</li>
  <li><b>Hardness</b> slider / spinbox (0 – 100 %) — Edge feather with
      terrain-blending semantics:
      <ul>
        <li>100 % = crisp polygon edge on every side (default).</li>
        <li>&lt; 100 % = feathers ONLY the edges that face a neighbour
            with a <b>different</b> fill (Color: different QColor;
            Texture: different <code>texture_id</code>) OR an empty
            neighbour.  Edges shared with an identically-filled
            neighbour always stay HARD so matching-colour regions
            remain one continuous blob.</li>
      </ul>
      Use case: paint a hill area with Hardness = 50 % — the inner
      hill-hill edges stay crisp (same colour), while the outer
      hill-grass edges fade softly into the surrounding terrain.
  </li>
  <li><b>Extend past map edge</b> — Checkbox underneath the two
      sliders.  Only has an effect when <b>Hardness &lt; 100 %</b>
      AND the hex sits at the outer map boundary.  When on, hex sides
      that face an <b>out-of-map</b> neighbour are kept HARD (no
      inward fade) and overpainted with a crisp quad that bleeds
      slightly past the raw hex edge.  The subsequent grid clip then
      cuts the band flush with the map boundary, so the user sees a
      razor-sharp cut at the edge instead of a soft fade into the
      void.  Mirrors the Grunge-mode mechanism of the same name.
      Stored per-hex, so some edge hexes can carry the flag while
      others don't.</li>
</ul>
<p>Technical note: hexes with non-default opacity or hardness bypass
the fast batched buffer and render individually with an offscreen
DestinationOut carve per soft edge.  No performance impact when both
sliders stay at 100 %.</p>

<h3>Edge group (Hex Edge mode)</h3>
<ul>
  <li><b>Type</b> dropdown — Line style for the edge band:
      <ul>
        <li><b>Solid</b> (default) — continuous band, no gaps.</li>
        <li><b>Dashed</b> — short strokes along the edge separated by
            gaps.  Pattern driven by the Dash / Gap rows below.</li>
        <li><b>Dotted</b> — round dots separated by gaps.  Dot
            diameter follows the Width slider; Gap controls spacing.</li>
      </ul>
      Changing Type shows / hides the Dash / Gap rows as appropriate.
      The hover preview matches the committed render so you see the
      exact pattern before clicking.</li>
  <li><b>Dash</b> slider / spin — Length of ONE dash segment in world
      units (mm).  Only visible when Type ≠ Solid.  Range 0.1 .. 10.0.
      For Dotted this field is ignored (dots use the Width as
      diameter).</li>
  <li><b>Gap</b> slider / spin — Length of ONE gap between dashes /
      dots (mm).  Only visible when Type ≠ Solid.  Range 0.1 .. 10.0.</li>
  <li><b>Fixed count</b> checkbox + <b>Count</b> spinbox (1..20) —
      Only visible when Type ≠ Solid.  When enabled, each hex edge
      renders EXACTLY <b>Count</b> evenly-distributed elements
      (6 edges × Count total), overriding the Dash + Gap spacing.
      The length of each element still follows the <b>Dash</b> slider.
      Keeps the look consistent regardless of hex size — ideal when
      the same preset should produce the same visual on big and small
      hexes.  Mirrors the Fixed-count idiom in the Border Layer.</li>
  <li><b>Include hex corners</b> checkbox — Only meaningful when
      Fixed count is ON.  When ON, the first + last element on each
      edge sit exactly ON the hex corners (adjacent edges share the
      corner element — drawn only once by the lower-indexed edge so
      you don't get a V-shaped double-stamp at the vertex).  When
      OFF, the elements fit INSIDE each edge with equal visible gaps
      at both ends, leaving the corners empty.</li>
  <li><b>Width</b> slider — Thickness of the edge accent line in
      world units.</li>
  <li><b>Quick-width preset buttons</b> — 0.5 / 1.0 / 2.0 / 3.0 / 5.0,
      one-click shortcuts for common widths.</li>
</ul>

<h3>Outline group (Hex Edge mode)</h3>
<ul>
  <li><b>Enable Outline</b> — Draws an outline around the edge
      accent.  For <b>Solid</b> line type the outline is a clean
      continuous inner ring along the inset polygon.  For
      <b>Dashed</b> / <b>Dotted</b> the outline <em>wraps each
      individual dash / dot</em> (wider-pen underlay + narrow main
      pen on top on the SAME hex polygon), so each visible element
      sits inside its own outline band — identical phase, no
      inset-polygon offset.</li>
  <li><b>Color</b> — Outline colour picker.</li>
  <li><b>Width</b> — Outline thickness.</li>
</ul>

<p><b>Opacity</b> slider (bottom of the group) — Overall opacity
multiplier for the whole edge-fill (main band AND outline together),
0 .. 100 %.  Composes on top of the layer-level opacity, so a layer at
50 % with a hex-edge at 50 % renders at 25 % total.  Stored per hex
(changing the slider affects only newly-painted hexes; older ones keep
their captured value).</p>

<h3>Stipple group (Stipple mode)</h3>
<p>Settings for the noise-fringed gradient band:</p>
<ul>
  <li><b>Spread</b> — Width of the gradient band in world units.
      Larger values fade further into the neighbour hex.</li>
  <li><b>Falloff</b> — Alpha fade from the inner edge to the outer
      edge.  0.0 = hard edge, 1.0 = fully soft.</li>
  <li><b>Jitter</b> — Noise amplitude on the outer boundary (0–100 %).
      Higher = more irregular edge.</li>
  <li><b>Priority</b> — Integer stacking level.  A higher-priority
      stipple bleeds into lower-priority neighbours but not vice
      versa; two zones at the same priority never bleed into each
      other.  Lets you build nested terrain transitions.</li>
  <li><b>Inset</b> — How far the gradient extends inward into the hex
      (in millimetres of hex radius).  Clipped to the union of (own
      hex + neighbour hex).</li>
  <li><b>Inset Falloff</b> — Alpha fade of the inward portion of the
      gradient.</li>
</ul>
<p>Underneath the stipple geometry sliders you'll find the shared
Paint Mode + Color + Texture sub-groups, identical layout to the Hex
group.</p>

<h3>Grunge (Automatic Boundaries) group (Grunge mode)</h3>
<p>Settings for the organic blob inside the hex.</p>

<h4>Shape sub-group</h4>
<ul>
  <li><b>Distance</b> — Inset of exposed edges (positive) or bleed out
      past the hex edges into neighbours (negative).  Range
      −0.30 … 0.50.  Merged edges with identical neighbours are not
      affected (they share a straight run on the raw hex edge).</li>
  <li><b>In Shift</b> — Pulls 2-of-3 junction corners inward for
      tighter pinches at grunge vertices.</li>
  <li><b>Out Shift</b> — Pushes 1-of-3 junction corners outward for
      lobes.</li>
  <li><b>Points</b> — Number of intermediate control points per edge.
      More = more wobble; raising Points also increases the number of
      noise harmonics so bumps actually get more detail, not just
      finer sampling of the same curve.</li>
  <li><b>Jitter</b> — Noise amplitude on the control points
      (0–100 %).</li>
  <li><b>Erode</b> — Punches irregular holes out of the grunge body
      (0–100 %).  0 = pristine blob.  Higher values create organic
      "eaten" patches; holes are stronger near the silhouette boundary
      but with a baseline hole density inside the blob too.  The
      pattern is seeded by the grunge's per-hex seed so it stays
      reproducible across saves.</li>
<!-- Hardness moved out of Shape sub-group — see below -->
</ul>

<p>Below the Shape sub-group (and ABOVE the Extend-past-map-edge
checkbox) sit three additional controls that affect the whole grunge
blob of the current stroke:</p>
<ul>
  <li><b>Opacity</b> slider / spinbox (0 – 100 %) — Body opacity of
      the grunge blob.  Independent of the outline opacity slider.
      Applied to every NEW grunge painted while the slider is at the
      current value; existing grunges keep whatever opacity they were
      painted with.  Merge logic: adjacent grunges with different
      opacities will NOT fuse into one blob (one opacity would have to
      win and that would break the slider's intent).</li>
  <li><b>Hardness</b> slider / spinbox (0 – 100 %) — Soft outer edge
      (Color mode only).  1.0 = crisp edge, lower values feather the
      blob inward.  <b>Extend past map edge + Hardness interaction:</b>
      when the checkbox is on, hex edges that sit at the map boundary
      stay HARD regardless of this slider — the soft fringe is patched
      with a hard quad over those edges so the grid clip produces a
      clean cut at the map edge.</li>
  <li><b>Extend past map edge</b> — Checkbox.  Edges facing off-map
      are treated as merged, so the blob flushes against the map
      boundary instead of showing an inset gap.</li>
</ul>
<p>Paint Mode + Color/Texture sub-groups for the grunge body sit
below the Shape sub-group, same layout as elsewhere.  The seed is
regenerated on every click/drag (so each click produces a new shape)
but is persisted in the model for stable reload.</p>

<h4>Outline sub-group</h4>
<p>Optional outline around the grunge blob — and (when Erode &gt; 0)
also around every erode-hole inside the blob.</p>
<ul>
  <li><b>Enable Outline</b>.</li>
  <li><b>Paint Mode</b> — Color or Texture.</li>
  <li><b>Color / Texture</b> — Shared sub-groups.</li>
  <li><b>Width</b> — Outline thickness.</li>
  <li><b>Opacity</b> — Outline alpha (0.0–1.0, independent of the
      body opacity).</li>
  <li><b>Draw Outline Above Shadow / Bevel</b> — Checkbox.  When on,
      the outline is rendered above the layer-level effects so it
      stays crisp even behind heavy shadows.</li>
</ul>
<p>Outlines of merged grunge hexes skip the shared edge, so no inner
seams appear between fused neighbours.  When Erode punches holes, the
outline wraps those hole boundaries too.</p>

<h3>Radius group</h3>
<ul>
  <li><b>Fill Radius</b> slider / spinbox — Brush radius in hexes.
      All hexes within the radius get the current paint on each click.
      Works for Hex, Dot Color, Coord Color, Stipple, Grunge and Hide
      Hex modes (Hex Edge is edge-local).  Also adjustable via
      <code>[</code> and <code>]</code>, Shift for a larger step.</li>
</ul>

<h3>Fill All group (Hex mode)</h3>
<ul>
  <li><b>Fill Everything</b> button — Replaces every hex on the map
      with the current paint in a single undoable command.  Only
      available in Hex mode.</li>
</ul>

<h3>Shadow group (layer-level, Grunge)</h3>
<p>See the <b>Effects Reference</b> page.  Only applies to Grunge
fills on this layer.</p>

<h3>Bevel &amp; Emboss group (layer-level, Grunge)</h3>
<p>See the <b>Effects Reference</b> page.  Only applies to Grunge
fills.  Contains an Enable Structure sub-section that overlays a
texture-based bump map, lit by the Bevel angle.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Input</th><th>Action</th></tr>
<tr><td>Left Click / Drag</td><td>Paint with the current mode at the
    current radius.</td></tr>
<tr><td>Right Click / Drag</td><td>Clear the hex's data corresponding
    to the active mode (colour, texture, stipple, grunge, edge
    accent, dot override, coord override or hide mark).</td></tr>
<tr><td><code>[</code> / <code>]</code></td><td>Shrink / grow fill
    radius.  Shift for a larger step.</td></tr>
</table>
""")

_DOCS["layer_asset"] = _page("Asset Layer", """
<p>Places images from the asset library onto the map — unit counters,
buildings, trees, VP tokens.  Assets are object-based: every placed
instance is independent and can be selected, moved, rotated, scaled or
copied.</p>
<p><b>Hotkey:</b> <code>A</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Place</b> — Click or drag to drop the current asset at the
      cursor.  Drag to keep stamping continuously while moving.</li>
  <li><b>Select</b> (<code>V</code>) — Pick an asset, then move
      (drag), resize (corner handles), rotate (green handle), copy /
      paste (<code>Ctrl+C / V</code>), nudge (arrow keys), delete
      (<code>Delete</code> or right-click).  The Options panel syncs
      to the selected asset.</li>
  <li><b>Erase</b> (<code>E</code>) — Brush that carves a per-layer
      mask.  Does not affect individual asset pixels; the mask lives at
      the layer level.  Use the <b>Eraser</b> group (Size + Hardness
      + Restore Erase Mask button) which is unified with the Image and
      Draw layer eraser UIs.</li>
  <li><b>Scatter</b> — Mass-places assets over a user-defined region
      (lasso or hex selection) in a single undoable batch.  See the
      <b>Scatter group</b> below for the full workflow.</li>
  <li><b>Hex</b> — Click-select hexes and drop N assets per hex in a
      single undoable batch.  Shows the full Place group (Scale,
      Rotation, Random Size, Random Rotation, Randomize + Abundance,
      Shadow) PLUS a dedicated <b>Hex Placement</b> group for per-hex
      count + variance + per-asset sizes.  See the <b>Hex Placement
      group</b> below.</li>
</ul>

<h3>Assets group</h3>
<ul>
  <li><b>Game combo</b> — Filter by game association.</li>
  <li><b>Category combo</b> — Filter by category (buildings, units,
      vegetation, terrain markers, …).</li>
  <li><b>Search</b> field — Filter by name.</li>
  <li><b>Caption</b> — "(N assets)" below the filter row shows how
      many assets match.</li>
  <li><b>Thumbnail grid</b> — Assets matching the filters.
      Double-click any thumbnail for a native-size preview.</li>
  <li><b>Show only Assets on map</b> checkbox — Restricts the picker
      to assets actually placed somewhere on the current map (scans all
      Asset layers in the project).  Handy when you want to quickly
      re-select one of the assets you are currently using without
      hunting through the full catalogue.  Combines with the Game /
      Category / Search filters — all active filters apply at once.</li>
  <li><b>Manager…</b> button — Opens the Asset Manager dialog.</li>
  <li><b>Expand</b> button — Opens a wider sidebar with the same
      thumbnails at larger size.</li>
</ul>

<h3>Scale group</h3>
<ul>
  <li><b>Scale</b> slider / spinbox — Uniform scale of each placed
      asset (0.1–3.0×).  1.0 = native size.</li>
  <li><b>Random Size</b> checkbox — Picks a random scale per stamp
      within the Min / Max range below.</li>
  <li><b>Min</b>, <b>Max</b> spinboxes — Bounds for the random scale.
      Linked log-uniform distribution.</li>
</ul>

<h3>Rotation group</h3>
<ul>
  <li><b>Rotation</b> slider / spinbox — Base rotation applied to each
      placed asset (0–360°).</li>
  <li><b>Quick-rotation buttons</b> — Preset shortcuts: 0 / 45 / 90 /
      180 / 270°.</li>
  <li><b>Random Rotation</b> checkbox — Rotates each stamp randomly
      instead of using the base value.</li>
</ul>

<h3>Placement group</h3>
<ul>
  <li><b>Snap to Hex Center</b> — Snaps each drop point to the nearest
      hex centre.</li>
  <li><b>Rasterize</b> — Snaps each drop point to a sub-grid within
      the hex.  Needs <b>Mode</b> + <b>Fixed</b> below.</li>
  <li><b>Mode</b> combo (Rasterize on) — <b>Fixed Pixels</b> uses an
      absolute pixel step; <b>Fraction of Hex</b> uses a percentage of
      the hex size.</li>
  <li><b>Fixed</b> spinbox (Rasterize on) — The step size in pixels
      or fraction, depending on Mode.</li>
  <li><b>Radius</b> slider — Scatter multiple stamps per click within
      a disc of this radius around the cursor.  0 = single stamp.</li>
  <li><b>Randomize</b> checkbox — Cycles through the currently
      filtered asset set so each stamp picks a different sprite.
      Useful for painting a varied forest from a single click &amp;
      drag.</li>
  <li><b>Abundance…</b> button (enabled when Randomize is on and the
      pool has 2+ assets) — Opens the Asset Abundance dialog.  Each
      pooled asset gets its own weight slider (1–100).  Weights are
      <i>relative</i> — an asset at 100 is picked 10× as often as one
      at 10.  Applies to both Place-mode drops and Scatter-mode batches.
      An <b>Equalise</b> button resets everyone to the same weight.</li>
  <li><b>Draw over Grid</b> — Per-selected-object flag (Select mode
      only).  Renders the specific asset above the hex-grid overlay
      so grid lines don't pass through it.  Undoable.</li>
</ul>

<h3>Auto-Text group</h3>
<p>Automatically places a matching Text object next to each placed
asset.  Useful for named tokens like hex numbers, VP labels, unit
designations.</p>
<ul>
  <li><b>Enable Auto-Text</b> — Master toggle.</li>
  <li><b>Layer</b> combo — Which Text layer receives the auto label.
      You need at least one Text layer in the project.</li>
  <li><b>Preset</b> combo — Text preset used to style the label (font
      family / size / colour / outline).  "(Default Settings)" uses
      Arial 12pt black if no preset is loaded.</li>
  <li><b>Y Offset</b> — Vertical offset of the label relative to the
      asset centre, in world pixels.  Negative = above the asset,
      positive = below.</li>
  <li><b>Free placement (click to confirm)</b> checkbox:
      <ul>
        <li><b>ON</b> (default) — After the asset is placed, the text
            label FOLLOWS the mouse cursor and the user confirms its
            position with a left click (right click / Esc cancels and
            leaves it at the computed anchor).  During this follow
            step the hovering half-transparent asset preview under
            the cursor is <b>hidden</b> so only the text being
            positioned is visible.  Great for maps where labels sit
            at varying distances from their assets.</li>
        <li><b>OFF</b> — The label snaps straight to
            (asset_x, asset_y + Y Offset) with no cursor-follow step
            — a single click places both asset AND label in one
            action.  Great for uniform grids of named tokens where
            every label should sit at exactly the same offset above
            / below its asset.</li>
      </ul>
  </li>
</ul>
<p>The label content is prompted via a small input dialog after each
asset placement.  Cancelling the dialog places the asset without
a label.</p>

<h3>Shadow group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.  Applies to every asset on
the layer.</p>

<h3>Scatter group (Scatter mode)</h3>
<p>Visible only when Mode = Scatter.  Sits <b>above</b> the Assets
browser so the sliders stay reachable without scrolling.  The panel's
layout is <b>identical to the Draw-layer Scatter group</b> — flat rows
(Region, Amount, Count/Density, Regularity, Distribution, Apply/Clear)
with inline labels.  Mass-places assets over a user-defined region
using the current <b>Scale / Rotation / Random Size / Random Rotation /
Randomize + Abundance / Shadow</b> settings from the groups below.</p>
<p>Honoured in Scatter: Scale, Rotation, Random Size, Random Rotation,
Randomize + Abundance, Draw-over-Grid, layer-level Shadow (applies to
every placed asset automatically).</p>
<p>Ignored in Scatter — the corresponding controls are <b>hidden</b>
inside the Placement group while Scatter is active, so no stale UI can
mislead you: <b>Snap to Hex Center</b>, <b>Rasterize</b>,
<b>Radius</b>, <b>Auto-Text</b>.  In addition, entering Scatter mode
<b>forces Snap-to-Hex, Rasterize and Radius to OFF/0</b> on the tool
itself — if you had any of these on while in Place mode, you'll need to
re-enable them when switching back to Place.  This prevents a confusing
case where a hidden Rasterize=on silently keeps running once you leave
Scatter.</p>

<h4>Region row</h4>
<ul>
  <li><b>Lasso</b> button — Left-click-drag a freehand polygon.
      Release closes it and the preview computes.</li>
  <li><b>Hex Select</b> button — Left-click (or drag) hexes to add
      them; right-click a highlighted hex to remove it.  The region is
      the union of all selected hex polygons.</li>
  <li><b>Path</b> button — Left-click-drag a freehand line.  On
      release the raw stroke is simplified (Douglas-Peucker) and
      smoothed (Catmull-Rom); assets are then distributed along the
      smooth centreline with optional perpendicular jitter.  Count /
      Density / Distribution do NOT apply — the dedicated
      <b>Per 100 wu / Width / Smoothness</b> group below takes over.</li>
</ul>
<p>Switching sub-mode clears the current region (a lasso polygon can't
be interpreted as a hex selection or path and vice versa).</p>

<h4>Amount row + Count / Density row (Lasso / Hex Select only)</h4>
<p>The Amount row's <b>Count</b> / <b>Density</b> toggle picks which
sizing basis is used.  Only the active mode's slider row is shown:</p>
<ul>
  <li><b>Count</b> — Absolute number of assets.  Slider 1..500 for
      coarse control; the spin field accepts values up to 5000 for
      manual entry.  Region area does not affect the count.</li>
  <li><b>Density</b> — Assets per 1000 world² (map area).  Total
      count scales with the region: bigger lasso → more assets.
      Slider 0.1..20.0 / spin same.</li>
</ul>
<p>Both buttons are disabled when Region = Path; the path group below
takes over.</p>

<h4>Path group (Region = Path only)</h4>
<ul>
  <li><b>Per 100 wu</b> slider / spin — Assets per 100 world-unit
      path length.  Total count scales with the drawn path's arc
      length — longer paths get more assets automatically.  Range
      0.1..20.0 per 100 world units.</li>
  <li><b>Width</b> slider / spin — Perpendicular jitter range in
      world units.  0 = every asset sits exactly on the centreline;
      higher values scatter assets symmetrically left/right of the
      line (shown as a translucent cyan band around the centreline in
      the overlay so you can see the jitter corridor).</li>
  <li><b>Smoothness</b> slider / spin (0 %..100 %) — Drives both the
      Douglas-Peucker simplification epsilon and the Catmull-Rom
      curve tension.  0 % = raw freehand polyline; 100 % = heavy
      simplification + max curvature.  Changing Smoothness after
      drawing re-smooths the existing path live.</li>
  <li><b>Along Jitter</b> slider / spin (0 %..100 %) — Randomly
      shifts each asset forward / backward along the centreline.
      0 % = exact arc-length steps (perfectly even spacing),
      100 % = each asset may move up to half a slice in either
      direction, enough to break the regular pattern.  Combines with
      Width: perpendicular jitter spreads sideways, Along Jitter
      spreads lengthwise.</li>
</ul>

<h4>Regularity row</h4>
<p>Slider 0 %..100 %, spin in percent:</p>
<ul>
  <li><b>0 %</b> — Fully random; asset positions may overlap any
      amount.</li>
  <li><b>50 %</b> — Each stamp keeps at least half the ideal-grid
      spacing (= √(area / N) × 0.5) from every other.</li>
  <li><b>100 %</b> — Poisson-disk-like: every stamp keeps the full
      ideal-grid spacing → quasi-regular placement.</li>
</ul>

<h4>Distribution row (Lasso / Hex Select only)</h4>
<p>Hidden when Region = Path (a linear region has no meaningful
radial centre).  Radial density gradient — concentrates assets near
the centre of the region and thins them out toward the boundary.
Slider 0 %..100 %:</p>
<ul>
  <li><b>0 %</b> — Uniform (no effect).</li>
  <li><b>50 %</b> — Candidates near the region's bounding-box corners
      are accepted at half the probability of candidates at the centre
      → noticeable density falloff.</li>
  <li><b>100 %</b> — Candidates right at the farthest corner are
      rejected entirely; stamps strongly cluster near the centroid.</li>
</ul>
<p>Combines freely with Regularity — e.g. Regularity 40 % +
Distribution 60 % gives spaced-out stamps that also thin out toward
the edge.</p>

<h4>Prevent Pixel Overlap</h4>
<p>Checkbox below Distribution.  When ON, every candidate's actual
alpha footprint is tested against an accumulating occupancy mask of
previously accepted stamps.  A candidate is rejected if any
<b>visible</b> pixel (alpha &gt; 0) would overlap another stamp's
visible pixels.  Fully transparent outer regions still overlap
freely, so assets with wide transparent borders pack more densely
than their axis-aligned bounding boxes would allow.</p>
<p>The per-stamp scale, rotation and image path chosen during the
overlap test are stored and reused by Apply — what you see in the
preview is exactly what gets placed (no re-roll on commit).
Slightly slower preview compute; set OFF for a classic Poisson-disk
feel driven purely by Regularity.</p>

<h4>Apply / Clear + floating bar</h4>
<ul>
  <li><b>Apply</b> button or <code>Enter</code> — Places one asset per
      preview dot in ONE undoable <code>CompoundCommand</code>.  Each
      stamp picks its image from the single active asset (default) or
      — if Randomize is on — via the Abundance-weighted random pick.
      Each stamp also re-rolls Scale / Rotation when Random Size /
      Random Rotation are enabled.</li>
  <li><b>Clear</b> button or <code>Esc</code> — Discards the region
      and preview without placing anything.</li>
</ul>
<p>While any region is being defined (lasso in progress, lasso closed,
hexes selected, or a path drawn), the same floating <b>Apply / Abort</b>
bar used by the Draw-layer Scatter hovers at the top of the canvas
(green Apply + red Abort).  In Hex Select sub-mode the Abort button
also shows the current hex count.  After a successful Apply the region
+ preview are fully reset — define a new region for the next batch.</p>

<h4>Preview</h4>
<p>Yellow dots show the computed stamp positions BEFORE Apply.  Change
any slider (Count / Density / Regularity / Distribution — or Per 100 wu
/ Width / Smoothness in Path mode) to re-roll the preview with the
same region.  The in-panel Apply button + the floating-bar Apply button
are both disabled until the preview contains at least one point.</p>

<h3>Hex Placement group (Hex mode)</h3>
<p>Visible only when Mode = Hex.  Lets you drop N assets per selected
hex in a single undoable batch.  The Scale group's Base Scale is
still honoured (as the default base in the Per-Asset Sizes dialog),
but the following controls are <b>hidden or disabled in Hex Mode</b>
to avoid conflicts with the Hex-specific sampling:</p>
<ul>
  <li><b>Placement group</b> (Snap-to-Hex, Rasterize, Radius,
      Randomize+Abundance) — Hex Mode drives asset selection via
      multi-select directly in the picker + the Per-Asset Sizes
      dialog instead.</li>
  <li><b>Rotation group</b> — Hex Mode always uses a fully random
      rotation per stamp.</li>
  <li><b>Random Size</b> checkbox — Per-asset size variance lives in
      the Per-Asset Sizes dialog (independent + / − sliders per
      asset).</li>
</ul>

<h4>Multi-select in the Asset picker (Hex Mode)</h4>
<p>Entering Hex Mode switches the asset picker into a toggle multi-
select:</p>
<ul>
  <li>Click a tile to <b>add</b> it to the selection; click again to
      <b>remove</b> it.</li>
  <li><b>Blue border</b> — exactly one asset selected (behaves like
      a single-asset picker at placement time).</li>
  <li><b>Green border</b> — two or more assets selected (treated as
      a pool; each stamp picks one at random, honouring Abundance
      weights if configured).</li>
  <li>The Per-Asset Sizes dialog lists every currently-selected
      asset for role + size configuration.</li>
</ul>

<ul>
  <li><b>Assets per Hex</b> spin — Base count placed in each selected
      hex (0..50).  Can be increased per hex by the +N variance
      controls below (never decreased — Hex Mode's count variance is
      positive-only).</li>
  <li><b>Max Delta</b> dropdown (0..3) — Maximum positive addition on
      top of the base count.  Setting Max Delta = N creates N per-step
      <b>+1 Chance</b>, <b>+2 Chance</b>, … <b>+N Chance</b> rows
      below.  Delta = 0 disables the variance (every hex gets exactly
      Assets-per-Hex).</li>
  <li><b>+N Chance</b> rows (0 %..100 % each) — Dynamically created,
      one per step up to Max Delta.  <b>Mutually exclusive slots</b>:
      per hex ONE random uniform roll picks either +1, +2, …, +N, or
      nothing.  The remaining probability (100 % − sum) is the chance
      that no extra asset spawns.  Example: Assets per Hex = 1,
      Delta = 2, +1 Chance = 40 %, +2 Chance = 10 % → 50 % of hexes
      stay at 1 asset, 40 % get 2 assets, 10 % get 3 assets.  A sum
      label below the rows warns if the total exceeds 100 % (excess
      slots are silently ignored).</li>
  <li><b>Prevent Pixel Overlap</b> checkbox — When ON, every candidate's
      visible-pixel footprint is tested against the opaque-pixel mask
      of assets already placed in the <i>same hex</i>; any overlap
      rejects the candidate and the sampler tries another position.
      Transparent borders may still overlap — only visible pixels
      count.  Occupancy resets per hex so adjacent hexes don't influence
      each other.  Slightly slower preview compute.</li>
  <li><b>Per-Asset Sizes…</b> button — Opens a dialog listing every
      currently-pickable asset (the active single asset, or the
      Randomize pool when Randomize is on).  Each row has three
      sliders (with matching spin boxes) controlling the random
      scale roll:
      <ul>
        <li><b>Base Scale</b> slider (0.05× .. 10.0×) — Centre of
            the roll range.</li>
        <li><b>Variance −</b> slider (0 % .. 90 %) — How much SMALLER
            the roll may go, as a percentage of base.</li>
        <li><b>Variance +</b> slider (0 % .. 90 %) — How much LARGER
            the roll may go, as a percentage of base.  Independent
            from Variance − so you can bias the distribution (e.g.
            Variance − = 40 %, Variance + = 5 % → mostly shrinks,
            rarely grows).</li>
      </ul>
      At placement, each stamp rolls uniformly in
      [base × (1 − Variance −), base × (1 + Variance +)].  The right
      pane shows a live preview of ONE project hex at exact grid
      scale with the selected asset at its current size, plus a
      cyan-tinted silhouette of the asset at the max roll
      (base × (1 + Variance +)) and an orange-tinted silhouette at
      the min roll (base × (1 − Variance −)) so you see exactly how
      big / small the random variants can get.
      The initial Base Scale for any newly-listed asset comes from
      the Scale group's live <code>placement_scale</code>, so the
      dialog respects whatever you already set.<br>
      Below the variance rows sits a <b>Role</b> toggle (Base /
      Addition / Both) that controls which "slot" of the per-hex
      count the asset is eligible for:
      <ul>
        <li><b>Base</b> — Only the fixed Assets-per-Hex slots.</li>
        <li><b>Addition</b> — Only the +N variance extras.</li>
        <li><b>Both</b> (default) — Eligible for both slots.</li>
      </ul>
      Each list row shows its role as a short suffix ([B], [A] or
      [B+A]).  Empty role pools produce fewer assets at placement
      time — no cross-role fallback.  "Apply to All" copies the
      current row's sizes AND role to every asset; "Reset Row"
      resets to the live Scale-group base + 0 % / 0 % + "Both".
      Per-asset overrides take precedence over the Place group's
      placement_scale / Random Size range.</li>
</ul>

<p><b>Random Rotation note:</b> Hex Mode <i>always</i> uses a fully
random rotation per stamp — the Rotation group in the Place section
is hidden while Hex is active to avoid confusion.</p>

<h4>Hex-mode interaction</h4>
<ul>
  <li><b>Left click on hex</b> — Adds the hex to the selection (cyan
      highlight).</li>
  <li><b>Right click on hex</b> — Removes the hex from the selection.</li>
  <li><b>Drag with LMB / RMB</b> — Multi-hex add / remove while
      dragging.</li>
  <li><b>Floating Apply / Abort bar</b> at the top of the canvas —
      same bar as Scatter.  Green Apply (counts the stamps about to
      be placed), red Abort (shows the Hex count).  Also bound to
      <code>Enter</code> / <code>Esc</code>.</li>
</ul>

<h4>Position sampling</h4>
<p>Within each selected hex the placer samples random (x, y)
candidates and accepts a candidate only when the asset's <b>visible
pixels</b> (alpha &gt; 0) stay fully inside the hex polygon.  Fully
transparent borders are allowed to extend past the edge — only opaque
pixels must stay contained.  Each stamp re-rolls Random Size /
Random Rotation / Randomize+Abundance independently, matching
Scatter.  If the sampler cannot fit the requested N inside a hex
after 40 attempts per stamp, it simply places fewer assets.</p>

<h3>Eraser group (Erase mode)</h3>
<p>Unified layout across Image / Asset / Draw layers — three
controls in a single <b>Eraser</b> group box that only appears when
Erase mode is active.</p>
<ul>
  <li><b>Size</b> slider / spinbox — Eraser brush diameter (1 – 300
      world px).  Also adjustable via <code>[</code> / <code>]</code>
      (Shift for a larger step) or <code>Ctrl + Drag</code> on the
      canvas.</li>
  <li><b>Hardness</b> slider / spinbox (0 – 100 %) — 100 % = sharp
      circular edge.  Lower values switch the eraser to a radial
      DestinationOut gradient so the erased boundary fades gradually
      into the visible assets instead of a stamped circle rim.  Inner
      core fraction equals the hardness value (e.g. 50 % → solid
      centre half, outer half feathered).</li>
  <li><b>Restore Erase Mask</b> button — Removes the erase mask
      entirely so every previously-erased asset becomes fully visible
      again.  Undoable.</li>
</ul>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Place</td><td>Left Click</td><td>Drops the current asset at
    the cursor (with current scale / rotation / placement options).</td></tr>
<tr><td>Place</td><td>Left Drag</td><td>Stamps the asset continuously
    along the drag path.  Rate limited by Placement options.</td></tr>
<tr><td>Place</td><td><code>Ctrl</code> + Left Click &amp; Drag</td><td>
    Live-adjusts the placement Scale.  Vertical mouse movement scales
    the value; no stamp is placed during the drag.</td></tr>
<tr><td>Place</td><td><code>Alt</code> + Left Click &amp; Drag</td><td>
    Live-adjusts the placement Rotation.  Vertical mouse movement
    rotates; no stamp is placed during the drag.</td></tr>
<tr><td>Place</td><td>Right Click</td><td>Removes the asset under the
    cursor.</td></tr>
<tr><td>Select</td><td>Left Click on asset</td><td>Selects the asset.
    Options panel syncs to it.</td></tr>
<tr><td>Select</td><td>Left Drag on asset body</td><td>Moves the
    selected asset.</td></tr>
<tr><td>Select</td><td>Left Drag on corner handle</td><td>Resizes the
    asset.</td></tr>
<tr><td>Select</td><td>Left Drag on green rotation handle</td><td>
    Rotates the selected asset.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the asset under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selection by one
    pixel.  Shift+Arrow for a larger step.</td></tr>
<tr><td>Select</td><td><code>Ctrl + C / V</code></td><td>Copy / paste
    the selected asset.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Erase</td><td>Left Drag</td><td>Carves the layer-level
    erase mask under the brush.</td></tr>
<tr><td>Erase</td><td><code>Ctrl</code> + Left Click &amp; Drag</td><td>
    Live-resize the eraser.  Vertical mouse movement scales the
    diameter; no erasing during the drag.</td></tr>
<tr><td>Erase</td><td><code>Shift</code> + Left Drag</td><td>Restore
    stroke — paints the original mask back under the brush (inverse
    erase).</td></tr>
<tr><td>Erase</td><td><code>[</code> / <code>]</code></td><td>Shrink
    / grow eraser radius.</td></tr>
<tr><td>Hex</td><td>Left Click on hex</td><td>Adds the hex to the
    selection (or drag for multiple).</td></tr>
<tr><td>Hex</td><td>Right Click on hex</td><td>Removes the hex from
    the selection.</td></tr>
<tr><td>Hex</td><td><code>Enter</code></td><td>Commits the preview
    (places all stamps as one undoable batch).</td></tr>
<tr><td>Hex</td><td><code>Esc</code></td><td>Discards the current
    selection + preview.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
<tr><td>Any</td><td><code>E</code></td><td>Toggles Erase mode.</td></tr>
</table>
""")

_DOCS["layer_text"] = _page("Text Layer", """
<p>Arbitrary text objects anchored anywhere in world space — labels,
area names, hex callouts, scenario notes.</p>
<p><b>Hotkey:</b> <code>T</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Place</b> — Click on the canvas to drop the current text at
      that position.  Content, style and effects come from the Options
      panel.</li>
  <li><b>Select</b> (<code>V</code>) — Pick a text object, then move
      (drag), rotate (green handle), copy / paste / nudge.  The
      Options panel syncs to the selected text.</li>
</ul>

<h3>Presets group</h3>
<p>Preview strip + preset combo + Load / Save / Del + Expand.  Presets
capture font, style, outline, shadow and all other parameters.  See
the <b>Common Tool-Options Patterns</b> page.</p>

<h3>Text group</h3>
<ul>
  <li><b>Content</b> text field — The text that will be placed next
      (Place mode) or the content of the currently selected text
      object (Select mode).  Multi-line is supported with Shift+Enter
      inside the field.</li>
  <li><b>Open Content on Placement</b> checkbox — When on, every Place-
      mode click opens a small prompt dialog where you type the text
      for that specific placement.  The dialog's input field is
      auto-focused — just start typing and press <code>Enter</code>
      (or click <b>OK</b>) to confirm.  <code>Esc</code> or <b>Cancel</b>
      aborts the placement.  The last-entered text is kept in the
      <b>Content</b> field so it pre-fills the next prompt.  Workflow
      tip: use this for long sessions where every label is different
      (hex names, notes, callouts) — faster than clearing the Content
      field between clicks.</li>
</ul>

<h3>Style group</h3>
<ul>
  <li><b>Font</b> combo — Any font installed on your system.  Shows a
      live font preview in the combo.</li>
  <li><b>Size</b> slider / spinbox — Font size in points (as rendered
      at hex-size scale).</li>
  <li><b>B / I / U</b> buttons — Bold, Italic, Underline toggles.</li>
  <li><b>Color</b> button — Text colour picker.</li>
  <li><b>Align</b> combo — Left / Center / Right.  Affects multi-line
      text alignment.</li>
  <li><b>Opacity</b> slider — Alpha of the text (0–100 %).</li>
  <li><b>Rotation</b> slider / spinbox — Free rotation (0–360°) with
      quick-rotation preset buttons (0 / 45 / 90 / 180 / 270°).</li>
  <li><b>Bend</b> slider / spinbox — Bends the baseline into an arc
      (−1.0 … +1.0).  Positive values arch upward, negative downward,
      zero is straight.  Each glyph is placed and rotated along the
      arc so text stays readable left-to-right.</li>
  <li><b>Draw over Grid</b> checkbox — Renders the text above the
      hex-grid overlay so grid lines don't pass through the glyphs.</li>
</ul>

<h3>Outline group</h3>
<ul>
  <li><b>Enable Outline</b> — Draws an outline around every glyph.</li>
  <li><b>Color</b> — Outline colour picker.</li>
  <li><b>Width</b> — Outline thickness in world units.</li>
</ul>

<h3>Shadow group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.  Applies to every text
object on the layer.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Place</td><td>Left Click</td><td>Drops the current text at
    the cursor, using the Content field and the Style / Outline /
    Shadow settings.</td></tr>
<tr><td>Place</td><td>Right Click</td><td>Deletes the text under the
    cursor.</td></tr>
<tr><td>Select</td><td>Left Click on text</td><td>Selects the text
    object.  Content, Style and Outline widgets sync to it.</td></tr>
<tr><td>Select</td><td>Double-click on text</td><td>Opens an inline
    text editor dialog so you can change the content without
    retyping into the Content field.</td></tr>
<tr><td>Select</td><td>Left Drag on text body</td><td>Moves the
    selected text.</td></tr>
<tr><td>Select</td><td>Left Drag on green rotation handle</td><td>
    Rotates the selected text.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the text under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selection by one
    pixel.  Shift+Arrow for a larger step.</td></tr>
<tr><td>Select</td><td><code>Ctrl + C / V</code></td><td>Copy / paste
    the selected text.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
</table>
""")

_DOCS["layer_hexside"] = _page("Hexside Layer", """
<p>Lines drawn along hex edges — rivers, walls, hedges, trenches,
coastlines, fortifications.  Edge-anchored, selectable objects with
automatic vertex-sharing so neighbouring hexsides meet cleanly at
corners.</p>
<p><b>Hotkey:</b> <code>H</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Place</b> — Click / drag along hex edges to drop a hexside on
      each.  Drag through many edges to place a run.</li>
  <li><b>Falloff</b> — Paints a terrain-blend gradient band along the
      edge, clipped to the neighbour hex.  Use for soft terrain
      transitions.</li>
  <li><b>Gradient</b> — Teeth or parallel-line decorators arranged
      along the edge — classic "forest edge" / "cliff" symbols.</li>
  <li><b>Select</b> (<code>V</code>) — Pick an existing hexside, drag
      endpoints or control points to warp it, edit per-object
      properties.</li>
</ul>

<h3>Presets group</h3>
<p>Standard preset UI.  See <b>Common Tool-Options Patterns</b>.
Presets include the shadow / bevel / structure effect fields.</p>

<h3>Hexside group (Place mode)</h3>
<p>Main appearance of the line.</p>
<ul>
  <li><b>Paint Mode</b> — Color or Texture.</li>
  <li><b>Color / Texture</b> sub-groups.</li>
  <li><b>Width</b> slider / spinbox — Line thickness in world
      units.</li>
  <li><b>Cap</b> combo — Endpoint shape:
      <ul>
        <li><b>Round</b> — Semi-circular cap (classic smooth
            termination).</li>
        <li><b>Flat</b> — Perpendicular square cut-off at the edge
            endpoint — crisp termination, useful for walls / fences
            where the line should visibly stop at the hex corner.</li>
        <li><b>Square</b> — Same perpendicular face as Flat, but
            extends by half the line width past the endpoint
            (Qt <code>SquareCap</code>).  Produces a short square
            stub at free ends — handy for a slightly chunkier,
            boxed look (e.g. palisade posts) while still joining
            cleanly at shared hex corners (the chain-based
            unified pass applies Miter join for both Flat and
            Square so adjacent hexsides fuse without a V-notch).</li>
      </ul>
      Applies to the main line AND the outline stroker (both color
      and texture paint modes).  Saved per hexside object, carried
      through presets and project files.</li>
  <li><b>Opacity</b> — Alpha of the main line (0.0–1.0).</li>
  <li><b>Hardness</b> — Edge softness (0–100 %).  1.0 = classic hard
      edge.  Lower values shrink the opaque core and fill the
      remaining width with low-alpha halo passes (constant total
      width), producing a feathered stroke.</li>
</ul>

<h3>Outline group</h3>
<ul>
  <li><b>Enable Outline</b>.</li>
  <li><b>Paint Mode</b> — Color or Texture.  Yes, outlines can be
      textured.</li>
  <li><b>Color / Texture</b> sub-groups.</li>
  <li><b>Width</b> — Outline thickness.</li>
  <li><b>Opacity</b> — Alpha of the outline (0.0–1.0).</li>
  <li><b>Draw Outline Above Shadow / Bevel</b> — Checkbox.  Draws the
      outline above the layer-level effects so it stays crisp.</li>
</ul>

<h3>Random group</h3>
<p>Catmull-Rom wavy variation.  Shared vertex displacement so
neighbouring hexsides meet cleanly at shared corners even when random
is on.</p>
<ul>
  <li><b>Enable Random</b> — Master toggle.</li>
  <li><b>Amplitude</b> — Maximum deviation from the straight edge
      centre, in world units.</li>
  <li><b>Offset</b> — Overall perpendicular shift of the line from
      the raw edge.  Useful for stacking two lines on the same edge
      (e.g. a river with a reflection).</li>
  <li><b>Distance</b> — Spacing of random control points along the
      edge.</li>
  <li><b>Endpoints</b> — Random endpoint displacement.  0 keeps ends
      locked to the edge corners.</li>
  <li><b>Jitter</b> — Extra noise on control points beyond the main
      amplitude.</li>
</ul>

<h3>Options group</h3>
<ul>
  <li><b>Taper Free Ends</b> — Narrows the width toward unconnected
      endpoints, hiding the abrupt termination.</li>
  <li><b>Length</b> — Fraction of the edge over which the taper
      applies (0.0–1.0).</li>
  <li><b>Shift</b> — Perpendicular offset from the edge centre.
      Useful when stacking two hexsides on the same edge.</li>
</ul>

<h3>Falloff group (Falloff mode)</h3>
<ul>
  <li><b>Width</b> — Band width perpendicular to the edge.</li>
  <li><b>Falloff</b> — Strength of the alpha fade (0–100 %).</li>
  <li><b>Random</b> — Edge variation applied to the band boundary.</li>
</ul>
<p>Produces a terrain-blend band half-inside each neighbour hex,
clipped to the neighbour polygon so colour never leaks past two
hexes.  Composited with max-compositing so overlapping bands do not
accumulate alpha.</p>

<h3>Gradient group (Gradient mode)</h3>
<ul>
  <li><b>Type</b> combo — Teeth or Lines.  Swaps the sub-controls
      below.</li>
</ul>
<h4>Teeth sub-group</h4>
<ul>
  <li><b>Count</b> — Number of teeth along the edge.</li>
  <li><b>Size</b> — Base size of each tooth.</li>
  <li><b>Length</b> — Perpendicular length of each tooth
      (0 = flat).</li>
  <li><b>Color</b> — Tooth colour.</li>
  <li><b>Opacity</b> — Alpha of the teeth.</li>
</ul>
<h4>Lines sub-group</h4>
<ul>
  <li><b>Color</b> — Line colour.</li>
  <li><b>Count</b> — Number of parallel lines.</li>
  <li><b>Length</b> — Perpendicular length of each line.</li>
  <li><b>Width</b> — Thickness of each line.</li>
  <li><b>Curve</b> — Curvature of each line (0 = straight).</li>
  <li><b>Bend</b> — Bends each line along the edge direction.</li>
  <li><b>Opacity</b> — Alpha of the lines.</li>
</ul>

<h3>Shadow group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.</p>

<h3>Bevel &amp; Emboss group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.  Contains the Enable
Structure sub-section for texture-based bump mapping.</p>

<h3>Map Frame group</h3>
<ul>
  <li><b>Create Map Frame</b> button — Places a hexside on every outer
      boundary edge of the map using the current tool settings.  Any
      pre-existing hexside on a boundary edge is replaced.  All
      placements happen in a single CompoundCommand so one
      <code>Ctrl+Z</code> undoes the entire frame.</li>
</ul>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Place</td><td>Left Click near edge</td><td>Places a hexside on
    the clicked edge.</td></tr>
<tr><td>Place</td><td>Left Drag</td><td>Places hexsides on every edge
    the drag crosses.</td></tr>
<tr><td>Place</td><td>Right Click near edge</td><td>Deletes the
    hexside on that edge.</td></tr>
<tr><td>Falloff</td><td>Left Click / Drag</td><td>Paints a
    falloff gradient band along the clicked edges.</td></tr>
<tr><td>Falloff</td><td>Right Click</td><td>Removes the falloff
    band from the edge under the cursor.</td></tr>
<tr><td>Gradient</td><td>Left Click / Drag</td><td>Places a teeth-
    or lines-decorated hexside on each edge.</td></tr>
<tr><td>Gradient</td><td>Right Click</td><td>Deletes the hexside
    under the cursor.</td></tr>
<tr><td>Select</td><td>Left Click on hexside</td><td>Selects the
    hexside.  Options panel syncs to it.</td></tr>
<tr><td>Select</td><td>Left Drag on endpoint / control point</td><td>
    Warps the hexside by moving that point.  Endpoints snap to the
    shared vertex with neighbours.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the hexside under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selection.  Shift
    for larger step.</td></tr>
<tr><td>Select</td><td><code>Ctrl + C / V</code></td><td>Copy / paste
    the selection.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
</table>
""")

_DOCS["layer_border"] = _page("Border Layer", """
<p>Thick decorative lines along hex edges — zone borders, territory
boundaries, hedges, railway tracks, political frontiers.</p>
<p><b>Hotkey:</b> <code>O</code></p>

<h3>Two borders per shared edge</h3>
<p>Borders are owned by the hex you placed them from.  A shared edge
can hold two independent borders — one anchored to each neighbour.
Each owner keeps its own offset and miter-trim, so same-owner
neighbours meet cleanly at corners while cross-owner borders can
freely overlap.  Right-click deletes only the border owned by the
hovered hex.</p>

<h3>Mode group</h3>
<ul>
  <li><b>Place</b> — Click near an edge to drop a border on that edge
      owned by the clicked hex.  Drag to place runs.</li>
  <li><b>Select</b> (<code>V</code>) — Pick a border, drag to move
      offset, edit per-object properties, delete.</li>
</ul>

<h3>Presets group</h3>
<p>Standard preset UI.  Presets include the shadow effect.</p>

<h3>Color group</h3>
<ul>
  <li><b>Color</b> button — Border colour picker.</li>
  <li><b>Palette</b> combo + <b>Manager…</b> button.</li>
  <li><b>Swatch grid</b>.</li>
  <li><b>Width</b> slider / spinbox — Line thickness in world units.</li>
  <li><b>Opacity</b> slider — Alpha of the main line (0.0–1.0).</li>
  <li><b>Offset</b> slider — Perpendicular offset from the edge centre
      (0–50 world units).  Combined with miter-trim at same-owner
      shared corners so adjacent offset-borders meet cleanly.</li>
</ul>

<h3>Line Type group</h3>
<ul>
  <li><b>Type</b> combo:
      <ul>
        <li><b>Solid</b> — Continuous line.</li>
        <li><b>Dotted</b> — Row of dots.  Diameter = Element Size.</li>
        <li><b>Dashed</b> — Row of dashes.  Length = Element Size.</li>
        <li><b>Dash-Dot</b> — Alternating dash + round dot separated
            by gaps.  Dash length = Element Size, dot diameter = Width,
            spacing = Gap Size (used twice per period: after the dash
            AND after the dot).  Rendered in TWO pen passes so the
            user-chosen Cap applies to the dashes while the embedded
            dot is always round.  Outline (if enabled) inherits the
            dash-dot geometry — each dash gets its own outline band
            (wider pen under, narrower main pen on top) and each dot
            gets a stand-alone outline ellipse whose radius is capped
            by half the gap so a visible slice of background always
            remains between dot outline and dash outline, even at
            large outline widths.</li>
        <li><b>Hatch</b> — Band of parallel short strokes along the
            edge.  Element Size controls the band width, Gap Size the
            spacing between strokes.</li>
      </ul>
  </li>
  <li><b>Element Size</b> slider / spinbox — Dash length, dot diameter,
      or hatch band width (depending on Type).</li>
  <li><b>Gap Size</b> slider / spinbox — Spacing between elements.</li>
  <li><b>Cap</b> combo — Flat / Round / Square.  Used for Solid,
      Dashed and Dash-Dot lines (applies to the dashes of Dash-Dot;
      the embedded dots are always round).  Dotted always uses Round
      so dots stay circular; Hatch uses Flat.  The outline inherits
      the same cap.</li>
  <li><b>Hatch Rotation</b> slider / spinbox (Hatch only) —
      World-space angle (0–180°) of the hatch strokes.  All hex edges
      on the map share the same visual hatch direction, so stripes
      march across the whole map at one consistent angle.</li>
  <li><b>Fixed count</b> checkbox — When on, places exactly
      <b>Count</b> evenly-spaced elements per stroke instead of using
      Gap Size.  Available for Dotted / Dashed / Hatch; disabled for
      Solid and Dash-Dot (Dash-Dot carries two element types so
      fixed-count placement is not meaningful there).</li>
  <li><b>Count</b> spinbox (Fixed count on) — Number of elements per
      stroke.</li>
  <li><b>Include hex corners</b> checkbox (Fixed count on) — When on,
      the first and last element sit on the hex corners; neighbouring
      borders at the same corner are de-duped so only one draws the
      corner element (no doubled dots at junctions).  When off, the
      corners stay empty and all N elements sit inside the stroke.</li>
</ul>

<h3>Outline group</h3>
<ul>
  <li><b>Enable Outline</b>.</li>
  <li><b>Color</b> + palette + swatch grid.</li>
  <li><b>Width</b> — Outline thickness.</li>
  <li><b>Opacity</b> — Outline alpha (0.0–1.0, independent of main
      line).</li>
</ul>
<p>Outlines are miter-trimmed at shared same-owner corners and are
carved around dash / dot / hatch patterns so the outline fits the
visible elements, not a solid line.</p>

<h3>Shadow group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Place</td><td>Left Click near edge</td><td>Places a border on
    that edge, owned by the hex closer to the click.</td></tr>
<tr><td>Place</td><td>Left Drag</td><td>Places borders on every edge
    the drag crosses.</td></tr>
<tr><td>Place</td><td>Right Click near edge</td><td>Deletes only the
    border owned by the hex nearer the click (two-owner edges keep
    the other border intact).</td></tr>
<tr><td>Select</td><td>Left Click on border</td><td>Selects the
    border.  Options panel syncs to it.</td></tr>
<tr><td>Select</td><td>Left Drag</td><td>Adjusts the border offset
    perpendicular to its edge.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the border under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selected offset.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
</table>
""")

_DOCS["layer_path"] = _page("Path Layer (Center-to-Center)", """
<p>Smoothed lines connecting hex centres — roads, rail tracks,
regional borders, communication lines.  Each path segment runs between
two adjacent hex centres and keeps a canonical edge identity so
networks stay connected across hexes.</p>
<p><b>Hotkey:</b> <code>P</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Place</b> — Click / drag to place path segments between hex
      centres.  Segments auto-connect at shared vertices.</li>
  <li><b>Select</b> (<code>V</code>) — Pick a path segment, drag
      control points along a segment to warp it; endpoints snap to
      the shared vertex with neighbours.</li>
  <li><b>Draw on Bottom</b> checkbox — Inserts newly created segments
      at the bottom of the layer's object list so they render below
      earlier segments.  Useful for layered "below bridge" effects.</li>
</ul>

<h3>Presets group</h3>
<p>Shared preset pool with Freeform Path — a preset saved from one is
usable in the other.  The Smoothness field is Freeform-only; when
saving from this tool the existing smoothness value is preserved so
Freeform users' settings are not clobbered.  Presets include the
shadow / bevel / structure effect fields.</p>

<h3>Main Path group</h3>
<p>Main stroke appearance.</p>
<ul>
  <li><b>Paint Mode</b> — Color or Texture.</li>
  <li><b>Color / Texture</b> sub-groups.</li>
  <li><b>Width</b> slider / spinbox — Line thickness.</li>
  <li><b>Opacity</b> — Main-line alpha (0.0–1.0).</li>
  <li><b>Hardness</b> — Soft outer edges (same mechanism as
      Hexside).</li>
  <li><b>Type</b> combo — Solid / Dashed / Dotted.</li>
  <li><b>Dash</b>, <b>Gap</b>, <b>Cap</b> — Visible for non-solid
      types.  Dashes in curves use an arc-length-linear distribution
      and each dash is drawn as a straight chord of equal length — no
      trapezoidal taper in sharp bends.</li>
</ul>

<h3>Background Path group</h3>
<p>Up to three background strokes drawn behind the main line (BG 1 =
closest to main line, BG 2 beneath it, BG 3 at the very bottom).  Each
is fully independent and uses the main-line path geometry.</p>
<ul>
  <li><b>Enable Background Path</b> — Turns on the first background
      (BG 1).</li>
  <li><b>Number of Paths</b> combo (1 / 2 / 3) — Picks how many
      background strokes are active:
      <ul>
        <li><b>1</b> — only BG 1</li>
        <li><b>2</b> — BG 1 + BG 2 (second background drawn underneath
            BG 1, typically wider / darker for a double-rim look)</li>
        <li><b>3</b> — BG 1 + BG 2 + BG 3 (third background underneath
            BG 2 for a triple-rim)</li>
      </ul>
      Dropdown is always enabled; picking any value automatically
      activates BG 1 if it was off.</li>
  <li><b>BG 1 / BG 2 / BG 3 tab buttons</b> — Below the dropdown.  One
      button per active BG slot determines which background's tool
      options are currently visible.  Only the slots allowed by the
      Number of Paths value are clickable; the others are greyed out.
      Tab switch is pure UI — the hidden BG options remain configured
      and keep rendering.</li>
</ul>
<p>Each background has its own full appearance stack, identical in
structure to the Main Path group:</p>
<ul>
  <li><b>Paint Mode</b> + <b>Color</b> + <b>Texture</b> sub-groups.</li>
  <li><b>Width</b> — Background width (typically wider than the main
      line, and growing further out toward BG 2 / BG 3).</li>
  <li><b>Opacity</b>, <b>Hardness</b>.</li>
  <li><b>Type</b>, <b>Dash</b>, <b>Gap</b>, <b>Cap</b>.</li>
  <li><b>Render as Ring</b> checkbox — Renders the background as a
      ring (background width minus main-line width) so the main stroke
      stays visible through it, producing an outlined-road look.
      Independent flag for BG 1, BG 2 and BG 3.</li>
</ul>

<h3>Random group</h3>
<ul>
  <li><b>Enable Random</b> — Catmull-Rom wavy variation; shared
      vertex displacement keeps networks connected.</li>
  <li><b>Amplitude</b> — Maximum deviation from the straight
      centre-to-centre line.</li>
  <li><b>Offset</b> — Perpendicular offset of the whole path.</li>
  <li><b>Distance</b> — Spacing of random control points.</li>
  <li><b>Endpoint</b> — Random displacement of the path endpoints.</li>
  <li><b>Jitter</b> — Extra noise on the control points.</li>
</ul>

<h3>Shadow group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.</p>

<h3>Bevel &amp; Emboss group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.  Includes the Enable
Structure sub-section for texture bump mapping.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Place</td><td>Left Click on hex</td><td>Starts a path at that
    hex centre.</td></tr>
<tr><td>Place</td><td>Left Drag through hexes</td><td>Places path
    segments between every adjacent hex the drag crosses.</td></tr>
<tr><td>Place</td><td>Right Click on segment</td><td>Deletes the
    segment under the cursor.</td></tr>
<tr><td>Select</td><td>Left Click on segment</td><td>Selects the
    segment.  Options panel syncs to it.</td></tr>
<tr><td>Select</td><td>Left Drag on segment</td><td>Drags a control
    point along the segment to warp it.  Endpoints snap to shared
    vertices with neighbours.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the segment under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selection.</td></tr>
<tr><td>Select</td><td><code>Ctrl + C / V</code></td><td>Copy / paste
    the selected segment.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
</table>
""")

_DOCS["layer_freeform"] = _page("Freeform Path Layer", """
<p>Hand-drawn paths not tied to hex centres.  Automatic Catmull-Rom
smoothing + Douglas-Peucker simplification.  Great for coastlines,
irregular roads, rivers that don't follow hex edges.</p>
<p><b>Hotkey:</b> <code>R</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Draw</b> — Freehand drawing with the mouse.  Also supports
      Shift-click waypoint polylines.</li>
  <li><b>Select</b> (<code>V</code>) — Pick a path, drag endpoints or
      interior waypoints to warp it, edit per-object properties.</li>
  <li><b>Draw on Bottom</b> checkbox — Inserts new paths below earlier
      paths on the same layer.</li>
  <li><b>Snap to endpoints</b> checkbox — When on, strokes released
      close to an existing path's endpoint are automatically appended
      to that path (merging or looping as appropriate).</li>
</ul>

<h3>Drawing gestures</h3>
<table>
<tr><th>Input</th><th>Action</th></tr>
<tr><td>Left Drag</td><td>Freehand stroke.  Simplified on release.</td></tr>
<tr><td><code>Shift</code> + Left Click</td><td>Append a waypoint to a
    straight-line polyline.</td></tr>
<tr><td><code>Shift</code> + Left Press-Hold-Release</td><td>Draw-Layer
    style: a <b>single</b> press-hold-release commits ONE finished
    segment (two vertices + optional bend) just like a stroke in the
    Draw layer.  Press anchors the start vertex, hold-drag shows the
    live preview, release commits the end vertex at the release
    position and finalises the path.  While the mouse is held you can
    press <code>Alt</code> to bend the live segment into an arc — the
    arc is finalised too on release (see Shift+Alt below).  A pure
    click (no drag, no bend) just adds the one vertex and stays in
    multi-click polyline mode as before.</td></tr>
<tr><td>Left Click (during polyline)</td><td>Commit the polyline at
    the current point.</td></tr>
<tr><td><code>Enter</code></td><td>Commit pending polyline.</td></tr>
<tr><td><code>Escape</code> / Right Click</td><td>Cancel pending
    polyline.</td></tr>
<tr><td>Right Click</td><td>Delete the path under the cursor.</td></tr>
<tr><td><code>Ctrl</code> + release</td><td>Invert the "Snap to
    endpoints" setting for the just-released stroke.</td></tr>
</table>
<p>Strokes may start outside the hex grid but are not rendered there —
the committed path is clipped to the grid when the layer's
clip-to-grid flag is on (default).</p>

<h3>Presets group</h3>
<p>Shared preset pool with the Center Path tool.  See that page for
details.  The <b>Smoothness</b> value in the preset is applied to the
tool when loaded here (Center Path has no Smoothness UI).</p>

<h3>Main Path group</h3>
<p>Identical structure to the Center Path's Main Path group — Paint
Mode, Color / Texture sub-groups, <b>Width</b>, <b>Opacity</b>,
<b>Hardness</b> (soft outer-edge halo), <b>Type</b> (Solid / Dashed /
Dotted) with Dash / Gap / Cap — with one addition:</p>
<ul>
  <li><b>Smoothness</b> slider — Controls the Douglas-Peucker
      simplification tolerance applied on stroke release.  0 = keep
      every sampled point; 1 = heavy simplification.  Also used for
      the Catmull-Rom tension.</li>
</ul>

<h3>Background Path group</h3>
<p>Up to three background strokes with the full styling stack from
Center Path: Paint Mode + Color / Texture, Width, <b>Opacity</b>,
<b>Hardness</b> (directly below Opacity), Type / Dash / Gap / Cap,
plus <b>Render as Ring</b> per BG.</p>
<p>The <b>Number of Paths</b> dropdown selects how many background
slots are active (1 / 2 / 3).  Below the dropdown, three tab buttons
<b>BG 1 / BG 2 / BG 3</b> let you jump between the three option
blocks — only the slots allowed by the dropdown are clickable; only
one BG's options are visible at a time to keep the panel compact.</p>

<h3>Mid-stroke Shift (straight-line segment while drawing)</h3>
<p>Pressing <code>Shift</code> during a freehand stroke pauses point
sampling and anchors the stroke at the most recently committed sample.
A straight preview line follows the cursor from the anchor until Shift
is released, at which point the final cursor position is appended as
the next sample and the straight segment becomes part of the stroke.
Freehand drawing resumes immediately; press Shift again later to add
another straight segment within the same stroke.</p>

<h4>Bend straight segments — <code>Shift + Alt</code></h4>
<p>Available in THREE straight-line contexts, all with the same
<code>Alt</code>-plus-move controls:</p>
<ol>
  <li><b>Mid-stroke Shift</b> — Shift pressed <i>during</i> a freehand
      drag; the straight preview runs from the last freehand sample to
      the cursor.</li>
  <li><b>Shift+Click polyline (hover mode)</b> — after at least one
      vertex has been placed via Shift+Click, the preview runs from
      the last vertex to the hovering cursor.</li>
  <li><b>Shift+LMB press-hold (Draw-Layer style)</b> — Shift+LMB
      press anchors the start vertex; while the mouse stays held the
      preview runs from that vertex to the cursor.  Press
      <code>Alt</code> mid-hold to freeze the cursor as the endpoint
      and drive the apex with subsequent mouse motion exactly like
      the Draw layer.  <b>On LMB release the whole segment (straight
      or arc) is auto-committed as a finished freeform path</b> — same
      semantic as the Draw layer where release ends the stroke.  No
      stale hover line hangs around after.</li>
</ol>
<p>Workflow (same in all three contexts):</p>
<ul>
  <li>With Shift held, press <code>Alt</code> &mdash; the cursor
      position at that moment is <b>snapshotted as the fixed endpoint</b>
      of the curve (= where the straight line was going to end).</li>
  <li><b>Y drag (perpendicular to baseline)</b> &mdash; controls the
      <b>depth</b> of the bend.  Pushing the cursor further off the
      line deepens the bend.  Both sides work &mdash; cross the
      baseline to flip the curve direction.</li>
  <li><b>X drag (along the baseline)</b> &mdash; shifts the apex
      toward the anchor or endpoint, making the arc <b>asymmetric</b>
      (one side tightens, the other opens — the "radius" appears to
      change smoothly as you drag sideways).  A ~25-pixel dead-zone
      guards pure vertical drags from picking up a tiny horizontal
      jitter; past that threshold the shift ramps in smoothly.  The
      apex shift is clamped to ±40&nbsp;% of the baseline length so
      the arc always stays visibly bow-shaped — it never collapses
      into an S-curve.</li>
  <li>Release <code>Alt</code> to bake the arc into the stroke /
      polyline as a set of discrete samples.  The Shift anchor moves
      to the arc end so a subsequent Shift-move continues with
      another straight segment from the tip of the curve.  Press
      <code>Alt</code> again for the next bend.</li>
  <li>Releasing Shift (or the mouse) while <code>Alt</code> is still
      held bakes the arc as the final tail of the stroke.</li>
</ul>
<p>Internally the arc is a quadratic Bezier sampled at 24 points; the
usual Douglas-Peucker simplification at stroke commit still applies,
so overly dense arcs on flat sections don't bloat the saved path.</p>

<h3>Shadow / Bevel &amp; Emboss / Structure (layer-level)</h3>
<p>Same effects as the Center Path layer — see the <b>Effects
Reference</b> page.</p>

<h3>Snap to Endpoints behaviour</h3>
<p>Long paths that don't fit in one stroke can be drawn in several
pieces and merged automatically.  When the checkbox is on, a newly
released stroke is tested against every existing path's endpoints.
If the end lands close enough, the new stroke is appended to that
path (existing style wins).  When both ends snap, two paths are
joined into one (or the loop closes if both ends match the same
path).  A green circle at the target endpoint appears when the cursor
is within snap range.  Holding <code>Ctrl</code> at release inverts
the setting for that one stroke.</p>
""")

_DOCS["layer_blueprint"] = _page("Blueprint Layer", """
<p>A quick sketching layer for roughing out map layouts before committing
to real content.  Holds three loosely-coupled element types that share
the tool's current colour:</p>
<ul>
  <li><b>Marked hexes</b> — Per-hex colour tags with a semi-transparent
      fill and a solid outline (the "Commit Mode" look from the Fill
      tool).  Click a hex to toggle its mark on or off.</li>
  <li><b>Freeform paths</b> — Simple freehand-drawn strokes with a
      per-path colour, width and smoothness.</li>
  <li><b>Text labels</b> — Lightweight text pins at a world point; one
      colour, one point size, no font / rotation / outline.</li>
</ul>
<p>Each element stores its OWN colour, so a single Blueprint layer can
mix regions, hints, and text in different colours.  The tool's "current
colour" only affects NEW elements.</p>

<h3>Mode group (four modes)</h3>
<table>
<tr><th>Mode</th><th>Purpose</th></tr>
<tr><td><b>Hex</b></td><td>Left-click a hex to mark it; click a marked
    hex again to clear it.  Left-drag paints over a swath.  Right-click
    clears.</td></tr>
<tr><td><b>Freeform</b></td><td>Left-drag to draw a smooth stroke;
    Right-click deletes the path under the cursor.</td></tr>
<tr><td><b>Text</b></td><td>Left-click a world point; a dialog prompts
    for the label content.  Right-click deletes a text under cursor.</td></tr>
<tr><td><b>Select</b> (<code>V</code> toggles)</td><td>Pick + drag
    paths or texts; delete via <code>Del</code> or Right-click; nudge
    with the arrow keys (<code>Shift</code> = 10 px).  Double-click a
    text to edit its content.</td></tr>
</table>

<h3>Color group</h3>
<p>A single button opens the colour picker for the <i>current</i>
colour.  New hex marks / paths / texts use this colour; existing
elements are unaffected.</p>

<h3>Freeform group</h3>
<ul>
  <li><b>Size</b> slider + spin box — Stroke width in world pixels.</li>
  <li><b>Smoothness</b> slider — Douglas-Peucker simplification applied
      on release (0 = keep every sample, 100 % = heavy smoothing).  Also
      switches between straight segments (0) and Catmull-Rom curves.</li>
</ul>

<h3>Text group</h3>
<ul>
  <li><b>Size</b> slider + spin box — Font size in points for NEW texts.</li>
</ul>

<h3>Rendering</h3>
<p>Hex marks are drawn as semi-transparent polygons with a coloured
outline (same visual idiom as the Fill-tool "Commit Mode" preview).
Paths render as round-cap strokes.  Text is centred on its stored
anchor point.  Blueprint content is included in every export (PNG, PDF,
SVG) so it can either serve as a working overlay OR be left in the
final map as design annotation.</p>
""")

_DOCS["layer_shape"] = _page("Shape Layer", """
<p>Closed freeform shapes defined by a list of world-space points —
blobs, zones, areas with soft-edged fill and optional textured
outline.  Different from the Polygon layer in that shapes are drawn
by freehand or polygon placement and emphasise fill (not outline-only
primitives).</p>
<p><b>Hotkey:</b> <code>G</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Draw</b> — Freehand or polygon placement, depending on the
      modifier keys.  Drag = freehand, click = polygon vertex, Enter =
      commit.</li>
  <li><b>Select</b> (<code>V</code>) — Pick a shape, drag vertices,
      rotate, delete.</li>
</ul>

<h3>Fill group</h3>
<ul>
  <li><b>Paint Mode</b> — Color or Texture.</li>
  <li><b>Color / Texture</b> sub-groups.</li>
  <li><b>Opacity</b> — Fill alpha (0.0–1.0).</li>
  <li><b>Hardness</b> — Soft edge of the fill (0 = fully soft, 1.0 =
      hard edge).</li>
  <li><b>Smoothness</b> — Douglas-Peucker simplification tolerance on
      freehand strokes.</li>
</ul>

<h3>Outline group</h3>
<ul>
  <li><b>Enable Outline</b>.</li>
  <li><b>Paint Mode</b> — Color or Texture.</li>
  <li><b>Color / Texture</b> sub-groups.</li>
  <li><b>Width</b> — Outline thickness.</li>
</ul>

<h3>Shadow / Bevel &amp; Emboss / Structure (layer-level)</h3>
<p>Standard effects.  <b>Draw Outline Above Shadow / Bevel</b> toggle
keeps the outline crisp above the composite.  See the <b>Effects
Reference</b> page.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Draw</td><td>Left Drag</td><td>Freehand stroke — simplified on
    release.</td></tr>
<tr><td>Draw</td><td>Left Click</td><td>Polygon vertex placement.
    Subsequent clicks add vertices.</td></tr>
<tr><td>Draw</td><td><code>Enter</code></td><td>Commits the
    in-progress shape.</td></tr>
<tr><td>Draw</td><td><code>Escape</code> / Right Click</td><td>Cancels
    the in-progress shape.</td></tr>
<tr><td>Draw</td><td>Right Click on shape</td><td>Deletes the shape
    under the cursor.</td></tr>
<tr><td>Select</td><td>Left Click on shape</td><td>Selects the shape.
    Options panel syncs to it.</td></tr>
<tr><td>Select</td><td>Left Drag on body</td><td>Moves the selected
    shape.</td></tr>
<tr><td>Select</td><td>Left Drag on vertex handle</td><td>Moves that
    vertex.</td></tr>
<tr><td>Select</td><td>Left Drag on green rotation handle</td><td>
    Rotates the selected shape.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the shape under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selection.</td></tr>
<tr><td>Select</td><td><code>Ctrl + C / V</code></td><td>Copy / paste.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
</table>
""")

_DOCS["layer_sketch"] = _page("Polygon Layer", """
<p>Geometric shapes (rectangle, polygon, ellipse, line, freehand) for
administrative overlays — attack arrows, objective markers, zone
highlights.  Shown as "Polygon" in the Layer Panel.</p>
<p><b>Hotkey:</b> <code>S</code></p>

<h3>Mode group</h3>
<ul>
  <li><b>Draw</b> — Click / drag to place the active shape type.</li>
  <li><b>Select</b> (<code>V</code>) — Pick a shape, drag to move,
      resize via corner handles, rotate via the green handle.</li>
  <li><b>Draw over Grid</b> checkbox — Renders objects above the
      hex-grid overlay.</li>
</ul>

<h3>Shape group</h3>
<ul>
  <li><b>Type</b> combo:
      <ul>
        <li><b>Line</b> — Straight line segment.</li>
        <li><b>Rectangle</b> — Axis-aligned by default,
            Shift-constrained to a square.</li>
        <li><b>Polygon</b> — N-sided regular polygon with the
            <b>Sides</b> spinbox below.</li>
        <li><b>Ellipse</b> — Axis-aligned ellipse,
            Shift-constrained to a circle (same as the Perfect Circle
            checkbox below).</li>
        <li><b>Freehand</b> — Open or closed freehand path.</li>
      </ul>
  </li>
  <li><b>Sides</b> spinbox (Polygon only) — Number of sides (3+).</li>
  <li><b>Close Path</b> checkbox (Freehand only) — Closes the path so
      it can be filled.</li>
  <li><b>Perfect Circle</b> checkbox (Ellipse only) — Constrains to a
      circle without needing Shift.</li>
  <li><b>Snap to Grid</b> checkbox — Snaps vertices and bounding-box
      corners to the nearest hex centre or hex corner during
      placement.</li>
</ul>

<h3>Fill group</h3>
<ul>
  <li><b>Enable Fill</b> — Fills the closed shape.</li>
  <li><b>Paint Mode</b> — Color or Texture.</li>
  <li><b>Color / Texture</b> sub-groups.</li>
  <li><b>Opacity</b> — Fill alpha (0.0–1.0).</li>
</ul>

<h3>Outline group</h3>
<ul>
  <li><b>Enable Outline</b> — Draws the shape's outline.  The outline
      parameters stay in the model while disabled, so turning it back
      on restores them.</li>
  <li><b>Color</b> — Outline colour + palette + swatch grid.</li>
  <li><b>Width</b> — Outline thickness.</li>
  <li><b>Type</b> — Solid / Dashed / Dotted.</li>
  <li><b>Dash</b> / <b>Gap</b> (non-solid types).</li>
  <li><b>Cap</b> — Flat / Round / Square.</li>
</ul>

<h3>Shadow / Bevel &amp; Emboss / Structure (layer-level)</h3>
<p>Standard effects — see the <b>Effects Reference</b> page.</p>

<h3>Rotation group</h3>
<p>Pre-set rotation for newly drawn shapes + quick-rotation preset
buttons (0 / 45 / 90 / 180 / 270°).  Existing shapes can be rotated
in Select mode via their green rotation handle.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Draw</td><td>Left Drag</td><td>Draws the active shape.  For
    Rectangle / Ellipse / Line, the drag defines the bounding box;
    for Polygon, the enclosing circle; for Freehand, the path.</td></tr>
<tr><td>Draw</td><td><code>Shift</code> + Left Drag</td><td>Constrains
    Rectangle to a square, Ellipse to a circle, Line to multiples of
    15°.</td></tr>
<tr><td>Draw</td><td>Right Click on object</td><td>Deletes the object
    under the cursor.</td></tr>
<tr><td>Draw (Freehand)</td><td><code>Enter</code></td><td>Commits
    the in-progress freehand stroke.</td></tr>
<tr><td>Select</td><td>Left Click on object</td><td>Selects the
    object.  Options panel syncs to it.</td></tr>
<tr><td>Select</td><td>Left Drag on body</td><td>Moves the selected
    object.</td></tr>
<tr><td>Select</td><td>Left Drag on corner / vertex handle</td><td>
    Resizes / moves that vertex.</td></tr>
<tr><td>Select</td><td>Left Drag on green rotation handle</td><td>
    Rotates the selected object.</td></tr>
<tr><td>Select</td><td>Right Click</td><td>Deletes the object under
    the cursor.</td></tr>
<tr><td>Select</td><td>Arrow keys</td><td>Nudges the selection.  Shift
    for a larger step.</td></tr>
<tr><td>Select</td><td><code>Ctrl + C / V</code></td><td>Copy / paste.</td></tr>
<tr><td>Select</td><td><code>Delete</code></td><td>Deletes the
    selection.</td></tr>
<tr><td>Any</td><td><code>V</code></td><td>Toggles Select mode.</td></tr>
</table>
""")

_DOCS["layer_draw"] = _page("Draw Layer", """
<p>Freeform brush painting using a channel-mask system.  Each channel
has its own content (colour or texture) and its own painted alpha
mask.  Channels composite top-down inside the layer.  Think of it as
a mini Photoshop inside a layer: many independent content slots that
all share the same brush-painted mask shape.</p>
<p><b>Hotkey:</b> <code>D</code></p>

<h3>Mid-stroke Shift (straight-line segment while painting)</h3>
<p>Pressing <code>Shift</code> during a brush stroke pauses stamping
and anchors the straight-line preview at the most recently stamped
position.  A thin dashed cyan line follows the cursor from the anchor
until Shift is released, at which point brush stamps are interpolated
along that straight line in one commit.  The stroke continues from
the end of the straight segment, so you can freely mix curved freehand
and straight segments inside a single undo step.</p>
<p><b>Shift from the start of a stroke:</b> pressing Shift <i>before</i>
the mouse now opens the stroke directly in the straight-line-preview
state.  The anchor is the end of the previous stroke (if any),
otherwise this very press.  Dragging moves the preview endpoint;
releasing the mouse (or Shift) commits the straight line as brush
stamps.  This replaces the earlier "Shift+drag = flow-drag" shortcut
— flow is still adjustable from the Tool Options slider.  The
<b>Shift+click</b> straight-line-from-last-stroke-end shortcut keeps
working (it's the degenerate zero-drag case of the new flow).</p>

<h4>Bend straight segments — <code>Shift + Alt</code></h4>
<p>Activates whenever a straight-line Shift preview is visible —
both the mid-stroke case AND the Shift-at-press case — so you can
turn any straight segment into a curved one in a single continuous
gesture:</p>
<ul>
  <li>Press <code>Alt</code> with Shift still held &mdash; the cursor
      position at that moment is <b>snapshotted as the fixed endpoint</b>.
      The dashed preview switches from a straight line to a live arc.</li>
  <li><b>Y drag (perpendicular to baseline)</b> &mdash; controls the
      <b>depth</b> of the bend.  Both sides work &mdash; cross the
      baseline to flip the curve direction.</li>
  <li><b>X drag (along the baseline)</b> &mdash; shifts the apex
      toward the anchor or endpoint, making the arc <b>asymmetric</b>
      (one side tightens, the other opens — the "radius" appears to
      change smoothly as you drag sideways).  A ~25-pixel dead-zone
      guards pure vertical drags from picking up a tiny horizontal
      jitter; past that threshold the shift ramps in smoothly.  The
      apex shift is clamped to ±40&nbsp;% of the baseline length so
      the arc always stays visibly bow-shaped — it never collapses
      into an S-curve.</li>
  <li>Release <code>Alt</code> to <b>stamp brush dabs along the arc</b>
      with the usual spacing / flow / random-size settings, then keep
      the Shift anchor at the arc's tail so another Shift-move
      continues straight from the tip.  Press <code>Alt</code> again
      for the next bend.</li>
  <li>Releasing Shift or the mouse while <code>Alt</code> is still
      held bakes the arc as the final segment.</li>
</ul>
<p>Internally the arc is a 24-sample quadratic Bezier; each sub-
segment is stamped independently so the brush honours its
Soft/Hard / Random Size / Random Shape settings pixel-by-pixel just
like a freehand stroke.</p>

<h3>Mode group</h3>
<ul>
  <li><b>Draw</b> — Paint brush strokes onto the active channel's
      alpha mask.</li>
  <li><b>Fill</b> — Flood-fill the active channel's mask with its
      content.  Starts at the clicked position, floods connected
      pixels that were previously empty.
      <ul>
        <li><b>Expand</b> slider — Grows the filled region by N pixels
            after flooding, to close hairline gaps.</li>
      </ul>
  </li>
  <li><b>Erase</b> (<code>E</code>) — Removes painted regions from
      the active channel's mask.  Opens the <b>Eraser</b> group (Size +
      Hardness + Restore Erase Mask button) which replaces every other
      group except Mode.  Same layout as the Image and Asset layer
      eraser UIs.  See the <b>Eraser group</b> below.</li>
  <li><b>Scatter</b> — Paint MANY brush stamps at once over a region
      you define, instead of clicking each stamp by hand.  Ideal for
      seeding forests / scatter debris / grain-like textures with a
      stamp-based brush.  All stamps commit as ONE undo step.  See
      the <b>Scatter group</b> below.</li>
</ul>

<h3>Eraser group (Erase mode)</h3>
<p>Unified across Image / Asset / Draw layers — identical layout
and three controls in a single <b>Eraser</b> group box that only
appears when Mode = Erase.</p>
<ul>
  <li><b>Size</b> slider / spinbox (0.1 – 500.0 px) — Eraser brush
      diameter.  Also adjustable via <code>Ctrl + Drag</code> on the
      canvas.  Shares the field <code>tool.brush_size</code> with the
      draw brush — moving the slider in Erase mode changes it for
      draw too.</li>
  <li><b>Hardness</b> slider / spinbox (0 – 100 %) — SEPARATE from
      the draw-brush Hardness in the Brush group, so adjusting it
      here doesn't change your draw-brush hardness.  100 % = sharp
      circular edge; lower values produce a radial soft fringe via
      the same stamp-based mechanism the draw brush uses.</li>
  <li><b>Restore Erase Mask</b> button — Clears the ACTIVE channel's
      mask in one click (destructive: every painted pixel on this
      channel is gone).  Undoable — the mutation is wrapped in a
      DrawMaskCommand so <code>Ctrl+Z</code> brings the content
      back.</li>
</ul>

<h3>Scatter group (Scatter mode)</h3>
<p>Visible only when Mode = Scatter.  Scatters the current brush
(active channel's colour / texture / size / hardness / flow / random
family) over a user-defined region.</p>

<h4>Region</h4>
<ul>
  <li><b>Lasso</b> — Left-click-drag with the mouse to trace a freehand
      closed polygon.  Release = polygon closes, preview computes.
      Right-click cancels.</li>
  <li><b>Hex Select</b> — Left-click (or drag) hexes to add them to
      the selection (cyan highlight).  Right-click a highlighted hex
      to remove it.  The region is the union of all selected hexes.</li>
  <li><b>Path</b> — Left-click-drag to freehand-draw a line.  On
      release the raw stroke is simplified (Douglas-Peucker) and
      smoothed (Catmull-Rom) into a clean centreline; stamps are then
      distributed along that centreline with optional perpendicular
      jitter.  Count/Density/Distribution do NOT apply here — a
      dedicated <b>Per 100 wu / Width / Smoothness</b> group below
      replaces them.</li>
</ul>

<h4>Amount (Lasso / Hex Select only)</h4>
<p>Pick ONE basis for the stamp count:</p>
<ul>
  <li><b>Count</b> — Absolute number of stamps (slider 1..500 for
      coarse control, spin field accepts values up to 5000 for manual
      entry).  Same region → same count regardless of area.</li>
  <li><b>Density</b> — Stamps per 1000 world² (map area).  Total
      count scales with the selected region: bigger lasso → more
      stamps automatically.</li>
</ul>
<p>Disabled when Region = Path; the path group below takes over.</p>

<h4>Path group (Region = Path only)</h4>
<ul>
  <li><b>Per 100 wu</b> slider / spin — Stamps per 100 world-unit
      path length.  Total count scales with the drawn path's arc
      length — longer paths get more stamps automatically.  Range
      0.1..20.0 stamps per 100 world units.</li>
  <li><b>Width</b> slider / spin — Perpendicular jitter range in world
      units.  0 = every stamp sits exactly on the centreline; higher
      values scatter stamps symmetrically left/right of the line
      (shown as a translucent cyan band around the centreline in the
      overlay so you can see the jitter corridor).</li>
  <li><b>Smoothness</b> slider / spin (0 %..100 %) — Drives both the
      Douglas-Peucker simplification epsilon and the Catmull-Rom curve
      tension.  0 % = raw freehand polyline (all drag points kept);
      100 % = heavy simplification + max curvature.  Changing
      Smoothness after drawing re-smooths the existing path live.</li>
  <li><b>Along Jitter</b> slider / spin (0 %..100 %) — Randomly
      shifts each stamp forward / backward along the centreline.
      0 % = exact arc-length steps (perfectly even spacing),
      100 % = each stamp may move up to half a slice in either
      direction, enough to break the regular pattern.  Combines with
      Width: perpendicular jitter spreads sideways, Along Jitter
      spreads lengthwise.</li>
</ul>

<h4>Regularity</h4>
<p>Slider 0 %..100 %:</p>
<ul>
  <li><b>0 %</b> — Fully random; stamps may overlap any amount.</li>
  <li><b>50 %</b> — Each stamp keeps at least half the ideal-grid
      spacing (= √(area / N) × 0.5) from every other.  Looks organic
      yet visibly spaced.</li>
  <li><b>100 %</b> — Poisson-disk-like: every stamp keeps the full
      ideal-grid spacing → quasi-regular placement.</li>
</ul>

<h4>Distribution (Lasso / Hex Select only)</h4>
<p>Hidden when Region = Path (a linear region has no meaningful
radial centre).  Radial density gradient — concentrates stamps near
the centre of the region and thins them out toward the boundary.
Slider 0 %..100 %:</p>
<ul>
  <li><b>0 %</b> — <i>No effect</i>.  Stamps are distributed uniformly
      across the region (bounded only by Regularity and
      point-in-region tests).</li>
  <li><b>50 %</b> — Candidates near the region's bounding-box corners
      are accepted at half the probability of candidates at the centre
      → noticeable density falloff.</li>
  <li><b>100 %</b> — Candidates right at the farthest corner are
      rejected entirely; stamps strongly cluster near the centroid.
      Good for island-like shapes or soft-edged clearings.</li>
</ul>
<p>The gradient uses the region's bounding-box centre as the "centre"
and its half-diagonal as the normalisation radius.  For roughly
circular lassos this gives an intuitive centre-weighted falloff; for
long/thin shapes the centre still works but the density profile is
elongated along the long axis.  Combines freely with Regularity —
e.g. Regularity 40 % + Distribution 60 % gives spaced-out stamps that
also thin out toward the edge.</p>

<h4>Apply / Clear</h4>
<ul>
  <li><b>Apply</b> button (or <code>Enter</code>) — Paints all preview
      stamps into the active channel's mask.  Uses ONE undoable
      <code>DrawMaskCommand</code>, so Ctrl+Z reverts the whole batch
      at once.  <b>After Apply the lasso / hex selection + preview
      are fully reset</b> — define a new region for the next batch.</li>
  <li><b>Clear</b> button (or <code>Esc</code>) — Discards the region
      and preview without painting anything.</li>
</ul>

<h4>Floating Apply / Abort bar</h4>
<p>While any region is being defined (lasso in progress, lasso closed,
hexes selected, or a path drawn), a floating bar hovers at the top
of the canvas with two action buttons — same visual idiom as the
Fill-tool's Commit Delete bar:</p>
<ul>
  <li><b>Apply</b> (green) — Stamps every preview point into the
      active channel as one undoable batch, then clears the region.
      Mirrors the Apply button in the Scatter panel + the
      <code>Enter</code> shortcut.  The button text also shows the
      preview count (e.g. <code>Apply (42 stamps)</code>) and is
      disabled while the preview is empty.</li>
  <li><b>Abort</b> (red) — Discards the current selection (lasso /
      hex set / path) and the computed preview without painting.
      Same as pressing <code>Esc</code>.  In <b>Hex Select</b>
      sub-mode the button also shows the current hex count (e.g.
      <code>Abort (5 Hexes selected)</code>).</li>
</ul>
<p>The bar stacks below the Fill-tool's Commit / Commit Delete bars
when all three happen to be visible at once.</p>

<h4>Per-stamp randomisation</h4>
<p>If the active channel has <b>Random Size</b> or <b>Random Shape</b>
enabled, each scatter stamp re-samples those values independently —
so a batch of 50 stamps shows organic variation in size and silhouette
even though they all share the same brush base.  Stamps are allowed
to overflow the region's boundary at their outer silhouette; only the
stamp POSITION needs to sit inside the region.</p>

<h4>Preview</h4>
<p>Yellow dots show the computed stamp positions BEFORE Apply.
Change any slider (Count / Density / Regularity, or Per 100 wu /
Width / Smoothness in Path mode) to re-roll the preview with the
same region.  Switching between Lasso / Hex Select / Path clears the
region — pick the sub-mode first, THEN draw the region.</p>

<h3>Channels group</h3>
<p>List of named channels.  Each channel has its own content and
alpha mask; all channels composite top-down inside the layer.</p>
<ul>
  <li><b>Channel list</b> — Each row shows a visibility checkbox + the
      channel name.</li>
  <li><b>Visibility checkbox</b> — Shows or hides the channel without
      deleting it.</li>
  <li><b>Double-click name</b> — Rename inline.</li>
  <li><b>Add</b> button — Appends a new channel.  New channels inherit
      the current brush + content settings.</li>
  <li><b>Delete</b> button — Removes the selected channel.</li>
  <li><b>Up / Down</b> buttons — Reorder.  The top channel renders on
      top of lower channels.</li>
</ul>

<h3>Presets group</h3>
<p>Save and re-apply the complete Draw tool state — per-channel
settings (colour, texture, brush, hardness/flow, random-shape,
edge-bleed, fill-expand) <i>and</i> every layer-level effect
(outline, drop shadow, bevel & emboss, structure) — as a named
preset.</p>
<ul>
  <li><b>Preview strip</b> — Renders a horizontal painted band of the
      currently-selected preset so you can see colour, outline, shadow,
      bevel and structure at a glance.</li>
  <li><b>Preset combo</b> — Select from built-in presets (shipped with
      the app under <code>assets/presets/draw/</code>) and user presets
      (stored under <code>%APPDATA%/WargameMapTool/draw_presets/</code>).
      Built-in and user presets are merged alphabetically; identically
      named user presets shadow the built-in.</li>
  <li><b>Expand</b> button — Opens a side-panel dock listing every
      preset as a card with name + large preview.  Clicking a card
      applies that preset to the active channel.</li>
  <li><b>Load</b> button — Applies the selected preset's channel-level
      fields to the <b>active channel</b> AND its layer-level effects
      to the owning Draw layer.  Requires a channel to be selected
      (create one first with Channels → Add).</li>
  <li><b>Save</b> button — Captures the current channel + layer state
      as a new preset.  Prompts for a name; defaults to the currently
      selected preset so you can overwrite easily.  Built-in preset
      names are reserved.</li>
  <li><b>Del</b> button — Deletes the selected user preset.  Built-in
      presets cannot be deleted.</li>
</ul>
<p>Presets travel with Project Bundles (Export / Open Project Bundle)
so sharing a .hexmap-bundle also ships the sender's custom Draw
presets.  On the receiving end they land in the user preset directory
(with rename / skip / overwrite conflict handling from the bundle
import dialog).</p>

<h3>Channel Content group</h3>
<p>Content of the active channel.  All settings are per-channel —
switching channels restores every slider and picker from that
channel's saved state.</p>

<h4>Paint Mode</h4>
<p>Color or Texture.</p>

<h4>Color / Texture</h4>
<p>Shared Color + Texture sub-groups as everywhere else.</p>

<h4>Opacity</h4>
<p>Channel-level opacity (0.0–1.0).  Composited inside the layer before
layer opacity.</p>

<h3>Edge Bleeding group (per channel)</h3>
<p>Adds an edge chamfer that fades from the channel's content to a
separate edge colour or tiled texture, along the painted mask
boundary.  Great for weathering effects, foam / rim highlights and
terrain transitions.  Only available while the channel's Channel
Content is in <b>Color</b> mode.  Lives at the BOTTOM of the Draw
options panel (below Bevel &amp; Emboss) because it is a fine-tuning
pass applied after the main content + effects are set up.</p>
<ul>
  <li><b>Enable</b> — Explicit on/off switch.  Toggling does NOT lose
      the picked colour or texture.</li>
  <li><b>Paint Mode</b> — Color | Texture toggle, same idiom as
      Outline / Hexside / Fill.
      <ul>
        <li><b>Color</b> sub-group: colour button + palette combo +
            Manager button + swatch grid (same layout as other Color
            pickers across the app).</li>
        <li><b>Texture</b> sub-group: Game / Category / Search filters,
            scrollable thumbnail grid, Manager button, Zoom slider
            (0.1x – 10.0x), Rotation slider + preset buttons
            (0, 60, 90, 120, 180, 270°).  Textures are tiled
            world-locked so adjacent channels stay aligned.</li>
      </ul>
  </li>
  <li><b>Distance</b> — Thickness of the edge chamfer in mask pixels
      (1 – 100).  Controls how far the edge source bleeds inward.</li>
  <li><b>Organic</b> — Value-noise amplitude on the chamfer boundary
      (0.0 – 1.0).  Higher values give rougher, less uniform edges.
      0 = perfectly smooth gradient.</li>
</ul>

<h3>Brush group</h3>
<p>Besides PNG brushes the library ships a family of PROCEDURAL
brushes that are generated in native pixel resolution at every brush
size, so they stay sharp even when the Size slider is dialed way up
(unlike PNG brushes, which can look blocky when scaled beyond their
native size).  The brush grid is sorted ALPHABETICALLY by display
name.</p>
<ul>
  <li><b>Round Hard / Round Soft</b> — Classic round brushes.</li>
  <li><b>Grunge</b> — Round silhouette + dense crosshatch of random
      scratches.  For mud / dirt / weathering patches.</li>
  <li><b>Grunge Thin</b> — Same round silhouette as Grunge but with
      THINNER crosshatch lines.  Lighter weathering overlay.</li>
  <li><b>Grunge Sparse</b> — Irregular polygon silhouette + ONE short
      thin scratch.  Lighter, airier dirt look than Grunge.</li>
  <li><b>Grunge Scratch</b> — Irregular polygon silhouette + ONE long
      thin scratch across the full stamp.  Good as a single scuff
      mark; combine with Random Rotation for varied scratch
      directions.</li>
  <li><b>Puddle</b> — Organic irregular pool silhouette (metaball-merged
      from 3 overlapping deformed blobs) with 5 – 10 small satellite
      droplets scattered around the body.  For painting puddles, mud
      splashes, or wet ground stains.  Combine with Random Rotation
      for varied puddle orientations.</li>
  <li><b>Speckle Dots</b> — Evenly scattered medium dots.</li>
  <li><b>Speckle Grain</b> — Dense fine grain, almost sand-like.</li>
  <li><b>Speckle Splatter</b> — Sparse big splats with heavy size
      jitter.  Good for weathering stains.</li>
</ul>
<ul>
  <li><b>Brush selector</b> — Thumbnail grid of available brushes.
      Manager and Expand buttons open the Brush Manager dialog / a
      wider sidebar.  User brushes are PNG files whose alpha channel
      becomes the brush shape.</li>
  <li><b>Size</b> slider / spinbox — Brush diameter in world units.
      Also adjustable via <code>Ctrl</code> + Left-Drag and
      <code>[</code> / <code>]</code>.</li>
  <li><b>Opacity</b> slider / spinbox — Per-channel opacity of the
      brush content (0 – 100 %).  Two visually-identical variants
      live here, one for Color mode and one for Texture mode; only
      the active channel's variant is shown.  Moved into the Brush
      group so paint-behaviour sliders (Size, Opacity, Hardness,
      Flow) sit together.</li>
  <li><b>Hardness</b> slider / spinbox — Edge softness of the brush
      stamp (0 % = fully feathered, 100 % = crisp edge).  Also
      adjustable via <code>Ctrl + Alt</code> + Left-Drag (vertical).
      Shared between Color and Texture channel modes.</li>
  <li><b>Flow</b> slider / spinbox — Accumulation rate per stamp
      (1 % – 100 %).  Lower flow means each stamp deposits less
      colour / alpha, so multiple strokes build up the mark
      gradually.  Also adjustable via <code>Shift</code> + Left-Drag.
      Shared between Color and Texture channel modes.</li>
  <li><b>Random Size</b> checkbox — Picks a random size per stamp
      within the Min / Max bounds below.</li>
  <li><b>Min</b>, <b>Max</b> spinboxes — Random-size bounds.</li>
  <li><b>Random Rotation</b> checkbox — Rotates each stamp along the
      stroke by a fresh random angle in [0, 360°).  Great for grunge /
      scratch brushes so successive dabs don't look identically oriented.
      Ignored in Erase mode.  Combine with Random Size and / or Random
      Shape for maximum organic variation.  When off, the manual
      <b>Brush Rotation</b> angle (set via <code>Alt + Left Drag</code>
      horizontal) is applied instead; 0° = no rotation.</li>
  <li><b>Random Shape</b> checkbox — Replaces the chosen PNG brush
      with a procedural organic silhouette generated per stroke.  When
      on, the sub-sliders below become active.</li>
  <li><b>Points</b> slider — Number of radial harmonics (round →
      spiky).</li>
  <li><b>Shape</b> slider — Morphs from a unit circle to an
      axis-aligned square (0 = round, 1 = square).</li>
  <li><b>Aspect</b> slider — Per-stroke aspect-ratio randomness; at
      1.0 the brush is log-uniform stretched in [1/2 … 2] with a random
      base rotation so the stretched blob doesn't always point along
      the pixel grid.</li>
  <li><b>Depth</b> slider — How deeply the Points harmonics bite into
      the blob (0–100 %; internally 0–0.8).</li>
  <li><b>Erode</b> slider — Punches irregular holes out of the brush
      alpha mask (0–100 %).  0 = pristine blob.  Higher values create
      organic "eaten" patches; holes are stronger near the silhouette
      boundary but with a baseline hole density inside the blob too.
      The pattern is seed-stable within a stroke and changes per new
      stroke.</li>
  <li><b>Hardness</b> slider — Edge softness (crisp → Gaussian fade).
      Also <code>Alt</code> + Left-Drag.</li>
  <li><b>Flow</b> slider — Paint accumulation per stamp.  At 1.0 each
      stamp fully opaques the mask; lower values let overlapping
      stamps build up gradually.  Also <code>Shift</code> +
      Left-Drag.</li>
</ul>

<h3>Shadow group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.  Applies to the layer's
combined composite, not individual channels.</p>

<h3>Bevel &amp; Emboss group (layer-level)</h3>
<p>See the <b>Effects Reference</b> page.  Contains the Enable
Structure sub-section.</p>

<h3>Outline group (layer-level)</h3>
<ul>
  <li><b>Enable Outline</b>.</li>
  <li><b>Color</b>.</li>
  <li><b>Width</b>.</li>
  <li><b>Draw Outline Above Shadow / Bevel</b> — Keeps the outline
      crisp above the layer-level effects.</li>
</ul>
<p>The outline surrounds the composited mask of all visible channels
on the layer, not each channel individually.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Mode</th><th>Input</th><th>Action</th></tr>
<tr><td>Draw</td><td>Left Drag</td><td>Paints the brush stroke into
    the active channel's alpha mask.</td></tr>
<tr><td>Draw</td><td>Right Drag</td><td>Erases (same as Erase mode
    without switching).</td></tr>
<tr><td>Draw</td><td><code>Ctrl</code> + Left Drag</td><td>Live-resize
    the brush.  Horizontal distance scales the diameter.</td></tr>
<tr><td>Draw</td><td><code>Alt</code> + Left Drag</td><td>Adjusts
    hardness.</td></tr>
<tr><td>Draw</td><td><code>Shift</code> + Left Drag</td><td>Adjusts
    flow.</td></tr>
<tr><td>Draw</td><td><code>Shift</code> + Left Click</td><td>Photoshop-
    style straight line.  Paints a brush stroke from the endpoint of
    the previous stroke to the clicked point.  Requires a prior
    stroke on the current channel.</td></tr>
<tr><td>Fill</td><td>Left Click</td><td>Flood-fills connected empty
    pixels in the active channel starting at the click point.</td></tr>
<tr><td>Erase</td><td>Left Drag</td><td>Removes painted regions from
    the active channel's mask.</td></tr>
<tr><td>Erase</td><td>Right Drag</td><td>Restores painted regions
    (inverse erase).</td></tr>
<tr><td>Any</td><td><code>[</code> / <code>]</code></td><td>Shrink
    / grow brush radius.  Shift for a larger step.</td></tr>
<tr><td>Any</td><td><code>E</code></td><td>Toggles Erase mode.</td></tr>
</table>
""")

# ═══════════════════════════════════════════════════════════════════════════
# DIALOGS
# ═══════════════════════════════════════════════════════════════════════════

_DOCS["dlg_settings"] = _page("Map Settings Dialog", """
<p>Opens via <b>Edit &gt; Map Settings</b>.  Same UI as the New Map
dialog but in Settings mode:</p>
<ul>
  <li><b>Hex Size</b>, <b>Orientation</b> and <b>First Row</b> are
      locked (read-only).  Changing them would require remapping every
      existing object.</li>
  <li><b>Columns / Rows</b> are editable; use the <b>Column Side</b>
      (flat-top) or <b>Row Side</b> (pointy-top) combos to decide
      which side grows or shrinks on a size change.</li>
  <li>Every visual setting (Lines, Center Dots, Coordinates, Border,
      Half Hexes, Megahex Overlay) is freely editable.</li>
  <li>The <b>Fill Color</b> field is not available in Settings mode —
      it only applies to new projects.</li>
</ul>
<p>Resizing re-anchors existing hex-keyed data (fills, grunges,
stipples, dot/coord/hidden overrides, hexsides, borders, centre paths)
and pixel-keyed objects (assets, text, polygons, shapes, freeform
paths, Draw layer masks, Background image offset) so they stay
attached to the same visual hexes.  Out-of-bounds data is dropped on
shrink.  The whole resize is one undoable step.</p>
""")

_DOCS["dlg_export"] = _page("Export Dialog", """
<p>Exports the current map to PNG or PDF (<b>File &gt; Export</b> or
<code>Ctrl+Shift+E</code>).  A progress dialog appears during the
render.</p>

<ul>
  <li><b>Format</b> — PNG (raster) or PDF (vector where possible).</li>
  <li><b>DPI</b> — Resolution for PNG.  Higher DPI = larger file + more
      detail.  Typical values: 150 (screen / print-ready for posters),
      300 (fine print).  PDF uses vector output and ignores DPI for
      vector layers, but still uses it to rasterize bitmap layers.</li>
  <li><b>Show Grid</b> — Draws the hex-grid overlay in the export.
      Independent of the View menu toggle.</li>
  <li><b>Show Center Dots / Coordinates / Megahexes</b> — Independent
      toggles for the export.</li>
  <li><b>Include image extending beyond map</b> — Expands the export
      bounds to cover any Image layers that overhang the hex grid.</li>
  <li><b>Export single layer</b> — When on, only the currently active
      layer is rendered.</li>
  <li><b>Filename</b> field + <b>Browse…</b> button — Output path.</li>
</ul>

<h3>Resolution group (PNG)</h3>
<ul>
  <li><b>DPI</b> — see above.</li>
  <li><b>Estimated:</b> label — Shows the output image dimensions and
      MB size (based on DPI × map bounds).</li>
  <li><b>Max effect RAM / layer</b> combo — Maximum RAM allowed per
      layer for Shadow / Bevel / Structure effects.  Presets: 1 / 2 /
      4 / 8 / 16 GB.  Default 2 GB (safe on any 8+ GB system).  When
      a layer's effect composite would exceed this cap, the composite
      renders at REDUCED resolution and is bilinear-upscaled to the
      display size — shadow is diffuse by nature so the slight
      softening is imperceptible.  Raise this for pixel-perfect
      effects on huge maps IF your system has the RAM.</li>
  <li><b>Disk-cached rendering (for huge exports)</b> checkbox —
      Enable to render each layer into a temporary PNG in
      <code>%APPDATA%\\WargameMapTool\\temp_export_&lt;timestamp&gt;\\</code>
      first, then composite all PNGs into the final output.  Peak RAM
      becomes INDEPENDENT of the layer count — essential for 50+
      layers at high DPI on huge maps (e.g. 250×150 cm @ 300 DPI).
      Costs extra disk I/O (typically 20–60 seconds).  Temp folder is
      deleted when the export completes (even on error).</li>
  <li><b>Live warning label</b> — Appears below the memory settings
      when the export is estimated to exceed the chosen cap:
      <ul>
        <li>⚠ orange: cap exceeded — effects will render at reduced
            resolution.  Suggests raising the cap or enabling disk
            cache.</li>
        <li>Gray note: composite uses significant RAM but fits under
            the cap.</li>
        <li>Green note (disk mode): confirms disk-cached rendering is
            active with peak-RAM estimate.</li>
      </ul>
  </li>
</ul>

<h3>Quality guarantee</h3>
<p>Export ALWAYS uses the highest-quality render settings regardless
of the live-view Performance toggles (Sharp Lines, Texture Rendering,
Edge Bleed, Draw Mask Quality, Visible GFX).  Every Draw-channel mask
is additionally rescaled on the fly to match the export DPI (capped
per axis by the mask dimension safety net), so nothing is bilinearly
upsampled from a 2× live mask into a higher-DPI target — Draw-layer
output comes out as sharp as the source geometry allows at the chosen
DPI.  "Render Active Layer to Image" follows the same pipeline.</p>

<h3>If the Export dialog says effects were skipped / downscaled</h3>
<ul>
  <li><b>Preferred fix</b>: tick <b>Disk-cached rendering</b> —
      handles any export size regardless of RAM.</li>
  <li><b>Alternative</b>: raise <b>Max effect RAM / layer</b> if you
      have enough RAM (16 GB → 8 GB cap works; 32 GB → 16 GB cap).</li>
  <li><b>Alternative</b>: lower DPI (150 instead of 300 gives 4×
      smaller composites with still-print-quality results for
      posters).</li>
</ul>
""")

_DOCS["dlg_preset_manager"] = _page("Preset Manager Dialog", """
<p>Central hub for every <b>custom</b> (user-made) preset across all
preset-backed layer types.  Reached via <b>Edit &gt; Preset
Manager…</b>.  Built-in presets that ship with the application are
hidden here — the manager is strictly for presets you created locally
(or imported from a shared bundle).</p>

<h3>Left sidebar — Layer Type</h3>
<p>Click one of the five entries to switch which type is shown on the
right:</p>
<ul>
  <li><b>Draw</b> — Draw tool presets (brush + channel content +
      layer-level effects).</li>
  <li><b>Border</b> — Border tool presets.</li>
  <li><b>Paths</b> — SHARED pool for Path (Center) and Path
      (Freeform) — they live together in one list because the preset
      schema is identical.</li>
  <li><b>Hexside</b> — Hexside tool presets.</li>
  <li><b>Text</b> — Text tool presets.</li>
</ul>

<h3>Right panel — Preset list + preview</h3>
<p>The list shows every CUSTOM preset of the selected type.  Clicking
one renders a thumbnail preview below (same renderer used by the
Tool Options sidebar).  Double-clicking a row opens the rename
dialog.</p>

<h3>Per-preset actions</h3>
<ul>
  <li><b>Rename</b> — Rename the selected preset.  Fails if the new
      name already exists.</li>
  <li><b>Duplicate</b> — Copy the preset under a new name (default:
      <code>&lt;name&gt; (copy)</code>, with a numeric suffix if the
      copy would collide).  Useful for creating variations off a
      starting point without losing the original.</li>
  <li><b>Delete</b> — Removes the preset file.  Asks for confirmation
      because the delete cannot be undone.</li>
</ul>

<h3>Import / Export</h3>
<ul>
  <li><b>Import…</b> — Pick a single preset JSON file; it is copied
      into the active layer-type's preset directory.  If a preset
      with the same name already exists you are asked whether to
      overwrite it.  Built-in preset names cannot be overwritten.</li>
  <li><b>Export Selected…</b> — Writes the currently selected preset
      as a standalone JSON file at a path of your choosing.</li>
  <li><b>Export All…</b> — Writes every custom preset of the current
      layer type into a ZIP archive.  Great for backup / sharing a
      collection of presets without using a full project bundle.</li>
</ul>

<p>Preset files on disk live under
<code>%APPDATA%\\WargameMapTool\\&lt;type&gt;_presets\\</code> —
the dialog just presents a GUI over those directories.  Edits made
from within tool-options panels (Save, Save As, Delete from the preset
sidebar) and from the Preset Manager both write to the same place.</p>
""")

_DOCS["dlg_assets"] = _page("Asset Manager Dialog", """
<p>Browse, import, rename, delete and categorise assets.  User assets
live in <code>%APPDATA%\\WargameMapTool\\assets\\</code>; built-ins
ship with the app.</p>
<ul>
  <li><b>Game combo</b> — Filter by game association.</li>
  <li><b>Category combo</b> — Filter by category.</li>
  <li><b>Search</b> field — Filter by name.</li>
  <li><b>Thumbnail grid</b> — Assets matching the filters.
      Double-click any thumbnail for a full-size preview.</li>
  <li><b>Import…</b> button — Opens a file picker and copies the
      chosen image(s) into the user library.</li>
  <li><b>Rename</b> — Renames the selected asset.</li>
  <li><b>Set Game</b> — Changes the game association.  Available for
      built-in assets via a per-user override file.</li>
  <li><b>Set Category</b> — Changes the category.  Available for
      built-in assets via the override file.</li>
  <li><b>Delete</b> — User assets only.  Disabled for built-ins.</li>
  <li><b>Preview panel</b> on the right — Larger preview of the
      selected asset.</li>
</ul>
""")

_DOCS["dlg_textures"] = _page("Texture Manager Dialog", """
<p>Central registry of textures.  Reached via <b>Edit &gt;
Textures</b> (<code>Ctrl+T</code>) or from the <b>Manager…</b> button
in every texture picker.</p>
<ul>
  <li><b>Game combo</b> — Filter by game association.</li>
  <li><b>Category combo</b> — Filter by category (grass, water, forest,
      stone, …).</li>
  <li><b>Search</b> field — Filter by name.</li>
  <li><b>Thumbnail grid</b> — Textures matching the filters.
      Double-click any thumbnail for a native-resolution preview.</li>
  <li><b>Preview label</b> — Large preview of the selected texture.
      Double-click it to open a full-size preview window.</li>
  <li><b>Import…</b> — Adds image files from disk to the user
      library.</li>
  <li><b>Edit…</b> — Opens the Texture Edit dialog (post-processing
      before saving).</li>
  <li><b>Rename</b> — Renames the selected texture.  Available for
      built-ins via a per-user override file.</li>
  <li><b>Set Game</b> / <b>Set Category</b> — Change the texture's
      metadata.  Available for built-ins via the override file.</li>
  <li><b>Delete</b> — User textures only.  Built-ins cannot be
      deleted.</li>
</ul>
""")

_DOCS["dlg_patterns"] = _page("Pattern Manager Dialog", """
<p>Central registry of <b>Patterns</b> — the greyscale height-/bump-map
images consumed by the <b>Structure</b> effect (Draw / Fill-Grunge /
Hexside / Path Center / Path Freeform / Shape / Sketch layers).
Reached via <b>Edit &gt; Edit Patterns…</b>.</p>

<p>Deliberately simpler than the Texture Manager — Patterns have no
Game or Category taxonomy and no Edit dialog.  Just a flat,
searchable list:</p>

<ul>
  <li><b>Import…</b> — Adds one or more PNG / JPG / etc. files from
      disk into the user Pattern library (under
      <code>%APPDATA%/WargameMapTool/patterns/</code>).</li>
  <li><b>Rename</b> — Renames the selected pattern.  Available for
      built-ins via a per-user override file.</li>
  <li><b>Delete</b> — User patterns only.  Built-ins cannot be
      deleted.</li>
  <li><b>Search</b> field — Filters the thumbnail grid by name.</li>
  <li><b>Thumbnail grid</b> — Patterns matching the filter.
      Double-click any thumbnail for a native-resolution preview.</li>
  <li><b>Preview label</b> — Large preview of the selected pattern.
      Double-click to open a full-size preview window.</li>
</ul>

<p><b>Built-ins:</b> the <b>Walls</b> pattern ships with every install.
Drop additional PNGs into <code>assets/patterns/</code> (or the
installer's equivalent) to add more.  New entries without a shipped
<code>catalog.json</code> are picked up automatically — the filename
becomes the display name.</p>

<p><b>Where patterns are used:</b> every layer that exposes a Structure
sub-group inside Bevel &amp; Emboss pulls its combo from this
library.  Changing a pattern (rename / delete / import) refreshes
every open tool-options panel live.</p>
""")

_DOCS["dlg_texture_edit"] = _page("Texture Edit Dialog", """
<p>Non-destructive post-processing on a texture sample before saving
it into the library.  Opened from the Texture Manager's Edit…
button.</p>
<ul>
  <li><b>Mosaic</b> checkbox — Toggles a mosaic pixelation effect.
      Only when on is the block size baked into the saved texture.</li>
  <li><b>Block Size</b> slider (Mosaic on) — Size of each mosaic
      block in pixels.</li>
  <li><b>Tile Size</b> slider — Scale factor for the tiled preview
      (affects how the texture would tile when used on a hex).</li>
  <li><b>Rotation</b> slider — Rotation of the tile pattern.</li>
  <li><b>Mirror</b> checkbox(es) — Horizontal / vertical mirror of
      each tile.</li>
  <li><b>Brightness</b> slider — Linear brightness adjustment.</li>
  <li><b>Contrast</b> slider — Linear contrast adjustment.</li>
  <li><b>Preview</b> panel — Live tiled preview at current settings.</li>
  <li><b>Save</b> button — Writes the edited copy; the original is
      preserved unless the Save-As name matches it.</li>
  <li><b>Cancel</b> button — Discards changes.</li>
</ul>
""")

_DOCS["dlg_palettes"] = _page("Palette Editor Dialog", """
<p>Manage user colour palettes.  Each palette is a named list of
colour swatches; every tool's colour picker sees the same palette
list.</p>
<ul>
  <li><b>Palette list</b> — Shows every palette (built-in + user).</li>
  <li><b>New</b> button — Creates an empty palette.</li>
  <li><b>Duplicate</b> button — Clones the selected palette (useful
      to fork a built-in).</li>
  <li><b>Delete</b> button — Removes the selected palette (user
      palettes only).</li>
  <li><b>Rename</b> — Renames the selected palette (user only).</li>
  <li><b>Swatch grid</b> — Each colour is a labelled button showing
      the colour patch above and its name beneath.</li>
  <li><b>Add swatch</b> button — Opens a colour picker + name prompt
      to append a new swatch.</li>
  <li><b>Edit swatch</b> button — Opens the swatch for colour +
      name editing.</li>
  <li><b>Delete swatch</b> button — Removes the selected swatch.</li>
  <li><b>Rename swatch</b> — Double-click the swatch name.</li>
  <li><b>Reorder</b> — Drag swatches in the grid.</li>
</ul>
""")

_DOCS["dlg_calcgrid"] = _page("Calculate Grid Dialog", """
<p>Helper for maps where only one metric is known (e.g. the physical
hex size on a printed sheet, or a target paper format).  Enter the
known value and the dialog computes the remaining dimensions.</p>
<ul>
  <li><b>Paper format</b> + <b>Orientation</b> + <b>Margin</b> — Same
      fields as in New Map.</li>
  <li><b>Hex size</b> field — If filled, Columns / Rows are computed
      to fit the paper at that hex size.</li>
  <li><b>Columns</b> / <b>Rows</b> field — If filled, Hex size is
      computed to fit the paper at that grid.</li>
  <li><b>Apply</b> button — Writes the computed values back into the
      New Map dialog's fields.</li>
  <li><b>Cancel</b> button — Closes without applying.</li>
</ul>
""")

_DOCS["dlg_edit_image"] = _page("Edit Image Dialog", """
<p>Modal editor for an Image-layer bitmap.  All edits are applied to a
working copy; <b>Apply</b> commits, <b>Cancel</b> discards.  A
built-in undo stack (10 steps) lets you step back within the
dialog.</p>

<h3>Tools</h3>
<ul>
  <li><b>Paint Brush</b> — Brush tool.  Draws with the Paint Color at
      the Paint Size.  Constrained to the current selection (if
      any).</li>
  <li><b>Eraser</b> — Same brush geometry as Paint Brush but writes
      full transparency instead of the paint colour.  Honours the
      current selection constraint.</li>
  <li><b>Posterize</b> — Reduces the image to N colour levels.  The
      <b>Levels</b> slider selects N; the <b>Apply Posterize</b>
      button commits the quantisation once you're happy with the
      preview.</li>
  <li><b>Color Select</b> — Click a colour on the image to create a
      selection of all pixels similar to it.  The <b>Threshold</b>
      slider controls the colour-distance tolerance.</li>
  <li><b>Invert</b> — Swaps selected / unselected pixels.</li>
  <li><b>Deselect</b> — Clears the selection.</li>
  <li><b>Delete Selected Pixels</b> — Erases pixels in the selection
      (sets alpha to 0).</li>
  <li><b>Fill Selection with Color</b> — Fills every pixel in the
      current selection with the Paint Color.  No-op if nothing is
      selected.</li>
  <li><b>Add Outline</b> — Traces a black outline (configurable
      width) around the current selection OR around every opaque
      cluster if nothing is selected.</li>
</ul>

<h3>Brush options (Paint tool)</h3>
<ul>
  <li><b>Paint Size</b> slider — Brush diameter.</li>
  <li><b>Paint Color</b> picker.</li>
  <li>Brush cursor overlay on the image canvas.</li>
</ul>

<h3>Overlays</h3>
<ul>
  <li><b>Grid overlay</b> checkbox + <b>Opacity</b> slider — Draws
      the hex grid on top of the working image for alignment.</li>
  <li><b>Flattened layer composite</b> checkbox + <b>Opacity</b>
      slider — Draws every other visible layer on top of the working
      image, to show how the image fits in context.</li>
</ul>

<h3>Buttons</h3>
<ul>
  <li><b>Apply</b> — Commits the working copy to the Image layer
      (overwrites the original) and closes.  Undoable in the main
      project.  The source layer's <b>Lock position + zoom</b> and
      <b>Cut at edges</b> toggles are preserved — Apply is a pure
      image edit without side-effects on position / clip state.</li>
  <li><b>Apply to New Layer</b> — Alternative commit: instead of
      overwriting the source Image layer, creates a NEW
      <b>BackgroundImageLayer</b> above it with the working copy's
      pixels and leaves the source untouched.  The new layer INHERITS
      the source's full transform — offset, scale, morph corners,
      <b>Cut at edges</b> AND <b>Lock position + zoom</b> — so the
      edited image sits pixel-for-pixel over the original with the
      same lock / clip behaviour.  Use when you want to keep the
      original around (e.g. experimental retouches, A/B comparison).</li>
  <li><b>Cancel</b> — Discards the working copy.</li>
  <li><b>Export Image…</b> — Saves the current working-copy pixels
      as a PNG to disk (standard file-picker).  Does not alter the
      source Image layer or close the dialog.  Useful for exporting
      a cleaned-up or recoloured version of the bitmap for external
      use.</li>
  <li><b>Undo / Redo</b> — Steps through the dialog's internal history
      (10 steps).  Separate from the main project history.</li>
  <li><b>Fit / −/+ zoom</b> — Fit resets viewport zoom to show the
      whole image; the minus / plus buttons step zoom in / out.</li>
</ul>

<h3>Mouse gestures</h3>
<table>
<tr><th>Tool</th><th>Input</th><th>Action</th></tr>
<tr><td>Paint / Erase</td><td>Left Drag</td><td>Paints with the Paint
    Color (Paint tool) or erases to full transparency (Erase tool) at
    the Paint Size.  Constrained to the current selection if any.</td></tr>
<tr><td>Paint / Erase</td><td><code>Ctrl</code> + Left Click &amp;
    Drag</td><td>Live-resize the brush.  Vertical mouse movement
    scales the paint radius; no painting / erasing during the
    drag.</td></tr>
<tr><td>Any</td><td>Right Drag</td><td>Pans the image viewport.</td></tr>
<tr><td>Navigate (no tool)</td><td>Left Drag</td><td>Pans the image
    viewport (same as Right-Drag).</td></tr>
<tr><td>Color Select</td><td>Left Click</td><td>Picks the clicked
    colour and creates a selection of all similar pixels using the
    Threshold slider.</td></tr>
<tr><td>Color Select</td><td>Shift + Left Click</td><td>Adds similar
    pixels to the existing selection.</td></tr>
<tr><td>Any</td><td>Mouse Wheel</td><td>Zooms the image viewport.</td></tr>
<tr><td>Any</td><td>Middle Drag</td><td>Pans the image viewport.</td></tr>
<tr><td>Any</td><td><code>Ctrl + Z / Y</code></td><td>Dialog-internal
    undo / redo (10 steps).</td></tr>
</table>
""")

_DOCS["dlg_render_layer"] = _page("Render Layer to Image", """
<p>Renders the currently active layer into a brand-new <b>Image Layer</b>
inserted directly above it, at 1:1 world scale with a transparent
background and no grid overlay.  The source layer is hidden (not
deleted).  Reached via <b>Edit &gt; Render Active Layer to Image</b>
(<code>Ctrl+Shift+R</code>) or the Layer Panel right-click menu.</p>

<p>The rendered pixels are stored on the new Image Layer in memory
and auto-written to the project directory next to the <code>.hexmap</code>
file as <code>{sanitized_layer_name}_{id}.png</code> on the next project
save — the same mechanism used by Edit Image, Merge Down, Bake Global
Lighting and Bake Blend.  No file dialog, no manual path picking —
<i>the project directory IS the storage.</i></p>

<p>Because the image needs the project to exist on disk to be
persisted, a warning dialog appears if the project has not been saved
yet.  The dialog offers to save the project first (opens the Save-As
dialog) or to continue without saving (the image then only lives in
RAM until the next project save — losing it on app close).</p>

<p>Useful for: mask / alpha workflows, re-using a layer as a texture
elsewhere, flattening complex procedural layers for speed, freezing
a Draw layer's state so it can be edited with the Image Edit dialog.</p>

<h3>Output resolution</h3>
<p>Renders at <b>192 DPI</b> (= 2× native canvas resolution) by
default.  The 2× factor was chosen to match the maximum Draw-channel
mask resolution (which is hard-capped at 2× world-pixel to keep RAM
bounded) — rendering at a higher DPI would bilinearly upsample the
2× mask into a bigger target buffer, producing a visibly softer
result than the live canvas.  The matching DPI guarantees NO
upsample, so Draw layers come out as sharp as they look on the
canvas at 100 % zoom.  Pure vector / texture layers would tolerate a
higher DPI but the 2× default is a safe sweet spot across all layer
types.</p>
""")

_DOCS["dlg_random_map"] = _page("Create Random Map", """
<p>Procedural terrain generator.  Produces a Fill layer plus any
required textures / Grunge Fill layers for transitions.  Reached via
<b>Edit &gt; Create Random Map</b> (<code>Ctrl+Shift+M</code>).</p>

<h3>Seed group</h3>
<ul>
  <li><b>Seed</b> spinbox — Deterministic seed for the RNG.</li>
  <li><b>Randomize</b> button — Rolls a new random seed and
      regenerates the preview.</li>
  <li><b>Reload Preview</b> button — Re-renders with the <i>current</i>
      seed.  Use after changing colour / texture / slider values so
      they become visible without changing the underlying terrain
      layout.</li>
</ul>

<h3>Terrain sliders</h3>
<ul>
  <li><b>Water</b> — Fraction of hexes that become water (0–100 %).</li>
  <li><b>Hill 1 / 2 / 3</b> — Three hill levels.  Hills stack
      hierarchically: hill3 hexes are also in hill2 + hill1; hill2
      hexes are also in hill1, so higher hills visually sit on top of
      the lower levels.</li>
  <li><b>Forest</b> — Fraction of ground hexes that become forest.
      Forest-on-Hill overlays join the Hill 1 Grunge layer (not Hill 2
      or 3) so forests on low hills blend with the hill fill.</li>
  <li><b>Ground</b> — Base terrain.  Derived as the remainder after
      the other roles.</li>
</ul>

<h3>Per-role appearance</h3>
<p>Each role (Water, Hill 1/2/3, Forest, Ground) has its own:</p>
<ul>
  <li><b>Color</b> picker.</li>
  <li><b>Texture</b> button (with thumbnail preview).  Click to
      open the Texture picker.</li>
  <li><b>Zoom</b> spinbox — Texture tile zoom specific to this role.</li>
</ul>

<h3>Transitions</h3>
<ul>
  <li><b>Transitions</b> combo:
      <ul>
        <li><b>Hexside Edges</b> — Classic terrain-blend hexsides
            placed on every edge between adjacent roles.</li>
        <li><b>Grunge Fills</b> — Per-role Grunge Fill layers
            (Hills use the Smooth preset, Water/Forest use Irregular;
            Forest-on-Hill overlays join the Hill 1 Grunge layer).
            Base Fill layer is painted with the Ground colour behind
            the grunge overlays.</li>
        <li><b>None</b> — No transitions; sharp hex boundaries.</li>
      </ul>
  </li>
</ul>

<h3>Preview</h3>
<p>Live preview with textured hexes using each role's real texture
tile (zoom honoured).  Updates on every slider / colour / texture
change.  <b>Reload Preview</b> re-renders without changing the seed;
<b>Randomize</b> picks a new seed.</p>

<h3>Define Hexgrid</h3>
<p>Same workflow as on the Image layer — click three hex corners to
auto-align.  Press <code>Escape</code> to exit; the button also
unchecks automatically.</p>

<h3>OK / Cancel</h3>
<p>Pressing OK creates all layers via an undoable command: one
RandomMapCommand that adds the base Fill layer plus the per-role
Grunge Fill layers (if Grunge Fills transition is selected).
<code>Ctrl+Z</code> removes everything in one step.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Context</th><th>Input</th><th>Action</th></tr>
<tr><td>Define Hexgrid active (main canvas)</td><td>Left Click on
    image / canvas</td><td>Picks a hex corner.  Three clicks define
    the hex geometry.</td></tr>
<tr><td>Define Hexgrid active</td><td><code>Escape</code></td><td>
    Cancels the picking and unchecks the button.</td></tr>
<tr><td>Preview</td><td>Mouse Wheel</td><td>Zooms the preview panel.</td></tr>
<tr><td>Texture button</td><td>Left Click</td><td>Opens the texture
    picker for that role.</td></tr>
</table>
""")

_DOCS["dlg_terrain_overview"] = _page("Create Terrain Overview", """
<p>Pick hexes on the map and render them into a labelled reference
grid.  Reached via <b>Edit &gt; Create Terrain Overview</b>
(<code>Ctrl+Shift+T</code>).</p>

<h3>Workflow</h3>
<ol>
  <li><b>Pick Hexes</b> button — Activates a picking mode on the main
      canvas.  Each selected hex becomes a slot in the overview.
      Press <code>Escape</code> to finish.</li>
  <li>For each slot, enter a <b>Label</b> (short) and an optional
      <b>Description</b>.  The slot list on the left shows every
      slot with its current label.</li>
  <li>Choose the layout:
      <ul>
        <li><b>Columns</b> — Number of slot columns.</li>
        <li><b>Row Spacing</b> — Vertical spacing between slot
            rows.</li>
        <li><b>Scale</b> — 1.0 = true 1:1 at hex size, higher scales
            the sheet up.</li>
        <li><b>Show Grid</b> / <b>Show Dot</b> / <b>Show
            Coordinates</b> per slot — Independent of the main View
            toggles.</li>
      </ul>
  </li>
  <li><b>Preview</b> — Live preview of the sheet.</li>
  <li><b>Export</b>:
      <ul>
        <li><b>PDF</b> — Multi-page PDF (one page per generated
            page, single file).</li>
        <li><b>PNG (Native)</b> — Single large PNG at the current
            scale.</li>
        <li><b>PNG (A4 / A3 / Letter / Legal)</b>, portrait or
            landscape — One PNG per page.  Rows are split across
            pages automatically when Scale 1.0 is used for true 1:1
            printing; a warning appears if the configuration does
            not fit.</li>
      </ul>
  </li>
</ol>

<h3>Saving with the project</h3>
<p>Slots, labels, descriptions and all layout / page-format settings
are stored inside the <code>.hexmap</code> project file.  Save the
project to persist the overview between sessions.  When the dialog is
re-opened later, the preview is rendered immediately from the saved
slots — no need to re-pick.</p>

<h3>Delete Everything</h3>
<p>The red <b>Delete Everything…</b> button in the bottom-left clears
all slots and every saved overview setting after a confirmation
prompt.  Useful when starting a fresh overview from scratch.  The
action is also written to the project on the next save.</p>

<h3>Rendering</h3>
<p>Each slot is composited from every visible layer then tightly
clipped to the hex polygon so the rectangular corners around each
hexagon stay transparent — neighbour-hex bleed is eliminated.  A
solid white background keeps the sheet print-clean.</p>

<h3>Mouse gestures</h3>
<table>
<tr><th>Context</th><th>Input</th><th>Action</th></tr>
<tr><td>Pick Hexes active (main canvas)</td><td>Left Click on hex
    </td><td>Adds the clicked hex as a new slot.</td></tr>
<tr><td>Pick Hexes active (main canvas)</td><td>Left Click on existing
    slot</td><td>Removes that slot.</td></tr>
<tr><td>Pick Hexes active</td><td><code>Escape</code></td><td>Exits
    the picking mode and returns to the dialog.</td></tr>
<tr><td>Slot list</td><td>Left Click on row</td><td>Selects the slot
    for label / description editing.</td></tr>
<tr><td>Slot list</td><td>Drag row</td><td>Reorders the slots.</td></tr>
<tr><td>Slot list</td><td>Right Click</td><td>Context menu: Delete
    slot, Clear label, …</td></tr>
<tr><td>Preview</td><td>Mouse Wheel</td><td>Zooms the preview.</td></tr>
</table>
""")

_DOCS["dlg_global_lighting"] = _page("Global Lighting", """
<p>Edits the map-wide lighting tint and film-grain overlay (<b>Edit
&gt; Global Lighting</b>).  Both effects are applied above the layers
but below the grid overlay.</p>

<h3>Lighting Tint</h3>
<ul>
  <li><b>Enable</b> checkbox — Master toggle for the tint.</li>
  <li><b>Color</b> picker — Tint colour (multiplied over the map).</li>
  <li><b>Opacity</b> slider — Strength of the tint (0.0–1.0).</li>
</ul>

<h3>Grain Overlay</h3>
<ul>
  <li><b>Enable</b> checkbox — Master toggle for the grain.</li>
  <li><b>Intensity</b> slider — Strength of the noise (0.0–1.0).</li>
  <li><b>Scale</b> slider — Grain pattern scale.  Low = fine film
      grain, high = coarse blobs.</li>
  <li><b>Monochrome</b> checkbox — Grayscale noise (classic film
      grain) vs. RGB noise (colour speckle).</li>
  <li><b>Seed</b> spinbox — Reproducible noise pattern.</li>
</ul>

<h3>Bake to Layer</h3>
<ul>
  <li><b>Bake to Layer</b> button — Renders the current tint + grain
      composite into a new Image layer at the top of the stack, at
      2× super-sampling, and disables the live-effect flags to prevent
      double drawing.  Undoable.  The baked layer can be edited like
      any other image (opacity, position lock, erase mask, Edit Image
      dialog, …).</li>
</ul>
""")

_DOCS["dlg_performance"] = _page("Performance Dialog", """
<p>Quality vs. speed toggles that affect live canvas rendering.
Reached via <b>View &gt; Performance</b>
(<code>Ctrl+Shift+P</code>).  Export always uses the highest-quality
settings regardless of these values.</p>

<ul>
  <li><b>Texture Rendering</b> radio (Performance vs. Quality) —
      Top-level cache resolution for every layer:
      <ul>
        <li><b>Performance</b> — World-pixel caches (one pixel per
            world unit).  Cheapest to build and pan, but textures
            sampled from the cache soften when you zoom in.</li>
        <li><b>Quality</b> — Screen-pixel caches (one pixel per
            device pixel at the current zoom).  Textures stay crisp
            at every zoom level; cache is rebuilt once per zoom
            settle.</li>
      </ul>
      Default: <b>Quality</b>.  Toggle via
      <code>Ctrl+Shift+Q</code>.</li>
  <li><b>Sharp lines</b> checkbox — When on, layer caches render at
      screen-pixel resolution so lines stay sharp at any zoom.  When
      off, caches use world-pixel resolution (faster, but lines
      blur on zoom).</li>
  <li><b>Rendering Backend</b> → <b>Use GPU Rendering (QOpenGLWidget)</b>
      checkbox — Switches the canvas from the CPU raster engine to an
      OpenGL-backed widget.  Big win for panning / zooming on
      medium-to-large maps, especially when many layers are visible.
      Caveat: a handful of advanced Image-layer blend modes
      (ColorDodge / ColorBurn / SoftLight / Exclusion / Plus) fall
      back to invisible on some OpenGL drivers — the layer panel
      shows a yellow warning triangle on affected Image layers and
      live-view skips them, but <b>export (PNG / PDF) still renders
      them correctly on the CPU raster engine</b>.  Requires a
      restart to take effect.</li>
  <li><b>Edge bleed quality</b> slider — Resolution scale of the Draw
      layer's edge-bleed chamfer (0.25×–1.0×).  Lower = faster,
      coarser edge.</li>
  <li><b>Fill quality</b> slider — Resolution scale of Fill's stipple
      / grunge noise passes.  Lower = faster, chunkier noise.</li>
  <li><b>Graphic effects</b> checkbox — Master switch for Shadow /
      Bevel / Structure on all layers.  Turn off for maximum
      performance when editing other aspects.</li>
  <li><b>Mouse Hover Effects</b> checkbox
      (Visible GFX page, below Graphic effects) — Master switch for
      every tool's cursor-hover preview:
      <ul>
        <li><b>ON</b> (default) — Full WYSIWYG hover previews under
            the mouse cursor on every tool (Fill-hex highlight, Border
            / Hexside / Path edge-style preview, Draw brush stamp
            ghost, Asset placement pixmap, Grunge contour, Scatter
            preview dots, etc.).</li>
        <li><b>OFF</b> — Every <code>tool.paint_overlay</code> call is
            skipped on the canvas; no hover preview is drawn at all.
            Staged-item overlays (Fill / Border / Hexside / Path
            staging + Scatter stage) are <b>not</b> affected — they
            represent pending commits, not hover previews.  Selection
            handles and move/drag overlays are also unaffected.</li>
      </ul>
      Persistent setting (<code>hover_effects_enabled</code> in
      <code>app_settings.json</code>).  Flip OFF on slow systems
      where the per-mousemove repaint of the full-fidelity previews
      produces noticeable lag.</li>
  <li><b>Draw mask quality</b> slider — Paint-mask resolution scale
      for Draw layer channels.  Lower = less memory + faster, but
      painted edges get chunkier.</li>
  <li><b>Defer window</b> / <b>Repaint window</b> timers — Advanced
      tuning of the deferred-redraw throttling.  Leave at defaults
      unless you have specific profiling data.</li>
  <li><b>Cache Rebuild Delay</b> (<code>Ctrl+Shift+D</code>) — How
      long to wait after an edit (stroke, hex paint, etc.) before
      the layer cache is rebuilt from scratch.  A longer delay lets
      the user make many consecutive edits without paying for a
      cache rebuild between each one; the rebuild runs once when
      editing pauses.  <b>0 ms</b> disables deferral entirely.
      Default <b>200 ms</b>.</li>
  <li><b>Zoom Settle Delay</b> (<code>Ctrl+Shift+Z</code>) — Same
      idea for zoom wheels: during active zooming the caches are
      drawn stale; the real rebuild fires this many milliseconds
      after the last wheel event.  Default <b>200 ms</b>.</li>
  <li><b>Pan Settle Delay</b> (<code>Ctrl+Shift+N</code>) — Mirrors
      the Zoom Settle pattern for pan (middle-mouse + right-mouse
      drag).  While the user keeps panning, DrawLayer / HexsideLayer
      effects caches serve stale-blits (cheap).  After the last pan
      move + this delay the full cache rebuild runs once so the
      next frame is pixel-accurate.  <b>0 ms</b> disables the
      fast-path = every pan frame rebuilds (pre-settle behaviour).
      Default <b>200 ms</b>.</li>
  <li><b>Performance HUD</b> (<code>F10</code>) — Toggles a
      diagnostic overlay in the top-right of the canvas showing
      per-frame total time, 60-frame moving average + FPS, the 6
      slowest layers (with rolling averages) and the time spent
      outside layer paint calls ("other" — grid, border fill, tool
      overlay, etc.).  Use it to find the layer that's dominating a
      frame when the editor feels sluggish; disable again with F10.
      Zero cost when disabled.</li>
  <li><b>Placement</b> (own sidebar page, between Render Quality
      and Visible GFX) — controls the Fill-tool stage-then-commit
      workflow.  Three options:
      <ul>
        <li><b>Quality (Render on Click)</b> — Classic behaviour:
            every click renders immediately for BOTH Hex paint modes
            and Grunge.</li>
        <li><b>Grunge only (Stage &rarr; Commit for Grunge)</b> —
            Hex clicks render immediately; Grunge clicks are STAGED.
            A floating Commit bar appears over the canvas as soon as
            at least one Grunge hex is staged.  Clicking the bar
            bakes the whole stage into real grunges in ONE undoable
            step.  Press <b>Esc</b> to discard the stage, <b>Enter</b>
            to commit.  <b>Right-click on a staged hex</b> removes
            just that hex from the stage.  Big relief on large maps
            where each grunge normally triggers a full merged-blob
            rebuild.</li>
        <li><b>Performance (Stage &rarr; Commit for BOTH Hex and
            Grunge)</b> — BOTH the Hex paint modes (Color &amp;
            Texture) AND Grunge are staged.  Same bar, same
            Enter / Esc / right-click semantics as Grunge-only mode.
            Maximum responsiveness on very large maps with heavy
            fill content.</li>
      </ul>
      Switching OUT of a staging mode discards any pending stage
      that the new mode cannot commit (e.g. switching from
      Performance back to Grunge-only drops staged Hex fills).
  </li>
</ul>

<p>Below the Fill-tool Placement group the same page also hosts
<b>three additional per-tool placement toggles</b>, each with a
simple Quality / Performance pair:</p>
<ul>
  <li><b>Border-tool Placement  (Place mode only)</b> — In Performance
      mode every border Place-click is STAGED instead of rendered; the
      shared Commit bar at the top of the canvas aggregates border
      stages with Fill / Hexside / Path stages into one total count.
      Big win on large maps where each border triggers an outline-ring
      + miter-trim rebuild.  Border Select mode always runs
      immediately.</li>
  <li><b>Hexside-tool Placement  (Place mode only)</b> — Analog:
      Place-mode Hexside clicks stage.  <b>Falloff</b>, <b>Teeth</b>
      and <b>Select</b> sub-modes ALWAYS execute immediately regardless
      of this setting.  Endpoint snapping in staged hexsides snaps to
      already-committed hexsides, not to other staged items in the same
      batch — commit first if you need cross-stage snapping.</li>
  <li><b>Path-tool Placement  (Center-to-Center Place mode only)</b> —
      Analog: Place-mode Path clicks stage.  Select mode unaffected.</li>
</ul>

<p>Shared workflow for all four tools:</p>
<ul>
  <li><b>LMB</b> in Place/Performance mode → add to stage, draw the
      semi-transparent (50 % opacity) preview using the tool's full
      target style (line type, dashes, hatch, outline, etc.).</li>
  <li><b>RMB</b> on a staged edge/link → remove just that item from
      the stage (does NOT touch any committed objects underneath).</li>
  <li>The floating <b>Commit bar</b> at the top of the canvas appears
      whenever ANY of the four tools has at least one staged item.
      Its text shows a per-tool breakdown, e.g.
      <code>Commit 12 staged items  (3 Fill, 7 Border, 2 Path)</code>.</li>
  <li><b>Enter</b> or clicking the Commit bar → flush every tool's
      stage.  Each tool packs its own CompoundCommand, so Ctrl+Z after
      a shared commit undoes one tool at a time.</li>
  <li><b>Esc</b> while a stage is pending → discard the active tool's
      stage.</li>
  <li>Switching a tool from Performance back to Quality via this
      dialog discards that tool's pending stage automatically.</li>
</ul>
""")

_DOCS["dlg_brush_manager"] = _page("Brush Manager Dialog", """
<p>Manage user brush images used by the Draw layer.  User brushes are
PNG files in <code>%APPDATA%\\WargameMapTool\\brushes\\</code>;
built-ins ship with the app.</p>
<ul>
  <li><b>Game combo</b> — Filter by game association.</li>
  <li><b>Category combo</b> — Filter by category.</li>
  <li><b>Search</b> field — Filter by name.</li>
  <li><b>Thumbnail grid</b> — Brushes matching the filters.
      Double-click any thumbnail for a full-size preview.</li>
  <li><b>Import…</b> button — Adds new brush PNGs.  Any PNG with an
      alpha channel works; the alpha channel becomes the brush
      shape.</li>
  <li><b>Rename</b> — Renames a user brush.  Disabled for built-ins.</li>
  <li><b>Delete</b> — Removes a user brush.  Disabled for
      built-ins.</li>
</ul>
""")

_DOCS["dlg_layer_color"] = _page("Layer Color Tag Dialog", """
<p>Sets an optional colour tag on a layer (right-click a layer in the
Layer Panel &gt; Change color tag).</p>
<ul>
  <li><b>Color picker</b> — Choose any colour.</li>
  <li><b>None</b> button — Removes the tag.</li>
  <li><b>OK / Cancel</b>.</li>
</ul>
<p>Purely visual — the tag appears as a coloured swatch next to the
layer icon.  Useful for grouping related layers in a complex project.</p>
""")

_DOCS["dlg_bundle_import"] = _page("Project Bundle Import", """
<p>Shown when opening a <code>.hexmap-bundle</code> file via
<b>File &gt; Project Bundle &gt; Open…</b> (<code>Ctrl+Alt+O</code>).
Previews the bundle's content before anything lands on disk so you
can see what you're about to install and resolve name clashes up
front.</p>

<p><b>Header section</b> — Bundle metadata:
title, author (if set at export time), source-tool version, a
one-line summary and the total number of items per category
(textures, brushes, palettes, grid / hexside / border / path / text
presets, user asset PNGs, background images).  Warnings section
flags any references that could not be resolved on export (should be
empty in the normal case — presented in yellow).</p>

<p><b>Conflict mode</b> — Radio group that controls what happens
when a bundled file's name already exists in your AppData:</p>
<ul>
  <li><b>Rename imported copies</b> (default) — Appends a numeric
      suffix ( <code>_2</code>, <code>_3</code>, …) to every clashing
      file.  Guarantees nothing of yours is overwritten; your
      existing versions stay untouched.  Use this when you don't
      know whether the bundle's assets are updates or alternates.</li>
  <li><b>Skip existing</b> — Keeps your existing file, drops the
      bundled one.  The project may reference the imported name but
      will resolve to your existing file.  Use when you're sure your
      local version is the one you want.</li>
  <li><b>Overwrite existing</b> — Replaces your local file with the
      bundled copy.  Destructive for the affected files.  Use when
      the bundle is known to ship newer / canonical versions
      (e.g. you're updating a shared asset pack).</li>
</ul>

<p><b>OK</b> installs the extracted bundle under the chosen conflict
policy, copies the project into
<code>%APPDATA%/WargameMapTool/bundle_imports/&lt;session&gt;/</code>
and hands it to the normal <b>load_project()</b> pipeline.  The
newly-loaded map has no file path yet — the first Save prompts for a
real target location.</p>

<p><b>Cancel</b> drops the imported temp files and returns to the
app without modifying anything.</p>
""")

_DOCS["dlg_recent_projects"] = _page("Recent Projects", """
<p>Shown from the Startup Dialog's <b>Load User Project</b> tile —
lists the last 5 <code>.hexmap</code> files you opened or saved so
you can jump back into recent work without digging through a file
dialog.</p>

<ul>
  <li><b>Project tiles</b> — One row per recent project with the file
      name, parent folder path and last-saved timestamp.  Click a
      tile to load the project immediately.  Missing files
      (renamed / moved / deleted) show greyed-out and clicking them
      is a no-op.</li>
  <li><b>Locate another project…</b> — Falls through to the standard
      file picker (<code>File &gt; Open…</code>) when the project
      you want isn't in the recent list.</li>
  <li><b>Close / X</b> — Returns to the Startup Dialog without
      loading anything.</li>
</ul>

<p>The recent list is maintained automatically — every Open and
successful Save pushes the file path to the head of the list and
drops the oldest entry when more than 5 are tracked.  Stored in
<code>%APPDATA%/WargameMapTool/app_settings.json</code>.</p>
""")

_DOCS["dlg_startup"] = _page("Startup Dialog", """
<p>Shown once at app launch, right after the main window appears.
Lets you pick between three entry points.</p>

<p>Three big tiles, each with a hand-drawn hex-grid preview:</p>
<ul>
  <li><b>Start New Project</b> — Opens the New Map dialog so you can
      pick grid size, hex size, orientation, coord format and starting
      fill colour.  Confirming the dialog creates an empty Fill
      "Terrain" layer with your chosen colour.</li>
  <li><b>Load User Project</b> — Opens a file dialog pointing at
      <code>.hexmap</code> files.  Same flow as
      <b>File &gt; Open…</b> (<code>Ctrl+O</code>).</li>
  <li><b>Load Test Template</b> — Loads a sample map with one of
      each layer (Image, Terrain FillLayer in green, Hexsides, Borders,
      Paths, Freeform Paths, Draw, Text, Polygons, Shapes, Assets, Blueprint).
      Useful as a scratchpad to experiment with every layer type.</li>
</ul>

<p>A small <b>"Close (keep empty project)"</b> link under the three
tiles lets you dismiss the dialog without picking — the app then sits
on a blank project.  You can still use File &gt; New / Open / Project
Bundle &gt; Open any time afterwards.</p>

<p><b>Re-open from inside the app:</b>
<b>File &gt; Show Startup Dialog…</b> (<code>Ctrl+Alt+N</code>) brings
this dialog back up at any time during a running session (same three
tiles, same dispatch logic).  Unsaved changes trigger the standard
save-or-discard prompt before the choice is applied, so a
Test-Template pick does not silently overwrite your current work.
The close link under the tiles swaps its label dynamically:
<b>"Close (keep current project)"</b> when invoked from inside the
app, <b>"Close (keep empty project)"</b> when shown at startup.</p>

<p><b>Why this exists:</b> the former startup loaded the 11-layer
template unconditionally, including a per-hex fill pass that cost
noticeable time on big grids.  Deferring to the user's actual choice
makes the cold-boot path much lighter.</p>
""")

_DOCS["dlg_about"] = _page("About", """
<p>Static dialog with the application logo, name, version number and
copyright notice.  Open via <b>Help &gt; About</b>.  No interactive
widgets.</p>
""")


# ===========================================================================
# Developer Checklist — central reference for every subsystem you have to
# touch when adding a new tool / layer / data field / preset etc.  Keep
# this page in sync whenever a new global touch-point appears.
# ===========================================================================

_DOCS["dev_checklist"] = _page("Developer Checklist", """
<p>When adding a new feature, consult this checklist to avoid missing a
subsystem.  The checklist is organised by <i>what you are adding</i>
(new tool, new layer type, new data field, new preset type, …) — each
section lists every file / subsystem that has to be touched.</p>

<p>Keep this page up-to-date: whenever a new global touch-point is
introduced (e.g. a new export pipeline, a new catalog type), add it to
the relevant section so future additions are not missed.</p>

<h2>1. Adding a new <b>Tool</b></h2>
<ul>
  <li><b>Tool class</b> in <code>app/tools/</code> inheriting from
      <code>BaseTool</code> — implements <code>mouse_press</code>,
      <code>mouse_move</code>, <code>mouse_release</code>, optionally
      <code>key_press</code>, <code>paint_overlay</code>,
      <code>cursor()</code>.</li>
  <li><b>ToolManager registration</b>:
      <code>app/tools/tool_manager.py</code> — add to tool dict,
      activation logic.</li>
  <li><b>MainWindow wiring</b> (<code>app/main_window.py</code>):
      instantiate as <code>self._xxx_tool = XxxTool(…)</code>; assign
      the project reference in every project-switch path
      (<code>_on_new</code>, <code>_open_project_impl</code>,
      bundle import).</li>
  <li><b>Toolbar button + icon + keyboard shortcut</b> — registered in
      <code>MainWindow._create_toolbar</code>.</li>
  <li><b>Tool-Options builder</b> in
      <code>app/panels/tool_options/{tool}_options.py</code> + dispatch
      in <code>dock_widget.py</code> (<code>_builder_for_tool</code>
      mapping, cache invalidation hook, sidebar-width save hook).</li>
  <li><b>Preset integration</b> — if the tool has a matching preset
      type (Hexside / Border / Path / Text / …), wire the Tool-Options
      panel to the preset manager:
      <ul>
        <li>Preset combo + Load / Save-As / Delete buttons, OR the
            standard preset-sidebar widget from
            <code>sidebar_widgets.py</code>.</li>
        <li>On <b>Save-As</b>: collect every tool-settings field into
            the preset dataclass, write via
            <code>{type}_preset_manager.save_preset</code>.</li>
        <li>On <b>Load</b>: read via <code>load_preset</code>,
            <i>apply EVERY field</i> back into the tool AND refresh
            the Tool-Options UI (<code>refresh_ui_from_tool()</code>).
            Do not use conditional assignments — missing fields in
            preset B after loading preset A are a common bug source
            (see §8).</li>
        <li>Track the currently-loaded preset name so "Save" overwrites
            the same slot and "Save As" prompts for a new name.</li>
        <li>When new tool-settings fields are added later, extend the
            preset's serialize / deserialize AND the Save-As / Load
            handlers.  Preset fields silently fall back to defaults
            otherwise.</li>
      </ul>
  </li>
  <li><b>Tool Preview overlay</b> — <code>paint_overlay()</code> on
      the tool draws placement previews, hover highlights, selection
      handles, etc.  Make sure cursor updates propagate via
      <code>ToolManager.notify_cursor_changed()</code>.
      <ul>
        <li><b>Second-phase placement UX</b> — when a tool enters a
            temporary "cursor-follow" sub-mode (e.g. Asset Auto-Text
            label repositioning after an asset is placed, where a left
            click confirms the label's world position), the HOVER
            preview of the <i>primary</i> placement MUST be suppressed
            during that sub-mode.  Rendering a hovering half-opaque
            asset / brush / shape next to the item the user is actively
            positioning is visually confusing (two things fight for
            attention under the cursor).  The convention is to guard
            the preview-draw block in <code>paint_overlay</code> with
            the sub-mode flag (e.g.
            <code>and self._auto_text_follow_obj is None</code>).  See
            <code>AssetTool.paint_overlay</code> for the reference
            implementation.</li>
        <li><b>User toggle between free + anchored placement</b> — if
            a tool supports both a cursor-follow mode AND a one-shot
            anchored mode (like Auto-Text's "Free placement"
            checkbox), expose the choice as a checkbox in the tool
            options panel and branch the placement handler accordingly:
            free mode calls <code>begin_&lt;x&gt;_follow()</code>, anchored
            mode skips the follow registration so the next click
            resumes normal placement.  Default to the more flexible
            option (usually free) so legacy users don't notice a
            behaviour change.</li>
      </ul>
  </li>
  <li><b>Tool Preview panel</b>
      (<code>app/panels/tool_preview_widget.py</code>) — the side-
      panel widget that renders a miniature sample of the tool's
      current style builds <i>mock</i> model instances (e.g.
      <code>HexEdgeFill</code>, path objects, sketch shapes) from the
      tool's live fields.  Whenever you add a NEW tool field that
      affects rendering (line type, dash pattern, blend mode, bg3
      overrides, hex-mode knobs, etc.), extend the matching
      <code>mini.*</code> construction block so the preview mirrors
      the committed render.  Missing fields fall back to dataclass
      defaults and the preview silently diverges from reality — a
      very common cause of "preview looks wrong" bug reports.  Use
      <code>getattr(tool, "field", default)</code> so older tools
      that don't yet carry the field remain compatible.</li>
  <li><b>Shortcut consistency pass</b>: every object-based tool should
      support V = toggle Select Mode, Right-click = delete under cursor
      in Select mode, Arrow / Shift+Arrow nudge (pixel tools),
      Ctrl+C / Ctrl+V (where meaningful), E = erase toggle (where
      applicable), <code>[</code> / <code>]</code> for brush radius,
      Enter = commit in-progress freehand, Shift-drag constrain for
      shapes.</li>
  <li><b>Documentation page</b> for the tool + the associated layer
      type (if any) in this dialog.</li>
  <li><b>Shortcuts cheat sheet</b>:
      <code>app/panels/shortcuts_dialog.py</code> AND the
      <code>shortcuts_cheat</code> page in this dialog AND
      <code>hotkeys.md</code> in memory.</li>
</ul>

<h2>2. Adding a new <b>Layer Type</b></h2>
<ul>
  <li><b>Layer class</b> in <code>app/layers/</code> inheriting from
      <code>Layer</code> (<code>app/layers/base_layer.py</code>) with
      <code>paint()</code>, <code>serialize()</code> and the
      <code>deserialize()</code> classmethod.</li>
  <li><b>Model dataclasses</b> in <code>app/models/</code> for any
      per-object state (texture refs, position, rotation, …) with
      their own serialize/deserialize round-trip.</li>
  <li><b>LAYER_TYPES</b> dict in <code>app/io/project_io.py</code> —
      maps the <code>"type"</code> string in JSON to the layer class
      so files open cleanly on load.</li>
  <li><b>MainWindow._on_add_layer</b> — add branch for the new type
      (dropdown item in the Layer Panel + default construction).</li>
  <li><b>Layer Panel icon</b>: single-letter badge colour in
      <code>app/panels/layer_panel.py</code> (scan existing
      <code>layer-type-icon</code> code).</li>
  <li><b>Commands</b> in <code>app/commands/</code>: Add / Edit /
      Remove / Move / compound commands for drag operations.  Max
      undo stack = 20.</li>
  <li><b>Export pipelines</b>:
      <ul>
        <li><b>PNG / PDF</b> — handled via <code>paint()</code> in the
            tiled renderer (<code>app/io/export.py</code>
            <code>_paint_map</code>).  Usually no work needed if
            <code>paint()</code> is clean.</li>
        <li><b>SVG</b> — <code>app/io/export_svg.py</code> reuses
            <code>_paint_map</code> with a <code>QSvgGenerator</code>
            backend.  Vector draw calls (<code>drawPath</code>,
            <code>drawText</code>, <code>drawEllipse</code>, …) become
            true SVG elements; raster buffers from offscreen
            <code>QPainter(QImage)</code> blocks (Fill color buffers,
            Draw TiledMask composites, Hexside-Falloff bands, Shadow /
            Bevel / Structure composites, Background images) are
            embedded as base64 PNG inside <code>&lt;image&gt;</code>
            elements.  <b>No per-layer conversion function is required</b>
            — a clean <code>paint()</code> on the Layer is enough.
            Caveat: embedded raster blocks dominate the SVG file size
            (several MB on large hex grids with shadow + Fill color
            buffers), and CompositionMode tricks only survive when they
            run inside an offscreen buffer before the final
            <code>drawImage</code> blit (which is already the case for
            every layer that uses non-SourceOver modes).</li>
      </ul>
  </li>
  <li><b>Map resize logic</b> in <code>app/io/map_resize.py</code>:
      hex-keyed data must shift on add/remove axis; pixel-based
      objects (assets, text, shapes) must translate; background offset
      + Draw-layer <code>_mask_world_offset</code> must follow the
      content.</li>
  <li><b>Minimap rendering</b> (<code>app/panels/minimap_widget.py</code>)
      — usually automatic via layer polymorphism, but verify at low
      resolution.</li>
  <li><b>Global Lighting bake</b>
      (<code>app/commands/bake_lighting_commands.py</code>): new layer
      types are included in the baked composite automatically if
      <code>paint()</code> is standard.</li>
  <li><b>Terrain Overview</b> (<code>app/panels/</code>):
      currently FillLayer-centric.  If a new "fill-like" layer should
      feed the overview, extend the sampler.</li>
  <li><b>Random Map Generator</b>: if the new layer has a role in
      procedural maps, add construction logic in
      <code>app/generation/random_map_generator.py</code> +
      <code>app/commands/random_map_commands.py</code>.</li>
  <li><b>Project Bundle</b> ref-collector in
      <code>app/io/project_bundle.py</code>: if the new layer stores a
      field matching one of the known <code>*_texture_id</code> /
      <code>*_path</code> conventions it is auto-picked-up; otherwise
      extend <code>_TEXTURE_ID_KEYS</code> / <code>_BRUSH_ID_KEYS</code>
      / <code>_IMAGE_PATH_KEYS</code>.</li>
  <li><b>Test Template</b> (<code>MainWindow.apply_default_template()</code>
      in <code>app/main_window.py</code>): add an instance of the new
      layer type to the template so the "Load Test Template" tile in
      the StartupDialog creates a ready-to-use example map.  Pick a
      sensible default name + insert at the correct Z-order position
      relative to the existing stack (bottom = Image, top = Assets).</li>
  <li><b>Documentation page</b> for the layer in this dialog +
      mouse-gesture table (Mode / Input / Action rows).</li>
</ul>

<h2>3. Adding a new <b>Data Field</b> on an existing layer / object /
GridConfig</h2>
<ul>
  <li><b>serialize() / deserialize()</b> round-trip + backward-compat
      default when loading older files.  Legacy files must still open
      cleanly — never crash on missing keys.</li>
  <li><b>_sync_widgets_from_object</b> / <b>refresh_ui_from_tool</b> in
      the matching tool-options builder — every UI widget must reflect
      the model state when a selection / channel / layer is activated.</li>
  <li><b>Paint-mode sync</b> (<code>sync_paint_mode_ui</code>) if the
      field participates in the Color/Texture toggle so the two
      sub-groups stay in agreement with the stored mode.</li>
  <li><b>Preset round-trip</b>: if the field belongs to a preset-backed
      layer (Hexside / Border / Path / Text), ensure the field is
      written AND read by the preset manager (common bug source) — and
      update the tool's Save-As / Load preset handlers too.</li>
  <li><b>New Map / Map Settings dialog</b>
      (<code>app/panels/new_map_dialog.py</code>) <b>for GridConfig
      fields only</b>:
      <ul>
        <li>Add the UI widget (slider / spin / checkbox / colour button
            …) inside a themed <code>QGroupBox</code>.</li>
        <li>Read the widget's value in
            <code>_build_config()</code> and set it on the returned
            <code>HexGridConfig</code>.</li>
        <li>Write the stored value back to the widget in
            <code>_apply_config()</code> — <b>always unconditionally</b>
            (avoid <code>if config.foo:</code> guards; otherwise
            loading preset B after preset A keeps A's value when B
            has the default).  See §8 "Preset stale-state" bug.</li>
        <li>Fields NOT exposed by the dialog UI (canvas background,
            global lighting, grain, …) are preserved via the
            <code>self._base_config</code> round-trip — new such
            fields need no dialog edit but the mechanism must survive.</li>
        <li><b>Grid Preset round-trip</b> — any new GridConfig field
            must appear in <code>HexGridConfig.serialize()</code> AND
            <code>HexGridConfig.deserialize()</code>
            (<code>app/hex/hex_grid_config.py</code>), otherwise
            saving a user-defined preset silently drops the field and
            loading it falls back to the dataclass default.  This is
            the same JSON used by the built-in presets in
            <code>assets/presets/grid/*.json</code> AND the user
            presets in <code>%APPDATA%/…/presets/*.json</code>.  <b>A
            failing round-trip here is invisible in the New-Map
            dialog</b> (the UI still reflects the live value) but
            breaks the moment the user clicks Save-As / Load, so
            audit both methods in the same commit that adds the
            widget.</li>
      </ul>
  </li>
  <li><b>Command dispatch</b>: any new user-facing change must go
      through a Command for undo/redo — check that EditXxxCommand
      <code>setattr(obj, key, val)</code> accepts the new field name.</li>
  <li><b>Project Bundle auto-detection</b>: new ID-valued fields must
      be routed into one of the bundle's key-sets in
      <code>app/io/project_bundle.py</code>:
      <ul>
        <li><code>_TEXTURE_ID_KEYS</code> for Texture-catalog ids —
            naming convention <code>*_texture_id</code>.</li>
        <li><code>_PATTERN_ID_KEYS</code> for Pattern-catalog ids
            (Structure effect) — naming convention
            <code>*_pattern_id</code>.</li>
        <li><code>_BRUSH_ID_KEYS</code> for Brush-catalog ids —
            naming convention <code>*_brush_id</code>.</li>
      </ul>
      Keys outside the three sets are NOT bundled → the asset is
      missing on the recipient's PC.  Always audit the key-sets when
      adding a new ID field.</li>
  <li><b>Texture Picker filter row</b>: every new texture picker
      block (whether you clone an existing one or build a new
      sub-section) must include the standard <b>Game / Category /
      Scope / Search</b> row.  Use the helper
      <code>app.panels.tool_options.helpers.make_texture_scope_combo
      (parent, on_change)</code> for the Scope combo and call the
      shared predicate <code>app.io.texture_library.tex_scope_matches
      (tex, scope)</code> inside the picker's filter function.
      Default scope is "All"; "User Only" hides every texture with
      <code>builtin=True</code>.  Adding a new picker without the
      Scope row is a visual inconsistency bug — users expect the
      toggle to be present everywhere textures can be chosen.</li>
  <li><b>Random Map Generator</b> + <b>Terrain Overview</b>: if the
      field influences visual appearance in a way those tools need to
      reproduce or sample, update them too.</li>
</ul>

<h2>4. Adding a new <b>Preset Type</b></h2>
<ul>
  <li><b>Manager module</b> in <code>app/io/{type}_preset_manager.py</code>
      following the <code>path_preset_manager.py</code> template:
      list/save/load/delete + <code>is_builtin_preset</code>.</li>
  <li><b>AppData directory helper</b> in <code>app/io/user_data.py</code>
      (<code>get_{type}_presets_dir()</code>).</li>
  <li><b>Built-in preset directory</b>:
      <code>assets/presets/{type}/</code> with shipped JSON files.</li>
  <li><b>Preset sidebar</b> (list + load + save-as + delete) in
      <code>app/panels/tool_options/sidebar_widgets.py</code>.</li>
  <li><b>Tool-options integration</b>: load/save buttons wired to the
      manager; selected preset name tracked for "Save over" vs "Save
      As".</li>
  <li><b>Project Bundle export AND import</b> in
      <code>app/io/project_bundle.py</code> — extend the
      <code>preset_dirs</code> dict (export) AND the
      <code>preset_targets</code> dict (import) with the new type.
      Easy to miss.</li>
  <li><b>Preset Manager integration</b>
      (<code>app/panels/preset_manager_dialog.py</code>): append a new
      <code>_PresetTypeInfo</code> entry to the <code>_TYPES</code>
      list so the new preset type shows up in the central Preset
      Manager (Edit &gt; Preset Manager…).  The descriptor needs the
      five manager-API callables, the preview renderer and the
      AppData directory helper — all already wired for existing
      types; literally one more <code>_PresetTypeInfo(...)</code>
      block.</li>
  <li><b>Documentation page</b> for the preset type + its sidebar.</li>
</ul>

<h2>5. Adding a new <b>Catalog</b> (like textures / patterns / brushes)</h2>
<ul>
  <li><b>Library module</b> in <code>app/io/{thing}_library.py</code> —
      <code>LibraryXxx</code> dataclass + <code>XxxCatalog</code> +
      <code>load_catalog()</code> + import/delete/rename.  Built-in vs
      user split: user items go under <code>%APPDATA%/</code>; built-ins
      live under <code>assets/{thing}/</code> and are scanned at startup
      (either via a shipped <code>catalog.json</code> OR synthesised
      from the directory listing — see
      <code>pattern_library.py</code> for the catalog-less bootstrap
      pattern).</li>
  <li><b>AppData + built-in dir helpers</b> in
      <code>app/io/user_data.py</code> — a pair
      <code>get_user_{thing}_dir()</code> /
      <code>get_builtin_{thing}_dir()</code>.</li>
  <li><b>Module-level image cache</b> in
      <code>app/io/{thing}_cache.py</code> (see
      <code>texture_cache.py</code> / <code>pattern_cache.py</code> as
      templates).</li>
  <li><b>Thumbnail cache</b> — reuse
      <code>app/io/texture_thumb_cache.py</code>; sidebar and tool-
      options benefit from persistent disk thumbnails.</li>
  <li><b>Manager dialog</b> in <code>app/panels/</code> for import /
      rename / set metadata / delete.  If your catalog has NO taxonomy
      (like Pattern — no Game / Category / Edit), see
      <code>pattern_manager_dialog.py</code> for a minimal search-only
      template.</li>
  <li><b>Browser sidebar widget</b> in
      <code>app/panels/tool_options/sidebar_widgets.py</code>.</li>
  <li><b>Project Bundle</b> support
      (<code>app/io/project_bundle.py</code>) — you must:
      <ul>
        <li>Add a new <code>_XXX_ID_KEYS</code> set with every JSON key
            whose string value is an ID of this catalog type.</li>
        <li>Add a new <code>xxx_ids: set[str]</code> field to
            <code>ReferencedAssets</code>.</li>
        <li>Extend <code>collect_referenced_assets()</code> to route
            the matching keys into the new set.</li>
        <li>Add <code>xxx_count</code> to both <code>BundleResult</code>
            (export counts) and <code>ImportResult</code>
            (<code>xxxs_installed</code>).</li>
        <li>Add a new bundle section (export loop that writes
            <code>{thing}/catalog.json</code> + per-item files; import
            loop that places files via <code>_place_file</code> and
            merges catalogs via <code>_merge_catalog</code>).</li>
        <li>Add the count to the bundle manifest + the Export and
            Import summary strings in
            <code>MainWindow._on_export_bundle</code> /
            <code>_on_open_bundle</code>, AND in
            <code>bundle_import_dialog.py</code>.</li>
      </ul></li>
  <li><b>Dock refresh hook</b>
      (<code>app/panels/tool_options/dock_widget.py</code>): add a
      <code>refresh_xxx_catalog()</code> method that iterates every
      cached builder and calls a per-builder refresh hook (see
      <code>refresh_texture_catalog</code> and
      <code>refresh_pattern_catalog</code> as templates).  Call it from
      the <code>MainWindow._on_edit_xxx</code> handler via
      <code>dialog.catalog_changed.connect</code>.</li>
  <li><b>Random Map Generator UI</b> if the catalog is used for role
      assignments (texture picker per role, etc.).</li>
</ul>

<h2>6. Adding a new <b>Menu Item</b> / <b>Dialog</b></h2>
<ul>
  <li><b>MainWindow menu construction</b> — add
      <code>QAction</code> + shortcut + <code>triggered.connect</code>
      handler.</li>
  <li><b>Handler method</b> on <code>MainWindow</code>: respect
      <code>_check_unsaved_changes()</code> for destructive flows;
      show loading dialog for long-running ops.</li>
  <li><b>Dialog class</b> in <code>app/panels/</code>.</li>
  <li><b>Shortcuts cheat sheet</b> + <code>hotkeys.md</code>.</li>
  <li><b>Help &gt; Documentation</b> (this dialog) — add a
      <code>_DOCS["dlg_xxx"]</code> entry + a <code>_TREE</code> row.</li>
</ul>

<h2>6b. Verification checklist after any model / catalog change</h2>
<p>Whenever you add a new field, add a new catalog, or rename an
existing field, run through <b>every</b> item in this list — a green
tick on each one means the change is production-ready.  Each point
has a self-contained headless test you can script in ~30 lines (see
the test harness notes under §Global Infrastructure).</p>
<ol>
  <li><b>.hexmap save</b> — <code>project_io.save_project()</code>
      writes the new field to JSON.  Inspect the file: your key
      must be present (or legitimately omitted for a default value).</li>
  <li><b>.hexmap load</b> — <code>project_io.load_project()</code>
      round-trips the value; the loaded layer / object has the same
      field value you set before saving.</li>
  <li><b>Legacy .hexmap load</b> — hand-craft a JSON file with the
      OLD field name (or missing fields) and confirm it still loads
      without crashing.  Values should either use the deserialize
      fallback (for renames) or fall back to the dataclass default
      (for additions).</li>
  <li><b>Export as PNG</b> — <code>export.export_png()</code> on a
      project that exercises the new field produces a non-empty PNG;
      no exceptions, <code>dropped=0</code>, <code>downscaled=0</code>
      on a reasonable-sized map.</li>
  <li><b>Export as PDF</b> — <code>export.export_pdf()</code> succeeds
      on the same project.</li>
  <li><b>Preset save</b> — if the field belongs to a preset-backed
      layer (Hexside / Border / Path / Path-Freeform / Draw / Text /
      Grid), save a preset that sets the field; the generated JSON
      file must contain the key.</li>
  <li><b>Preset load</b> — load the just-saved preset back into a
      fresh preset dataclass; every field survives the round-trip.</li>
  <li><b>Legacy preset load</b> — hand-craft a preset JSON with the
      OLD field name (or missing fields); loading must apply the
      deserialize fallback or fall back to defaults.</li>
  <li><b>Preset apply to layer</b> — the per-tool
      <code>_apply_preset</code> / <code>apply_preset_to_layer</code>
      helper copies the field from the preset onto the layer; the
      layer attribute matches after the call.</li>
  <li><b>Tool Preview</b> — the Tool-Preview panel's mock-layer
      construction copies the field.  For layer-level effect fields,
      make sure the field name is in
      <code>_LAYER_EFFECT_ATTRS</code> in
      <code>app/panels/tool_preview_widget.py</code>.  For tool-level
      fields, confirm the matching <code>mini.*</code> block in the
      preview widget reads the tool's live value (via
      <code>getattr(tool, "field", default)</code>) so older tools
      stay compatible.</li>
  <li><b>Project Bundle round-trip</b> — export a bundle that
      references the new field; open the exported
      <code>.hexmap-bundle</code> in a clean AppData profile to make
      sure Import re-creates the project exactly.  New ID-valued
      fields must be routed into the right key-set (see §3).</li>
  <li><b>Undo / Redo</b> — mutating the field through its Command
      goes on the undo stack; undo restores the previous value,
      redo re-applies it.</li>
</ol>

<h2>7. Global Infrastructure to Remember</h2>
<ul>
  <li><b>Help &gt; Documentation</b> + <b>Help &gt; Shortcuts</b>
      (two separate dialogs, keep both in sync).</li>
  <li><b>hotkeys.md</b> in memory folder — single source of truth for
      key/mouse bindings.</li>
  <li><b>PROJECT.md</b> + <b>MEMORY.md</b> + topic files in memory —
      every major change updates MEMORY.md AT LEAST.</li>
  <li><b>Save / Load</b> of <code>.hexmap</code>
      (<code>app/io/project_io.py</code>) — atomic writes, path
      relativisation for portability.</li>
  <li><b>Export</b>:
      <ul>
        <li>PNG / PDF (<code>app/io/export.py</code>) incl. disk-cached
            mode for huge exports + memory cap.</li>
        <li>SVG (<code>app/io/export_svg.py</code>) — NOT automatic per
            layer, each layer type needs its own branch.</li>
        <li>HEXMAP export = file-copy of the project JSON.</li>
      </ul>
  </li>
  <li><b>Project Bundle</b>
      (<code>app/io/project_bundle.py</code>) — portable ZIP with
      every referenced asset.  Export + Import + conflict resolution
      dialog.</li>
  <li><b>Tool Preview panel</b>
      (<code>app/panels/tool_options/dock_widget.py</code>) — the
      framework that shows the per-tool options; cache invalidation on
      project-switch + active-layer-switch; sidebar width persistence.</li>
  <li><b>Minimap</b> (<code>app/panels/minimap_widget.py</code>) —
      shows the whole map; renders every layer (polymorphic
      <code>paint()</code>).  Watch out for Minimap scale contaminating
      per-layer <code>_last_paint_zoom</code> caches (known class of
      bug).</li>
  <li><b>Layer Panel</b> (<code>app/panels/layer_panel.py</code>) —
      type icon, colour tag, opacity slider, lock, right-click actions
      (Rename / Delete / Duplicate / Change color tag /
      Render Active Layer to Image).</li>
  <li><b>Map Grid Settings dialog</b>
      (<code>app/panels/new_map_dialog.py</code>) — doubles as the New
      Map dialog and the Edit Map Settings dialog.  Every GridConfig
      field used anywhere in the renderer must be exposed here OR
      preserved via the <code>_base_config</code> round-trip mechanism
      (non-UI fields survive preset load).</li>
  <li><b>Random Map Generator</b>
      (<code>app/generation/random_map_generator.py</code> +
      <code>app/panels/random_map_dialog.py</code>) — role → colour /
      texture mapping, Grunge vs Edges transitions, forest-on-hill
      overlay logic.</li>
  <li><b>Terrain Overview</b> — persisted per project; A4 / A3 / Letter
      / Legal multi-page export; per-hex clip to avoid neighbour
      bleed.</li>
  <li><b>Global Lighting + Bake-to-Layer</b>
      (<code>app/commands/bake_lighting_commands.py</code>) —
      super-sampling, undoable, disables live-render flags after bake.</li>
  <li><b>Performance Dialog</b> — quality toggles for Draw / Fill /
      Edge-Bleed; respect global quality flags
      (<code>set_draw_quality_mode</code>, etc.) during export.</li>
  <li><b>Autosave</b> — serialises via <code>save_project</code>;
      new fields that are not persisted will not survive autosave
      recovery.</li>
  <li><b>Palette / Brush / Texture Managers</b> — each opens globally
      (Edit &gt; Textures… Ctrl+T, Manager… button next to every
      palette combo).  New catalog types should follow the same
      pattern.</li>
  <li><b>Universal UI helpers</b> in
      <code>app/panels/tool_options/helpers.py</code>:
      <code>make_palette_swatch</code>,
      <code>install_texture_doubleclick</code>,
      <code>make_palette_row</code>,
      <code>update_color_btn</code>.  Use them for consistency.</li>
  <li><b>Paint-mode consistency hook</b>:
      <code>sync_paint_mode_ui()</code> on every options builder — the
      dock calls it on tool-reactivation AND on active-layer-switch so
      cached panels cannot show stale Color/Texture visibility.</li>
  <li><b>Defensive refresh hook</b>: <code>refresh_ui_from_tool()</code>
      on every options builder — re-runs
      <code>_sync_widgets_from_object(sel)</code> when a selection
      exists.  Prevents mode-switch bugs.</li>
  <li><b>Debug Logger</b> (<code>app/io/debug_log.py</code>) —
      installed in <code>main.py</code>; uncaught exceptions + stderr
      + Qt warnings land in
      <code>%APPDATA%/WargameMapTool/bug_log.txt</code>.  Viewable via
      Help &gt; About &gt; Debug….  New catastrophic code paths should
      call <code>write_entry</code> for extra context.</li>
  <li><b>Build / Version</b>: <code>app/version.py</code> holds the
      <code>VERSION</code> constant; <code>bump_version.py</code> at
      project root bumps the patch version; PyInstaller build commands
      live in <code>main.py</code> bottom comments.</li>
</ul>

<h2>8. Common "I forgot that one" classes of bugs</h2>
<ul>
  <li>Preset load leaves a stale value from the previous preset
      because the field is behind an
      <code>if config.xxx:</code> condition in
      <code>_apply_config</code> (unconditional assignment is safer).</li>
  <li>Tool-options panel is cached by the dock — a mode switch via
      keyboard shortcut needs an explicit
      <code>_mode_changed_cb</code> hook, otherwise the panel UI
      lags behind the tool state.</li>
  <li>New layer effect works in the editor but is invisible in Export
      because the export pipeline uses a different render path (e.g.
      disk-cached mode) or a lower memory cap than the interactive
      view.</li>
  <li>Minimap or Preview contaminates a per-layer scale cache with
      its tiny zoom — keep caches keyed by zoom tuple and reject
      stale entries on scale-ratio mismatch.</li>
  <li>New texture-ID field not picked up by the Project Bundle
      collector because it is spelled differently from
      <code>*_texture_id</code> — extend the key-sets.</li>
  <li>New preset type not included by the Project Bundle
      export / import because <code>preset_dirs</code> /
      <code>preset_targets</code> dicts in
      <code>project_bundle.py</code> were not updated.</li>
</ul>
""")


# ---------------------------------------------------------------------------
# Tree structure
# ---------------------------------------------------------------------------
_TREE: list[tuple[str, list[tuple[str, str]]]] = [
    ("Getting Started", [
        ("overview",                "Overview"),
        ("new_map",                 "New Map Dialog"),
        ("navigation",              "Canvas & Navigation"),
        ("shortcuts_cheat",         "Shortcuts Cheat Sheet"),
    ]),
    ("Common Patterns", [
        ("common_building_blocks",  "Tool-Options Patterns"),
        ("common_effects",          "Effects Reference"),
    ]),
    ("Menus", [
        ("menu_file",  "File Menu"),
        ("menu_edit",  "Edit Menu"),
        ("menu_view",  "View Menu"),
        ("menu_help",  "Help Menu"),
    ]),
    ("UI Panels", [
        ("panel_layers",       "Layer Panel"),
        ("panel_options",      "Tool Options Panel"),
        ("panel_tool_preview", "Tool Preview"),
        ("panel_minimap",      "Minimap"),
        ("panel_statusbar",    "Status Bar"),
    ]),
    ("Layer Types", [
        ("layer_background", "Background (Image) Layer"),
        ("layer_fill",       "Fill Layer"),
        ("layer_asset",      "Asset Layer"),
        ("layer_text",       "Text Layer"),
        ("layer_hexside",    "Hexside Layer"),
        ("layer_border",     "Border Layer"),
        ("layer_path",       "Path Layer (Center-to-Center)"),
        ("layer_freeform",   "Freeform Path Layer"),
        ("layer_shape",      "Shape Layer"),
        ("layer_sketch",     "Polygon Layer"),
        ("layer_draw",       "Draw Layer"),
        ("layer_blueprint",  "Blueprint Layer"),
    ]),
    ("Developer", [
        ("dev_checklist",        "Developer Checklist"),
    ]),
    ("Dialogs", [
        ("dlg_settings",         "Map Settings"),
        ("dlg_export",           "Export"),
        ("dlg_preset_manager",   "Preset Manager"),
        ("dlg_assets",           "Asset Manager"),
        ("dlg_textures",         "Texture Manager"),
        ("dlg_texture_edit",     "Texture Edit"),
        ("dlg_patterns",         "Pattern Manager"),
        ("dlg_brush_manager",    "Brush Manager"),
        ("dlg_palettes",         "Palette Editor"),
        ("dlg_calcgrid",         "Calculate Grid"),
        ("dlg_render_layer",     "Render Layer to Image"),
        ("dlg_random_map",       "Create Random Map"),
        ("dlg_terrain_overview", "Create Terrain Overview"),
        ("dlg_global_lighting",  "Global Lighting"),
        ("dlg_performance",      "Performance"),
        ("dlg_edit_image",       "Edit Image Dialog"),
        ("dlg_layer_color",      "Layer Color Tag"),
        ("dlg_bundle_import",    "Project Bundle Import"),
        ("dlg_recent_projects",  "Recent Projects"),
        ("dlg_startup",          "Startup Dialog"),
        ("dlg_about",            "About"),
    ]),
]


# ---------------------------------------------------------------------------
# Dialog class
# ---------------------------------------------------------------------------

class DocumentationDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Documentation")
        self.resize(1000, 720)
        self.setMinimumSize(700, 500)
        # Non-modal: user can keep clicking in the main window while the
        # docs stay open on top (common ref/manual pattern).  The caller
        # uses show() rather than exec() to honour this.
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        # Independent window so the OS treats it as its own top-level
        # entry in the taskbar and alt-tab list.
        self.setWindowFlag(Qt.WindowType.Window, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, stretch=1)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setMinimumWidth(210)
        self._tree.setMaximumWidth(300)
        self._tree.setStyleSheet("QTreeWidget::item { padding: 3px 4px; }")

        self._key_map: dict[QTreeWidgetItem, str] = {}

        for category, pages in _TREE:
            cat_item = QTreeWidgetItem(self._tree, [category])
            cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            font = cat_item.font(0)
            font.setBold(True)
            cat_item.setFont(0, font)
            cat_item.setForeground(0, cat_item.foreground(0))
            for key, label in pages:
                page_item = QTreeWidgetItem(cat_item, [f"  {label}"])
                self._key_map[page_item] = key

        self._tree.expandAll()
        self._tree.currentItemChanged.connect(self._on_item_changed)
        splitter.addWidget(self._tree)

        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(False)
        self._browser.document().setDefaultStyleSheet(_CSS)
        self._browser.anchorClicked.connect(self._on_link_clicked)
        splitter.addWidget(self._browser)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([230, 750])

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        first_cat = self._tree.topLevelItem(0)
        if first_cat and first_cat.childCount():
            self._tree.setCurrentItem(first_cat.child(0))

    def _on_item_changed(self, current: QTreeWidgetItem, _) -> None:
        if current is None:
            return
        key = self._key_map.get(current)
        if key and key in _DOCS:
            self._browser.setHtml(_DOCS[key])
            self._browser.verticalScrollBar().setValue(0)

    def show_page(self, key: str) -> None:
        """Programmatically navigate to a page by key."""
        for item, k in self._key_map.items():
            if k == key:
                self._tree.setCurrentItem(item)
                break

    def _on_link_clicked(self, url) -> None:
        """Handle internal page: links (e.g. <a href='page:dlg_edit_image'>)."""
        s = url.toString()
        if s.startswith("page:"):
            self.show_page(s[5:])
