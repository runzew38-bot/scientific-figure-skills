"""Public M3.3.1 contracts, real input readers, committed receipts and editable previews."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from backend_adapters import run_materials
from geometry_engine import Affine
from interface_adapter import build_atom_lineage, digest, removal_records
from interface_candidate_qa import validate_interface_candidate

EX=ROOT/"examples/interface-adapter"
RECORDS=EX/"records"
SVG="{http://www.w3.org/2000/svg}"


def read(path):
    return json.loads(path.read_bytes())


class InterfaceAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index=read(RECORDS/"index.json")
        cls.cases={case:read(RECORDS/row["record"]) for case,row in cls.index["illustrated"].items()}

    def test_every_saved_candidate_meets_contract(self):
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
        schema=read(ROOT/"contracts/interface-candidate-v1.schema.json")
        parent=read(ROOT/"contracts/crystal-structure-v1.schema.json")
        Draft202012Validator.check_schema(schema)
        registry=Registry().with_resource(schema["$id"].rsplit("/",1)[0]+"/crystal-structure-v1.schema.json",
                                          Resource.from_contents(parent))
        validator=Draft202012Validator(schema,registry=registry)
        ids=set()
        files={v["record"] for v in self.index["illustrated"].values()}|{v["record"] for v in self.index["coherent_candidates"]}
        self.assertEqual(len(files),16)
        for name in files:
            data=read(RECORDS/name)
            validator.validate(data)
            self.assertEqual(digest(data["structure"]),data["output_sha256"])
            self.assertNotIn(data["candidate_id"],ids)
            ids.add(data["candidate_id"])
        wrong=deepcopy(self.cases["sigma3"])
        wrong["scientific_review"]="approved"
        self.assertFalse(validator.is_valid(wrong))
        wrong=deepcopy(self.cases["sigma3"])
        wrong["atom_lineage"][0]["image_shift"]=[.5,0,0]
        self.assertFalse(validator.is_valid(wrong))

    def test_input_and_artifact_hashes(self):
        for k,sha in self.index["input_sha256"].items():
            self.assertEqual(sha256((EX/"inputs"/("synthetic-"+k+".vasp")).read_bytes()).hexdigest(),sha)
        for name,sha in self.index["record_sha256"].items():
            self.assertEqual(sha256((RECORDS/name).read_bytes()).hexdigest(),sha)
        for name,view in read(EX/"diagnostics/verification.json")["views"].items():
            for filename,sha in view["sha256"].items():
                self.assertEqual(sha256((EX/"diagnostics"/filename).read_bytes()).hexdigest(),sha)

    def test_four_independent_states_and_archived_qa(self):
        for name,n,status in (("sigma3",48,"pass"),("sigma5",80,"blocked"),("coherent",8,"requires_confirmation")):
            c=self.cases[name]
            self.assertEqual((c["generation_status"],c["mapping_status"],c["qa_status"],c["scientific_review"]),
                             ("generated","resolved",status,"pending"))
            paths={s:EX/"inputs"/rec["locator"] for s,rec in c["source"]["inputs"].items()}
            self.assertEqual(validate_interface_candidate(c,source_paths=paths),c["qa"])
            self.assertEqual(len(c["atom_lineage"]),n)
            self.assertFalse(c["deletion_log"])
            self.assertEqual(len({(r["side"],r["crystal_id"],r["crystal_revision"],r["parent_atom_id"],tuple(r["image_shift"]))
                                  for r in c["atom_lineage"]}),n)

    def test_sigma5_identifies_actual_distinct_atoms_and_images(self):
        c=self.cases["sigma5"]
        ids={s["derived_atom_id"] for s in c["structure"]["sites"]}
        for pair in c["qa"]["short_contacts"]:
            a,b=pair["first"],pair["second"]
            self.assertTrue({a["derived_atom_id"],b["derived_atom_id"]}<=ids)
            self.assertNotEqual(a["side"],b["side"])
            self.assertEqual(len(pair["pair_pbc_shift"]),3)
            self.assertAlmostEqual(pair["reference_distance_angstrom"],math.sqrt(8))
        self.assertAlmostEqual(min(p["distance_angstrom"] for p in c["qa"]["short_contacts"]),1.26491106)

    def test_repeat_labels_do_not_decide_lineage(self):
        c=self.cases["coherent"]
        witness=[(r["side"],r["provider_label"]) for r in c["atom_lineage"]]
        self.assertLess(len(set(witness)),len(witness))
        self.assertTrue(all(len(r["candidates"])==1 for r in c["atom_lineage"]))
        all_ids={r["derived_atom_id"] for r in c["atom_lineage"]}
        self.assertEqual(len(all_ids),8)
        z=read(RECORDS/"zsl.json")["square_net"]
        self.assertEqual((z["three_percent"]["match_count"],z["half_percent"]["match_count"]),(1,0))
        self.assertEqual(len(self.index["coherent_candidates"]),14)

    def test_competing_witnesses_quarantine_both_observations(self):
        from types import SimpleNamespace
        c = self.cases["sigma3"]
        parents = [c["crystal_a"],c["crystal_b"]]
        sites = parents[0]["atomic_sites"]
        # Distinct output observations share a possible source. Even the singleton
        # receives no inherited identity until the ambiguity has been resolved.
        class Vector(list):
            def tolist(self):
                return list(self)
        class Element:
            symbol = "Cu"
        element = Element()
        atoms = [SimpleNamespace(frac_coords=Vector([x,0,0]),coords=Vector([x*4,0,0]),
                                 species={element:1}) for x in (0,.5,.75)]
        first,second = [dict(parent_atom_id=s["atom_id"],image_shift=[0,0,0]) for s in sites[:2]]
        options = [[first],[first,second],[]]
        raw = dict(sites=[dict(side="A",candidates=w) for w in options],structure=atoms,
                   transforms={"A":c["transformation_a"]})
        audit,_,moves = build_atom_lineage(raw,*parents,candidate_id="fault-control")
        self.assertCountEqual([r["mapping_status"] for r in audit],["ambiguous","ambiguous","unresolved"])
        self.assertEqual(sorted(len(r["candidates"]) for r in audit),[0,1,2])
        self.assertTrue(all(r["parent_atom_id"] is None and r["atom_lineage_id"] is None for r in audit))
        self.assertFalse(moves)
        reordered=dict(raw,sites=list(reversed(raw["sites"])),structure=list(reversed(raw["structure"])))
        other,_,_=build_atom_lineage(reordered,*parents,candidate_id="fault-control")
        self.assertEqual(audit,other)

    def test_removal_is_an_explicit_tombstone(self):
        c=self.cases["sigma3"]
        r=c["atom_lineage"][0]
        entry={k:r[k] for k in ("parent_atom_id","side","image_shift")}
        parents={"A":c["crystal_a"],"B":c["crystal_b"]}
        transforms={side:c["transformation_"+side.lower()] for side in parents}
        with self.assertRaises(ValueError): removal_records([entry],parents,transforms)
        row,=removal_records([dict(entry,reason="explicit removal test only")],parents,transforms)
        self.assertEqual(row["operation"],"removed")
        self.assertEqual(row["atom_lineage_id"],r["atom_lineage_id"])
        self.assertIsNone(row["final_coordinates"])
        self.assertEqual(row["original_coordinates"],r["original_coordinates"])

    def test_editable_svg_and_explicit_normal(self):
        for name,c in self.cases.items():
            root=ET.parse(EX/"diagnostics"/(name+".svg")).getroot()
            paths=[p for p in root.iter(SVG+"path") if p.get("data-node","").startswith("atom-")]
            self.assertEqual({p.get("data-node") for p in paths},{r["derived_atom_id"] for r in c["atom_lineage"]})
            self.assertTrue(all("geometry" in p.get("data-editable","") for p in paths))
            self.assertIsNotNone(root.find(".//*[@id='arrow.end.node.a.normal-arrow']"))
            self.assertEqual(len(list(root.iter(SVG+"marker"))),0)
            self.assertEqual(root.get("data-mode"),"diagnostic")

    def test_v1_zoom_golden_geometry(self):
        # Reuse the legacy ROI as a *geometric control*, independent of either phase.
        example=ROOT.parent/"steel-scientific-schematics/examples/grain-boundary-zoom.svg"
        doc=ET.parse(example).getroot()
        rect=doc.find(".//*[@id='region-and-callouts']/"+SVG+"rect")
        src=doc.find(".//*[@id='grain-context']")
        dst=doc.find(".//*[@id='same-region-detail']")
        x,y,w,h=(float(rect.get(k)) for k in ("x","y","width","height"))
        outline=[tuple(map(float,p.split(","))) for poly in dst.findall(SVG+"polygon")
                 for p in poly.get("points").split()]
        left,top=map(min,zip(*outline))
        right,bottom=map(max,zip(*outline))
        mapping=Affine((right-left)/w,0,0,(bottom-top)/h,left-x*(right-left)/w,top-y*(bottom-top)/h)
        def centres(group):
            return [(float(c.get("cx")),float(c.get("cy"))) for c in group.findall(SVG+"circle")]
        expected=sorted(centres(dst))
        mapped=sorted(mapping.apply(p) for p in centres(src) if x<=p[0]<=x+w and y<=p[1]<=y+h)
        self.assertEqual(len(expected),len(mapped))
        self.assertGreaterEqual(len(mapped),2)
        self.assertLess(max(math.dist(a,b) for a,b in zip(expected,mapped)),1e-9)

    def test_reader_stable_across_order_and_preserves_mixed_sites(self):
        script=ROOT/"scripts"
        with TemporaryDirectory() as td:
            original=EX/"inputs/synthetic-substrate.vasp"
            source=original.read_text().splitlines()
            reorder=Path(td)/"reordered.vasp"
            reorder.write_text("\n".join(source[:8]+list(reversed(source[8:])))+"\n")
            cif=Path(td)/"mixed.cif"
            cif.write_text("""data_test
