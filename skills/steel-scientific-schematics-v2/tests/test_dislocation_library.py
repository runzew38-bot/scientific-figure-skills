"""Physical controls for M3.2; fixture lengths, structures and fields are synthetic."""
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "dislocations"
sys.path.insert(0,str(ROOT/"scripts"))
from backend_adapters import capability, invoke
from component_renderers import lookup_renderer
from crystal_structure import cartesian, dot, fractional, resolve_atom
from dislocation_components import descriptor, render, validate_component
from dislocation_model import (RESERVED, add, character, characterized_source, check_glide_panels, displacement, indices,
                               mul, reciprocal, resolve, sample_atoms, sub)
from panel_state import panel_states
from publication_export import png_info
from render_errors import RenderError
from scene_renderer import render_svg
from validate_bundle import validate_bundle

spec = importlib.util.spec_from_file_location("dislocation_fixtures",EXAMPLES/"generate.py")
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)


def params(name):
    component = fixtures.NAMES[name]
    host = fixtures.crystals.specimen(name.split("-")[0],"spatial")["scene"]["objects"][0]["geometry"]["parameters"]["structure"]
    return fixtures.parameters(component,host)


def hcp(component):
    host = fixtures.crystals.specimen("hcp","spatial")["scene"]["objects"][0]["geometry"]["parameters"]["structure"]
    p = fixtures.parameters(component,host)
    p["prototype"]="hcp"
    core = [.1,.2,.25]
    m = p["model"]
    m.update(core_position=core,slip_direction=[2,-1,-1,0],slip_plane={"indices":[0,0,0,1],"offset":.25})
    m["burgers_vector"]["coefficients"] = [1,0,0]
    if component=="edge_dislocation":
        m.update(line_direction=[0,1,-1,0],half_plane_indices=[2,-1,-1,0])
    elif component=="screw_dislocation":
        m["line_direction"] = m["slip_direction"]
    p["view"].update(mode="spatial",camera=[1,1,2],up=[0,0,1],show_atoms=True,plane_extent="window")
    p["view"].pop("section_thickness_angstrom",None)
    p["window"]["center_fractional"] = core
    return p


