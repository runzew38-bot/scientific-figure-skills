# Grain boundary local zoom

## V1 source and numerical check

The reference [grain-boundary-zoom.svg](../../steel-scientific-schematics/examples/grain-boundary-zoom.svg)
has SHA-256 `184d73f4de8d025b5459965a5f81d7702dde7705443bb525666d10ae9ec71bca`.
The 170 × 66 mm page uses a 170 × 66 SVG viewBox. The table uses SVG user units, which equal page millimetres in this figure.

| Quantity | Overview | Detail |
| --- | --- | --- |
| Rectangle (x, y, width, height) | (33.3, 27.4, 16, 9.6) | (98, 13, 60, 36) |
| Upper leader | (49.3, 27.4), top right | (98, 13), top left |
| Lower leader | (49.3, 37), bottom right | (98, 49), bottom left |
| Boundary crossing at upper edge | (40.92399, 27.4) | (126.59, 13) |
| Boundary crossing at lower edge | (42.46001, 37) | (132.35, 49) |
| H symbol radius / stroke width | 0.255 / 0.11 | 0.82 / 0.11 |
| Shared grain outline stroke width | 0.25 | 0.32 |

Both axes scale by 3.75. The overview group contains eleven grain polygons and six H circles. The inset contains the two grain polygons adjoining the selected boundary and six H circles. The polygon vertices of the legacy SVG were rounded to four decimals. Intersecting the overview boundary segment from (40.5328, 24.9551) to (42.9983, 40.3643) with the two horizontal ROI edges and applying the mapping reproduces the two printed detail crossings to within 0.00005 page units.

| H symbol in file order | Overview centre | Detail centre |
| --- | --- | --- |
| 1 | (41.18, 29) | (127.55, 19) |
| 2 | (41.758, 31.8) | (129.7175, 29.5) |
| 3 | (41.944, 34.4) | (130.415, 39.25) |
| 4 | (42.336, 36.1) | (131.885, 45.625) |
| 5 | (35.7, 30.1) | (107, 23.125) |
| 6 | (46.5, 33.9) | (147.5, 37.375) |

All six centres obey `q = (98,13) + 3.75 × [p − (33.3,27.4)]`. Applying that scale to the original radius would give 0.95625. V1 chose a display radius of 0.82 (3.216×) and retained the 0.11 stroke. The legend circle is a separate key. V1's SVG names semantic groups, while individual circles and polygons carry no IDs or source-revision links. Correspondence above was reconstructed from coordinates and fills. The old figure labels H trapping as proposed and supplies idealized symbols. It supplies no measured H distribution, atomic coordinates, crystallographic boundary character or calibrated physical length.

## V2 geometry and editing

The [editable-scene notes](../../steel-scientific-schematics/references/editable-scenes.md) and [scene script](../../steel-scientific-schematics/scripts/schematic_scene.py) assign stable object identities, derive connector endpoints from object geometry and record revision metadata. That source script supports rectangles, ellipses, text and straight connectors. The V2 [zoom implementation](../scripts/grain_boundary_zoom.py) extends these principles to projected vector primitives while leaving the original script and figure intact.

`append_grain_boundary_zooms(root, source_group, zoom_specs, *, source_scene_id, source_revision)` accepts a layout root and its direct projected mother group. Create every scientific primitive once in that group, giving each an XML ID. For a projected atom use a native circle with a stable `data-atom-id`. Different projected periodic images can share an atom ID and must have distinct source object IDs; carry their image offsets as separate data attributes. The renderer copies those attributes unchanged. A cloned XML ID includes the ROI ID and source primitive ID; `data-source-object-id` points back to that source primitive. Multiple ROIs can therefore display the same atom independently. Distinct source scene IDs or revisions in the ROI and mother are rejected. Supply both identifiers from the current source record.

```python
spec = {
    "id": "detail", "source_scene_id": "section", "source_revision": "r2",
    "roi_origin": [33.3, 27.4], "roi_width": 16, "roi_height": 9.6,
    "zoom_scale": 3.75, "zoom_viewport": [98, 13, 60, 36],
    "panel_transform": [1, 0, 0, 1, 0, 0], "crop_geometry": "rect",
    "connector_anchors": [["top_right", "top_left"], ["bottom_right", "bottom_left"]],
    "annotation_layers": {"frames": True, "leaders": True, "labels": True},
    "label": "Interface detail", "label_position": [98, 10],
}
records = append_grain_boundary_zooms(root, source_group, [spec],
                                      source_scene_id="section", source_revision="r2")
```

`roi_origin` and `zoom_viewport` use common panel-local units. For a mother point p, inset origin v, ROI origin r and uniform scale k, its local inset position is `v + k(p − r)`. Width and height of the viewport must each match k times the corresponding ROI dimension. P is the source group's panel-to-parent transform in SVG order [a,b,c,d,e,f]. Both frames, the inset and its annotation positions share P. A point already on the overview page maps to `P(v + k(P⁻¹(p_page) − r))`. `ZoomMapping.from_spec(spec).source_to_zoom_page` maps a mother-local point to the inset page. Its `.inverse()` recovers that point. `page_to_zoom_page` and its inverse map between page coordinate systems. These relationships also hold for rotated, scaled or sheared panels. Any outer component-to-page transform applies once to the complete component.

The source group accepts native circles, ellipses, lines, rectangles, polygons, polylines and paths with explicit presentation attributes. An optional single SVG matrix can transform an individual primitive. The mother group and inset share the same projection, object order, display radius, paint and stroke geometry. The vector clip boundary intersects all shapes, including curved paths and glyphs whose centres lie outside the ROI. The code tests the painted circular footprint against the ROI before copying disks. It retains complete geometry for other primitive types under a native rectangular clip. The returned `source_object_copies` therefore lists editable objects retained under the clip; the separate `intersecting_atom_ids` records disk intersections, including periodic images in display order.

Each leader is a native line joining corners recomputed from the current rectangles. Each frame is a separate editable rectangle; labels are editable text. Switch these elements off independently with `annotation_layers`. `frame_style`, `leader_style` and `label_style` accept SVG presentation attributes. Change the source geometry and ROI in the component parameters and rebuild to update both views. Manual edits to exported copies are local to that export. The native SVG is an input to the existing Inkscape vector PDF backend. A PDF export can preserve the drawn vectors while losing SVG group IDs and source-link attributes; retain the SVG and source specification for correspondence and editing.

The [figure-craft guide](../../steel-scientific-schematics/references/figure-craft.md) places emphasis on continuity at the same boundary and a legible source and detail when annotations are hidden. Undirected dashed leaders locate the selected area. Any physical direction arrow or scientific claim needs its own support, as set out in the [material checks](../../steel-scientific-schematics/references/materials-checks.md). V2 derives sites, grains and boundary geometry from its own bound candidate. The legacy H symbols solely test the older figure's coordinate mapping.
