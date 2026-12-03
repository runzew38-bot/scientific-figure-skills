"""Regression tests for two independent source bases and evidence-bound geometry."""
from copy import deepcopy
import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))

from crystal_structure import cartesian, record
from grain_boundary_adapter import schematic_spec, spec_from_characterization, spec_from_crystals
from grain_boundary_model import CHECKS, build_grain_boundary, verify_record_binding


def schematic():
    return schematic_spec(grain_boundary_id="s1",interface_id="region-cut",revision="r3",
                          crystal_a_id="grain-A",crystal_a_revision="r1",crystal_b_id="grain-B",
                          crystal_b_revision="r2",locator="authored conceptual section")


class ArchiveTests(unittest.TestCase):
    def test_schematic_is_runnable_without_numeric_dependencies_or_atoms(self):
        s = schematic()
        self.assertEqual(tuple(s["qa"]["checks"]),CHECKS)
        self.assertEqual(s["qa"]["status"],"requires_confirmation")
        self.assertEqual(s["qa"]["geometry"],{"boundary_character":"schematic"})
        self.assertIsNone(s["atom_lineage_reference"])
        self.assertTrue(verify_record_binding(s))
        s["qa"]["geometry"]["boundary_character"]="twist"
        with self.assertRaisesRegex(ValueError,"changed"):
            verify_record_binding(s)

    def test_concept_cannot_take_atom_evidence(self):
        for key,value in (("structure",{"sites":[{}]}),("atom_lineage_reference",{"candidate_id":"invented"})):
            with self.subTest(key=key):
                s = schematic()
                s[key]=value
                self.assertEqual(build_grain_boundary(s)["checks"]["atom_identity"]["status"],"blocked")

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"),"schema validator environment required")
    def test_schema_rejects_schematic_atom_payload_and_source_promotion(self):
        from jsonschema import Draft202012Validator
        validator = Draft202012Validator(json.loads((ROOT/"contracts/grain-boundary-v1.schema.json").read_text()))
        s = schematic()
        validator.check_schema(validator.schema)
        validator.validate(s)
        s["atoms"]=[{"species":"Cu"}]
        self.assertFalse(validator.is_valid(s))
        s.pop("atoms")
        s["source"]["kind"]="file_supported"
        self.assertFalse(validator.is_valid(s))


@unittest.skipUnless(importlib.util.find_spec("scipy") and importlib.util.find_spec("numpy"),
                     "materials geometry environment required")
class IndependentCrystalTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        from scipy.spatial.transform import Rotation
        # Neither side is aligned with lab, and the parent cells differ in metric,
        # element, ID and revision. hkl=(100) is not parallel to direct [100].
        a = np.array([[2.,0,0],[1,3,0],[0,0,4]])
        lab = Rotation.from_euler("y",21,degrees=True).as_matrix()
        z = Rotation.from_euler("z",30,degrees=True).as_matrix()
        b = np.diag([1.3,.8,1.1]) @ a @ z
        defs = []
        for name,revision,basis,elem in (("first","1",a,"Fe"),("second","7",b,"Ni")):
            f = [.13,.24,.35]
            site = dict(atom_id="sourceSite",fractional_coordinates=f,cartesian_coordinates=cartesian(f,basis.tolist()),
                        species=[dict(element=elem,occupancy=1)],atomic_radius="unknown")
            defs.append(record(name,revision,"ideal",dict(origin="ideal_definition",locator=name+" ideal unit cell"),
                               basis.tolist(),[True]*3,[site]))
        target = lab @ np.linalg.solve(a,[1,0,0])
        self.normal = target/np.linalg.norm(target)
        self.spec = spec_from_crystals(*defs,grain_boundary_id="generic",interface_id="physical-cut",revision="2",
                grain_a_orientation=lab.tolist(),grain_b_orientation=(lab@z).tolist(),
                rotation_axis=dict(side="A",basis="direct_lattice",indices=[0,0,1]),misorientation_angle=30,
                plane_a=[1,0,0],plane_b=[1,0,0],interface_normal=self.normal.tolist(),
                boundary_translation=dict(side_a_angstrom=[2,0,0],side_b_angstrom=[1,.2,0],b_minus_a_angstrom=[-1,.2,0]),
                boundary_type="tilt",sigma_value=None,termination=None,locator="declared two-crystal construction")

    def test_true_reciprocal_planes_independent_sources_and_translated_frames(self):
        import numpy as np
        s = self.spec
        self.assertTrue(verify_record_binding(s))
        self.assertEqual(s["crystal_b_revision"],"7")
        self.assertEqual(s["qa"]["geometry"]["boundary_character"],"tilt")
        self.assertAlmostEqual(s["qa"]["geometry"]["angle_deg"],30)
        direct = np.array(s["grain_a_orientation"])@np.array(s["parent_lattice_vectors_angstrom"]["A"])[0]
        self.assertGreater(np.linalg.norm(np.cross(direct,self.normal)),.2)
        q = s["qa"]["checks"]
        for k in ("source_integrity","revision_consistency","orientations","interface_normal",
                  "rotation_axis","rotation_angle","boundary_planes","boundary_translation"):
            self.assertEqual(q[k]["status"],"pass",(k,q[k]))
        for k in ("atom_identity","atom_deletions","atom_overlap","cross_boundary_contacts","termination",
                  "lattice_matching","sigma"):
            self.assertEqual(q[k]["status"],"requires_confirmation")
        self.assertIsNone(s["atom_lineage_reference"])
        self.assertNotIn("plane_point_lab_angstrom",s["qa"]["geometry"])

    def test_changed_frames_plane_axis_angle_and_translation(self):
        for check,edit in (
                ("orientations",lambda s:s["grain_b_orientation"][0].__setitem__(0,2.0)),
                ("orientations",lambda s:s["parent_lattice_vectors_angstrom"]["B"][0].__setitem__(1,1.5)),
                ("rotation_angle",lambda s:s.update(misorientation_angle=31)),
                ("rotation_axis",lambda s:s["rotation_axis"].update(indices=[0,0,-1])),
                ("boundary_planes",lambda s:s.update(plane_b=[-1,0,0])),
                ("interface_normal",lambda s:s.update(interface_normal=[1,0,0])),
                ("boundary_translation",lambda s:s["boundary_translation"].update(b_minus_a_angstrom=[0,0,0])),
                ("revision_consistency",lambda s:s.update(crystal_b_revision="8")),
                ("source_integrity",lambda s:s["parent_crystals"]["B"]["source"].update(locator="changed"))):
            with self.subTest(check=check):
                s=deepcopy(self.spec)
                edit(s)
                self.assertEqual(build_grain_boundary(s)["checks"][check]["status"],"blocked")

    def test_indexed_file_can_support_geometry_without_atomic_positions(self):
        # Interchange-format regression fixture; it is not a measured specimen.
        model=self.spec
        keys=("grain_boundary_id","interface_id","revision","crystal_a_id","crystal_b_id","crystal_a_revision",
              "crystal_b_revision","grain_a_orientation","grain_b_orientation","rotation_axis","misorientation_angle",
              "plane_a","plane_b","interface_normal","boundary_translation","boundary_type","sigma_value","termination",
              "coordinate_convention")
        data={k:deepcopy(model[k]) for k in keys}
        data.update(origin="computed",locator="analytic fixture of two unit cells",method="analytic basis transformation",
                    boundary_translation=None)
        parents=model["parent_crystals"]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"indexed.json"
            path.write_text(json.dumps(data),encoding="utf8")
            s=spec_from_characterization(path,parents["A"],parents["B"])
            self.assertEqual(s["qa"]["checks"]["source_integrity"]["status"],"pass")
            self.assertEqual(s["qa"]["checks"]["interface_normal"]["status"],"pass")
            self.assertEqual(s["qa"]["checks"]["boundary_translation"]["status"],"requires_confirmation")
            self.assertEqual(s["qa"]["checks"]["atom_identity"]["status"],"requires_confirmation")
            self.assertIsNone(s["atom_lineage_reference"])
            path.write_text(json.dumps(dict(data,method="different analysis")),encoding="utf8")
            self.assertEqual(build_grain_boundary(s,source_paths={"characterization":path})["checks"]["source_integrity"]["status"],
                             "blocked")
            path.write_text(json.dumps(dict(data,crystal_b_revision="r0")),encoding="utf8")
            inconsistent=spec_from_characterization(path,parents["A"],parents["B"])
            self.assertEqual(inconsistent["qa"]["checks"]["source_integrity"]["status"],"blocked")


if __name__=="__main__":
    unittest.main()
