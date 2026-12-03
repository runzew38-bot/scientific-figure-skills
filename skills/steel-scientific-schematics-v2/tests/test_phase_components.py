"""Exercise all eight native scene entry points and independently reconstruct physical coordinates."""
from copy import deepcopy
from importlib.util import find_spec, module_from_spec, spec_from_file_location
import json
import math
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
EXAMPLE=ROOT/"examples/phase-precipitates"
ARCHIVES=EXAMPLE/"output"
loader=spec_from_file_location("phase_controls_reader",EXAMPLE/"generate.py")
controls=module_from_spec(loader)
loader.loader.exec_module(controls)

from component_renderers import lookup_renderer
from crystal_structure import cartesian, dot
from grain_boundary_components import pack_resource, unpack_resource
from phase_components import COMPONENTS, VERSION
from phase_interface_adapter import schematic_spec
from phase_scene import phase_bundle
from precipitate_model import build_precipitate
from scene_renderer import render_svg
from validate_bundle import validate_bundle


def xml(bundle):
    return ET.fromstring(render_svg(bundle,mode="diagnostic",arrow_mode="explicit"))


def named(root, key):
    return next(x for x in root.iter() if x.get("data-part")==key)


def metric(group, role):
    return next(record for el in group.iter() if el.get("data-kind")=="phase-projection"
                for record in (json.loads(el.text),) if record["role"]==role)


def data_for(spec,res,key):
    return res[spec[key]["id"]]["data"]


def build_particle(**changes):
    source,resources=controls.read_case(ARCHIVES,"plate")
    matrix=data_for(source,resources,"matrix_crystal_reference")
    precip=data_for(source,resources,"crystal_structure_reference")
    arguments=dict(precipitate_id="one-particle",revision="1",phase_id="Ni",matrix=matrix,precipitate=precip,
              morphology="plate",dimensions=source["dimensions"],source=source["source"],
              orientation_relationship=source["orientation_relationship"],orientation_matrix=source["orientation_matrix"])
    return build_precipitate(**dict(arguments,**changes)),resources