class CrystalGeometryTests(unittest.TestCase):
    def test_perfect_bcc_edge_and_reciprocal_plane(self):
        f = resolve("edge_dislocation",params("bcc-edge"))
        self.assertEqual(f.burgers,(2,2,2))
        self.assertAlmostEqual(dot(f.t,f.burgers),0)
        self.assertAlmostEqual(dot(f.normal,f.slip),0)
        self.assertEqual(reciprocal([-1,-1,2],f.rows),(-.25,-.25,.5))

    def test_fcc_edge_and_bcc_screw_with_independent_host_basis(self):
        p=params("fcc-screw")
        m=p["model"]
        m.update(dislocation_type="edge",line_direction=[1,1,-2],half_plane_indices=[2,-2,0],
                 core_position=[.15,.15,.2])
        m["slip_plane"]["offset"]=.5
        m["displacement_field"].update(poisson_ratio=.28,log_reference_angstrom=1)
        _,_,sites=validate_component("edge_dislocation",p)
        self.assertTrue(any(a.half_plane for a in sites))
        p=params("bcc-edge")
        m=p["model"]
        m.update(dislocation_type="screw",line_direction=[1,1,1])
        del m["half_plane_indices"]
        for k in ("poisson_ratio","log_reference_angstrom"):
            del m["displacement_field"][k]
        p["view"]["section_thickness_angstrom"]=4
        core=[.235,-.25,.25]
        m["core_position"]=core
        m["slip_plane"]["offset"]=dot(core,m["slip_plane"]["indices"])
        geometry=render("screw_dislocation",p,{"origin":[0,0]})
        self.assertIsNotNone(geometry.find(".//*[@data-part='one-turn-material-trace']"))

    def test_signed_screw_parallel_or_antiparallel(self):
        p = params("fcc-screw")
        for sign in (1,-1):
            p["model"]["line_direction"] = [sign,-sign,0]
            f = resolve("screw_dislocation",p)
            self.assertAlmostEqual(dot(f.t,f.burgers),sign*math.hypot(*f.burgers))

    def test_mixed_character_requires_different_model(self):
        self.assertEqual(character((270,0,0),(1,.2,0),.01),"mixed")
        self.assertEqual(character((0,.12,0),(-40,0,0),.01),"edge")
        p = params("bcc-edge")
        p["model"]["line_direction"]=[2,0,1]
        with self.assertRaisesRegex(ValueError,"mixed character"):
            resolve("edge_dislocation",p)

    def test_angle_uses_normalized_vectors(self):
        for length in (.1,1,400):
            for theta,expected in ((.009,"screw"),(.011,"mixed"),(89.991,"edge"),(89.989,"mixed")):
                a=math.radians(theta)
                self.assertEqual(character([length,0,0],[math.cos(a),math.sin(a),0],.01),expected)

    def test_units_perfect_translation_and_missing_parameters(self):
        for changes in ({"unit":"angstrom"},{"basis":"cartesian"},{"coefficients":[0,0,0]},
                        {"coefficients":[.25,.25,.25]},{"coefficients":["unknown",.5,.5]}):
            p = params("bcc-edge")
            p["model"]["burgers_vector"].update(changes)
            with self.subTest(changes=changes), self.assertRaises((ValueError,ValidationError)):
                validate_component("edge_dislocation",p)
        p = params("bcc-edge")
        del p["model"]["displacement_field"]["poisson_ratio"]
        with self.assertRaisesRegex(ValueError,"Poisson"):
            validate_component("edge_dislocation",p)

    def test_limits_and_nonfinite_values(self):
        for key in ("angular_tolerance_deg","length_tolerance_angstrom"):
            for value in (0,-1,4,math.nan,math.inf):
                p = params("fcc-screw")
                p["model"][key] = value
                with self.subTest(key=key,value=value), self.assertRaises((ValueError,ValidationError)):
                    validate_component("screw_dislocation",p)

    def test_direct_and_reciprocal_indices_in_skew_hcp(self):
        p = hcp("slip_system")
        rows=p["structure"]["lattice_vectors"]
        direction=indices([2,-1,-1,0],"hcp")
        self.assertEqual(direction,(3,0,0))
        h=indices([1,0,-1,0],"hcp",plane=True)
        g=reciprocal(h,rows)
        self.assertEqual(h,(1,0,0))
        for i,axis in enumerate(rows):
            self.assertAlmostEqual(dot(g,axis),h[i])
        self.assertNotEqual(g[1],0)
        validate_component("slip_system",p)
        for v,system in (([2,-1,0,0],"hcp"),([2,-1,-1,0],"bcc"),([0,0,0],"fcc"),([.5,1,0],"bcc")):
            with self.subTest(v=v), self.assertRaises(ValueError):
                indices(v,system)

    def test_hcp_edge_and_screw(self):
        for name in ("edge_dislocation","screw_dislocation"):
            p = hcp(name)
            f,_,atoms=validate_component(name,p)
            self.assertEqual(character(f.t,f.burgers,.01),p["model"]["dislocation_type"])
            self.assertTrue(atoms)
            if name=="edge_dislocation":
                self.assertTrue(any(a.half_plane for a in atoms))

    def test_slip_direction_and_line_must_lie_in_plane(self):
        for key in ("slip_direction","line_direction"):
            p=params("bcc-edge")
            p["model"][key]=[0,0,1]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,"outside the slip plane"):
                resolve("edge_dislocation",p)
        p=params("fcc-slip")
        p["model"]["slip_direction"]=[1,0,-1]
        with self.assertRaisesRegex(ValueError,"follow the slip direction"):
            resolve("slip_system",p)

    def test_core_and_sheet_are_bound_to_geometry(self):
        for edit,pattern in (({"core_position":[1,1,1]},"Core"),({"half_plane_indices":[1,0,0]},"contain the line"),
                             ({"half_plane_indices":[2,2,0]},"first reciprocal")):
            p=params("bcc-edge")
            p["model"].update(edit)
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError,pattern):
                validate_component("edge_dislocation",p)
        p=params("bcc-edge")
        p["window"]["center_fractional"]=[20,20,20]
        with self.assertRaisesRegex(ValueError,"observation window"):
            validate_component("edge_dislocation",p)

    def test_sheet_members_are_material_sites_on_signed_extra_side(self):
        p=params("bcc-edge")
        f,_,atoms=validate_component("edge_dislocation",p)
        members=[a for a in atoms if a.half_plane]
        self.assertGreater(len(members),2)
        for a in members:
            self.assertAlmostEqual(dot(reciprocal(f.extra_hkl,f.rows),sub(a.reference,f.core)),0)
            self.assertGreater(dot(f.burgers,f.m)*f.local(a.reference)[1],0)
            self.assertGreater(math.dist(a.position,a.reference),0)

    def test_frame_rotation_covariance(self):
        p=params("bcc-edge")
        orig=resolve("edge_dislocation",p)
        def rotate(v):
            return [-v[1],v[0],v[2]]
        host=p["structure"]
        host["lattice_vectors"]=[rotate(a) for a in orig.rows]
        for site in host["atomic_sites"]:
            site["cartesian_coordinates"]=rotate(site["cartesian_coordinates"])
        f=resolve("edge_dislocation",p)
        for key in ("core","burgers","normal","t","m","n"):
            self.assertLess(math.dist(getattr(f,key),rotate(getattr(orig,key))),1e-10)

    def test_field_winding_core_exclusion_and_signed_screw_rise(self):
        for name in ("bcc-edge","fcc-screw"):
            p=params(name)
            kind=p["model"]["dislocation_type"]
            f=resolve(fixtures.NAMES[name],p)
            field=p["model"]["displacement_field"]
            above=displacement(f,field,kind,-4,1e-9)
            below=displacement(f,field,kind,-4,-1e-9)
            self.assertLess(math.dist(sub(above,below),f.burgers),1e-8)
            with self.assertRaisesRegex(ValueError,"excluded"):
                displacement(f,field,kind,0,0)
            if kind=="screw":
                self.assertLess(math.dist(displacement(f,field,kind,0,4),mul(.25,f.burgers)),1e-10)

    def test_slip_overlay_and_camera_changes(self):
        p=params("fcc-slip")
        first=render("slip_system",p,{"origin":[0,0]})
        self.assertIsNone(first.find(".//*[@data-part='core']"))
        p["view"]["camera"]=[0,1,0]
        second=render("slip_system",p,{"origin":[0,0]})
        plane=".//*[@data-part='slip-plane']"
        self.assertNotEqual(first.find(plane).get("points"),second.find(plane).get("points"))

    def test_section_core_must_be_in_the_selected_slab(self):
        p=params("bcc-edge")
        p["window"]["center_fractional"]=[.5,-.5,.25]
        p["view"]["section_thickness_angstrom"]=1
        with self.assertRaisesRegex(ValueError,"outside the physical section"):
            validate_component("edge_dislocation",p)

    def test_section_and_spatial_views_share_reference_atoms(self):
        p=params("bcc-edge")
        p["window"]["half_lengths_angstrom"][2]=7
        p["view"]["section_thickness_angstrom"]=1.6
        with self.assertRaisesRegex(ValueError,"Section misses"):
            validate_component("edge_dislocation",p)
        p["view"]["section_thickness_angstrom"]=5.68
        _,_,section=validate_component("edge_dislocation",p)
        p["view"].update(mode="spatial")
        del p["view"]["section_thickness_angstrom"]
        f,_,space=validate_component("edge_dislocation",p)
        ids=lambda atoms:{(a.atom_id,a.shift) for a in atoms}
        self.assertLess(ids(section),ids(space))
        for a in space:
            ref=resolve_atom(p["structure"],crystal_id=p["model"]["crystal_id"],revision=p["model"]["crystal_revision"],
                             atom_id=a.atom_id,image_shift=list(a.shift))
            self.assertLess(math.dist(a.reference,ref["cartesian_coordinates"]),1e-10)
        self.assertEqual(len(ids(space)),len(space))
        self.assertTrue(all(math.dist(f.point(*f.local(a.reference)),a.reference)<1e-9 for a in space))


