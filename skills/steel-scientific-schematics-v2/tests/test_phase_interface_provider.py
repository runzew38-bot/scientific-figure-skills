"""Live M3.3.1 and M3.3.2.1 replay plus adversarial geometry and provenance controls."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from interface_adapter import digest
from phase_interface_adapter import build_phase_controls, spec_from_indexed_characterization
from phase_interface_model import assess_phase_interface, resolve_reference, verify_phase_binding

INPUT = ROOT/"examples"/"interface-adapter"/"inputs"
PATHS = dict(A=INPUT/"synthetic-substrate.vasp",B=INPUT/"synthetic-film.vasp")
QUALIFIED = all(find_spec(x) for x in ("numpy","pymatgen","scipy","ase","spglib"))


def value(control,key):
    return resolve_reference(control["spec"][key],control["resources"])


def substitute(control,key,edit):
    """Alter contents and consistently issue their new resource digest, so numerical QA must catch falsification."""
    ref = control["spec"][key]
    entry = control["resources"][ref["id"]]
    edit(entry["data"])
    ref["sha256"] = digest(entry["data"])


def assess(control,paths=PATHS):
    return assess_phase_interface(control["spec"],control["resources"],source_paths=paths)


@unittest.skipUnless(QUALIFIED,"requires installed qualified ASE/pymatgen materials interpreter")
class PhaseProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = build_phase_controls(INPUT)

    def test_generated_controls_and_immutable_scientific_records(self):
        names = ["coherent_candidate","semi_coherent_candidate","incoherent_candidate"]
        for key,name in zip(("coherent","semicoherent","incoherent"),names):
            with self.subTest(key=key):
                control = self.controls[key]
                q = verify_phase_binding(control["spec"],control["resources"])
                self.assertEqual((q["geometry_status"],q["classification"]),("pass",name))
                self.assertEqual((q["status"],q["scientific_review"]),("requires_confirmation","pending"))
                self.assertEqual(q["checks"]["orientation_relationship"]["status"],"pass")
                self.assertEqual(q,assess(control))
                if find_spec("jsonschema"):
                    from jsonschema import Draft202012Validator
                    schema = json.loads((ROOT/"contracts"/"phase-interface-v1.schema.json").read_text(encoding="utf8"))
                    Draft202012Validator(schema).validate(control["spec"])
                json.dumps(control,allow_nan=False)
        c = self.controls["coherent"]
        q = c["qa"]["checks"]
        self.assertEqual(q["zsl"]["match_index"],5)
        self.assertTrue(q["periodic_contact_coverage"]["reference_only_gap"])
        self.assertEqual(q["contact_reference"]["status"],"requires_confirmation")
        self.assertEqual(q["cross_interface_geometry"]["pairs_evaluated"],64)
        self.assertEqual(len(q["registry"]["pairs"]),2)
        self.assertLess(q["registry"]["maximum_lateral_residual_angstrom"],1e-10)
        self.assertEqual(value(c,"atom_lineage_reference"),value(c,"candidate_reference")["atom_lineage"])
        archived = json.loads((INPUT.parent/"records"/"coherent-t0-m5.json").read_text(encoding="utf8"))
        self.assertEqual(archived["candidate_id"],value(c,"candidate_reference")["candidate_id"])
        self.assertEqual(archived["output_sha256"],value(c,"candidate_reference")["output_sha256"])
        self.assertTrue(value(c,"provider_reference")["independent_recalculation"]["analyzer_correspondences"])
        s = self.controls["semicoherent"]["qa"]["checks"]
        self.assertEqual((s["registry"]["matrix_repeats"],s["registry"]["precipitate_repeats"]),(51,50))
        self.assertAlmostEqual(s["misfit_dislocation"]["spacing_angstrom"],51*8**.5)
        self.assertEqual(s["misfit_dislocation"]["occurrences"],3)
        i = self.controls["incoherent"]["qa"]["checks"]["registry"]
        self.assertEqual(i["irrational_radical"],5)
        self.assertEqual(i["examined_sites"],289)
        self.assertLess(i["measured_registry_fraction"],.1)
        for key in ("semicoherent","incoherent"):
            self.assertIsNone(self.controls[key]["spec"]["atom_lineage_reference"])

    def test_coherent_candidate_requires_emitted_layer_tensor_source_and_contact_geometry(self):
        c = self.controls["coherent"]
        for key in ("ZSL_candidate","atom_lineage_reference","provider_reference","orientation_relationship"):
            altered = deepcopy(c)
            altered["spec"][key] = None
            with self.subTest(missing=key):
                self.assertEqual(assess(altered)["classification"],"interface_only")
        def change_gradient(data):
            data["B"]["deformation_gradient_F"][0][0] += .041
        altered = deepcopy(c)
        substitute(altered,"applied_strain",change_gradient)
        substitute(altered,"provider_reference",lambda d: change_gradient(d["applied_strain"]))
        self.assertEqual(assess(altered)["status"],"blocked")
        altered = deepcopy(c)
        substitute(altered,"provider_reference",lambda d:
            d["independent_recalculation"]["provider_registered_tensor_3d"][0].__setitem__(0,.44))
        self.assertEqual(assess(altered)["status"],"blocked")
        altered = deepcopy(c)
        substitute(altered,"provider_reference",lambda d:
            d["independent_recalculation"]["analyzer_correspondences"][0].update(common_reindex=[[1,0],[0,1]]))
        self.assertEqual(assess(altered)["status"],"blocked")
        for key in ("matrix_interface_plane","interface_normal"):
            altered = deepcopy(c)
            altered["spec"][key] = [1,0,0]
            self.assertEqual(assess(altered)["status"],"blocked")
        # Equalizing one pair of opposite-side fractional coordinates creates a PBC overlap.
        altered = deepcopy(c)
        def overlap(candidate):
            sites = candidate["structure"]["sites"]
            a,b = [next(s for s in sites if s["side"] == side) for side in ("A","B")]
            b["fractional_coordinates"] = a["fractional_coordinates"][:]
            b["cartesian_coordinates"] = a["cartesian_coordinates"][:]
            candidate["output_sha256"] = digest(candidate["structure"])
        substitute(altered,"candidate_reference",overlap)
        q = assess(altered)
        self.assertEqual((q["status"],q["classification"]),("blocked","interface_only"))
        self.assertNotEqual(q["checks"]["periodic_contact_coverage"]["status"],"pass")

    def test_missing_and_falsified_disregistry(self):
        c = self.controls["semicoherent"]
        for key in ("registry_reference","misfit_dislocation_reference","misfit_definition_reference"):
            altered = deepcopy(c)
            altered["spec"][key] = None
            with self.subTest(key=key):
                self.assertEqual(assess(altered)["classification"],"interface_only")
        for key,edit in (
            ("registry_reference",lambda r:r.update(core_positions_angstrom=[0,1,2])),
            ("registry_reference",lambda r:r.update(origin_precipitate_lab_angstrom=[0,0,0])),
            ("registry_reference",lambda r:r.update(patch_half_width_angstrom=1.0)),
            ("misfit_dislocation_reference",lambda r:r.update(signed_relief_component_angstrom=-2.828)),
        ):
            altered = deepcopy(c)
            substitute(altered,key,edit)
            with self.subTest(key=key):
                self.assertEqual(assess(altered)["status"],"blocked")
        atomic = deepcopy(self.controls["coherent"])
        for key in ("misfit_definition_reference","misfit_dislocation_reference"):
            ref = c["spec"][key]
            atomic["spec"][key] = ref
            atomic["resources"][ref["id"]] = c["resources"][ref["id"]]
        self.assertEqual(assess(atomic)["status"],"blocked")

    def test_unstrained_rotated_model_needs_exact_and_finite_evidence(self):
        for edit in (lambda r:r["irrational_rotation_witness"].update(signed_integer_pair=[3,4]),
                     lambda r:r.update(sample_grid_shape=[1,1]),
                     lambda r:r.update(registry_tolerance_cycles=.5),
                     lambda r:r.update(window_extent_angstrom=[1,1])):
            altered = deepcopy(self.controls["incoherent"])
            substitute(altered,"registry_reference",edit)
            q = assess(altered)
            self.assertEqual((q["status"],q["classification"]),("blocked","interface_only"))

    def test_independent_file_indexing_does_not_generate_atoms_or_identity(self):
        s = self.controls["coherent"]["spec"]
        parents = {k:value(self.controls["coherent"],f+"_crystal") for k,f in (("A","matrix"),("B","precipitate"))}
        keys = ("interface_id","revision","matrix_phase","precipitate_phase","matrix_crystal","precipitate_crystal",
                "matrix_orientation","precipitate_orientation","matrix_interface_plane","precipitate_interface_plane",
                "interface_normal","termination")
        obs = {k:s[k] for k in keys}
        obs.update(kind="indexed_phase_interface",origin="synthetic_fixture",locator="independent fixture input",
                   method="indexed orientation/plane control file",termination=None)
        with TemporaryDirectory() as td:
            path = Path(td)/"indexed.json"
            path.write_text(json.dumps(obs),encoding="utf8")
            control = spec_from_indexed_characterization(path,parents=parents,source_paths=PATHS)
            q = control["qa"]
            self.assertEqual(q["checks"]["source"]["status"],"pass")
            self.assertEqual(q["classification"],"interface_only")
            self.assertIsNone(control["spec"]["atom_lineage_reference"])
            self.assertEqual(assess(control)["checks"]["source"]["status"],"requires_confirmation")
            path.write_text(json.dumps(dict(obs,revision="2")),encoding="utf8")
            self.assertEqual(assess(control,dict(PATHS,characterization=path))["status"],"blocked")

    def test_missing_parent_bytes_and_relabelled_synthetic_parents(self):
        for key in self.controls:
            with self.subTest(key=key):
                control = deepcopy(self.controls[key])
                self.assertEqual(assess(control,{})["classification"],"interface_only")
                control["spec"]["source"]["origin"] = "experimental_reported"
                self.assertEqual(assess(control)["status"],"blocked")
        altered = deepcopy(self.controls["incoherent"])
        def relabel(parent):
            for atom in parent["atomic_sites"]:
                atom["species"][0]["element"] = "Fe"
        substitute(altered,"precipitate_crystal",relabel)
        q = assess(altered)
        self.assertEqual((q["classification"],q["checks"]["parent_structures"]["status"]),("interface_only","blocked"))


if __name__ == "__main__":
    unittest.main()