@unittest.skipUnless(find_spec("jsonschema"),"SceneSpec validator required")
class PhaseComponents(unittest.TestCase):
    def test_all_eight_public_nodes_native_scoped_and_editable(self):
        kinds=dict(controls.CASE_COMPONENTS, generic="phase_interface", orientation="orientation_relationship")
        self.assertEqual(set(kinds.values()),set(COMPONENTS))
        for case,kind in kinds.items():
            with self.subTest(case=case):
                if case in ("generic","orientation"):
                    bundle=phase_bundle(kind,*controls.read_case(ARCHIVES,"coherent"))
                else:
                    bundle=controls.bundle_for(ARCHIVES,case)
                node=bundle["scene"]["objects"][0]
                root=xml(bundle)
                parts=[x for x in root.iter() if x.get("data-part")]
                self.assertTrue(all(x.get("data-source-entity") and x.get("data-entity-revision")
                                    and x.get("data-source-locator") for x in parts))
                ids=[n.get("id") for n in root.iter() if n.get("id")]
                self.assertEqual(len(ids),len(set(ids)))
                for item in parts:
                    if item.get("data-arrow-for"):
                        self.assertIn(item.get("data-arrow-for"),ids)
                self.assertFalse(any(n.tag.endswith(("}marker","}use","}image")) for n in root.iter()))
                self.assertIn("Synthetic fixture",named(root,"source-review").text)
                self.assertIn("pending",named(root,"source-review").text)
                self.assertTrue(callable(lookup_renderer((kind,VERSION),"diagnostic")))
                with self.assertRaisesRegex(ValueError,"review"):
                    lookup_renderer((kind,VERSION),"publication")(node["geometry"]["parameters"],{"origin":[0,0]})

    def test_coherent_image_and_parent_lineage_project_back_to_each_site(self):
        spec,res=controls.read_case(ARCHIVES,"coherent")
        c=data_for(spec,res,"candidate_reference")
        root=xml(phase_bundle("coherent_interface",spec,res))
        m=metric(root,"atomic_candidate")
        seeds={s["derived_atom_id"]:s for s in c["structure"]["sites"]}
        shifts=set()
        sides=set()
        for el in root.iter():
            if not el.get("data-atom-id"):
                continue
            side=el.get("data-side")
            sides.add(side)
            shift=tuple(map(int,el.get("data-output-image-shift").split()))
            shifts.add(shift)
            site=seeds[el.get("data-atom-id")]
            q=[x+y for x,y in zip(site["cartesian_coordinates"],cartesian(shift,c["structure"]["lattice_vectors"]))]
            actual=list(map(float,el.get("data-xyz-angstrom").split()))
            self.assertLess(math.dist(actual,q),2e-8)
            parent=c["crystal_"+side.lower()]
            original=next(s for s in parent["atomic_sites"] if s["atom_id"]==el.get("data-parent-atom-id"))
            image=list(map(int,el.get("data-parent-image-shift").split()))
            v=cartesian([x+y for x,y in zip(original["fractional_coordinates"],image)],parent["lattice_vectors"])
            transform=c["transformation_"+side.lower()]
            world=[dot(r,v)+w for r,w in zip(transform["matrix"],transform["translation_angstrom"])]
            self.assertLess(math.dist(world,q),2e-6)
            x=(float(el.get("cx"))-m["screen_center_mm"][0])/m["mm_per_angstrom"]
            y=(m["screen_center_mm"][1]-float(el.get("cy")))/m["mm_per_angstrom"]
            z=float(el.get("data-projection-depth-angstrom"))
            recovered=[o+x*right+y*up+z*front for o,right,up,front in
                      zip(m["projection_center_angstrom"],m["screen_right"],m["screen_up"],m["camera_unit"])]
            self.assertLess(math.dist(recovered,q),2e-6)
        self.assertGreater(len(shifts),1)
        self.assertEqual(sides,{"A","B"})

    def test_seven_shapes_rotation_and_distinct_source_projection(self):
        rotation=[[0,-1,0],[1,0,0],[0,0,1]]
        tetra=dict(kind="polyhedron",source="declared tetrahedron",
                   vertices_angstrom=[[4,2,1],[4,-2,-1],[-4,2,-1],[-4,-2,1]],
                   faces=[[0,1,2],[0,3,1],[0,2,3],[1,3,2]])
        for shape in ("spherical","ellipsoidal","plate","lath","prism","faceted","custom"):
            with self.subTest(shape=shape):
                dims=dict(length=8,width=8 if shape=="spherical" else 4,thickness=8 if shape=="spherical" else 2,unit="angstrom")
                boundary=tetra if shape in ("custom","faceted") else None
                s,r=build_particle(morphology=shape,dimensions=dims,shape_rotation=rotation,boundary=boundary)
                root=xml(phase_bundle("precipitate_morphology",s,r,view={"camera_lab":[0,0,1],"up_lab":[0,1,0]}))
                envelope=named(root,"morphology-envelope")
                self.assertEqual(envelope.get("data-editor-check"),"envelope")
                self.assertEqual(json.loads(envelope.get("data-shape-rotation")),rotation)
                self.assertFalse(any(x.get("data-atom-id") for x in root.iter()))
                m=metric(root,"morphology-envelope")
                self.assertAlmostEqual(m["mm_per_angstrom"],5)
                if shape=="ellipsoidal":
                    self.assertAlmostEqual(float(envelope.get("rx")),20)
                    self.assertAlmostEqual(float(envelope.get("ry")),10)
                    self.assertIn("90",envelope.get("transform"))
                if shape in ("faceted","custom"):
                    self.assertEqual(m["boundary"]["faces"],tetra["faces"])
        s,r=build_particle(geometry_mode="structure_projection",shape_rotation=rotation)
        root=xml(phase_bundle("precipitate",s,r))
        parent=data_for(s,r,"crystal_structure_reference")
        self.assertEqual({x.get("data-atom-id") for x in root.iter() if x.get("data-atom-id")},
                         {a["atom_id"] for a in parent["atomic_sites"]})
        for n in named(root,"morphology-envelope-group").iter():
            self.assertIsNone(n.get("data-atom-id"))
        self.assertEqual(named(root,"crystal-projection").get("data-coordinate-frame"),"matrix_cartesian")

    def test_selected_atoms_and_unknown_relations(self):
        phase,resources=controls.read_case(ARCHIVES,"coherent")
        candidate=data_for(phase,resources,"candidate_reference")
        chosen=next(x["derived_atom_id"] for x in candidate["structure"]["sites"] if x["side"]=="B")
        source=dict(origin="synthetic_fixture",locator="single named film site",method="explicit source selection")
        s,r=build_particle(candidate=candidate,site_ids=[chosen],geometry_mode="atomistic",selection_source=source)
        ref=s["atomic_sites_reference"]
        r[ref["id"]]=dict(id=ref["id"],revision=ref["revision"],kind="InterfaceCandidate",data=candidate)
        root=xml(phase_bundle("precipitate",s,r))
        atoms=[n for n in root.iter() if n.get("data-atom-id")]
        self.assertEqual([n.get("data-atom-id") for n in atoms],[chosen])
        self.assertEqual(atoms[0].get("data-scientific-id"),s["atom_lineage_reference"]["lineage_ids"][0])
        s,r=build_particle(orientation_relationship=None,orientation_matrix=None)
        root=xml(phase_bundle("orientation_relationship",s,r))
        self.assertIn("unspecified",named(root,"or-relation").text)
        self.assertIn("unresolved",named(root,"or-no-frame-precipitate").text)
        root=xml(phase_bundle("orientation_relationship",*build_particle()))
        self.assertEqual(named(root,"or-matrix-direction").get("data-vector-lab"),"1 0 0")

    def test_matrix_context_is_sourced_outside_the_particle_and_requires_a_parent(self):
        for case in ("sphere","plate"):
            s,r=controls.read_case(ARCHIVES,case)
            root=xml(controls.bundle_for(ARCHIVES,case))
            matrix=data_for(s,r,"matrix_crystal_reference")
            context=named(root,"matrix-context")
            self.assertEqual(context.get("data-parent-crystal-id"),matrix["crystal_id"])
            self.assertEqual(context.get("data-parent-revision"),matrix["revision"])
            self.assertEqual(context.get("data-resource-sha256"),s["matrix_crystal_reference"]["sha256"])
            self.assertIn("Cu matrix",named(context,"matrix-context-label").text)
            self.assertIn("schematic",named(context,"matrix-context-label").text)
            envelope=named(root,"morphology-envelope")
            if case=="sphere":
                ymax=float(envelope.get("cy"))+max(float(envelope.get("rx")),float(envelope.get("ry")))
            else:
                ymax=max(float(point.split(",")[1]) for point in envelope.get("points").split())
            leader=named(context,"matrix-context-leader")
            self.assertGreater(min(float(leader.get(k)) for k in ("y1","y2")),ymax)
            self.assertFalse(any(el.get("data-atom-id") for el in context.iter()))
        s,_=build_particle(matrix=None,precipitate=None,orientation_relationship=None,orientation_matrix=None,
                           source=dict(origin="conceptual_design",locator="anonymous conceptual shape"))
        root=xml(phase_bundle("precipitate",s,{}))
        self.assertFalse(any(el.get("data-part")=="matrix-context" or el.get("data-atom-id") for el in root.iter()))

    @unittest.skipUnless(find_spec("ase"),"requires the ASE XYZ reader")
    def test_nonperiodic_source_uses_recorded_xyz_and_omits_cell_edges(self):
        from structure_adapter import read_structure
        path=ROOT/"examples/crystal-lattices/inputs/cluster.xyz"
        crystal=read_structure(path,backend="ase",fmt="xyz",crystal_id="cluster",revision="1",origin="synthetic_fixture")
        s,r=build_particle(precipitate=crystal,orientation_relationship=None,orientation_matrix=None,
                           geometry_mode="structure_projection")
        r["cluster"]=dict(id="cluster",revision="1",kind="CrystalStructure",data=crystal)
        root=xml(phase_bundle("precipitate",s,r))
        group=named(root,"crystal-projection")
        xyz=sorted(tuple(map(float,x.get("data-xyz-angstrom").split())) for x in group.iter() if x.get("data-atom-id"))
        self.assertEqual(xyz,[(0,0,0),(1,2,3)])
        self.assertFalse(any("edge" in (x.get("data-part") or "") for x in group.iter()))
        self.assertEqual(group.get("data-coordinate-frame"),"intrinsic_parent_cartesian")

    def test_repeated_nodes_and_reversed_spatial_projection(self):
        s,r=controls.read_case(ARCHIVES,"coherent")
        bundle=phase_bundle("coherent_interface",s,r,view=dict(camera_lab=[1,.7,-.6],up_lab=[0,0,1]))
        copy=deepcopy(bundle["scene"]["objects"][0])
        copy["id"]="another"
        bundle["scene"]["objects"].append(copy)
        bundle["panels"]["panels"][0]["inherit"].append(copy["id"])
        root=xml(bundle)
        ids=[n.get("id") for n in root.iter() if n.get("id")]
        self.assertEqual(len(ids),len(set(ids)))
        for el in root.iter():
            if el.get("data-arrow-for"):
                self.assertIn(el.get("data-arrow-for"),ids)
        group=named(root,"candidate-sites")
        plane=named(group,"interface-plane")
        pt=s["qa"]["checks"]["registry"]["plane_point_lab_angstrom"]
        pos=list(group).index(plane)
        for i,atom in enumerate(group):
            if atom.get("data-atom-id"):
                coords=tuple(map(float,atom.get("data-xyz-angstrom").split()))
                height=dot(s["interface_normal"],[a-b for a,b in zip(coords,pt)])
                self.assertEqual(height>0,i<pos)

    def test_indexed_net_segments_are_true_lattice_lines_without_atoms(self):
        for case,kind in (("semicoherent","semi_coherent_interface"),("incoherent","incoherent_interface")):
            s,r=controls.read_case(ARCHIVES,case)
            root=xml(phase_bundle(kind,s,r))
            reg=data_for(s,r,"registry_reference")
            self.assertFalse(any(x.get("data-atom-id") for x in root.iter()))
            for el in root.iter():
                if el.get("data-role")!="indexed-lattice-row":
                    continue
                side=el.get("data-side")
                a,b=reg[side+"_rows_lab_angstrom"]
                origin=reg["origin_"+side+"_lab_angstrom"]
                family=int(el.get("data-family"))
                for end in json.loads(el.get("data-endpoints-angstrom")):
                    v=[x-y for x,y in zip(end,origin)]
                    ab=dot(a,b)
                    aa,bb=dot(a,a),dot(b,b)
                    fi=(dot(a,v)*bb-dot(b,v)*ab)/(aa*bb-ab*ab)
                    fj=(dot(b,v)*aa-dot(a,v)*ab)/(aa*bb-ab*ab)
                    self.assertAlmostEqual((fj,fi)[family],int(el.get("data-row-index")),places=7)

    def test_overlay_is_linked_to_named_defect_and_separate_envelope(self):
        s,r=controls.read_case(ARCHIVES,"semicoherent")
        overlay=data_for(s,r,"misfit_dislocation_reference")
        root=xml(phase_bundle("interface_misfit_overlay",s,r,overlay=overlay))
        ids=[x.get("id") for x in root.iter() if x.get("id")]
        self.assertEqual(len(ids),len(set(ids)))
        for index,entry in enumerate(overlay["occurrences"]):
            el=named(root,f"array-line-{index}")
            self.assertEqual(el.get("data-occurrence-id"),entry["occurrence_id"])
            self.assertEqual(json.loads(el.get("data-endpoints-angstrom")),entry["line_endpoints_cartesian_angstrom"])
        root=xml(controls.bundle_for(ARCHIVES,"misfit-overlay"))
        inset=named(root,"inset-envelope")
        self.assertEqual(inset.get("data-source-entity"),controls.read_case(ARCHIVES,"plate")[0]["precipitate_id"])
        self.assertIsNone(inset.get("data-atom-id"))
        self.assertEqual(named(root,"burgers-vector-head").get("data-arrow-for"),named(root,"burgers-vector").get("id"))
        unexpected=deepcopy(overlay)
        unexpected["burgers_cartesian_angstrom"][0]*=-1
        with self.assertRaisesRegex(ValueError,"bound dislocation"):
            xml(phase_bundle("interface_misfit_overlay",s,r,overlay=unexpected))

    def test_scientific_gates_and_revision_tampering(self):
        s,r=controls.read_case(ARCHIVES,"incoherent")
        with self.assertRaisesRegex(ValueError,"classification"):
            xml(phase_bundle("coherent_interface",s,r))
        bundle=phase_bundle("incoherent_interface",s,r)
        p=bundle["scene"]["objects"][0]["geometry"]["parameters"]
        p["source_revision"]+="edited"
        with self.assertRaisesRegex(ValueError,"mother scene"):
            validate_bundle(bundle)
        p["source_revision"]=bundle["scene"]["revision"]
        res=unpack_resource(p["resources"])
        res[s["registry_reference"]["id"]]["data"]["axes_lab"][0][0]+=1
        p["resources"]=pack_resource(res)
        with self.assertRaisesRegex(ValueError,"SHA-256"):
            validate_bundle(bundle)
        conceptual=schematic_spec(interface_id="symbolic",revision="1",matrix_phase="matrix",precipitate_phase="particle",
                                  locator="region definition")
        root=xml(phase_bundle("phase_interface",conceptual["spec"],conceptual["resources"]))
        self.assertFalse(any(x.get("data-atom-id") or x.get("data-normal-lab") for x in root.iter()))
        self.assertIn("unresolved",named(root,"interface-scope").text)


if __name__=="__main__":
    unittest.main()