class StateAndEvidenceTests(unittest.TestCase):
    def test_glide_core_and_atomic_trajectory(self):
        bundle=fixtures.bundle_for("bcc-glide")
        states=validate_bundle(bundle,return_states=True)
        p,q=[states[k]["feature"]["geometry"]["parameters"] for k in ("a","b")]
        frames=[resolve("dislocation_glide",v) for v in (p,q)]
        self.assertLess(math.dist(sub(frames[1].core,frames[0].core),frames[0].burgers),1e-10)
        atoms=[{(a.atom_id,a.shift):a for a in sample_atoms(v,f)} for v,f in zip((p,q),frames)]
        self.assertEqual(atoms[0].keys(),atoms[1].keys())
        for key in atoms[0]:
            self.assertEqual(atoms[0][key].reference,atoms[1][key].reference)
        key=("site2",(0,0,0))
        self.assertAlmostEqual(dot(sub(atoms[1][key].position,atoms[0][key].position),frames[0].m),-.7646,places=3)

    def test_glide_climb_wrong_distance_and_fake_trajectory_rejected(self):
        for edit in ({"direction":[-1,-1,2]},{"direction":[1,-1,0]},{"distance_angstrom":1},{"progress":.6}):
            p=params("bcc-glide")
            p["model"]["motion"].update(edit)
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError,"Glide"):
                validate_component("dislocation_glide",p)

    def test_screw_glides_transverse_to_line_not_along_b(self):
        p=params("fcc-screw")
        f=resolve("screw_dislocation",p)
        m=p["model"]
        m["motion"]={"direction":[1,1,-2],"distance_angstrom":1,"initial_core":m["core_position"],
                     "final_core":fractional(add(f.core,f.m),f.rows),"progress":0}
        resolve("dislocation_glide",p)
        m["motion"]["direction"]=[1,-1,0]
        with self.assertRaisesRegex(ValueError,"across the line"):
            resolve("dislocation_glide",p)

    def test_glide_intermediate_and_lineage_integrity(self):
        b=fixtures.bundle_for("bcc-glide")
        states=panel_states(b)
        mid=copy.deepcopy(states["b"])
        m=mid["feature"]["geometry"]["parameters"]["model"]
        m["motion"]["progress"]=.5
        m["core_position"]=[(x+y)/2 for x,y in zip(m["motion"]["initial_core"],m["motion"]["final_core"])]
        validate_component("dislocation_glide",mid["feature"]["geometry"]["parameters"])
        b["panels"]["panels"].insert(1,dict(id="mid",parent="a"))
        b["panels"]["panels"][-1]["parent"]="mid"
        states["mid"]=mid
        check_glide_panels(b,states)
        for key,value in (("dislocation_id","replacement"),("crystal_revision","other"),("revision","new")):
            target=copy.deepcopy(states)
            target["mid"]["feature"]["geometry"]["parameters"]["model"][key]=value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,"identity"):
                check_glide_panels(b,target)
        del states["mid"]["feature"]
        with self.assertRaisesRegex(ValueError,"removed"):
            check_glide_panels(b,states)

    def test_glide_requires_both_states_and_consistent_view(self):
        b=fixtures.bundle_for("bcc-glide")
        b["panels"]["panels"].pop()
        with self.assertRaisesRegex(ValueError,"initial and final"):
            check_glide_panels(b,panel_states(b))
        b=fixtures.bundle_for("bcc-glide")
        states=panel_states(b)
        states["b"]["feature"]["geometry"]["parameters"]["view"]["camera"]=[0,1,0]
        with self.assertRaisesRegex(ValueError,"camera"):
            check_glide_panels(b,states)

    def test_mislabelled_evidence_unknown_revision_and_schematics(self):
        p=params("fcc-screw")
        m=p["model"]
        m["crystal_revision"]="absent"
        with self.assertRaisesRegex(ValueError,"revision"):
            validate_component("screw_dislocation",p)
        m["crystal_revision"]=p["structure"]["revision"]
        m["evidence_status"]="provided_characterization"
        with self.assertRaises(ValidationError):
            validate_component("screw_dislocation",p)
        m.update(model_type="schematic",evidence_status="conceptual",
                 displacement_field={"model":"schematic","assumptions":"Conceptual overlay only","boundary":"open_window"})
        m["source"]["characterization"]="illustration"
        f,_,atoms=validate_component("screw_dislocation",p)
        self.assertTrue(all(a.reference==a.position for a in atoms))
        with self.assertRaisesRegex(ValueError,"diagnostic"):
            validate_component("screw_dislocation",p,require_confirmed=True)

    def test_glide_rejects_independent_motion_of_scene_frame(self):
        b=fixtures.bundle_for("bcc-glide")
        states=panel_states(b)
        states["b"]["feature"]["transform"]["translate"]=[3,4]
        with self.assertRaisesRegex(ValueError,"local reference frame"):
            check_glide_panels(b,states)

    def test_incorrect_scientific_model_cannot_pass_qa(self):
        b=fixtures.bundle_for("fcc-screw")
        b["scene"]["objects"][0]["geometry"]["parameters"]["model"]["line_direction"]=[1,1,-2]
        with self.assertRaisesRegex(ValueError,"edge character"):
            validate_bundle(b)
        with self.assertRaises((ValueError,RenderError)):
            render_svg(b,mode="publication")

    def test_registry_compiles_and_future_renderers_unavailable(self):
        contract=json.loads((ROOT/"contracts/dislocation-v1.schema.json").read_bytes())
        Draft202012Validator.check_schema(contract)
        for name in (*fixtures.NAMES.values(),*RESERVED):
            entry=descriptor(name)
            Draft202012Validator.check_schema(entry["parameter_schema"])
            self.assertTrue(entry["editable_fields"] and entry["source_requirements"])
            if name in RESERVED:
                self.assertEqual(entry["status"],"interface_only")
                with self.assertRaises(RenderError):
                    lookup_renderer((name,entry["component_version"]),"diagnostic")

    def test_altered_scene_registry_cannot_waive_scientific_checks(self):
        b=fixtures.bundle_for("bcc-edge")
        schema=b["scene"]["component_registry"][0]["parameter_schema"]
        b["scene"]["component_registry"][0]["parameter_schema"]={"$schema":schema["$schema"],"type":"object"}
        b["scene"]["objects"][0]["geometry"]["parameters"]["model"]["line_direction"]=[2,0,1]
        with self.assertRaisesRegex(ValueError,"mixed character"):
            validate_bundle(b)


class FileAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("ase","pymatgen"):
            cap=capability(name)
            if cap["status"]!="available":
                raise unittest.SkipTest(cap["reason"])
        with tempfile.TemporaryDirectory() as tmp:
            reference=ROOT/"examples/crystal-lattices/inputs/POSCAR"
            host=invoke("pymatgen","read_structure",path=reference,fmt="poscar",crystal_id="ref",revision="r1",
                        origin="synthetic_fixture",symprec=.001,angle_tolerance=1)["output"]
            p=fixtures.parameters("edge_dislocation",host)
            atoms=sample_atoms(p,resolve("edge_dislocation",p))
            # Independent input file and explicit mapping. Permute rows to rule out positional pairing.
            mapping=[dict(atom_id=a.atom_id,image_shift=list(a.shift),observed_id=f"obs{i}") for i,a in enumerate(atoms)]
            rows=["Fe "+" ".join(map(str,a.position))+" "+ref["observed_id"] for a,ref in zip(atoms,mapping)]
            path=Path(tmp)/"synthetic-defect.extxyz"
            path.write_text(f"{len(rows)}\nProperties=species:S:1:pos:R:3:atom_id:S:1\n"+"\n".join(reversed(rows))+"\n",encoding="ascii")
            observed=invoke("ase","read_structure",path=path,fmt="extxyz",crystal_id="deformed",revision="r1",
                            origin="synthetic_fixture")["output"]
            cls.digest=hashlib.sha256(path.read_bytes()).hexdigest()
            cls.ideal=copy.deepcopy(p)
            cls.expected={r["observed_id"]:a.position for r,a in zip(mapping,atoms)}
            m=p["model"]
            characterization=Path(tmp)/"synthetic-characterization.txt"
            characterization.write_bytes(b"Synthetic BCC edge mapping control")
            source=characterized_source(observed,characterization,"independent_analysis")
            cls.characterization_hash=hashlib.sha256(characterization.read_bytes()).hexdigest()
            m.update(model_type="structure_backed",evidence_status="provided_characterization",source=source,
                     displacement_field={"model":"mapped_sites","boundary":"open_window",
                                         "mapping_frame":"aligned_cartesian_angstrom","assumptions":"Shared unwrapped Cartesian frame",
                                         "mapping":mapping})
            p["observed_structure"]=observed
            cls.mapped=p

    def test_file_backed_parent_does_not_promote_analytical_field(self):
        self.assertEqual(self.ideal["structure"]["structure_type"],"file_backed")
        self.assertEqual(self.ideal["model"]["model_type"],"ideal")
        self.assertEqual(self.ideal["model"]["evidence_status"],"defined_model")
        validate_component("edge_dislocation",self.ideal)

    def test_actual_extxyz_positions_identity_sha_and_nonmutation(self):
        p=copy.deepcopy(self.mapped)
        before=copy.deepcopy(p)
        _,_,atoms=validate_component("edge_dislocation",p)
        self.assertEqual(p,before)
        self.assertEqual(p["observed_structure"]["source"]["sha256"],self.digest)
        self.assertEqual(p["model"]["source"]["characterization_sha256"],self.characterization_hash)
        self.assertGreater(len(atoms),5)
        for a in atoms:
            self.assertLess(math.dist(a.position,self.expected[a.observed_id]),1e-10)
        with self.assertRaisesRegex(ValueError,"confirmation"):
            validate_component("edge_dislocation",p,require_confirmed=True)

    def test_mapped_extxyz_reaches_normal_scene_entry(self):
        b=fixtures.bundle_for("bcc-edge")
        b["scene"]["objects"][0]["geometry"]["parameters"]=self.mapped
        root=ET.fromstring(render_svg(b,arrow_mode="explicit"))
        mapped=root.findall(".//*[@data-observed-id]")
        self.assertGreater(len(mapped),0)
        for atom in mapped:
            xyz=tuple(map(float,atom.get("data-xyz").split()))
            self.assertLess(math.dist(xyz,self.expected[atom.get("data-observed-id")]),1e-10)

    def test_file_sha_characterization_and_aligned_frame_required(self):
        for key in ("structure_sha256","characterization_sha256","mapping_frame"):
            p=copy.deepcopy(self.mapped)
            field="displacement_field" if key=="mapping_frame" else "source"
            del p["model"][field][key]
            with self.subTest(key=key), self.assertRaises((ValueError,ValidationError)):
                validate_component("edge_dislocation",p)

    def test_reject_incomplete_duplicate_changed_species_and_undeformed_mapping(self):
        for edit in ("missing","duplicate","species","undeformed","rigid"):
            p=copy.deepcopy(self.mapped)
            mapping=p["model"]["displacement_field"]["mapping"]
            observed=p["observed_structure"]["atomic_sites"]
            if edit=="missing":
                mapping.pop()
            elif edit=="duplicate":
                mapping[1]["observed_id"]=mapping[0]["observed_id"]
            elif edit=="species":
                observed[0]["species"][0]["element"]="Ni"
            else:
                by_id={s["atom_id"]:s for s in observed}
                for ref in mapping:
                    position=resolve_atom(p["structure"],crystal_id="ref",revision="r1",
                                          atom_id=ref["atom_id"],image_shift=ref["image_shift"])
                    x,y,z=position["cartesian_coordinates"]
                    by_id[ref["observed_id"]]["cartesian_coordinates"]=[1-y,x+2,z+3] if edit=="rigid" else [x,y,z]
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                validate_component("edge_dislocation",p)


