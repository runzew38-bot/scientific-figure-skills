"""Build and query a private catalog from an M3.5.1 local structure audit."""

import argparse
from collections import Counter
from collections.abc import Mapping
from contextlib import closing, contextmanager
import csv
import hashlib
from io import StringIO
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unicodedata

from local_structure_source import SourceValidationError, local_path


UNKNOWN = "unknown"
DATASET_POLICIES = {
    "steel_alloy": "local_only",
    "general_materials": "local_only",
    "csd_mof_2021": "local_only_restricted",
}
RESTRICTED = "csd_mof_2021"
AUDIT_DATASETS = {
    "STEEL_ALLOY": ("steel_alloy", "STEEL-ALLOY"),
    "GENERAL_MATERIALS": ("general_materials", "GENERAL-MATERIALS"),
    "CSD_MOF_2021": (RESTRICTED, "MOF"),
}
AUDIT_ACCESS = "local_only_no_egress"
VALIDATION = "STRUCTURE-VALIDATION.csv"
COMPARISON = "PARSER-COMPARISON.csv"
CSD_POLICY = "CSD-LICENSE-AND-AI-POLICY.md"
METHOD = "work/professional-method.json"
PERSONAL_METADATA = "PERSONAL-STRUCTURE-METADATA.jsonl"
CANDIDATES = "DUPLICATE-CANDIDATES.csv"
CATALOG_APPLICATION = 0x4C534331
CATALOG_VERSION = 1
SHA256 = re.compile(r"[0-9a-f]{64}")
WINDOWS_DEVICE = re.compile(r"(?i:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])")
FILTERS = {
    "structure_id", "relative_path", "original_filename", "sha256", "file_format",
    "source", "license", "access_policy", "parse_status", "comparison_status",
    "validation_status",
}
ENTRY_DEFAULTS = {
    "source": UNKNOWN,
    "license": UNKNOWN,
    "composition": UNKNOWN,
    "lattice_summary": UNKNOWN,
    "space_group_declaration": UNKNOWN,
    "site_count": UNKNOWN,
    "occupancy_summary": UNKNOWN,
    "parser_versions": UNKNOWN,
    "parser_status": UNKNOWN,
    "parse_status": UNKNOWN,
    "comparison_status": UNKNOWN,
    "validation_status": UNKNOWN,
    "related_structures": UNKNOWN,
}


