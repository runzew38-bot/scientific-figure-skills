"""Independent scientific and integration controls for CrystalStructure and component v1."""
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "crystal-lattices"
sys.path.insert(0, str(ROOT / "scripts"))
from backend_adapters import BackendError, capability, invoke
from component_renderers import lookup_renderer
from crystal_components import IDS, VERSION, descriptor, scene_registration
from crystal_projection import Camera, EDGES, periodic_images, plane_section
from crystal_structure import (UNKNOWN, cartesian, check_prototype, dot, fractional, ideal_lattice,
                               record, resolve_atom, validate_structure)
from geometry_engine import panel_to_figure, transform_point
from render_errors import RenderError
from scene_renderer import render_svg
from structure_adapter import verify_fractional_occupancies
from validate_bundle import validate_bundle
import importlib.util
spec = importlib.util.spec_from_file_location("lattice_specimen", EXAMPLE / "generate.py")
examples = importlib.util.module_from_spec(spec)
spec.loader.exec_module(examples)
NS = {"s":"http://www.w3.org/2000/svg"}


def ideal(name, **overrides):
    args = dict(crystal_id="control", revision="one", element="Fe", a=4, source={"locator":"unit test"})
    if name=="hcp":
        args["c"] = 6
    return ideal_lattice(name, **dict(args,**overrides))


class StructureTests(unittest.TestCase):
    def test_bcc_basis(self):
        self.assertEqual([s["fractional_coordinates"] for s in ideal("bcc")["atomic_sites"]],
                         [[0,0,0],[.5,.5,.5]])

    def test_fcc_basis(self):
        coords = {tuple(s["cartesian_coordinates"]) for s in ideal("fcc")["atomic_sites"]}
        self.assertEqual(coords,{(0,0,0),(0,2,2),(2,0,2),(2,2,0)})

    def test_hcp_basis_and_ab_stacking(self):
        hcp = ideal("hcp")
        self.assertAlmostEqual(hcp["lattice_parameters"]["gamma"],120)
        self.assertEqual(hcp["lattice_vectors"][0],[4,0,0])
        self.assertEqual(hcp["lattice_vectors"][2],[0,0,6])
        site = hcp["atomic_sites"][1]
        self.assertEqual(site["fractional_coordinates"],[2/3,1/3,.5])
        self.assertLess(math.dist(site["cartesian_coordinates"],[2,2/math.sqrt(3),3]),1e-12)

    def test_skew_cartesian_round_trip(self):
        rows = [[2,1,0],[0,3,1],[1,0,4]]
        f = [-.25,.5,1.5]
        self.assertEqual(cartesian(f,rows),[1,1.25,6.5])
        self.assertLess(math.dist(f,fractional([1,1.25,6.5],rows)),1e-12)
        for bad in ([[1,0,0],[2,0,0],[0,0,1]], [[0,1,0],[1,0,0],[0,0,1]]):
            with self.assertRaises(ValueError):
                fractional([0,0,0],bad)

    def test_periodic_images_preserve_identity_and_offsets(self):
        for name,n in (("bcc",9),("fcc",14),("hcp",9)):
            sites = ideal(name)["atomic_sites"]
            images = [(s["atom_id"],shift,point) for s in sites for point,shift in periodic_images(s)]
            self.assertEqual(len(images),n)
            self.assertEqual(len({(site,shift) for site,shift,_ in images}),n)
            self.assertEqual(len({point for _,_,point in images}),n)
        shifted = {"fractional_coordinates":[2,-.25,1]}
        images = list(periodic_images(shifted))
        self.assertEqual(len(images),4)
        for f,shift in images:
            self.assertEqual(list(f),[x+y for x,y in zip(shifted["fractional_coordinates"],shift)])
            self.assertTrue(all(0<=x<=1 for x in f))

    def test_evidence_rejects_experimental_relabelling(self):
        with self.assertRaises(ValueError):
            ideal("bcc",source={"origin":"experimental_reported","locator":"unsupported claim"})
        model = ideal("fcc")
        model.update(structure_type="file_backed",evidence_status="parsed_input")
        with self.assertRaises(ValueError):
            validate_structure(model)
        model = ideal("fcc")
        model["evidence_status"] = "observed"
        with self.assertRaises(ValueError):
            validate_structure(model)

    def test_conceptual_source_and_unknown_cell(self):
        point = {"atom_id":"illustration","species":[{"element":"Fe","occupancy":1}],
                 "atomic_radius":UNKNOWN,"cartesian_coordinates":[0,0,0],"fractional_coordinates":UNKNOWN}
        model = record("example","one","conceptual",{"origin":"conceptual_design","locator":"unit test"},
                       UNKNOWN,[False]*3,[point])
        self.assertEqual(model["evidence_status"],"schematic")
        with self.assertRaises(ValueError):
            check_prototype("bcc",model)
        model["pbc"][1] = True
        with self.assertRaises(ValueError):
            validate_structure(model)

    def test_unknown_lengths_forbidden_in_ideal(self):
        for name,override in (("hcp",{"c":None}),("bcc",{"a":UNKNOWN}),("fcc",{"a":-1}),("bcc",{"a":math.inf})):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ideal(name,**override)

    def test_reject_duplicate_sites_invalid_occupancy_and_wrong_coordinates(self):
        for edit in ("duplicate","occupancy","cartesian","element","metric"):
            model = ideal("bcc")
            site = model["atomic_sites"][-1]
            if edit=="duplicate":
                site["atom_id"] = model["atomic_sites"][0]["atom_id"]
            elif edit=="occupancy":
                site["species"][0]["occupancy"] = -.1
            elif edit=="element":
                site["species"][0]["element"] = "Unobtainium"
            elif edit=="metric":
                model["lattice_parameters"]["a"] += 1
            else:
                site["cartesian_coordinates"][1] += .1
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                validate_structure(model)

    def test_wrong_prototype_or_partial_basis_rejected(self):
        with self.assertRaises(ValueError):
            check_prototype("fcc",ideal("bcc"))
        model = ideal("bcc")
        model["atomic_sites"][0]["species"][0]["occupancy"] = .5
        validate_structure(model)
        with self.assertRaises(ValueError):
            check_prototype("bcc",model)


