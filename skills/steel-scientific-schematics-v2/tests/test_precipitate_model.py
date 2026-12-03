"""Independent controls for morphology evidence, labeled source sites and archive integrity."""
from copy import deepcopy
import importlib.util
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from interface_adapter import digest
from phase_orientation import IDENTITY
from precipitate_model import build_precipitate, validate_precipitate, verify_precipitate_binding

CANDIDATE = ROOT / "examples/interface-adapter/records/coherent-t0-m0.json"


def dimensions(length=8, width=8, thickness=8, unit="angstrom"):
    return dict(length=length, width=width, thickness=thickness, unit=unit)


def tetra():
    return dict(kind="polyhedron", source="synthetic tetrahedron vertices and outward faces",
                vertices_angstrom=[[4, 2, 1], [4, -2, -1], [-4, 2, -1], [-4, -2, 1]],
                faces=[[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]])


class PrecipitateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.candidate = json.loads(CANDIDATE.read_text(encoding="utf-8"))
        cls.a, cls.b = cls.candidate["crystal_a"], cls.candidate["crystal_b"]
        cls.custom = dict(name="custom", variant_id="aligned-axes", source="indexed synthetic fixture",
                          matrix=dict(role="matrix", plane=[0,0,1], direction=[1,0,0]),
                          precipitate=dict(role="precipitate", plane=[0,0,1], direction=[1,0,0]))

    def build(self, **updates):
        args = dict(precipitate_id="p1", revision="r2", phase_id="synthetic-Ni", matrix=self.a,
                    precipitate=self.b, morphology="spherical", dimensions=dimensions(),
                    orientation_relationship=self.custom, orientation_matrix=IDENTITY,
                    source={"origin": "synthetic_fixture", "locator": "synthetic shape prescription"})
        return build_precipitate(**dict(args, **updates))

    def test_seven_morphologies_and_unit_conversion(self):
        for mode in ("spherical", "ellipsoidal", "plate", "lath", "prism", "faceted", "custom"):
            kw = dict(morphology=mode)
            if mode != "spherical":
                kw["dimensions"] = dimensions(.8, .4, .2, "nm")
            if mode in ("custom", "faceted"):
                kw["boundary"] = tetra()
            with self.subTest(mode=mode):
                s = self.build(**kw)
                self.assertIsNone(s["atomic_sites_reference"])
                self.assertEqual(s["qa"]["status"], "pass")
                self.assertEqual(s["morphology_parameters"]["dimensions_angstrom"][0], 8)
                self.assertEqual(s["qa"]["scientific_acceptance"], "pending")
                self.assertTrue(verify_precipitate_binding(s))

    def test_or_and_shape_axes_independent(self):
        left = self.build()
        right = self.build(morphology="plate", dimensions=dimensions(16, 9, 2),
                           shape_rotation=[[0,-1,0],[1,0,0],[0,0,1]])
        self.assertEqual(left["crystal_structure_reference"], right["crystal_structure_reference"])
        self.assertEqual(left["orientation_matrix"], right["orientation_matrix"])
        self.assertEqual(right["morphology_parameters"]["long_axis_matrix_cartesian"], [0,1,0])
        self.assertEqual(left["qa"]["checks"]["orientation_relationship"], right["qa"]["checks"]["orientation_relationship"])

    def test_independent_missing_structures_and_unknown_relation(self):
        s = self.build(matrix=None, precipitate=None, orientation_relationship=None, orientation_matrix=None,
                       source={"origin":"conceptual_design","locator":"author's spherical envelope"})
        self.assertEqual(s["structure_type"], "conceptual")
        self.assertIsNone(s["crystal_structure_reference"])
        self.assertEqual(s["qa"]["checks"]["morphology"]["status"], "pass")
        self.assertEqual(s["qa"]["status"], "requires_confirmation")
        with self.assertRaises(ValueError):
            self.build(precipitate=None, geometry_mode="structure_projection")

    def test_parent_site_projection_and_source_revision_binding(self):
        s = self.build(geometry_mode="structure_projection")
        self.assertEqual(s["atomic_sites_reference"]["site_ids"], sorted(a["atom_id"] for a in self.b["atomic_sites"]))
        self.assertIsNone(s["atom_lineage_reference"])
        changed = deepcopy(self.b)
        changed["revision"] = "different"
        self.assertEqual(validate_precipitate(s, matrix=self.a, precipitate=changed)["status"], "blocked")
        s["dimensions"]["length"] = 2
        self.assertEqual(validate_precipitate(s, matrix=self.a, precipitate=self.b)["status"], "blocked")
        with self.assertRaises(ValueError):
            verify_precipitate_binding(s)

    def test_source_bytes_and_experimental_provenance(self):
        files = ROOT / "examples/interface-adapter/inputs"
        paths = {"matrix": files / "synthetic-substrate.vasp", "precipitate": files / "synthetic-film.vasp"}
        s = self.build(source_paths=paths, geometry_mode="structure_projection")
        self.assertEqual(s["qa"]["checks"]["parent_structure"]["source_file_bytes"]["matrix"],
                         self.a["source"]["sha256"])
        check = validate_precipitate(s, matrix=self.a, precipitate=self.b, source_paths=dict(paths, matrix=paths["precipitate"]))
        self.assertEqual(check["checks"]["parent_structure"]["status"], "blocked")
        with self.assertRaises(ValueError):
            self.build(geometry_mode="structure_projection",
                       source={"origin":"experimental_reported","locator":"reported label on synthetic POSCAR"})

    @unittest.skipUnless(importlib.util.find_spec("ase"), "materials interpreter needed for XYZ import")
    def test_nonperiodic_source_sites_without_crystal_orientation(self):
        from structure_adapter import read_structure
        path = ROOT / "examples/crystal-lattices/inputs/cluster.xyz"
        parsed = read_structure(path, backend="ase", fmt="xyz", crystal_id="cluster", revision="r2",
                                origin="synthetic_fixture")
        spec = self.build(matrix=None, precipitate=parsed, geometry_mode="structure_projection",
                          orientation_relationship=None, orientation_matrix=None, source_paths={"precipitate":path})
        self.assertEqual(parsed["lattice_vectors"], "unknown")
        self.assertEqual(spec["qa"]["checks"]["geometry_and_lineage"]["site_count"], 2)
        self.assertEqual(spec["qa"]["checks"]["parent_structure"]["source_file_bytes"]["precipitate"],
                         parsed["source"]["sha256"])
        self.assertEqual(spec["qa"]["status"], "requires_confirmation")

    def test_invalid_polyhedron_analytical_and_sizes(self):
        bad = tetra()
        for update in (dict(morphology="plate", dimensions=dimensions()),
                       dict(dimensions=dimensions(math.nan)), dict(dimensions=dimensions(unit="px")),
                       dict(morphology="spherical", dimensions=dimensions(9, 8, 7)),
                       dict(morphology="custom", dimensions=dimensions(8,4,2)),
                       dict(morphology="custom", dimensions=dimensions(8,4,2), boundary=dict(bad, faces=bad["faces"][:-1])),
                       dict(morphology="spherical", boundary=dict(kind="ellipsoid", source="unsourced mesh", faces=[])),
                       dict(morphology="faceted", dimensions=dimensions(8,4,2), boundary=dict(bad,
                            vertices_angstrom=[[x,y,0] for x,y,z in bad["vertices_angstrom"]]))):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.build(**update)

    def test_independent_atom_selection_and_synthetic_provenance(self):
        c = self.candidate
        site = next(s["derived_atom_id"] for s in c["structure"]["sites"] if s["side"] == "B")
        provenance = dict(origin="synthetic_fixture", locator="explicit M331 site choice", method="one designated film-site ID")
        args = dict(geometry_mode="atomistic", candidate=c, site_ids=[site], selection_source=provenance)
        s = self.build(**args)
        self.assertEqual(s["atomic_sites_reference"]["site_ids"], [site])
        self.assertEqual(s["atom_selection"]["envelope_association"], "unverified")
        self.assertEqual(s["qa"]["checks"]["geometry_and_lineage"]["site_count"], 1)
        self.assertNotEqual(s["qa"]["status"], "blocked")
        for edit in (dict(site_ids=None), dict(site_ids=[]), dict(selection_source=None), dict(site_ids=["invented"]),
                     dict(selection_source=dict(provenance,origin="experimental_reported")),
                     dict(source={"origin":"experimental_reported","locator":"changed label on synthetic slab"})):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.build(**dict(args, **edit))
        wrong = deepcopy(c)
        wrong["atom_lineage"][0]["atom_lineage_id"] = "rewritten"
        self.assertEqual(validate_precipitate(s,matrix=self.a,precipitate=self.b,candidate=wrong)["status"], "blocked")

    def test_linked_reference_digest_and_unavailable_resource(self):
        resource = {"id":"strain","revision":"r1","data":{"matrix_basis":"(001) cubic example"}}
        ref = {"id":"strain","revision":"r1","sha256":digest(resource["data"])}
        s = self.build(lattice_mismatch_reference=ref)
        self.assertEqual(s["qa"]["checks"]["linked_references"]["status"], "requires_confirmation")
        kw = dict(matrix=self.a, precipitate=self.b, resources={"strain":resource})
        self.assertEqual(validate_precipitate(s, **kw)["checks"]["linked_references"]["status"], "pass")
        resource["revision"] = "r2"
        self.assertEqual(validate_precipitate(s, **kw)["checks"]["linked_references"]["status"], "blocked")

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "jsonschema optional")
    def test_schema_and_revision_integrity(self):
        import jsonschema
        schema = json.loads((ROOT / "contracts/precipitate-v1.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        s = self.build()
        jsonschema.validate(s, schema)
        s["precipitate_revision"] = "stale"
        self.assertEqual(validate_precipitate(s,matrix=self.a,precipitate=self.b)["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
