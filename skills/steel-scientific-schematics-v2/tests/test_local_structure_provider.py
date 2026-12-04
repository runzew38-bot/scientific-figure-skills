"""Synthetic local assets only. Backend calls use the configured materials Python."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import backend_adapters
import crystal_structure
from interface_adapter import build_atom_lineage
from local_structure_catalog import DATASET_POLICIES, create_catalog
from local_structure_provider import LocalStructureProvider


class ProviderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        root = self.folder / "assets"
        root.mkdir()
        self.root = root
        inputs = SKILL / "examples" / "crystal-lattices" / "inputs"
        self.rows = []
        def entry(name, fmt, source, *, dataset="steel_alloy", locator=None, **extra):
            self.rows.append(dict(dataset_id=dataset, structure_id=name, relative_path=locator or name,
                                  file_format=fmt, sha256=hashlib.sha256(source).hexdigest(),
                                  file_size=len(source), source="synthetic", license="fixture", **extra))
        for name, fmt in (("mixed.cif","cif"),("POSCAR","poscar"),("cluster.xyz","xyz"),
                          ("periodic.extxyz","extxyz")):
            shutil.copyfile(inputs/name, root/name)
            entry(name, fmt, (root/name).read_bytes())
        # Separate synthetic restricted archive. No CSD data or production configuration.
        source = (inputs / "mixed.cif").read_bytes()
        # Synthetic metal/organic linker motif for exercising a restricted dataset.
        # It has no experimental source or claim of a validated framework topology.
        mock_mof = source[:source.index(b"Fe1 Fe")] + (
            b"Zn1 Zn 0 0 0 1\nO1 O 0.2 0.15 0 1\nC1 C 0.5 0.15 0 1\nO2 O 0.8 0.15 0 1\n")
        with zipfile.ZipFile(root / "synthetic.zip","x") as z:
            z.writestr("fixture.cif", mock_mof)
        entry("mock-framework","cif",mock_mof,dataset="csd_mof_2021",locator="synthetic.zip!/fixture.cif",
              source_kind="synthetic_fixture",
              archive_sha256=hashlib.sha256((root / "synthetic.zip").read_bytes()).hexdigest())
        for name,fmt in (("unknown.xsd","xsd"),("incomplete.cif","cif")):
            data = b"<fixture/>" if fmt=="xsd" else source.replace(b"_cell_length_a 4", b"_cell_length_a ?")
            (root / name).write_bytes(data)
            entry(name,fmt,data,dataset="general_materials")
        self.db = self.folder/"catalog.sqlite"
        create_catalog(self.db, self.rows)
        self.config = self.folder/"library.json"
        self.settings = dict(catalog_location=str(self.db), datasets={
            name:dict(root=str(root), access_policy=policy, local_processing_enabled=False)
            for name,policy in DATASET_POLICIES.items()})
        self.save()
        self.library = LocalStructureProvider(self.config)

    def save(self):
        self.config.write_text(json.dumps(self.settings),encoding="utf-8")

    def read(self, sid, backend="ase", **kw):
        return self.library.read_structure("steel_alloy",sid,backend,origin="synthetic_fixture",**kw)

    def test_catalog_selection_and_reference(self):
        self.assertEqual({x["dataset_id"] for x in self.library.list_datasets()},set(DATASET_POLICIES))
        files=self.library.list_structures("steel_alloy", {"file_format":"cif"})
        self.assertEqual([x["structure_id"] for x in files],["mixed.cif"])
        ref=self.library.find_structure_reference(self.root/"mixed.cif")
        self.assertEqual(ref,self.library.get_structure_reference("steel_alloy","mixed.cif"))
        self.assertTrue(self.library.verify_source(ref)["verified"])
        with self.assertRaises(ValueError):
            self.library.find_structure_reference("unregistered.cif")
        for ds,key in (("invalid","mixed.cif"),("steel_alloy","missing")):
            with self.assertRaises(ValueError):
                self.library.get_structure_reference(ds,key)
        self.assertIn("validation_status",self.library.get_validation_status("steel_alloy","mixed.cif"))

    def test_hash_and_stale_reference(self):
        ref=self.library.get_structure_reference("steel_alloy","mixed.cif")
        with self.assertRaises(ValueError):
            self.library.verify_source(dict(ref,relative_path="another.cif"))
        with (self.root/"mixed.cif").open("ab") as f:
            f.write(b"\n")
        with self.assertRaises(ValueError):
            self.library.verify_source(ref)
        with patch.object(backend_adapters,"invoke") as backend:
            with self.assertRaises(ValueError):
                self.read("mixed.cif")
            backend.assert_not_called()

    def test_restricted_defaults_and_ai_boundary(self):
        for key in ("csd_mof_2021",):
            with self.assertRaises(PermissionError):
                self.library.list_structures(key)
            with self.assertRaises(PermissionError):
                LocalStructureProvider(self.config,allow_restricted=True).read_structure(key,"mock-framework","ase")
        self.settings["datasets"]["csd_mof_2021"]["local_processing_enabled"]=True
        self.save()
        locked=LocalStructureProvider(self.config)
        ai=LocalStructureProvider(self.config,audience="ai",allow_restricted=True)
        for lib in (locked,ai):
            for fn in (lib.get_validation_status,lib.get_structure_reference):
                with self.assertRaises(PermissionError):
                    fn("csd_mof_2021","mock-framework")
        with self.assertRaises(ValueError):
            ai.find_structure_reference("synthetic.zip!/fixture.cif")
        with self.assertRaises(PermissionError):
            ai.read_structure("steel_alloy","mixed.cif","ase")
        self.settings["datasets"]["csd_mof_2021"]["access_policy"]="local_only"
        self.save()
        with self.assertRaises(ValueError):
            LocalStructureProvider(self.config,allow_restricted=True)

    def test_explicit_local_synthetic_restricted_zip(self):
        self.settings["datasets"]["csd_mof_2021"]["local_processing_enabled"]=True
        self.save()
        permitted=LocalStructureProvider(self.config,allow_restricted=True)
        ref=permitted.find_structure_reference("synthetic.zip!/fixture.cif")
        result=permitted.read_structure("csd_mof_2021",ref["structure_id"],"ase",origin="synthetic_fixture")
        s=result["crystal_structure"]
        self.assertEqual(s["source"]["locator"],"synthetic.zip!/fixture.cif")
        self.assertEqual(ref["sha256"],s["source"]["sha256"])
        with self.assertRaises(PermissionError):
            self.library.resolve_atom(s,s["atomic_sites"][0]["atom_id"])
        # Parser diagnostics for restricted local material must not escape through an exception.
        with patch.object(backend_adapters,"invoke",side_effect=ValueError("fixture sentinel")):
            with self.assertRaises(ValueError) as ctx:
                permitted.read_structure("csd_mof_2021",ref["structure_id"],"ase")
        self.assertNotIn("sentinel",str(ctx.exception))

    def test_missing_rights_stay_disabled_even_with_local_opt_in(self):
        self.settings["datasets"]["csd_mof_2021"]["local_processing_enabled"]=True
        other_db=self.folder/"unconfirmed.sqlite"
        records=copy.deepcopy(self.rows)
        restricted=next(r for r in records if r["dataset_id"]=="csd_mof_2021")
        restricted.pop("source_kind")
        restricted["license"]="unknown"
        create_catalog(other_db,records)
        self.settings["catalog_location"]=str(other_db)
        self.save()
        local=LocalStructureProvider(self.config,allow_restricted=True)
        with self.assertRaises(PermissionError):
            local.list_structures("csd_mof_2021")
        with patch.object(backend_adapters,"invoke") as backend:
            with self.assertRaises(PermissionError):
                local.read_structure("csd_mof_2021","mock-framework","ase")
            backend.assert_not_called()

    def test_dual_backend_cif_poscar_occupancy_and_symmetry(self):
        for fmt in ("mixed.cif","POSCAR"):
            records=[]
            for backend in ("ase","pymatgen"):
                r=self.read(fmt,backend)
                s=crystal_structure.validate_structure(r["crystal_structure"])
                self.assertEqual(r["parser_information"]["versions"][backend],s["source"]["adapter_version"])
                self.assertEqual(s["source"]["locator"],fmt)
                self.assertEqual(len(set(a["atom_id"] for a in s["atomic_sites"])),len(s["atomic_sites"]))
                if fmt=="mixed.cif":
                    self.assertEqual(set(s["source"]["asymmetric_unit_labels"]),{"Fe1","Ni1","C1"})
                    self.assertTrue(any(len(a["species"])==2 for a in s["atomic_sites"]))
                records.append(s)
            self.assertEqual(records[0]["crystal_id"],records[1]["crystal_id"])
            self.assertNotEqual(records[0]["revision"],records[1]["revision"])
        sym=self.read("POSCAR","pymatgen",symprec=.001,angle_tolerance=.1)
        self.assertIn("spglib",sym["parser_information"]["versions"])
        self.assertEqual(sym["crystal_structure"]["space_group"],"unknown")
        self.assertIn("symmetry_candidate",sym["crystal_structure"]["source"])

    def test_xyz_extxyz_images_and_lineage(self):
        cloud=self.read("cluster.xyz")["crystal_structure"]
        self.assertEqual(cloud["lattice_vectors"],"unknown")
        with self.assertRaises(ValueError):
            self.library.resolve_atom(cloud,cloud["atomic_sites"][0]["atom_id"],[1,0,0])
        s=self.read("periodic.extxyz")["crystal_structure"]
        a=self.library.resolve_atom(s,"corner",[1,0,0])
        self.assertEqual(a["source_sha256"],s["source"]["sha256"])
        self.assertEqual(a["parent_atom_id"],"corner")
        self.assertEqual(a["fractional_coordinates"],[1,0,0])
        for shift in ([0.5,0,0],[True,0,0]):
            with self.assertRaises(ValueError):
                self.library.resolve_atom(s,"corner",shift)
        # Exercise the existing M3.3.1 interface using the scoped parent, not a new index identity.
        from pymatgen.core import Lattice, Structure
        pm=Structure(Lattice(s["lattice_vectors"]),["Fe"],[[0,0,0]])
        output=dict(structure=pm,transforms={"A":{"matrix":[[1,0,0],[0,1,0],[0,0,1]],
                    "translation_angstrom":[0,0,0],"transformation_id":"synthetic-id"}},
                    sites=[dict(side="A",candidates=[{"parent_atom_id":a["parent_atom_id"],"image_shift":[0,0,0]}])])
        lineage, _, _=build_atom_lineage(output,s,s,candidate_id="synthetic")
        self.assertEqual((lineage[0]["crystal_revision"],lineage[0]["parent_atom_id"]),(s["revision"],"corner"))

    def test_parser_revision_and_ambiguous_source_labels(self):
        original=self.read("mixed.cif")["crystal_structure"]
        base_invoke=backend_adapters.invoke
        duplicate_label = False
        def different_version(*args,**kwargs):
            r=base_invoke(*args,**kwargs)
            r["output"]["source"]["adapter_version"]="fixture-next"
            r["versions"]["ase"]="fixture-next"
            if duplicate_label:
                r["output"]["source"]["asymmetric_unit_labels"].append("C1")
            return r
        with patch.object(backend_adapters,"invoke",side_effect=different_version):
            new=self.read("mixed.cif")["crystal_structure"]
        self.assertNotEqual(original["revision"],new["revision"])
        named=next(a["atom_id"] for a in original["atomic_sites"] if a["source_id"]=="C1")
        self.assertEqual(self.library.match_atom(original,new,named)["status"],"resolved")
        duplicate_label = True
        with patch.object(backend_adapters,"invoke",side_effect=different_version):
            uncertain=self.read("mixed.cif")["crystal_structure"]
        self.assertEqual(self.library.match_atom(original,uncertain,named)["status"],"ambiguous")
        other=self.read("periodic.extxyz")["crystal_structure"]
        self.assertEqual(self.library.match_atom(original,other,named)["status"],"ambiguous")
        # POSCAR's parser-local site indices cannot supply a cross-parser witness.
        a=self.read("POSCAR","ase")["crystal_structure"]
        b=self.read("POSCAR","pymatgen")["crystal_structure"]
        self.assertEqual(self.library.match_atom(a,b,a["atomic_sites"][0]["atom_id"])["status"],"ambiguous")

    def test_edited_coordinates_labels_or_revision_cannot_inherit_identity(self):
        out=self.read("mixed.cif")
        self.assertTrue(out["validation_summary"]["source_sha256_verified"])
        self.assertTrue(out["validation_summary"]["crystal_v1_validated"])
        self.assertEqual(out["validation_summary"]["scientific_review"],"pending")
        original=out["crystal_structure"]
        atom=original["atomic_sites"][0]["atom_id"]
        moved=copy.deepcopy(original)
        site=moved["atomic_sites"][0]
        site["fractional_coordinates"][0]+=.1
        site["cartesian_coordinates"]=crystal_structure.cartesian(site["fractional_coordinates"],moved["lattice_vectors"])
        relabelled=copy.deepcopy(original)
        relabelled["source"]["asymmetric_unit_labels"].append("unobserved")
        for changed in (moved,relabelled,dict(original,revision="unbound")):
            with self.assertRaises(ValueError):
                self.library.resolve_atom(changed,atom)
            with self.assertRaises(ValueError):
                self.library.match_atom(original,changed,atom)

    def test_unsupported_or_unavailable(self):
        with patch.object(backend_adapters,"invoke") as backend:
            for key,name,parser in (("general_materials","unknown.xsd","ase"),
                                    ("steel_alloy","cluster.xyz","pymatgen")):
                with self.assertRaises(ValueError):
                    self.library.read_structure(key,name,parser)
            backend.assert_not_called()
        with self.assertRaises(backend_adapters.BackendError):
            self.library.read_structure("general_materials","incomplete.cif","pymatgen")
        with patch.dict(os.environ,{"SFD_STRUCTURE_PYTHON":str(self.folder/"absent-python")}):
            with self.assertRaisesRegex(backend_adapters.BackendError,"unavailable"):
                self.read("POSCAR")
