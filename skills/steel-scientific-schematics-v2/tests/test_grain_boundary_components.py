"""Exercise registered components, source-backed geometry and repeated scene instances."""
from copy import deepcopy
from importlib.util import find_spec
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
OUT = EXAMPLES / "grain-boundaries" / "output"
sys.path.insert(0, str(ROOT / "scripts"))

from crystal_structure import cartesian, dot
from grain_boundary_adapter import schematic_spec
from grain_boundary_components import COMPONENTS, VERSION, pack_resource, unpack_resource
from grain_boundary_scene import boundary_bundle
from component_renderers import lookup_renderer
from scene_renderer import render_svg
from validate_bundle import validate_bundle


def archives(name):
    records = OUT / "records"
    index = json.loads((records / "index.json").read_bytes())[name]
    location = index["candidate"]
    folder = EXAMPLES / "interface-adapter" / "records" if location["base"] == "interface-adapter" else records
    return json.loads((records / index["boundary"]).read_bytes()), json.loads((folder / location["file"]).read_bytes())


def xml(bundle):
    return ET.fromstring(render_svg(bundle, mode="diagnostic", arrow_mode="explicit"))


def getpart(root, part):
    return next(el for el in root.iter() if el.get("data-part") == part)


@unittest.skipUnless(find_spec("jsonschema"), "requires the SceneSpec validator")
class GrainBoundaryRenderTests(unittest.TestCase):
    def test_all_registered_entries_render_native_editable_art(self):
        cases = dict(bicrystal="sigma3", grain_boundary_plane="sigma3", twin_boundary="sigma3",
                     symmetric_tilt_grain_boundary="sigma5", twist_grain_boundary="twist",
                     grain_boundary_local_zoom="sigma5", grain_boundary_defect_overlay="sigma3")
        self.assertEqual(set(COMPONENTS), cases.keys())
        for kind, case in cases.items():
            with self.subTest(kind=kind):
                opts = {"overlay":json.loads((OUT / "records/overlay.json").read_bytes())} if kind.endswith("overlay") else {}
                bundle = boundary_bundle(*archives(case), kind, **opts)
                self.assertTrue(callable(lookup_renderer((kind,VERSION),"diagnostic")))
                root = xml(bundle)
                keys = {e.get("data-part") for e in root.iter()}
                self.assertTrue({"boundary-trace","boundary-plane"} & keys)
                if kind.endswith("overlay"):
                    self.assertTrue({"burgers-vector","burgers-vector-head","dislocation-line","dislocation-core"} <= keys)
                self.assertIn("scientific review pending", getpart(root,"review-label").text)
                self.assertEqual({e.get("data-side") for e in root.iter() if e.get("data-atom-id")}, {"A","B"})
                self.assertFalse(any(e.tag.endswith(("}marker","}use","}image")) for e in root.iter()))
                ids = [el.get("id") for el in root.iter() if el.get("id")]
                self.assertEqual(len(ids),len(set(ids)))

    def test_each_periodic_atom_recovers_actual_parent_and_screen_projection(self):
        spec, c = archives("extra-tilt")
        root = xml(boundary_bundle(spec,c,"symmetric_tilt_grain_boundary"))
        seeds = {s["derived_atom_id"]:s for s in c["structure"]["sites"]}
        parents = {side:{p["atom_id"]:p for p in c["crystal_"+side]["atomic_sites"]} for side in ("a","b")}
        m = json.loads(next(n.text for n in root.iter() if n.get("data-kind") == "grain-boundary-view"))
        images = set()
        for e in root.iter():
            if not e.get("data-atom-id"):
                continue
            side = e.get("data-side").lower()
            p = parents[side][e.get("data-parent-atom-id")]
            shift = list(map(int,e.get("data-parent-image-shift").split()))
            pf = [x+y for x,y in zip(p["fractional_coordinates"],shift)]
            v = cartesian(pf,c["crystal_"+side]["lattice_vectors"])
            t = c["transformation_"+side]
            xyz = [dot(row,v)+s for row,s in zip(t["matrix"],t["translation_angstrom"])]
            q = [float(a) for a in e.get("data-xyz-angstrom").split()]
            self.assertLess(math.dist(q,xyz),2e-5)
            seed = seeds[e.get("data-atom-id")]
            out_image = tuple(map(int,e.get("data-output-image-shift").split()))
            images.add(out_image)
            q2 = [x+y for x,y in zip(seed["cartesian_coordinates"],cartesian(out_image,c["structure"]["lattice_vectors"]))]
            self.assertLess(math.dist(q,q2),1e-8)
            off = [x-y for x,y in zip(q,m["projection_center_angstrom"])]
            for key,axis,sense,origin in zip(("cx","cy"),("screen_right","screen_up"),(1,-1),m["screen_center_mm"]):
                self.assertAlmostEqual(float(e.get(key)),origin+sense*dot(off,m[axis])*m["mm_per_angstrom"],places=5)
        self.assertGreater(len(images),1)

    def test_two_panels_two_objects_zoom_clip_and_identity_stay_local(self):
        bundle = boundary_bundle(*archives("sigma5"),"grain_boundary_local_zoom")
        scene, panels, visual = bundle["scene"],bundle["panels"],bundle["visual"]
        other = deepcopy(scene["objects"][0])
        other["id"] = "duplicate"
        scene["objects"].append(other)
        panels["panels"][0]["inherit"].append("duplicate")
        second = deepcopy(panels["panels"][0])
        second.update(id="b",parent="a")
        panels["panels"].append(second)
        visual["reading_direction"] = "left_to_right"
        layout = visual["composition"]
        layout["columns"] = 2
        layout["placement"]["b"] = deepcopy(layout["placement"]["a"])
        slot = layout["placement"]["b"]
        slot["column"] = 2
        slot["viewport"]["x_mm"] = 189
        scene["figure_canvas"]["width_mm"] = 373
        root = xml(bundle)
        ids = [e.get("id") for e in root.iter() if e.get("id")]
        self.assertEqual(len(ids),len(set(ids)))
        records = [json.loads(n.text)["zooms"][0] for n in root.iter() if n.get("data-kind")=="grain-boundary-view"]
        self.assertEqual(len(records),4)
        self.assertEqual(len({r["clip_id"] for r in records}),4)
        for r in records:
            self.assertIn(r["clip_id"],ids)
            self.assertTrue(set(r["source_object_copies"]) <= set(ids))
            self.assertTrue(set(r["source_object_copies"].values()) <= set(ids))
        byid = {e.get("id"):e for e in root.iter() if e.get("id")}
        for e in root.iter():
            if e.get("data-source-object-id"):
                source = byid[e.get("data-source-object-id")]
                self.assertEqual(e.get("data-atom-id"),source.get("data-atom-id"))
            clip = e.get("clip-path")
            if clip:
                self.assertIn(clip[5:-1],byid)

    def test_independent_view_and_section_thickness(self):
        s,c = archives("sigma5")
        full = xml(boundary_bundle(s,c,"bicrystal"))
        axis = s["qa"]["geometry"]["axis_lab"]
        view = dict(mode="section",camera_lab=[-x for x in axis],up_lab=s["qa"]["geometry"]["boundary_normal_lab"],
                    half_extents_angstrom=[12,1.5,7],section_thickness_angstrom=3)
        cut = xml(boundary_bundle(s,c,"bicrystal",view=view))
        atoms = lambda r: [e for e in r.iter() if e.get("data-atom-id")]
        self.assertLess(len(atoms(cut)),len(atoms(full)))
        self.assertIn("away from viewer",getpart(cut,"axis-label").text)
        with self.assertRaisesRegex(ValueError,"same physical depth"):
            xml(boundary_bundle(s,c,"bicrystal",view=dict(view,section_thickness_angstrom=9)))
        normal = s["qa"]["geometry"]["boundary_normal_lab"]
        axial = xml(boundary_bundle(s,c,"grain_boundary_plane",view=dict(mode="spatial",camera_lab=normal)))
        self.assertTrue(getpart(axial,"boundary-normal").tag.endswith("circle"))
        with self.assertRaisesRegex(ValueError,"tangent"):
            xml(boundary_bundle(s,c,"grain_boundary_plane",view=dict(mode="section",camera_lab=normal)))

    def test_spatial_plane_paint_order_changes_with_normal_sense(self):
        s,c = archives("sigma3")
        g = s["qa"]["geometry"]
        n = g["boundary_normal_lab"]
        for sign in (1,-1):
            camera = [sign*x for x in n]
            root = xml(boundary_bundle(s,c,"grain_boundary_plane",view=dict(mode="spatial",camera_lab=camera)))
            children = list(getpart(root,"mother"))
            plane = children.index(getpart(root,"boundary-plane"))
            self.assertGreater(plane,0)
            self.assertLess(plane,len(children)-1)
            for i,el in enumerate(children):
                if not el.get("data-atom-id"):
                    continue
                xyz = tuple(map(float,el.get("data-xyz-angstrom").split()))
                self.assertEqual(sign*(dot(n,xyz)-g["plane_offset_angstrom"]) >= 0, i > plane)

    @unittest.skipUnless(find_spec("numpy") and find_spec("scipy"), "materials Python computes independent geometry")
    def test_indexed_geometry_from_different_parent_cells_and_characterization(self):
        from grain_boundary_adapter import spec_from_characterization, spec_from_crystals
        from grain_boundary_model import CONVENTION
        folder = EXAMPLES / "interface-adapter"
        archived = json.loads((folder / "records/coherent-t0-m0.json").read_bytes())
        a,b = (archived["crystal_"+x] for x in "ab")
        paths = {side:folder / "inputs" / entry["locator"] for side,entry in archived["source"]["inputs"].items()}
        self.assertNotEqual(a["crystal_id"],b["crystal_id"])
        self.assertNotEqual(a["lattice_vectors"],b["lattice_vectors"])
        identity = [[1,0,0],[0,1,0],[0,0,1]]
        rotation = [[0,-1,0],[1,0,0],[0,0,1]]
        args = dict(grain_boundary_id="independent",interface_id="two-cells",revision="1",
                    grain_a_orientation=identity,grain_b_orientation=rotation,misorientation_angle=90,
                    rotation_axis={"side":"A","basis":"direct_lattice","indices":[0,0,1]},
                    plane_a=[0,0,1],plane_b=[0,0,1],interface_normal=[0,0,1],boundary_type="twist",
                    sigma_value=None,boundary_translation=None,termination=None,locator="Normalized fixture geometry")
        ideal = spec_from_crystals(a,b,**args,source_paths=paths)
        with TemporaryDirectory() as td:
            path = Path(td) / "indexed.json"
            doc = dict(**args,coordinate_convention=CONVENTION,crystal_a_id=a["crystal_id"],crystal_b_id=b["crystal_id"],
                       crystal_a_revision=a["revision"],crystal_b_revision=b["revision"],method="computed test geometry",
                       origin="computed")
            path.write_text(json.dumps(doc),encoding="utf-8")
            measured = spec_from_characterization(path,a,b,source_paths=paths)
            for spec,kind in ((ideal,"bicrystal"),(measured,"grain_boundary_plane")):
                bundle = boundary_bundle(spec,None,kind)
                root = xml(bundle)
                self.assertFalse(any(n.get("data-atom-id") for n in root.iter()))
                self.assertTrue(any(n.get("data-geometry-scope")=="indexed_only" for n in root.iter()))
                self.assertIn("offset unspecified", getpart(root,"indexed-scope").text)
                for side,parent,matrix in (("A",a,identity),("B",b,rotation)):
                    self.assertEqual(getpart(root,"basis-"+side).get("data-parent-id"),parent["crystal_id"])
                    for key,row in zip("abc",parent["lattice_vectors"]):
                        el = getpart(root,"basis-"+side+"-"+key)
                        expected = [dot(r,row) for r in matrix]
                        self.assertLess(math.dist(expected,map(float,el.get("data-vector-angstrom").split())),1e-10)
                altered = deepcopy(bundle)
                altered["scene"]["objects"][0]["scientific_ids"] = ["sites"]
                with self.assertRaisesRegex(ValueError,"unbound grain boundary"):
                    validate_bundle(altered)
            self.assertIn("File-supported",getpart(root,"subtitle").text)
            doc["crystal_b_revision"] = "invalid-revision"
            path.write_text(json.dumps(doc),encoding="utf-8")
            unchecked = spec_from_characterization(path,a,b,source_paths=paths)
            with self.assertRaisesRegex(ValueError,"source_integrity"):
                validate_bundle(boundary_bundle(unchecked,None,"grain_boundary_plane"))
        invalid = spec_from_crystals(a,b,**dict(args,plane_b=[1,0,0]),source_paths=paths)
        with self.assertRaisesRegex(ValueError,"boundary_planes"):
            validate_bundle(boundary_bundle(invalid,None,"bicrystal"))

    def test_wrong_source_and_scientific_edits_cannot_be_rendered(self):
        s,c = archives("sigma5")
        b = boundary_bundle(s,c,"symmetric_tilt_grain_boundary")
        p = b["scene"]["objects"][0]["geometry"]["parameters"]
        p["source_revision"] += "-stale"
        with self.assertRaisesRegex(ValueError,"mother scene"):
            validate_bundle(b)
        p["source_revision"] = b["scene"]["revision"]
        self.assertEqual(c,unpack_resource(p["candidate"]))
        edited = deepcopy(c)
        edited["structure"]["sites"][0]["cartesian_coordinates"][0] += .5
        p["candidate"] = pack_resource(edited)
        with self.assertRaisesRegex(ValueError,"changed"):
            validate_bundle(b)
        with self.assertRaisesRegex(ValueError,"checked twin"):
            validate_bundle(boundary_bundle(s,c,"twin_boundary"))
        p["candidate"] = pack_resource(c)
        p["spec"]["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            validate_bundle(b)

    def test_conceptual_regions_have_no_atomic_identity_or_declared_csl(self):
        s = schematic_spec(grain_boundary_id="Σ/Regions",interface_id="concept",revision="r2",
                           crystal_a_id="upper",crystal_a_revision="r1",crystal_b_id="lower",
                           crystal_b_revision="r1",locator="Conceptual scene test")
        b = boundary_bundle(s,None,"bicrystal")
        root = xml(b)
        self.assertEqual(getpart(root,"region-A").get("data-parent-crystal-id"),"upper")
        self.assertFalse(any(el.get("data-atom-id") or el.get("data-axis-lab") for el in root.iter()))
        self.assertNotIn("Σ"," ".join(root.itertext()))
        with self.assertRaisesRegex(ValueError,"requires an atomistic"):
            boundary_bundle(s,None,"twin_boundary")


if __name__ == "__main__":
    unittest.main()