class ProjectionTests(unittest.TestCase):
    def test_versioned_atom_reference_and_periodic_offset(self):
        model = ideal("bcc")
        ref = dict(crystal_id="control", revision="one", atom_id="site2", image_shift=[-1,2,0])
        coordinate = resolve_atom(model,**ref)
        self.assertEqual(coordinate["fractional_coordinates"],[-.5,2.5,.5])
        self.assertEqual(coordinate["cartesian_coordinates"],[-2,10,2])
        for override in ({"revision":"old"},{"crystal_id":"other"},{"atom_id":"absent"},{"image_shift":[.5,0,0]}):
            with self.assertRaises(ValueError):
                resolve_atom(model,**dict(ref,**override))

    def test_camera_handedness_and_depth(self):
        b = examples.specimen("bcc","plan")
        p = b["scene"]["objects"][0]["geometry"]["parameters"]
        rows = p["structure"]["lattice_vectors"]
        cam = Camera(rows,dict(p,mm_per_angstrom=1),(0,0))
        self.assertEqual(cam.project((1,1,0)),(2,-2))
        self.assertEqual(cam.depth((0,0,1)),2)
        opposite = Camera(rows,dict(p,camera=[0,0,-1],mm_per_angstrom=1),(0,0))
        self.assertEqual(opposite.project((1,1,0)),(-2,-2))
        self.assertEqual(opposite.depth((0,0,1)),-2)
        with self.assertRaises(ValueError):
            Camera(rows,dict(p,up=p["camera"]),(0,0))

    def test_perspective_near_and_far_and_unsafe_eye(self):
        p = examples.specimen("bcc","plan")["scene"]["objects"][0]["geometry"]["parameters"]
        rows = p["structure"]["lattice_vectors"]
        cam = Camera(rows,dict(p,projection="perspective",eye_distance=6),(0,0))
        self.assertAlmostEqual(cam.factor((0,0,1))/cam.factor((0,0,0)),2)
        with self.assertRaises(ValueError):
            Camera(rows,dict(p,projection="perspective",eye_distance=2),(0,0))

    def test_plane_is_fractional_and_nonzero_area(self):
        for indices,offset,n in (([1,1,1],1,3),([1,1,1],1.5,6),([0,0,1],0,4)):
            section = plane_section(indices,offset)
            self.assertEqual(len(section),n)
            self.assertTrue(all(abs(dot(p,indices)-offset)<1e-10 for p in section))
        for hkl,offset in (([0,0,0],0),([1,1,1],0),([0,0,1],1.5)):
            with self.assertRaises(ValueError):
                plane_section(hkl,offset)

    def test_scene_node_to_figure_mapping(self):
        b = examples.specimen("bcc","plan")
        scene = b["scene"]
        node = scene["objects"][0]
        p = node["geometry"]["parameters"]
        cam = Camera(p["structure"]["lattice_vectors"],p,(0,0))
        xy = transform_point(cam.project((1,1,1)),node["transform"])
        self.assertEqual(panel_to_figure(scene,b["visual"]["composition"]["placement"]["a"]["viewport"],xy),
                         (64.8,33.2))

    def test_plane_and_direction_native_and_depth_order(self):
        bundle = examples.specimen("fcc","plan")
        p = bundle["scene"]["objects"][0]["geometry"]["parameters"]
        p.update(plane={"hkl":[1,1,1],"offset":1},direction={"uvw":[1,1,0],"tail":[0,0,0]})
        tree = ET.fromstring(render_svg(bundle))
        self.assertIsNotNone(tree.find(".//s:polygon[@data-hkl]",NS))
        d = tree.find(".//s:path[@data-part='direction']",NS).get("d")
        self.assertTrue(d.startswith("M-14.8 14.8 L14.8 -14.8 "))
        self.assertIsNotNone(tree.find(".//*[@data-part='basis-c'][@data-projected='towards']"))
        sites = tree.findall(".//s:circle[@data-atom-id]",NS)
        z = {s["atom_id"]:s["fractional_coordinates"][2] for s in p["structure"]["atomic_sites"]}
        depths = [z[c.get("data-atom-id")]+int(c.get("data-image-shift").split()[2]) for c in sites]
        self.assertEqual(depths,sorted(depths))
        p["direction"]["tail"] = [1,1,0]
        with self.assertRaises(ValueError):
            render_svg(bundle)

    def test_explicit_physical_radii_and_display_controls(self):
        b = examples.specimen("bcc","plan")
        p = b["scene"]["objects"][0]["geometry"]["parameters"]
        p.update(radius_mode="site",opacity=.7,atom_color="#ffff00",depth_sort=False)
        with self.assertRaises(ValueError):
            render_svg(b)
        for s in p["structure"]["atomic_sites"]:
            s["atomic_radius"] = .4
        atoms = ET.fromstring(render_svg(b)).findall(".//s:circle[@data-atom-id]",NS)
        self.assertAlmostEqual(float(atoms[0].get("r")),2.96)
        self.assertEqual(atoms[0].get("opacity"),"0.7")
        self.assertIn("#ffff00",{c.get("fill") for c in atoms})

    def test_spatial_fcc_sites_have_separate_silhouettes(self):
        from itertools import combinations
        tree = ET.fromstring(render_svg(examples.specimen("fcc","spatial")))
        atoms = tree.findall(".//s:circle[@data-atom-id]",NS)
        for a,b in combinations(atoms,2):
            centres = [[float(atom.get(k)) for k in ("cx","cy")] for atom in (a,b)]
            self.assertGreater(math.dist(*centres),float(a.get("r"))+float(b.get("r")))


