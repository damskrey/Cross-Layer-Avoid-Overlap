# Cross-Layer Avoid Overlap

A QGIS plugin that automatically clips polygons while you digitize, so they do not overlap features in the edited layer or in other polygon layers.

## Features

- Always checks the layer being edited.
- Also checks **all visible polygon layers** (default) or **only the layers you select**.
- Runs after adding or editing geometry (new feature, vertex edit, reshape, move, add part, paste).
- Handles layers with different CRS.
- On single-part layers, a polygon split into several pieces becomes several features with copied attributes.

## Requirements

QGIS 3.30 or later, including 4.x.

## Installation

1. Download the plugin ZIP.
2. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**.
3. Select the ZIP and click **Install Plugin**.

## Usage

1. Turn on **Cross-Layer Avoid Overlap** from the toolbar button (on by default).
2. Use the arrow next to the button to choose the reference layers.
3. Start editing a polygon layer and digitize across a neighbouring polygon. The overlapping part is removed automatically.

The plugin works independently of the built-in QGIS overlap setting. While the plugin is on, overlaps are clipped even if QGIS is set to Allow Overlap. Turn the plugin off to allow overlaps.

## Tips

- Enable snapping (vertex and segment) along shared boundaries.
- Use the same CRS for all layers.
- Set the built-in QGIS overlap option to Allow Overlap, so clipping does not run twice.
- Verify results with the Topology Checker.

## Limitations

- Clipping is a separate undo step: press Ctrl+Z once to undo the clip, twice to undo the digitizing.
- The plugin only clips. It does not fill gaps.
- Very small slivers or gaps can remain, especially between layers with different CRS.
- A new feature that is completely covered by others is removed, with a warning.

## Feedback

Report bugs and ideas on the [issue tracker](https://github.com/damskrey/Cross-Layer-Avoid-Overlap/issues).