class VectorDeliveryTests(unittest.TestCase):
    def test_all_four_bundles_reproduce_svg_and_native_scientific_parts(self):
        for name in fixtures.NAMES:
            with self.subTest(name=name):
                folder=EXAMPLES/"previews"
                bundle=json.loads((folder/(name+".bundle.json")).read_bytes())
                self.assertEqual(bundle,fixtures.bundle_for(name))
                svg=render_svg(bundle,arrow_mode="explicit")
                self.assertEqual(svg,(folder/(name+".svg")).read_bytes())
                root=ET.fromstring(svg)
                ids={el.get("id"):el for el in root.iter() if el.get("id")}
                self.assertEqual(len(ids),len(root.findall(".//*[@id]"))+1)
                self.assertEqual(ids["background.figure"].get("fill"),"#FFFFFF")
                self.assertFalse(any(el.tag.endswith(("}marker","}image")) for el in root.iter()))
                for head in root.findall(".//*[@data-arrow-for]"):
                    shaft=ids[head.get("data-arrow-for")]
                    self.assertTrue(shaft.tag.endswith("}path") and head.tag.endswith("}path"))
                    self.assertIn("-head",head.get("data-part"))
                self.assertTrue(root.findall(".//*[@data-atom-id]"))
                for key in ("slip-plane","burgers","burgers-head"):
                    self.assertIn("part.a.feature."+key,ids)
                if name=="fcc-screw":
                    self.assertIn("part.a.feature.one-turn-material-trace",ids)
                    self.assertIn("part.a.feature.dislocation-line",ids)
                if name=="bcc-glide":
                    self.assertIn("part.b.feature.tracked-site",ids)
                    a,b=[ids["part."+panel+".feature.atom-site2-0-0-0"] for panel in "ab"]
                    self.assertEqual(a.get("data-parent-xyz"),b.get("data-parent-xyz"))
                    self.assertNotEqual(a.get("data-xyz"),b.get("data-xyz"))
    def test_release_rasters_dimensions_hashes_and_editor_evidence(self):
        folder=EXAMPLES/"previews"
        results=json.loads((folder/"verification.json").read_bytes())
        ai=json.loads((folder/"illustrator-audit.json").read_bytes())
        for name in fixtures.NAMES:
            rec=results["views"][name]
            for file,expected in rec["sha256"].items():
                data=(folder/file).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),expected)
                if file.endswith(".png"):
                    self.assertEqual(png_info(data)["pixels"],rec["raster"]["pixels"])
            self.assertGreaterEqual(rec["cross_engine"]["iou"],.8)
            self.assertLessEqual(rec["cross_engine"]["ink_mae"],.15)
            audit=ai["cases"][name]
            self.assertEqual(audit["source_svg_sha256"],rec["sha256"][name+".svg"])
            self.assertTrue(audit["same_after_ai_reopen"])
            self.assertTrue(all(item["editable"] for item in audit["import"]["arrows"].values()))