class CatalogError(ValueError):
    """Catalog errors intentionally omit locators, IDs and source contents."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _require(condition, code, message):
    if not condition:
        raise CatalogError(code, message)


def _audit_check(condition, message):
    _require(condition, "audit_inconsistent", message)


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def _digest(value):
    return isinstance(value, str) and bool(SHA256.fullmatch(value))


def _dataset(dataset_id):
    _require(isinstance(dataset_id, str) and dataset_id in DATASET_POLICIES,
             "unknown_dataset", "Unregistered dataset")


def _relative(path):
    invalid = ':"<>|?*!\\'
    _require(_text(path) and not any(c in path for c in invalid),
             "invalid_locator", "Expected a portable relative source path")
    parts = path.split("/")
    _require(all(part and not part.endswith((".", " ")) and
                 not WINDOWS_DEVICE.fullmatch(part.split(".", 1)[0]) for part in parts),
             "invalid_locator", "Unsafe path component")
    return path


def _locator(path):
    _require(isinstance(path, str), "invalid_locator", "Expected a source locator")
    base, sep, member = path.partition("!/")
    _relative(base)
    if not sep:
        return None, None
    _relative(member)
    _require(Path(base).suffix.lower() in {".rar", ".zip"},
             "invalid_locator", "Unsupported archive type")
    return base, member


def _locator_key(locator):
    return unicodedata.normalize("NFC", locator).casefold()


def _size(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        value = int(value)
    _require(type(value) is int and value >= 0,
             "invalid_record", "Expected a nonnegative byte size or count")
    return value


def _entry(entry):
    _require(isinstance(entry, Mapping), "invalid_record", "Expected a structure record")
    record = dict(ENTRY_DEFAULTS, **entry)
    dataset_id = record.get("dataset_id")
    _dataset(dataset_id)
    digest = record.get("sha256")
    _require(_text(record.get("structure_id")) and _digest(digest),
             "invalid_record", "Expected a structure ID and full SHA-256")
    revision = f"sha256:{digest}"
    _require(record.setdefault("revision", revision) == revision,
             "invalid_record", "Structure revision disagrees with SHA-256")
    policy = DATASET_POLICIES[dataset_id]
    _require(record.setdefault("access_policy", policy) == policy,
             "policy_mismatch", "Structure access policy disagrees with dataset policy")
    path = record.get("relative_path")
    archive, member = _locator(path)
    for key, value in (("archive_path", archive), ("archive_member", member)):
        _require(record.setdefault(key, value) == value,
                 "invalid_record", "Archive fields disagree with the source locator")
    archive_digest = record.setdefault("archive_sha256", None)
    _require(_digest(archive_digest) if archive else archive_digest is None,
             "invalid_record", "Archive member requires a pinned archive SHA-256")
    filename = path.rsplit("/", 1)[-1]
    _require(record.setdefault("original_filename", filename) == filename,
             "invalid_record", "Original filename disagrees with the source locator")
    _require(record.get("file_format") in ("cif", "xsd", "poscar", "xyz", "extxyz"),
             "invalid_record", "Unsupported catalog structure format")
    record["file_size"] = _size(record.get("file_size"))
    _require(_text(record["source"]) and _text(record["license"]),
             "invalid_record", "Missing source or license status")
    return record


def _encode(obj):
    try:
        return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, OverflowError):
        raise CatalogError("invalid_record", "Catalog data must be finite JSON") from None


def _validate_archive_assignments(records, restricted_digests=()):
    digests = set(restricted_digests)
    archives = {}
    for record in records:
        if record["archive_path"] is None:
            continue
        locator = record["dataset_id"], _locator_key(record["archive_path"])
        digest = record["archive_sha256"]
        _require(archives.setdefault(locator, digest) == digest,
                 "invalid_record", "A catalog archive has conflicting identities")
        if record["dataset_id"] == RESTRICTED:
            digests.add(digest)
    for record in records:
        _require(record["dataset_id"] == RESTRICTED or
                 (record["archive_sha256"] not in digests and record["sha256"] not in digests),
                 "policy_mismatch", "A restricted archive cannot be used as a personal asset")
    restricted_asset_digests = {r["sha256"] for r in records if r["dataset_id"] == RESTRICTED}
    _require(all(r["dataset_id"] == RESTRICTED or r["sha256"] not in restricted_asset_digests
                 for r in records),
             "policy_mismatch", "A restricted structure cannot be assigned to a personal dataset")
    return digests


def _temp_output(destination):
    fd, name = tempfile.mkstemp(prefix=".structure-catalog-", dir=destination.parent)
    os.close(fd)
    return Path(name)


def _local(value):
    try:
        return local_path(value)
    except SourceValidationError as exc:
        raise CatalogError("invalid_local_path", str(exc)) from None


def _external_path(path):
    local = _local(path)
    skill_root = Path(__file__).absolute().parents[1]
    _require(not local.is_relative_to(skill_root), "invalid_output",
             "Select outputs outside the code workspace")
    for parent in local.parents:
        try:
            (parent / ".git").lstat()
        except FileNotFoundError:
            continue
        raise CatalogError("invalid_output", "Select outputs outside Git worktrees")
    return local


def _output(path):
    destination = _external_path(path)
    _require(not destination.exists(), "output_exists", "An output already exists")
    return destination


def _publish(staged, destination):
    # Creating a hard link is atomic and fails if another process provisioned this name.
    try:
        os.link(staged, destination)
    except FileExistsError:
        raise CatalogError("output_exists", "An output already exists") from None
    except OSError:
        raise CatalogError("output_unavailable", "Cannot publish an atomic local output") from None


def _stage_database(destination, records, profiles, restricted):
    counts = Counter(r["dataset_id"] for r in records)
    staged = _temp_output(destination)
    try:
        with closing(sqlite3.connect(staged, isolation_level=None)) as db:
            db.executescript(f"""
                PRAGMA application_id = {CATALOG_APPLICATION};
                PRAGMA user_version = {CATALOG_VERSION};
                PRAGMA foreign_keys = ON;
                BEGIN IMMEDIATE;
                CREATE TABLE datasets (dataset_id TEXT PRIMARY KEY, document TEXT NOT NULL);
                CREATE TABLE structures (
                    dataset_id TEXT NOT NULL REFERENCES datasets(dataset_id),
                    structure_id TEXT NOT NULL,
                    locator_key TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    document TEXT NOT NULL,
                    PRIMARY KEY (dataset_id, structure_id),
                    UNIQUE (dataset_id, locator_key)
                );
                CREATE INDEX structures_dataset_hash ON structures(dataset_id, sha256);
                CREATE TABLE restricted_archives (sha256 TEXT PRIMARY KEY);
            """)
            for dataset_id, policy in DATASET_POLICIES.items():
                profile = dict(profiles.get(dataset_id, {}), dataset_id=dataset_id,
                               access_policy=policy, count=counts[dataset_id])
                db.execute("INSERT INTO datasets VALUES (?, ?)", (dataset_id, _encode(profile)))
            _insert_records(db, records)
            db.executemany("INSERT INTO restricted_archives VALUES (?)", ((v,) for v in restricted))
            db.execute("COMMIT")
    except BaseException as exc:
        staged.unlink(missing_ok=True)
        if isinstance(exc, sqlite3.IntegrityError):
            raise CatalogError("duplicate_identity", "Repeated structure ID or source locator") from None
        if isinstance(exc, sqlite3.Error):
            raise CatalogError("output_unavailable", "Could not create a local SQLite catalog") from None
        raise
    return staged


def _create(catalog_path, records, profiles, restricted):
    destination = _output(catalog_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = _stage_database(destination, records, profiles, restricted)
    try:
        _publish(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
    return LocalStructureCatalog(destination)


def create_catalog(catalog_path, entries):
    """Create a new local catalog from curated, explicitly assigned records."""
    records = [_entry(r) for r in entries]
    restricted = _validate_archive_assignments(records)
    return _create(catalog_path, records, {}, restricted)


class LocalStructureCatalog:
    """Read-only private index. Authorize disclosure before calling from a consumer."""

    def __init__(self, path):
        self.path = _local(path)

    @contextmanager
    def _open(self, mode="ro"):
        uri = f"{_local(self.path).as_uri()}?mode={mode}"
        try:
            db = sqlite3.connect(uri, uri=True, isolation_level=None)
            try:
                app_id = db.execute("PRAGMA application_id").fetchone()[0]
                version = db.execute("PRAGMA user_version").fetchone()[0]
                _require((app_id, version) == (CATALOG_APPLICATION, CATALOG_VERSION),
                         "invalid_catalog", "Unrecognized local catalog format")
                yield db
            finally:
                db.close()
        except sqlite3.IntegrityError:
            raise CatalogError("duplicate_identity", "Repeated structure ID or source locator") from None
        except (sqlite3.Error, json.JSONDecodeError):
            raise CatalogError("catalog_unavailable", "Could not read the local catalog") from None

    def get(self, dataset_id, structure_id):
        _dataset(dataset_id)
        _require(_text(structure_id), "invalid_record", "Expected a structure ID")
        with self._open() as db:
            row = db.execute("SELECT document FROM structures WHERE dataset_id=? AND structure_id=?",
                             (dataset_id, structure_id)).fetchone()
            _require(row is not None, "structure_not_found", "No structure for the selected dataset and ID")
            return json.loads(row[0])

    def lookup(self, dataset_id, relative_path):
        records = self.list(dataset_id, {"relative_path": relative_path})
        _require(bool(records), "structure_not_found", "No structure for the selected dataset and locator")
        return records[0]

    def list(self, dataset_id, filters=None):
        _dataset(dataset_id)
        if filters is None:
            filters = {}
        _require(isinstance(filters, Mapping) and set(filters) <= FILTERS and
                 all(_text(v) for v in filters.values()), "invalid_filter", "Unknown or invalid catalog filter")
        sql = "SELECT document FROM structures WHERE dataset_id=?"
        args = [dataset_id]
        if "relative_path" in filters:
            locator = filters["relative_path"]
            _locator(locator)
            sql += " AND locator_key=?"
            args.append(_locator_key(locator))
        if "sha256" in filters:
            _require(_digest(filters["sha256"]), "invalid_filter", "Expected a full SHA-256")
            sql += " AND sha256=?"
            args.append(filters["sha256"])
        if "structure_id" in filters:
            sql += " AND structure_id=?"
            args.append(filters["structure_id"])
        with self._open() as db:
            results = (json.loads(row[0]) for row in db.execute(sql + " ORDER BY structure_id", args))
            return [r for r in results if all(r[k] == v for k, v in filters.items())]

    def datasets(self):
        with self._open() as db:
            profiles = (json.loads(row[0]) for row in db.execute(
                "SELECT document FROM datasets ORDER BY dataset_id"))
            return [{k: profile[k] for k in ("dataset_id", "count", "access_policy")}
                    for profile in profiles]



class _Audit:
    def __init__(self, directory):
        self.directory = _local(directory)
        self.manifest = {}
        try:
            manifest = _local(self.directory / "SHA256-MANIFEST.txt").read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            raise CatalogError("audit_unavailable", "Cannot read the audit SHA-256 manifest") from None
        for line in manifest.splitlines():
            pair = line.split(maxsplit=1)
            _audit_check(len(pair) == 2 and _digest(pair[0]), "Malformed audit SHA-256 manifest")
            digest, name = pair
            name = _relative(name)
            _audit_check(name not in self.manifest, "Repeated audit manifest entry")
            self.manifest[name] = digest

    def read(self, name):
        _audit_check(name in self.manifest, f"Missing audit checksum entry for {name}")
        try:
            path = _local(self.directory / name)
            _audit_check(path.is_relative_to(self.directory), "An audit artifact resolves outside its directory")
            data = path.read_bytes()
            _audit_check(hashlib.sha256(data).hexdigest() == self.manifest[name],
                         f"Audit checksum mismatch for {name}")
            return data.decode("utf-8-sig")
        except (OSError, UnicodeError):
            raise CatalogError("audit_unavailable", f"Cannot read audit artifact {name}") from None

    def json(self, name):
        try:
            return json.loads(self.read(name))
        except (json.JSONDecodeError, RecursionError):
            raise CatalogError("audit_inconsistent", f"Malformed audit JSON in {name}") from None

    def csv(self, name, fields):
        reader = csv.DictReader(StringIO(self.read(name), newline=""), strict=True)
        try:
            headers = reader.fieldnames
            _audit_check(headers and len(headers) == len(set(headers)) and set(fields) <= set(headers),
                         f"Missing or duplicate audit columns in {name}")
            rows = list(reader)
        except csv.Error:
            raise CatalogError("audit_inconsistent", f"Malformed audit CSV in {name}") from None
        _audit_check(all(None not in r and None not in r.values() for r in rows),
                     f"Malformed audit row width in {name}")
        return rows


COMPLETE_FIELDS = (
    "relative_path", "filename", "extension", "file_size", "sha256", "file_type",
    "dataset_id", "inventory_status", "scope", "source", "license", "access_policy",
)
LIST_FIELDS = COMPLETE_FIELDS + ("structure_id", "revision", "access_policy_id",
                                 "validation_report", "validation_status")
JOIN_FIELDS = ("path_id", "dataset_id", "sha256", "format", "relative_path", "policy_id",
               "pmg_status", "ase_status", "pmg_models", "ase_models")
OCCUPANCY_COUNTS = ("nonpositive_occupancy", "overoccupied_sites", "partial_occupancy_sites",
                    "mixed_sites", "dummy_sites")


def _profiles(audit):
    profiles = {}
    specs = audit.json("DATASET-PROFILES.json")
    _audit_check(isinstance(specs, list) and len(specs) == len(AUDIT_DATASETS),
                 "Expected three authoritative audit dataset profiles")
    for profile in specs:
        _audit_check(isinstance(profile, dict), "Malformed audit dataset profile")
        key = profile.get("dataset_id")
        _audit_check(isinstance(key, str) and key in AUDIT_DATASETS and key not in profiles,
                     "Missing, duplicate or unknown audit dataset ID")
        dataset_id, stem = AUDIT_DATASETS[key]
        rights = "archive_notice_verified" if dataset_id == RESTRICTED else "upstream_rights_unknown"
        expected = {
            "file_manifest": f"{stem}-INVENTORY.csv",
            "validation_report": f"{stem}-VALIDATION.json",
            "rights_status": rights,
        }
        _audit_check(all(profile.get(k) == v for k, v in expected.items()) and
                     all(profile.get(k) is True for k in
                         ("allow_local_inventory", "allow_local_deterministic_parse")) and
                     all(profile.get(k) is False for k in ("external_api", "cloud_ai", "public_git")),
                     "Audit dataset profile disagrees with the local access policy")
        _audit_check(all(_text(profile.get(k)) for k in ("access_policy_id", "source", "license")),
                     "Missing dataset provenance or policy")
        license_key = re.sub(r"[^a-z0-9]", "", profile["license"].lower())
        _audit_check(("ccbyncsa40" in license_key if dataset_id == RESTRICTED else
                      profile["license"] == UNKNOWN), "Audit dataset license evidence disagrees")
        profiles[key] = profile
    return profiles


def _complete_inventory(audit, policy_text):
    rows = audit.csv("COMPLETE-FILE-INVENTORY.csv", COMPLETE_FIELDS)
    complete = {}
    archives = {}
    restricted = set()
    for row in rows:
        path = row["relative_path"]
        key = _locator_key(path)
        archive, _ = _locator(path)
        _audit_check(key not in complete and _digest(row["sha256"]) and
                     row["access_policy"] == AUDIT_ACCESS and row["inventory_status"] == "read_and_hashed",
                     "Repeated locator, unverified bytes or incompatible policy in the complete inventory")
        _audit_check(row["scope"] == ("archive_member" if archive else "filesystem"),
                     "Complete inventory scope disagrees with locator")
        _size(row["file_size"])
        complete[key] = row
        if row["dataset_id"] == "container":
            _audit_check(not archive and row["file_type"] == "archive",
                         "Archive container is not a physical archive")
            archives[path] = row["sha256"]
        if row["dataset_id"] == "CSD_MOF_2021":
            _audit_check(archive is not None, "Restricted audited material must name its container")
            restricted.add(archive)
    checks = audit.json("inventory-checks.json")
    _audit_check(isinstance(checks, dict) and checks.get("archive_hashes") == archives,
                 "Complete inventory archive hashes disagree with the audit checks")
    license_key = re.sub(r"[^a-z0-9]", "", policy_text.lower())
    _audit_check("ccbyncsa40" in license_key and restricted and
                 all(p in policy_text and archives.get(p, "") and archives[p] in policy_text
                     for p in restricted), "CSD policy lacks matching license or archive evidence")
    return complete, archives, {archives[p] for p in restricted}


def _by_path(rows, field, description):
    indexed = {}
    for row in rows:
        path = row[field]
        _audit_check(path not in indexed, f"Repeated locator in {description}")
        indexed[path] = row
    return indexed


def _listed_entries(audit, profiles, complete, archives):
    records = {}
    for audit_id, profile in profiles.items():
        dataset_id = AUDIT_DATASETS[audit_id][0]
        inventory = profile["file_manifest"]
        rows = audit.csv(inventory, LIST_FIELDS)
        report = audit.json(profile["validation_report"])
        _audit_check(isinstance(report, dict) and _size(profile.get("count")) == len(rows) and
                     report.get("dataset_id") == audit_id and report.get("members") == len(rows) and
                     report.get("attempt_records") == len(rows) and report.get("not_run") == 0 and
                     report.get("source_validation_file") == VALIDATION and
                     report.get("comparison_file") == COMPARISON,
                     "Per-dataset audit count or validation report disagrees")
        for row in rows:
            path = row["relative_path"]
            full = complete.get(_locator_key(path), {})
            _audit_check(path not in records and all(full.get(k) == row[k] for k in COMPLETE_FIELDS),
                         "Dataset inventory diverges from the complete inventory")
            _audit_check(row["dataset_id"] == audit_id and
                         all(row[k] == profile[k] for k in ("source", "license", "access_policy_id",
                                                            "validation_report")),
                         "Inventory dataset or authority disagrees with its profile")
            archive, _ = _locator(path)
            _audit_check(archive is None or archive in archives, "Missing audited archive identity")
            records[path] = _entry({
                "dataset_id": dataset_id,
                "structure_id": row["structure_id"],
                "revision": row["revision"],
                "relative_path": path,
                "original_filename": row["filename"],
                "archive_sha256": archives.get(archive),
                "sha256": row["sha256"],
                "file_size": row["file_size"],
                "file_format": row["extension"].lstrip(".").lower(),
                "source": row["source"],
                "license": row["license"],
                "audit_dataset_id": audit_id,
                "audit_access_policy": row["access_policy"],
                "audit_access_policy_id": row["access_policy_id"],
                "rights_status": profile["rights_status"],
                "validation_status": row["validation_status"],
                "audit_inventory": inventory,
                "audit_validation_report": row["validation_report"],
            })
    expected = {r["relative_path"] for r in complete.values()
                if r["dataset_id"] in AUDIT_DATASETS and
                r["file_type"] in {"crystal_structure_file", "XSD_document"}}
    _audit_check(records.keys() == expected, "Dataset lists do not cover the audited structure assets")
    return records


def _validation(audit, records):
    validation = _by_path(audit.csv(VALIDATION, JOIN_FIELDS + (
        "parse_status", "nsites", "model_source", "finite_occupancy", "validation_flags",
        "spglib_status", "spg_0p001A", "spg_0p01A",
    ) + OCCUPANCY_COUNTS), "path_id", VALIDATION)
    comparison = _by_path(audit.csv(COMPARISON, JOIN_FIELDS + (
        "comparison_status", "pmg_sites", "ase_sites", "cell_metric_equal",
        "site_count_equal", "elements_equal", "occupancy_composition_equal",
        "species_and_coordinates_equal",
    )), "path_id", COMPARISON)
    methods = audit.json(METHOD)
    methods = methods if isinstance(methods, dict) else {}
    software = methods.get("software")
    _audit_check(isinstance(software, dict) and _text(methods.get("policy_id")) and
                 all(_text(software.get(k)) for k in ("ase", "pymatgen", "spglib")),
                 "Missing audit parser versions or validation policy")
    _audit_check(records.keys() == validation.keys() == comparison.keys(),
                 "Parser evidence does not cover the dataset inventory")
    for path, record in records.items():
        v = validation[path]
        c = comparison[path]
        _audit_check(all(v[k] == c[k] for k in JOIN_FIELDS) and
                     v["dataset_id"] == record["audit_dataset_id"] and v["sha256"] == record["sha256"] and
                     v["format"] == record["file_format"] and v["policy_id"] == methods["policy_id"] and
                     v["parse_status"] == record["validation_status"],
                     "Parser evidence disagrees with dataset identity, source bytes, format or validation")
        expected_path = record["archive_member"] or record["relative_path"]
        _audit_check(v["relative_path"] == expected_path,
                     "Parser evidence refers to a different archive member or file")
        site_count = _size(v["nsites"]) if v["nsites"] else UNKNOWN
        occupancy = UNKNOWN
        if v["finite_occupancy"]:
            _audit_check(v["finite_occupancy"] in ("0", "1"), "Invalid occupancy finiteness status")
            occupancy = {k: _size(v[k]) if v[k] else UNKNOWN for k in OCCUPANCY_COUNTS}
            occupancy.update(finite_occupancy=v["finite_occupancy"] == "1",
                             model_source=v["model_source"] or UNKNOWN)
        candidates = {k: _size(v[k]) for k in ("spg_0p001A", "spg_0p01A") if v[k]}
        record.update(
            site_count=site_count, site_count_source=v["model_source"] or UNKNOWN,
            occupancy_summary=occupancy, parse_status=v["parse_status"],
            parser_versions={k: software[k] for k in ("ase", "pymatgen", "spglib")},
            parser_status={"pymatgen": v["pmg_status"] or UNKNOWN, "ase": v["ase_status"] or UNKNOWN,
                           "spglib": v["spglib_status"] or UNKNOWN},
            validation_flags=v["validation_flags"] or UNKNOWN,
            validation_policy_id=v["policy_id"],
            comparison_status=c["comparison_status"] or UNKNOWN,
            parser_comparison={k: c[k] or UNKNOWN for k in (
                "pmg_sites", "ase_sites", "cell_metric_equal", "site_count_equal",
                "elements_equal", "occupancy_composition_equal", "species_and_coordinates_equal",
            )},
            candidate_symmetry=candidates or UNKNOWN,
        )


def _personal_metadata(audit, records):
    expected = {path for path, r in records.items() if r["dataset_id"] != RESTRICTED}
    seen = set()
    for line in audit.read(PERSONAL_METADATA).splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            raise CatalogError("audit_inconsistent", "Malformed personal metadata JSON line") from None
        path = item.get("path_id") if isinstance(item, dict) else None
        _audit_check(isinstance(path, str) and path in expected and path not in seen,
                     "Unexpected or repeated personal metadata locator")
        seen.add(path)
        record = records[path]
        file_format = item.get("format")
        _audit_check(item.get("sha256") == record["sha256"] and isinstance(file_format, str)
                     and file_format.removeprefix(".").lower() == record["file_format"],
                     "Personal structural metadata disagrees with source identity or format")
        tags = item.get("input_declarations_by_block")
        if isinstance(tags, list):
            record["input_declaration_tags_by_block"] = tags
        cells = {}
        counts = {}
        for backend, count_field in (("pymatgen", "occupancy_weighted_element_count"),
                                     ("ase", "parsed_element_count")):
            models = item.get(f"{backend}_models", [])
            _audit_check(isinstance(models, list), "Malformed personal parser model reports")
            for model in models:
                _audit_check(isinstance(model, dict), "Malformed personal model evidence")
                lengths = model.get("lattice_lengths_angstrom")
                angles = model.get("lattice_angles_degrees")
                _audit_check(all(isinstance(x, list) and len(x) == 3 and
                                 all(type(v) in (int, float) and math.isfinite(v) for v in x)
                                 for x in (lengths, angles)), "Malformed personal lattice evidence")
                cells.setdefault(backend, []).append({
                    "lengths_angstrom": lengths, "angles_degrees": angles,
                    "site_count": _size(model.get("site_count")),
                })
                counts.setdefault(backend, []).append({
                    count_field: _size(model[count_field]) if model.get(count_field) is not None else UNKNOWN,
                })
        record.update(lattice_summary=cells or UNKNOWN, composition_summary=counts or UNKNOWN)
    _audit_check(seen == expected, "Personal metadata does not cover the audited personal structures")


def _related(audit, records):
    fields = ("row_kind", "scope", "dataset_a", "file_a", "sha256_a", "dataset_b", "file_b",
              "sha256_b", "result", "model_result", "method", "p1_model_outcome")
    pairs = set()
    for row in audit.csv(CANDIDATES, fields):
        a = records.get(row["file_a"], {})
        _audit_check(a and row["dataset_a"] == a["audit_dataset_id"] and row["sha256_a"] == a["sha256"],
                     "Candidate evidence disagrees with its first source identity")
        if row["row_kind"] == "file_coverage_exception":
            _audit_check(not row["file_b"] and "related_structure_coverage" not in a,
                         "Invalid candidate coverage exception")
            a["related_structure_coverage"] = {"status": row["result"], "method": row["method"]}
            continue
        b = records.get(row["file_b"], {})
        key = frozenset((row["file_a"], row["file_b"]))
        _audit_check(row["row_kind"] == "candidate_pair" and b and a is not b and key not in pairs and
                     row["dataset_b"] == b["audit_dataset_id"] and row["sha256_b"] == b["sha256"] and
                     ((a["dataset_id"] == RESTRICTED) == (b["dataset_id"] == RESTRICTED)),
                     "Invalid candidate pair or mixed disclosure boundary")
        pairs.add(key)
        evidence = {k: row[k] or UNKNOWN for k in
                    ("scope", "result", "model_result", "method", "p1_model_outcome")}
        for source, target in ((a, b), (b, a)):
            if source["related_structures"] == UNKNOWN:
                source["related_structures"] = []
            source["related_structures"].append(dict(evidence, **{k: target[k] for k in
                ("dataset_id", "structure_id", "revision", "sha256")}))


def _read_audit(audit_dir):
    audit = _Audit(audit_dir)
    profiles = _profiles(audit)
    complete, archives, restricted = _complete_inventory(audit, audit.read(CSD_POLICY))
    records = _listed_entries(audit, profiles, complete, archives)
    _validation(audit, records)
    _personal_metadata(audit, records)
    _related(audit, records)
    rows = list(records.values())
    _validate_archive_assignments(rows, restricted)
    summaries = {AUDIT_DATASETS[key][0]: {k: profile[k] for k in (
        "source", "license", "rights_status", "access_policy_id", "file_manifest", "validation_report",
    )} for key, profile in profiles.items()}
    return rows, summaries, restricted


def build_catalog(audit_dir, catalog_path):
    """Verify the M3.5.1 evidence package and publish a new private SQLite index."""
    records, profiles, restricted = _read_audit(audit_dir)
    return _create(catalog_path, records, profiles, restricted)



def register_entries(catalog_path, entries):
    """Atomically append curated personal files, without replacing a registered revision."""
    records = [_entry(r) for r in entries]
    for record in records:
        _require(record["dataset_id"] != RESTRICTED and record["archive_path"] is None and
                 record["source"].strip().casefold() != UNKNOWN and
                 record["related_structures"] == UNKNOWN,
                 "policy_mismatch", "Registration requires a personal standalone file and an explicit source")
    counts = Counter(r["dataset_id"] for r in records)
    with LocalStructureCatalog(_external_path(catalog_path))._open("rw") as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        for record in records:
            digest = record["sha256"]
            conflict = db.execute("""
                SELECT 1 FROM structures WHERE dataset_id=? AND sha256=?
                UNION ALL SELECT 1 FROM restricted_archives WHERE sha256=?
            """, (RESTRICTED, digest, digest)).fetchone()
            _require(conflict is None, "policy_mismatch", "Source matches a registered restricted asset")
        _insert_records(db, records)
        for dataset_id, added in counts.items():
            payload = db.execute("SELECT document FROM datasets WHERE dataset_id=?", (dataset_id,)).fetchone()
            _require(payload is not None, "invalid_catalog", "Missing local dataset configuration")
            summary = json.loads(payload[0])
            summary["count"] += added
            db.execute("UPDATE datasets SET document=? WHERE dataset_id=?", (_encode(summary), dataset_id))
        db.execute("COMMIT")
    return sum(counts.values())


def _insert_records(db, records):
    db.executemany("INSERT INTO structures VALUES (?, ?, ?, ?, ?)", (
        (r["dataset_id"], r["structure_id"], _locator_key(r["relative_path"]), r["sha256"], _encode(r))
        for r in records
    ))


def initialize_configuration(root, audit_dir, catalog_path, config_path, *, unrar_path=None):
    """Create a catalog and external configuration while preserving existing files."""
    root = _local(root)
    audit_dir = _local(audit_dir)
    _require(root.is_dir(), "invalid_root", "Expected an existing source root directory")
    _require(audit_dir.is_dir(), "audit_unavailable", "Expected the expanded audit directory")
    catalog_path, config_path = _output(catalog_path), _output(config_path)
    _require(_locator_key(str(catalog_path)) != _locator_key(str(config_path)),
             "invalid_output", "Catalog and configuration must have distinct paths")
    for path in (catalog_path, config_path):
        _require(not path.is_relative_to(root) and not path.is_relative_to(audit_dir),
                 "invalid_output", "Select outputs outside the source root and audit directory")
    datasets = {key: {"root": str(root), "access_policy": policy}
                for key, policy in DATASET_POLICIES.items()}
    datasets[RESTRICTED]["local_processing_enabled"] = False
    configuration = {"catalog_location": str(catalog_path), "datasets": datasets}
    if unrar_path is not None:
        unrar_path = _local(unrar_path)
        _require(unrar_path.is_file(), "invalid_unrar", "Expected an existing local UnRAR executable")
        configuration["unrar_path"] = str(unrar_path)
    records, profiles, restricted = _read_audit(audit_dir)
    for path in (catalog_path, config_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    staged_database = _stage_database(catalog_path, records, profiles, restricted)
    try:
        staged_config = _temp_output(config_path)
        try:
            with staged_config.open("w", encoding="utf-8") as handle:
                json.dump(configuration, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            _publish(staged_database, catalog_path)
            try:
                _publish(staged_config, config_path)
            except BaseException:
                if catalog_path.exists() and catalog_path.samefile(staged_database):
                    catalog_path.unlink()
                raise
        finally:
            staged_config.unlink(missing_ok=True)
    finally:
        staged_database.unlink(missing_ok=True)
    return LocalStructureCatalog(catalog_path)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", required=True, help="Read-only local structure root")
    cli.add_argument("--audit-dir", required=True, help="Expanded M3.5.1 audit directory")
    cli.add_argument("--catalog", "--catalog-out", required=True, help="New external SQLite catalog")
    cli.add_argument("--config", "--config-out", required=True, help="New external configuration JSON")
    cli.add_argument("--unrar", help="Path to the local UnRAR executable")
    args = cli.parse_args(argv)
    try:
        result = initialize_configuration(args.root, args.audit_dir, args.catalog, args.config,
                                          unrar_path=args.unrar)
        print(_encode({"datasets": [{"dataset_id": x["dataset_id"], "count": x["count"]}
                                   for x in result.datasets()]}))
    except CatalogError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except OSError:
        print("output_unavailable: Could not initialize the local catalog or configuration", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
