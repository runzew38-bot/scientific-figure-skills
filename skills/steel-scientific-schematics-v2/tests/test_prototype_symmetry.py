"""Provenance, symmetry metadata and renderer gates for the three lattice prototypes."""
from copy import deepcopy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from test_crystal_library import EXAMPLE, examples, ideal
from backend_adapters import BackendError, capability, invoke
from component_renderers import lookup_renderer
from crystal_components import VERSION
from crystal_structure import UNKNOWN, check_prototype
from scene_renderer import render_svg
from validate_bundle import validate_bundle


def file_model(name="bcc", **fields):
    model = ideal(name)
    model.update(structure_type="file_backed", evidence_status="parsed_input",
                 source={"origin":"synthetic_fixture", "locator":"control.cif", "format":"cif",
                         "sha256":"0"*64, "adapter":"ase", "adapter_version":"3.29.0"})
    model.update(fields)
    return model


def candidate(**overrides):
    return dict({"number":229, "space_group":"Im-3m", "crystal_system":"cubic",
                 "symprec_angstrom":.001, "angle_tolerance_deg":1,
                 "pymatgen_version":"2026.5.4", "spglib_version":"2.7.0"}, **overrides)


class PrototypeMetadataTests(unittest.TestCase):
    def test_three_correct_prototype_definitions(self):
        for name,system,group in (("bcc","cubic","Im-3m (229)"), ("fcc","cubic","Fm-3m (225)"),
                                  ("hcp","hexagonal","P6_3/mmc (194)")):
            with self.subTest(name=name):
                model = ideal(name)
                self.assertEqual((model["crystal_system"],model["space_group"]), (system,group))
                before = deepcopy(model)
                self.assertEqual(check_prototype(name,model),"matched")
                self.assertEqual(model,before)

    def test_symbol_number_and_full_names(self):
        for name,label in (("bcc","229"), ("bcc","I m −3 m"), ("bcc","I 4/m -3 2/m"),
                           ("fcc","F m -3 m (225)"), ("fcc","F 4/m -3 2/m"),
                           ("hcp","P 6₃/m m c"), ("hcp","P 6_3/m 2/m 2/c"), ("hcp","-P 6c 2c")):
            with self.subTest(label=label):
                self.assertEqual(check_prototype(name,file_model(name,space_group=label)),"matched")

    def test_system_mismatch_even_with_correct_number_and_sites(self):
        for name,wrong in (("bcc","hexagonal"), ("fcc","tetragonal"), ("hcp","cubic")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError,"file declaration.crystal_system"):
                check_prototype(name,file_model(name,crystal_system=wrong))

    def test_group_mismatch_including_contradictory_symbol_number(self):
        for name,wrong in (("bcc","225"), ("fcc","Im-3m (225)"), ("hcp","P6_3/mmc (229)"),
                           ("bcc","I4/mmm"), ("bcc","-I 42 3"), ("bcc","I_m_-3_m")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError,"file declaration.space_group"):
                check_prototype(name,file_model(name,space_group=wrong))

    def test_ideal_and_file_unknowns_have_distinct_handling(self):
        for field in ("crystal_system","space_group"):
            model = ideal("bcc")
            model[field] = UNKNOWN
            model["source"]["symmetry_candidate"] = candidate()
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,"ideal definition missing"):
                check_prototype("bcc",model)
        model = file_model(space_group=UNKNOWN)
        self.assertEqual(check_prototype("bcc",model),"requires_confirmation")
        with self.assertRaisesRegex(ValueError,"requires_confirmation"):
            check_prototype("bcc",model,require_confirmed=True)
        model = file_model(crystal_system=UNKNOWN)
        self.assertEqual(check_prototype("bcc",model,require_confirmed=True),"declared_group_consistent")
        self.assertEqual(model["crystal_system"],UNKNOWN)

    def test_cif_alias_conflicts_checked_individually(self):
        model = file_model()
        model["source"]["declared_symmetry"] = [
            {"tag":"_space_group_name_h-m_alt","value":"I m -3 m"},
            {"tag":"_space_group_it_number","value":"225"},
            {"tag":"_space_group_crystal_system","value":"cubic"},
            {"tag":"_symmetry_cell_setting","value":"hexagonal"}]
        with self.assertRaises(ValueError) as error:
            check_prototype("bcc",model)
        self.assertIn("_space_group_it_number='225'",str(error.exception))
        self.assertIn("_symmetry_cell_setting='hexagonal'",str(error.exception))
        model["source"]["declared_symmetry"][1]["value"] = "229"
        model["source"]["declared_symmetry"][3]["value"] = "?"
        self.assertEqual(check_prototype("bcc",model),"matched")

    def test_matching_candidate_never_promotes_or_repairs_declarations(self):
        model = file_model(space_group=UNKNOWN,crystal_system=UNKNOWN)
        model["source"]["symmetry_candidate"] = candidate()
        before = deepcopy(model)
        self.assertEqual(check_prototype("bcc",model,require_confirmed=True),"candidate_consistent")
        self.assertEqual(model,before)
        model["space_group"] = "P 1"
        before = deepcopy(model)
        with self.assertRaisesRegex(ValueError,"file declaration.space_group='P 1'.*candidate number=229"):
            check_prototype("bcc",model)
        self.assertEqual(model,before)

    def test_conflicting_or_untraceable_candidate_is_rejected(self):
        for change in ({"number":225}, {"space_group":"Fm-3m"}, {"crystal_system":"trigonal"},
                       {"symprec_angstrom":float("inf")}, {"angle_tolerance_deg":0},
                       {"angle_tolerance_deg":181}, {"spglib_version":""}, {"pymatgen_version":"unknown"}):
            with self.subTest(change=change):
                model = file_model()
                model["source"]["symmetry_candidate"] = candidate(**change)
                with self.assertRaisesRegex(ValueError,"analysis candidate"):
                    check_prototype("bcc",model)

    def test_old_candidate_uses_original_pymatgen_adapter_version(self):
        model = file_model(space_group=UNKNOWN)
        model["source"].update(adapter="pymatgen",adapter_version="2026.5.4",symmetry_candidate=candidate())
        del model["source"]["symmetry_candidate"]["pymatgen_version"]
        self.assertEqual(check_prototype("bcc",model),"candidate_consistent")
        model["source"]["adapter"] = "ase"
        with self.assertRaisesRegex(ValueError,"missing pymatgen version"):
            check_prototype("bcc",model)

    def test_unknown_diagnostic_and_scientific_approval_gate(self):
        bundle = examples.specimen("bcc","plan")
        node = bundle["scene"]["objects"][0]
        params = node["geometry"]["parameters"]
        model = params["structure"] = file_model(space_group=UNKNOWN,crystal_system=UNKNOWN)
        root = ET.fromstring(render_svg(bundle))
        self.assertIsNotNone(root.find(".//*[@data-symmetry-status='requires_confirmation']"))
        publication = lookup_renderer(("bcc",VERSION),"publication")
        with self.assertRaisesRegex(ValueError,"requires_confirmation"):
            publication(params,{"origin":[0,0]})
        bundle["qa"]["checked_revision"] = bundle["qa"]["revision"]
        bundle["qa"]["scientific"].update(status="pass",
            reviewed_by={"reviewer_type":"automated","reviewed_at":"2026-01-01T00:00:00Z"})
        with self.assertRaisesRegex(ValueError,"lattice.geometry.parameters.structure.*requires_confirmation"):
            validate_bundle(bundle)
        model["source"]["symmetry_candidate"] = candidate()
        validate_bundle(bundle)
        geom = publication(params,{"origin":[0,0]})
        self.assertEqual(geom.element.get("data-symmetry-status"),"candidate_consistent")
        self.assertEqual(model["space_group"],UNKNOWN)

    def test_file_provenance_and_motif_cannot_be_bypassed(self):
        model = file_model()
        model["source"]["format"] = "poscar"
        with self.assertRaisesRegex(ValueError,"poscar has no native space_group"):
            check_prototype("bcc",model)
        model = file_model()
        model["source"]["declared_symmetry"] = [{"tag":"_space_group_crystal_system","value":"cubic"}]
        with self.assertRaisesRegex(ValueError,"no corresponding original CIF declaration"):
            check_prototype("bcc",model)
        model = file_model()
        site = model["atomic_sites"][1]
        site.update(fractional_coordinates=[.25,.5,.5], cartesian_coordinates=[1,2,2])
        with self.assertRaisesRegex(ValueError,"periodic motif"):
            check_prototype("bcc",model)


