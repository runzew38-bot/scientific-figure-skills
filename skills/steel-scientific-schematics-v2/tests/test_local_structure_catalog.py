"""Synthetic controls for catalog evidence, isolation and atomic registration."""

from contextlib import redirect_stdout, redirect_stderr
import csv
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_structure_catalog as catalog


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def entry(structure_id, locator, dataset="steel_alloy", fmt="cif", **extra):
    return dict(
        dataset_id=dataset, structure_id=structure_id, relative_path=locator,
        file_size=84, file_format=fmt, sha256=digest(structure_id + dataset),
        source="User-selected synthetic input", license="unknown",
    ) | extra


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")


def write_manifest(directory):
    manifest = directory / "SHA256-MANIFEST.txt"
    names = sorted(x for x in directory.rglob("*") if x.is_file() and x != manifest)
    manifest.write_text("".join(
        f"{hashlib.sha256(x.read_bytes()).hexdigest()}  {x.relative_to(directory).as_posix()}\n"
        for x in names
    ), encoding="utf-8")


def audit_fixture(directory):
    directory.mkdir()
    (directory / "work").mkdir()
    materials = (
        ("STEEL_ALLOY", "STEEL-ALLOY", "personal.rar!/alloys/first.cif"),
        ("GENERAL_MATERIALS", "GENERAL-MATERIALS", "personal.rar!/other/second.cif"),
        ("CSD_MOF_2021", "MOF", "restricted.zip!/licensed/third.cif"),
    )
    archives = {path: digest(path) for path in ("personal.rar", "restricted.zip")}
    policy = "fixture-audit-v1"
    complete, profiles, validation, comparison, personal_meta = [], [], [], [], []
    for dataset, stem, locator in materials:
        restricted = dataset == "CSD_MOF_2021"
        license_status = "CC-BY-NC-SA-4.0" if restricted else "unknown"
        profile = dict(
            dataset_id=dataset, file_manifest=f"{stem}-INVENTORY.csv",
            validation_report=f"{stem}-VALIDATION.json", access_policy_id=f"{dataset}.local-audit.v1",
            count=1, source="Synthetic local library", license=license_status,
            allow_local_inventory=True, allow_local_deterministic_parse=True,
            external_api=False, cloud_ai=False, public_git=False,
            rights_status="archive_notice_verified" if restricted else "upstream_rights_unknown",
        )
        profiles.append(profile)
        checksum = digest(locator)
        row = dict(
            relative_path=locator, filename=locator.rsplit("/", 1)[-1],
            extension=".cif", file_type="crystal_structure_file", file_size="100",
            sha256=checksum, dataset_id=dataset, inventory_status="read_and_hashed", scope="archive_member",
            source=profile["source"], license=license_status, access_policy="local_only_no_egress",
        )
        complete.append(row)
        write_csv(directory / profile["file_manifest"], [dict(
            row, structure_id=f"{dataset}:fixture", revision=f"sha256:{checksum}",
            access_policy_id=profile["access_policy_id"], validation_report=profile["validation_report"],
            validation_status="both",
        )])
        write_json(directory / profile["validation_report"], dict(
            dataset_id=dataset, members=1, attempt_records=1, not_run=0,
            source_validation_file="STRUCTURE-VALIDATION.csv", comparison_file="PARSER-COMPARISON.csv",
        ))
        join = dict(
            path_id=locator, relative_path=locator.split("!/", 1)[1], dataset_id=dataset,
            sha256=checksum, format="cif", policy_id=policy, pmg_status="ok", ase_status="ok",
            pmg_models="1", ase_models="1",
        )
        validation.append(dict(
            join, parse_status="both", nsites="2", model_source="pymatgen",
            nonpositive_occupancy="0", overoccupied_sites="0", partial_occupancy_sites="1",
            mixed_sites="0", dummy_sites="0", finite_occupancy="1", validation_flags="partial",
            spglib_status="ok", spg_0p001A="229", spg_0p01A="229",
        ))
        comparison.append(dict(
            join, comparison_status="agree", pmg_sites="2", ase_sites="2",
            cell_metric_equal="1", site_count_equal="1", elements_equal="1",
            occupancy_composition_equal="1", species_and_coordinates_equal="1",
        ))
        if not restricted:
            personal_meta.append(dict(
                path_id=locator, sha256=checksum, format=".cif",
                input_declarations_by_block=[["_symmetry_space_group_name_h-m"]],
                pymatgen_models=[dict(site_count=2, lattice_lengths_angstrom=[3, 3, 3],
                                      lattice_angles_degrees=[90, 90, 90],
                                      occupancy_weighted_element_count=1)],
            ))
    for path, checksum in archives.items():
        complete.append(dict(
            relative_path=path, filename=path, extension=Path(path).suffix, file_type="archive",
            file_size="256", sha256=checksum, dataset_id="container", inventory_status="read_and_hashed",
            scope="filesystem", source="Synthetic local library", license="unknown",
            access_policy="local_only_no_egress",
        ))
    write_csv(directory / "COMPLETE-FILE-INVENTORY.csv", complete)
    write_json(directory / "DATASET-PROFILES.json", profiles)
    write_json(directory / "inventory-checks.json", {"archive_hashes": archives})
    (directory / "CSD-LICENSE-AND-AI-POLICY.md").write_text(
        f"Fixture license CC BY-NC-SA 4.0.\nRestricted archive restricted.zip {archives['restricted.zip']}\n",
        encoding="utf-8",
    )
    write_csv(directory / "STRUCTURE-VALIDATION.csv", validation)
    write_csv(directory / "PARSER-COMPARISON.csv", comparison)
    write_json(directory / "work/professional-method.json", dict(
        policy_id=policy, software={"pymatgen": "1.0", "ase": "2.0", "spglib": "3.0"},
    ))
    (directory / "PERSONAL-STRUCTURE-METADATA.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in personal_meta), encoding="utf-8",
    )
    a, b = materials[:2]
    write_csv(directory / "DUPLICATE-CANDIDATES.csv", [dict(
        row_kind="candidate_pair", scope="within_personal_library",
        dataset_a=a[0], file_a=a[2], sha256_a=digest(a[2]), dataset_b=b[0], file_b=b[2],
        sha256_b=digest(b[2]), result="near_structure_candidate", model_result="near_structure_candidate",
        method="fixture_comparison", p1_model_outcome="",
    )])
    write_manifest(directory)
    return materials


class LocalCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "test.sqlite"

    def test_reads_exact_source_revision_and_duplicate_names_in_separate_datasets(self):
        steel = entry("shared-id", "file.cif")
        general = entry("shared-id", "file.cif", "general_materials")
        index = catalog.create_catalog(self.db, [steel, general])
        s = index.get("steel_alloy", "shared-id")
        self.assertEqual(index.lookup("steel_alloy", "file.cif"), s)
        self.assertEqual(index.list("steel_alloy", {"relative_path": "file.cif"}), [s])
        self.assertEqual(index.list("steel_alloy", {"sha256": steel["sha256"]}), [s])
        self.assertEqual(index.list("general_materials", {"sha256": steel["sha256"]}), [])
        self.assertEqual(index.lookup("general_materials", "file.cif")["sha256"], general["sha256"])
        self.assertEqual(s["revision"], "sha256:" + s["sha256"])
        self.assertEqual(s["original_filename"], "file.cif")
        self.assertIsNone(s["archive_path"])
        self.assertEqual(s["space_group_declaration"], "unknown")
        self.assertEqual(s["occupancy_summary"], "unknown")
        self.assertEqual({r["dataset_id"]: r["count"] for r in index.datasets()},
                         {"steel_alloy": 1, "general_materials": 1, "csd_mof_2021": 0})
        self.assertEqual(index.list("steel_alloy", {"relative_path": "not-registered.cif"}), [])
        with self.assertRaises(catalog.CatalogError) as absent:
            index.get("steel_alloy", "not-registered")
        self.assertEqual(absent.exception.code, "structure_not_found")

    def test_network_paths_are_rejected_before_filesystem_access(self):
        for value in ("//test-server/share/catalog.sqlite", "https://test.example/catalog.sqlite"):
            with self.subTest(value=value), patch.object(Path, "lstat", side_effect=AssertionError):
                with self.assertRaises(catalog.CatalogError) as invalid:
                    catalog.LocalStructureCatalog(value)
                self.assertEqual(invalid.exception.code, "invalid_local_path")
                with self.assertRaises(catalog.CatalogError):
                    catalog.create_catalog(value, [])
                with self.assertRaises(catalog.CatalogError):
                    catalog.build_catalog(value, self.db)
                with self.assertRaises(catalog.CatalogError):
                    catalog.register_entries(value, [])

    def test_failed_build_and_existing_output_preserved(self):
        with self.assertRaises(catalog.CatalogError):
            catalog.create_catalog(self.db, [entry("one", "entry.cif"), entry("one", "other.cif")])
        self.assertFalse(self.db.exists())
        with self.assertRaises(catalog.CatalogError):
            catalog.create_catalog(self.db, [entry("one", "Entry.cif"), entry("two", "entry.cif")])
        self.assertFalse(self.db.exists())
        catalog.create_catalog(self.db, [entry("one", "entry.cif")])
        original = self.db.read_bytes()
        with self.assertRaises(catalog.CatalogError) as conflict:
            catalog.create_catalog(self.db, [entry("two", "different.cif")])
        self.assertEqual(conflict.exception.code, "output_exists")
        self.assertEqual(self.db.read_bytes(), original)

    def test_pins_members_and_rejects_restricted_container_alias(self):
        restricted = entry("secret", "source.zip!/nested/one.cif", "csd_mof_2021",
                           archive_sha256=digest("archive"))
        alias = entry("alias", "different.zip!/nested/two.cif", archive_sha256=digest("archive"))
        with self.assertRaises(catalog.CatalogError) as confused:
            catalog.create_catalog(self.db, [alias, restricted])
        self.assertEqual(confused.exception.code, "policy_mismatch")
        self.assertNotIn("one.cif", str(confused.exception))
        with self.assertRaises(catalog.CatalogError):
            catalog.create_catalog(self.db, [dict(restricted, archive_sha256=None)])
        index = catalog.create_catalog(self.db, [restricted])
        record = index.lookup("csd_mof_2021", "source.zip!/nested/one.cif")
        self.assertEqual(record["archive_path"], "source.zip")
        self.assertEqual(record["archive_member"], "nested/one.cif")
        self.assertEqual(record["archive_sha256"], restricted["archive_sha256"])
        self.assertEqual(record["access_policy"], "local_only_restricted")

    def test_unsafe_paths_and_policy_downgrade(self):
        for locator in ("../one.cif", "/one.cif", "C:/one.cif", "aux.cif",
                        "src.zip!/nested/../one.cif", "src.zip!/member.cif!/second.cif"):
            with self.subTest(locator=locator), self.assertRaises(catalog.CatalogError):
                catalog.create_catalog(self.db, [entry("test", locator)])
        row = entry("test", "one.cif", "csd_mof_2021", access_policy="local_only")
        with self.assertRaises(catalog.CatalogError):
            catalog.create_catalog(self.db, [row])

    def test_append_with_atomic_rollback_and_no_restricted_shadows(self):
        restricted = entry("secret", "source.zip!/nested/one.cif", "csd_mof_2021",
                           archive_sha256=digest("archive"))
        index = catalog.create_catalog(self.db, [entry("first", "file.cif"), restricted])
        newest = entry("latest", "second.extxyz", fmt="extxyz")
        self.assertEqual(catalog.register_entries(self.db, [newest]), 1)
        before = index.list("steel_alloy")
        extra = entry("tentative", "third.poscar", fmt="poscar")
        alias = entry("different-id", "SECOND.extxyz", fmt="extxyz")
        with self.assertRaises(catalog.CatalogError):
            catalog.register_entries(self.db, [extra, alias])
        self.assertEqual(index.list("steel_alloy"), before)
        self.assertEqual(next(d["count"] for d in index.datasets() if d["dataset_id"] == "steel_alloy"), 2)
        for extra in (dict(newest, source="unknown"), dict(restricted, relative_path="local.cif"),
                      dict(newest, sha256=restricted["sha256"]),
                      dict(newest, sha256=restricted["archive_sha256"])):
            with self.assertRaises(catalog.CatalogError):
                catalog.register_entries(self.db, [extra])
        self.assertEqual(index.list("steel_alloy"), before)


class AuditImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.audit = self.root / "audit"
        self.raw = self.root / "source"
        self.raw.mkdir()
        self.db = self.root / "index.sqlite"
        self.config = self.root / "config.json"
        self.assets = audit_fixture(self.audit)

    def test_audit_identity_policy_and_parser_metadata(self):
        index = catalog.build_catalog(self.audit, self.db)
        steel = index.lookup("steel_alloy", self.assets[0][2])
        self.assertEqual(steel["audit_dataset_id"], "STEEL_ALLOY")
        self.assertEqual(steel["file_size"], 100)
        self.assertEqual(steel["parser_versions"]["ase"], "2.0")
        self.assertEqual(steel["parser_status"]["pymatgen"], "ok")
        self.assertEqual(steel["validation_status"], "both")
        self.assertEqual(steel["comparison_status"], "agree")
        self.assertEqual(steel["occupancy_summary"]["partial_occupancy_sites"], 1)
        self.assertEqual(steel["candidate_symmetry"]["spg_0p001A"], 229)
        self.assertEqual(steel["space_group_declaration"], "unknown")
        self.assertEqual(steel["lattice_summary"]["pymatgen"][0]["lengths_angstrom"], [3, 3, 3])
        self.assertEqual(steel["composition"], "unknown")
        self.assertEqual(steel["site_count"], 2)
        relation, = steel["related_structures"]
        self.assertEqual(relation["dataset_id"], "general_materials")
        self.assertEqual(relation["result"], "near_structure_candidate")
        restricted = index.lookup("csd_mof_2021", self.assets[2][2])
        self.assertEqual(restricted["archive_sha256"], digest("restricted.zip"))
        self.assertEqual(restricted["composition"], "unknown")
        self.assertEqual(restricted["lattice_summary"], "unknown")
        self.assertEqual(restricted["related_structures"], "unknown")

    def test_rejects_checksum_license_and_crossjoin_disagreements(self):
        policy = self.audit / "CSD-LICENSE-AND-AI-POLICY.md"
        original = policy.read_text(encoding="utf-8")
        policy.write_text("Corrupted policy", encoding="utf-8")
        with self.assertRaisesRegex(catalog.CatalogError, "checksum"):
            catalog.build_catalog(self.audit, self.db)
        write_manifest(self.audit)
        with self.assertRaisesRegex(catalog.CatalogError, "license or archive evidence"):
            catalog.build_catalog(self.audit, self.db)
        policy.write_text(original, encoding="utf-8")
        comparison = self.audit / "PARSER-COMPARISON.csv"
        comparison.write_text(comparison.read_text(encoding="utf-8").replace(
            digest(self.assets[0][2]), digest("unrelated bytes")), encoding="utf-8")
        write_manifest(self.audit)
        with self.assertRaisesRegex(catalog.CatalogError, "Parser evidence disagrees"):
            catalog.build_catalog(self.audit, self.db)
        self.assertFalse(self.db.exists())

    def test_cli_configuration_defaults_and_never_overwrites(self):
        cli = ["--root", str(self.raw), "--audit-dir", str(self.audit), "--catalog", str(self.db),
               "--config", str(self.config)]
        binary = self.root / "fake-unrar.exe"
        binary.write_bytes(b"Synthetic executable name")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(catalog.main(cli + ["--unrar", str(binary)]), 0)
        config = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(config["catalog_location"], str(self.db))
        self.assertEqual(config["unrar_path"], str(binary))
        self.assertFalse(config["datasets"]["csd_mof_2021"]["local_processing_enabled"])
        self.assertEqual(config["datasets"]["steel_alloy"]["root"], str(self.raw))
        self.assertEqual(config["datasets"]["general_materials"]["access_policy"], "local_only")
        self.assertEqual(sum(x["count"] for x in json.loads(output.getvalue())["datasets"]), 3)
        self.assertNotIn(self.assets[2][2], output.getvalue())
        original = self.config.read_bytes(), self.db.read_bytes()
        with redirect_stderr(io.StringIO()):
            self.assertEqual(catalog.main(cli), 1)
        self.assertEqual((self.config.read_bytes(), self.db.read_bytes()), original)

    def test_catalog_and_config_writes_reject_any_git_worktree(self):
        for marker_type in ("file", "directory"):
            worktree = self.root / marker_type / "unrelated-worktree"
            worktree.mkdir(parents=True)
            marker = worktree / ".git"
            if marker_type == "file":
                marker.write_text("Synthetic Git marker", encoding="utf-8")
            else:
                marker.mkdir()
            nested = worktree / "private" / "catalog.sqlite"
            with self.assertRaises(catalog.CatalogError) as denied:
                catalog.build_catalog(self.audit, nested)
            self.assertEqual(denied.exception.code, "invalid_output")
            self.assertFalse(nested.parent.exists())
            with self.assertRaises(catalog.CatalogError):
                catalog.initialize_configuration(self.raw, self.audit, self.db, worktree / "config.json")
            self.assertFalse(self.db.exists())
            nested.parent.mkdir()
            index = catalog.create_catalog(self.db, [])
            original = index.path.read_bytes()
            nested.write_bytes(original)
            self.db.unlink()
            with self.assertRaises(catalog.CatalogError):
                catalog.register_entries(nested, [entry("add", "new.cif")])
            self.assertEqual(nested.read_bytes(), original)

    def test_config_publish_race_does_not_leave_a_new_catalog(self):
        publish = catalog._publish

        def race(staged, destination):
            if destination == self.config:
                self.config.write_text("Other configuration", encoding="utf-8")
            return publish(staged, destination)

        with patch.object(catalog, "_publish", side_effect=race):
            with self.assertRaises(catalog.CatalogError):
                catalog.initialize_configuration(self.raw, self.audit, self.db, self.config)
        self.assertFalse(self.db.exists())
        self.assertEqual(self.config.read_text(encoding="utf-8"), "Other configuration")
        self.assertFalse(list(self.root.glob(".structure-catalog-*")))


if __name__ == "__main__":
    unittest.main()