class SceneIntegrationTests(unittest.TestCase):
    def test_invalid_scientific_coordinates_fail_before_rendering(self):
        b = examples.specimen("fcc","spatial")
        structure = b["scene"]["objects"][0]["geometry"]["parameters"]["structure"]
        structure["atomic_sites"][1]["cartesian_coordinates"][0] += 1
        with self.assertRaisesRegex(ValueError,"lattice.geometry.parameters.structure"):
            validate_bundle(b)

    def test_standard_hcp_2c_origin_preserved(self):
        bundle = examples.specimen("hcp","spatial")
        model = bundle["scene"]["objects"][0]["geometry"]["parameters"]["structure"]
        expected = [[1/3,2/3,.25],[2/3,1/3,.75]]
        for site,f in zip(model["atomic_sites"],expected):
            site.update(fractional_coordinates=f,cartesian_coordinates=cartesian(f,model["lattice_vectors"]))
        root = ET.fromstring(render_svg(bundle))
        atoms = root.findall(".//s:circle[@data-atom-id]",NS)
        self.assertEqual(len(atoms),2)
        self.assertTrue(all(atom.get("data-image-shift")=="0 0 0" for atom in atoms))
        self.assertEqual([site["fractional_coordinates"] for site in model["atomic_sites"]],expected)
        model["atomic_sites"][0]["fractional_coordinates"] = [0,0,.25]
        model["atomic_sites"][0]["cartesian_coordinates"] = cartesian([0,0,.25],model["lattice_vectors"])
        validate_bundle(bundle)  # The reversed choice of origin also gives the same AB motif.
        displaced = [.13,.07,.25]
        model["atomic_sites"][0].update(fractional_coordinates=displaced,
                                        cartesian_coordinates=cartesian(displaced,model["lattice_vectors"]))
        with self.assertRaisesRegex(ValueError,"periodic motif"):
            validate_bundle(bundle)

    def test_registry_contract_and_deferred_renderers(self):
        from jsonschema import Draft202012Validator
        self.assertEqual(len(IDS),7)
        for name in IDS:
            entry = descriptor(name)
            Draft202012Validator.check_schema(entry["parameter_schema"])
            self.assertTrue(entry["editable_fields"] and entry["source_requirements"])
            self.assertEqual(entry["coordinate_system"],"node_local_mm")
            if name not in ("bcc","fcc","hcp"):
                with self.assertRaises(RenderError):
                    lookup_renderer((name,VERSION),"diagnostic")
            with self.assertRaises(RenderError):
                lookup_renderer((name,"wrong-version"),"diagnostic")

    def test_six_real_scenes_editable_deterministic_and_recoverable(self):
        for name,count in (("bcc",9),("fcc",14),("hcp",9)):
            for view in ("plan","spatial"):
                with self.subTest(name=name,view=view):
                    bundle = examples.specimen(name,view)
                    data = render_svg(bundle)
                    self.assertEqual(data,render_svg(bundle))
                    root = ET.fromstring(data)
                    self.assertEqual(root.get("data-mode"),"diagnostic")
                    group = root.find(".//s:g[@data-crystal-id]",NS)
                    model = json.loads(group.find("s:metadata",NS).text)
                    self.assertEqual(model,bundle["scene"]["objects"][0]["geometry"]["parameters"]["structure"])
                    self.assertEqual(model["structure_type"],"ideal")
                    self.assertEqual(len(root.findall(".//s:circle[@data-atom-id]",NS)),count)
                    self.assertEqual(len(root.findall(".//s:path[@data-fractional-from]",NS)),12)
                    self.assertEqual(len(EDGES),12)
                    ids = [el.get("id") for el in root.iter() if "id" in el.attrib]
                    self.assertEqual(len(ids),len(set(ids)))
                    self.assertTrue(all(el.get("id") for el in group.iter() if "data-part" in el.attrib))
                    self.assertEqual(root.findall(".//s:image",NS),[])
                    with self.assertRaises(RenderError):
                        render_svg(bundle,mode="publication")

    def test_preview_files_and_engine_evidence(self):
        directory = EXAMPLE/"previews"
        audit = json.loads((directory/"verification.json").read_text())
        self.assertTrue(all(audit["versions"][k] for k in ("chrome","sharp","librsvg")))
        for view,details in audit["views"].items():
            self.assertGreater(details["cross_engine"]["iou"],.8)
            for filename,digest in details["sha256"].items():
                data = (directory/filename).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),digest)
                if filename.endswith(".png"):
                    self.assertEqual(examples.png_info(data)["pixels"],[600,552])
            name,kind = view.split("-")
            self.assertEqual((directory/(view+".svg")).read_bytes(),render_svg(examples.specimen(name,kind)))

    def test_actual_rasterizers(self):
        for name in ("sharp","chrome"):
            cap = capability(name)
            if cap["status"]!="available":
                self.skipTest(f"{name}: {cap['reason']}")
        with tempfile.TemporaryDirectory() as tmp:
            examples.generate(Path(tmp))
            self.assertEqual(len(list(Path(tmp).glob("*.png"))),12)


class StructureAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backends = {name:capability(name) for name in ("ase","pymatgen")}

    def read(self,name,fmt,filename,**options):
        cap = self.backends[name]
        if cap["status"]!="available":
            self.skipTest(f"{name}: {cap['reason']}")
        path = EXAMPLE/"inputs"/filename
        answer = invoke(name,"read_structure",path=path,fmt=fmt,crystal_id="fixture",revision="one",
                        origin="synthetic_fixture",**options)
        self.assertEqual(answer["versions"],cap["versions"])
        model = answer["output"]
        self.assertEqual(model["source"]["sha256"],hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(model["structure_type"],"file_backed")
        self.assertEqual(model["source"]["origin"],"synthetic_fixture")
        return validate_structure(model)

    def test_both_cif_adapters_keep_disorder_and_vacancy(self):
        for backend in self.backends:
            with self.subTest(backend=backend):
                model = self.read(backend,"cif","mixed.cif")
                self.assertEqual(model["space_group"],"P 1")
                self.assertEqual(model["crystal_system"],UNKNOWN)
                sites = {s["atom_id"]:s for s in model["atomic_sites"]}
                self.assertEqual(set(sites),{"Fe1","C1"})
                self.assertEqual({s["element"]:s["occupancy"] for s in sites["Fe1"]["species"]},
                                 {"Fe":.65,"Ni":.35})
                self.assertEqual([r["label"] for r in sites["Fe1"]["source_rows"]],["Fe1","Ni1"])
                self.assertEqual(sites["C1"]["species"][0]["occupancy"],.5)
                with self.assertRaises(ValueError):
                    check_prototype("bcc",model)

    def test_lost_cif_occupancy_is_an_error(self):
        tags = {"_atom_site_fract_"+axis:[0] for axis in "xyz"}
        tags.update(_atom_site_occupancy=[.5],_atom_site_type_symbol=["Fe"])
        with self.assertRaisesRegex(ValueError,"occupancy changed"):
            verify_fractional_occupancies(tags,ideal("bcc")["atomic_sites"])

    def test_nonperiodic_xyz_has_no_invented_cell(self):
        m = self.read("ase","xyz","cluster.xyz")
        self.assertEqual(m["lattice_vectors"],UNKNOWN)
        self.assertEqual(m["pbc"],[False]*3)
        self.assertEqual(m["atomic_sites"][1]["fractional_coordinates"],UNKNOWN)
        self.assertEqual(m["atomic_sites"][1]["cartesian_coordinates"],[1,2,3])

    def test_extxyz_retains_source_ids_and_occupancy(self):
        m = self.read("ase","extxyz","periodic.extxyz")
        self.assertEqual(m["pbc"],[True]*3)
        self.assertEqual([s["atom_id"] for s in m["atomic_sites"]],["corner","centre"])
        self.assertEqual(m["atomic_sites"][1]["species"][0]["occupancy"],.75)
        self.assertEqual(m["atomic_sites"][1]["fractional_coordinates"],[.5]*3)

    def test_both_poscar_adapters_and_file_backed_scene(self):
        for backend in self.backends:
            with self.subTest(backend=backend):
                m = self.read(backend,"poscar","POSCAR")
                check_prototype("bcc",m)
                b = examples.specimen("bcc","plan")
                b["scene"]["objects"][0]["geometry"]["parameters"]["structure"] = m
                self.assertIsNotNone(ET.fromstring(render_svg(b)).find(".//*[@data-structure-type='file_backed']"))
                self.assertEqual(m["space_group"],UNKNOWN)
                self.assertEqual(m["source"]["input_coordinates"],"fractional")
                self.assertEqual(m["source"]["input_scale"],[1])
                self.assertNotIn("symmetry_candidate",m["source"])

    def test_symmetry_suggestion_preserves_coordinates(self):
        original = self.read("pymatgen","poscar","POSCAR")
        m = self.read("pymatgen","poscar","POSCAR",symprec=.001,angle_tolerance=1)
        self.assertEqual(m["source"]["symmetry_candidate"]["number"],229)
        self.assertEqual(m["space_group"],UNKNOWN)
        self.assertEqual(m["atomic_sites"],original["atomic_sites"])
        self.assertEqual(m["lattice_vectors"],original["lattice_vectors"])

    def test_independent_symmetry_for_each_explicit_motif(self):
        if self.backends["pymatgen"]["status"]!="available":
            self.skipTest("pymatgen unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"POSCAR"
            for name,number in (("bcc",229),("fcc",225),("hcp",194)):
                structure = ideal(name)
                sites = structure["atomic_sites"]
                lines = [name, "1", *(" ".join(map(str,row)) for row in structure["lattice_vectors"]),
                         "Fe", str(len(sites)), "Direct",
                         *(" ".join(map(str,s["fractional_coordinates"])) for s in sites)]
                path.write_text("\n".join(lines)+"\n",encoding="ascii")
                result = invoke("pymatgen","read_structure",path=path,fmt="poscar",crystal_id="fixture",
                                revision="one",origin="synthetic_fixture",symprec=.001,angle_tolerance=1)
                self.assertEqual(result["output"]["source"]["symmetry_candidate"]["number"],number)

    def test_missing_cif_angles_unknown_occupancy_and_ambiguous_xyz(self):
        source = (EXAMPLE/"inputs/mixed.cif").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.cif"
            for text in (source.replace("_cell_angle_beta 90",""),source.replace("0.65","?")):
                path.write_text(text)
                for name,cap in self.backends.items():
                    if cap["status"]!="available":
                        self.skipTest(name+" unavailable")
                    with self.assertRaises(BackendError):
                        invoke(name,"read_structure",path=path,fmt="cif",crystal_id="x",revision="1",
                               origin="unverified")
        with self.assertRaises(BackendError):
            self.read("ase","xyz","periodic.extxyz")