class FileSymmetryIntegrationTests(unittest.TestCase):
    def read(self, backend, path, fmt, **options):
        info = capability(backend)
        if info["status"] != "available":
            self.skipTest(info["reason"])
        return invoke(backend,"read_structure",path=path,fmt=fmt,crystal_id="control",revision="1",
                      origin="synthetic_fixture",**options)["output"]

    def test_declared_cif_prototypes_reach_scene_validator(self):
        # Independent asymmetric-unit controls; the reader expands the declared space group.
        cases = (("bcc", "cubic", 229, "I m -3 m", 4, 90, "0 0 0"),
                 ("fcc", "cubic", 225, "F m -3 m", 4, 90, "0 0 0"),
                 ("hcp", "hexagonal", 194, "P 63/m m c", 6, 120, "0.3333333333333 0.6666666666667 0.25"))
        with TemporaryDirectory() as tmp:
            for name,system,number,symbol,c,gamma,site in cases:
                lines = ["data_fixture", "_cell_length_a 4", "_cell_length_b 4", f"_cell_length_c {c}",
                         "_cell_angle_alpha 90", "_cell_angle_beta 90", f"_cell_angle_gamma {gamma}",
                         f"_space_group_crystal_system {system}", f"_space_group_IT_number {number}",
                         f"_symmetry_space_group_name_H-M '{symbol}'", "loop_", "_atom_site_label",
                         "_atom_site_type_symbol", "_atom_site_fract_x", "_atom_site_fract_y",
                         "_atom_site_fract_z", "_atom_site_occupancy", f"Fe1 Fe {site} 1"]
                path = Path(tmp)/(name+".cif")
                raw = ("\n".join(lines)+"\n").encode()
                path.write_bytes(raw)
                for backend in ("ase","pymatgen"):
                    with self.subTest(name=name,backend=backend):
                        model = self.read(backend,path,"cif")
                        before = deepcopy(model)
                        self.assertEqual(check_prototype(name,model,require_confirmed=True),"matched")
                        bundle = examples.specimen(name,"spatial")
                        bundle["scene"]["objects"][0]["geometry"]["parameters"]["structure"] = model
                        validate_bundle(bundle)
                        self.assertEqual((model["crystal_system"],model["space_group"]),(system,symbol))
                        self.assertNotIn("symmetry_candidate",model["source"])
                        self.assertEqual(model,before)
                        self.assertEqual(path.read_bytes(),raw)

    def test_both_cif_importers_preserve_multiple_declarations(self):
        source = (EXAMPLE/"inputs/mixed.cif").read_text()
        source = source.replace("loop_", "_space_group_IT_number 1\n_space_group_crystal_system Triclinic\nloop_",1)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.cif"
            path.write_bytes(source.encode())
            for backend in ("ase","pymatgen"):
                with self.subTest(backend=backend):
                    model = self.read(backend,path,"cif")
                    self.assertEqual((model["crystal_system"],model["space_group"]),("triclinic","P 1"))
                    tags = {e["tag"]:e["value"] for e in model["source"]["declared_symmetry"]}
                    self.assertEqual(tags,{"_space_group_it_number":"1", "_space_group_crystal_system":"Triclinic",
                                           "_symmetry_space_group_name_h-m":"P 1"})
                    self.assertEqual(model["source"]["sha256"],hashlib.sha256(source.encode()).hexdigest())
            self.assertEqual(path.read_bytes(),source.encode())

    def test_lower_declared_symmetry_and_higher_computed_symmetry(self):
        source = (EXAMPLE/"inputs/mixed.cif").read_text().split("Fe1 Fe")[0]
        source += "Fe1 Fe 0 0 0 1\nFe2 Fe 0.5 0.5 0.5 1\n"
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"bcc-declared-p1.cif"
            path.write_bytes(source.encode())
            original = self.read("pymatgen",path,"cif")
            result = self.read("pymatgen",path,"cif",symprec=.001,angle_tolerance=1)
            report = result["source"]["symmetry_candidate"]
            self.assertEqual((report["number"],report["crystal_system"]),(229,"cubic"))
            self.assertEqual((report["symprec_angstrom"],report["angle_tolerance_deg"]),(.001,1))
            self.assertTrue(report["spglib_version"] and report["pymatgen_version"])
            self.assertEqual(result["space_group"],"P 1")
            self.assertEqual(result["source"]["declared_symmetry"],original["source"]["declared_symmetry"])
            before = deepcopy(result)
            with self.assertRaisesRegex(ValueError,"P 1.*candidate number=229"):
                check_prototype("bcc",result)
            self.assertEqual(result,before)
            self.assertEqual(result["atomic_sites"],original["atomic_sites"])
            self.assertEqual(result["lattice_vectors"],original["lattice_vectors"])
            self.assertEqual(path.read_bytes(),source.encode())

    def test_poscar_comment_and_unknowns_survive_explicit_analysis(self):
        source = (EXAMPLE/"inputs/POSCAR").read_text().splitlines()
        source[0] = "Author note mentioning Fm-3m (#225)"
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"POSCAR"
            raw = ("\n".join(source)+"\n").encode()
            path.write_bytes(raw)
            plain = self.read("pymatgen",path,"poscar")
            analyzed = self.read("pymatgen",path,"poscar",symprec=.001,angle_tolerance=1)
            for model,status in ((plain,"requires_confirmation"),(analyzed,"candidate_consistent")):
                self.assertEqual(model["source"]["poscar_comment"],source[0])
                self.assertEqual((model["crystal_system"],model["space_group"]),(UNKNOWN,UNKNOWN))
                self.assertEqual(check_prototype("bcc",model),status)
                self.assertEqual(model["atomic_sites"],plain["atomic_sites"])
            self.assertEqual(path.read_bytes(),raw)
            with self.assertRaises(BackendError):
                self.read("pymatgen",path,"poscar",symprec=float("inf"),angle_tolerance=1)
