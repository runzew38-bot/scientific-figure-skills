# Grain boundary and twin components

Each version 1.0 component renders through a registered SceneSpec node. The registry snapshot includes the parameter schema, coordinate system, anchors, editable fields and required scientific records for each entry. [Registry](registry.json) · [Grain boundary contract](../../contracts/grain-boundary-v1.schema.json)

| Component ID | Editable output |
| --- | --- |
| `bicrystal` | Two labelled regions for a conceptual specification, or projected parent-linked sites for an assembled candidate |
| `symmetric_tilt_grain_boundary` | A finite-thickness section or spatial projection, with verified mirror-related FCC orientations and an in-plane rotation axis |
| `twist_grain_boundary` | Independently oriented sites and a plane perpendicular to the relative rotation axis |
| `twin_boundary` | FCC Σ3 twin operation, signed planes and parent/twin atomic views |
| `grain_boundary_plane` | A reciprocal-lattice plane shown as a section trace or projected patch |
| `grain_boundary_local_zoom` | One or more vector crops of the same projected objects, editable frames and undirected leaders |
| `grain_boundary_defect_overlay` | A referenced M3.2 dislocation line, core and signed Burgers vector on a specified boundary plane |

## Supply a structure

Use the materials interpreter for the adapter. `spec_from_candidate` binds an assembled M3.3.1 grain-boundary candidate and its lineage. `spec_from_crystals` accepts two independent M3.1 crystal records, their orientations and an explicitly indexed interface. Before any atomic interface is assembled, bicrystal and plane components can show the two indexed basis frames and a parallel plane through an arbitrary display origin. No atomic positions are assigned to that view. `spec_from_characterization` accepts a normalized indexed observation with provenance. For a region-only concept, use `schematic_spec`. File-supported evidence needs an interface characterization with its SHA-256 and matching scope. A parent crystal file establishes the parent geometry. [Adapter](../../scripts/grain_boundary_adapter.py)

Crystal A and B each retain their right-handed direct lattice, stored as rows in Å. A fractional position plus an integer periodic image maps to its parent Cartesian coordinates through that lattice. The active side rotation multiplies the parent Cartesian **column**, followed by the side translation. Directions rotate without translation. For Miller components `h` and row lattice `L`, the plane normal in the parent is proportional to `solve(L, h)`. The shared laboratory normal and the two side-specific indices are separately checked. The reported plane position in the four periodic controls is a display guide midway between the two facing interior atomic layers. Chemical termination remains unknown.

The Σ3 FCC (111) control illustrates the importance of recording the representation. Its supplied 60°/[111] rotation is about the plane normal. Cubic reindexing of the same pair produces a 70.528779° in-plane ⟨110⟩ rotation. The record carries both matrices and the lattice mirror test. For the conventional FCC controls the independent CSL check computes the index of the intersection of the two primitive translation lattices. M3.3.2 fits emitted sites to their actual parent images and compares the fitted two-dimensional nets with the periodic output lattice. [Crystallographic checks](../../scripts/grain_boundary_model.py)

## Render a checked candidate

The host interpreter can open the archived records. With the skill's `scripts` directory on the Python import path, `boundary_bundle` builds the five-record bundle and the existing renderer validates and draws it.

```python
from grain_boundary_scene import boundary_bundle
from scene_renderer import render_svg

bundle = boundary_bundle(spec, candidate, "twin_boundary", view={"mode": "section"})
svg = render_svg(bundle, mode="diagnostic", arrow_mode="explicit")
```

Both `section` and `spatial` accept a camera, an up direction and a bounded physical observation window. Section thickness is in Å. The SVG stores the parent atom and crystal, candidate atom, periodic image and laboratory coordinates for each displayed site. Repeated views have distinct XML IDs. The zoom maps the mother geometry by the selected scale and clips the result to the detail viewport. The defect overlay checks the signed M3.2 Burgers translation, crystal revision, rigid side transform, line tangency and core-to-plane distance. Rendering the ideal overlay leaves the candidate's atomic coordinates intact. [Local zoom and V1 migration](../../references/grain-boundary-zoom-migration.md) · [Defect overlay](../../scripts/grain_boundary_overlay.py)

Published records include the parent/file hashes, pending scientific review and the 16 individual QA checks. A `blocked` short-contact case remains available as a diagnostic counterexample. Indexed-only observations do not supply atomic positions. Actual boundary energy, relaxation and chemical termination require independent evidence.

## Reproduce the diagnostics

Run the following from the V2 skill directory with the existing host, materials and render backends configured. Use fresh output and verification directories. The editor test saves native AI copies in the verification directory and opens them again.

```powershell
& $hostPython -B examples/grain-boundaries/generate.py $newOutput
& $hostPython -B examples/grain-boundaries/verify_editor.py "$newOutput/diagnostics" $newEditorWork $newEditorReport
```

The first command uses the M3.3.1 adapter to rebuild four candidates. Two compare equal in full to the archived controls and are referenced by hash. Six diagnostic SVGs and both raster backends' PNGs are archived. The zoom PDF was printed by Chrome and inspected for page dimensions, embedded fonts, text runs and vector paints. The Illustrator receipt records path edits and identity coverage for each imported and reopened document. [Candidate index](../../examples/grain-boundaries/output/records/index.json) · [Diagnostics and verification](../../examples/grain-boundaries/output/diagnostics)