_cell_length_a 4
_cell_length_b 4
_cell_length_c 4
_cell_angle_alpha 90
_cell_angle_beta 90
_cell_angle_gamma 90
_space_group_name_H-M_alt 'P 1'
_space_group_IT_number 1
loop_
_space_group_symop_operation_xyz
'x,y,z'
loop_
_atom_site_label
_atom_site_type_symbol
_atom_site_fract_x
_atom_site_fract_y
_atom_site_fract_z
_atom_site_occupancy
Cu1 Cu 0 0 0 0.6
Ni1 Ni 0 0 0 0.4
""",encoding="ascii")
            code="""import json,sys
sys.path.insert(0,sys.argv[1])
from interface_adapter import read_parent,composition
a,b=[read_parent(p,'test','r1')['record'] for p in sys.argv[2:4]]
m=read_parent(sys.argv[4],'mixed','r1',fmt='cif')['record']
print(json.dumps([sorted(s['atom_id'] for s in c['atomic_sites']) for c in (a,b)]+[composition(m['atomic_sites'][0]['species'])]))
"""
            first,second,mix=json.loads(run_materials("-c",code,str(script),str(original),str(reorder),str(cif)))
            self.assertEqual(first,second)
            self.assertEqual(mix,[dict(element="Cu",occupancy=.6),dict(element="Ni",occupancy=.4)])


if __name__=="__main__":
    unittest.main()
