"""Read one explicitly selected local asset through the existing crystal adapter."""
from collections import Counter
import json
import math
from pathlib import Path

import backend_adapters
import crystal_structure
from interface_adapter import digest
from local_structure_catalog import DATASET_POLICIES, LocalStructureCatalog
from local_structure_source import local_path, verified_source


FORMATS = {"ase": {"cif", "poscar", "xyz", "extxyz"}, "pymatgen": {"cif", "poscar"}}
REFERENCE_FIELDS = ("dataset_id", "structure_id", "revision", "sha256", "relative_path",
                    "archive_path", "archive_member", "archive_sha256", "file_size",
                    "file_format", "source", "license", "access_policy")


def reference_of(entry):
    return {k: entry[k] for k in REFERENCE_FIELDS}


def validation_of(entry):
    return {k: entry[k] for k in ("parser_status", "validation_status", "occupancy_summary")}


def parse_revision(structure):
    """Bind the scientific record and provenance used to resolve atoms; omit diagnostic prose."""
    source = {k: v for k, v in structure["source"].items() if k not in ("warnings", "parser_messages")}
    fields = {k: v for k, v in structure.items() if k not in ("revision", "source")}
    return "parse-" + digest([fields, source])


def labels_of(atom, declared):
    labels = {row["label"] for row in atom.get("source_rows", ()) if row.get("label")}
    if atom.get("source_id") in declared:
        labels.add(atom["source_id"])
    return labels.intersection(declared)


def same_cif_site(first, second):
    """Compare a label witness in the common input fractional cell; never search by distance."""
    def occupations(atom):
        return sorted((s["element"], s["occupancy"]) for s in atom["species"])
    a, b = occupations(first), occupations(second)
    if len(a) != len(b) or any(e != f or abs(n - m) > 1e-8 for (e, n), (f, m) in zip(a, b)):
        return False
    x, y = first["fractional_coordinates"], second["fractional_coordinates"]
    return (isinstance(x, (tuple, list)) and isinstance(y, (tuple, list))
            and all(abs(math.remainder(u - v, 1)) < 1e-6 for u, v in zip(x, y, strict=True)))


class LocalStructureProvider:
    """Local policy boundary. No renderer registration, network service or export operation."""

    def __init__(self, config_path, *, audience="local_program", allow_restricted=False):
        if audience not in ("local_program", "ai") or type(allow_restricted) is not bool:
            raise ValueError("Invalid local access context")
        config = json.loads(local_path(config_path).read_text(encoding="utf-8-sig"))
        self._settings = config["datasets"]
        if set(self._settings) != set(DATASET_POLICIES):
            raise ValueError("Configure all three datasets explicitly")
        for name, policy in DATASET_POLICIES.items():
            item = self._settings[name]
            if item["access_policy"] != policy or not Path(item["root"]).is_absolute():
                raise ValueError("Invalid dataset policy or root")
            local_path(item["root"])
        if not Path(config["catalog_location"]).is_absolute():
            raise ValueError("Configure an absolute local catalog location")
        self._catalog = LocalStructureCatalog(local_path(config["catalog_location"]))
        self._unrar = config.get("unrar_path")
        if self._unrar:
            self._unrar = local_path(self._unrar)
        self._audience = audience
        self._restricted = (audience == "local_program" and allow_restricted and
                            self._settings["csd_mof_2021"].get("local_processing_enabled") is True)

    def _authorize(self, dataset_id):
        if dataset_id not in DATASET_POLICIES:
            raise ValueError("Unknown dataset")
        if dataset_id == "csd_mof_2021" and not self._restricted:
            raise PermissionError("Restricted dataset: only an explicitly enabled local program may access records")

    def _get(self, dataset_id, structure_id):
        self._authorize(dataset_id)
        entry = self._catalog.get(dataset_id, structure_id)
        self._check_entry(dataset_id, entry)
        return entry

    @staticmethod
    def _check_entry(dataset_id, entry):
        if entry["access_policy"] != DATASET_POLICIES[dataset_id] or entry["dataset_id"] != dataset_id:
            raise PermissionError("Catalog and dataset policy disagree")
        if dataset_id == "csd_mof_2021":
            if (entry.get("rights_status") != "archive_notice_verified"
                    and entry.get("source_kind") != "synthetic_fixture"):
                raise PermissionError("Restricted source has no verified local processing basis")
            if str(entry.get("license", "unknown")).casefold() in {"", "unknown", "requires_confirmation"}:
                raise PermissionError("Restricted source license requires confirmation")

    def list_datasets(self):
        profiles = {r["dataset_id"]: r for r in self._catalog.datasets()}
        return [{"dataset_id": name, "count": profiles[name]["count"], "access_policy": policy}
                for name, policy in DATASET_POLICIES.items()]

    def list_structures(self, dataset_id, filters=None):
        self._authorize(dataset_id)
        entries = self._catalog.list(dataset_id, filters)
        for entry in entries:
            self._check_entry(dataset_id, entry)
        return entries

    def get_structure_reference(self, dataset_id, structure_id):
        return reference_of(self._get(dataset_id, structure_id))

    def find_structure_reference(self, relative_path, *, dataset_id=None):
        """Select by exact audited locator; an absolute file or archive may be under a configured root."""
        base, sep, member = str(relative_path).partition("!/")
        path = Path(base)
        matches = []
        if dataset_id is not None:
            self._authorize(dataset_id)
        for name in ([dataset_id] if dataset_id is not None else DATASET_POLICIES):
            if name == "csd_mof_2021" and not self._restricted:
                continue
            rooted = self._settings[name]["root"]
            if path.is_absolute() and not path.is_relative_to(rooted):
                continue
            relative = path.relative_to(rooted) if path.is_absolute() else path
            locator = relative.as_posix() + sep + member
            for row in self._catalog.list(name, {"relative_path": locator}):
                matches.append(self.get_structure_reference(name, row["structure_id"]))
        if len(matches) != 1:
            raise ValueError("Selection needs one registered, permitted source locator")
        return matches[0]

    def _source(self, entry):
        return verified_source(entry, self._settings[entry["dataset_id"]]["root"], unrar_path=self._unrar)

    def verify_source(self, reference):
        entry = self._get(reference["dataset_id"], reference["structure_id"])
        if reference != reference_of(entry):
            raise ValueError("Reference differs from the registered source revision")
        with self._source(entry):
            return {"verified": True, "sha256": entry["sha256"], "file_size": entry["file_size"]}

    def get_validation_status(self, dataset_id, structure_id):
        return validation_of(self._get(dataset_id, structure_id))

    def read_structure(self, dataset_id, structure_id, backend, *, symprec=None, angle_tolerance=None,
                       origin="unverified"):
        entry = self._get(dataset_id, structure_id)
        if self._audience != "local_program":
            raise PermissionError("Parsing requires a local program")
        fmt = entry["file_format"]
        if backend not in FORMATS or fmt not in FORMATS[backend]:
            raise ValueError("Unsupported format/backend combination; XSD requires verified conversion")
        if origin not in {"unverified", "experimental_reported", "computed", "synthetic_fixture"}:
            raise ValueError("Unknown input origin")
        options = {}
        if symprec is not None or angle_tolerance is not None:
            if backend != "pymatgen" or not all(type(v) in (int,float) and math.isfinite(v)
                                                for v in (symprec,angle_tolerance)):
                raise ValueError("Candidate symmetry requires pymatgen and two finite tolerances")
            if symprec <= 0 or not 0 < angle_tolerance <= 180:
                raise ValueError("Invalid symmetry tolerances")
            options = {"symprec": symprec, "angle_tolerance": angle_tolerance}
        ref = reference_of(entry)
        crystal_id = "crystal-" + digest([dataset_id, structure_id])
        try:
            with self._source(entry) as path:
                result = backend_adapters.invoke(backend, "read_structure", path=path, fmt=fmt,
                                                 crystal_id=crystal_id, revision=entry["revision"],
                                                 origin=origin, **options)
        except Exception:
            if dataset_id == "csd_mof_2021":
                raise ValueError("Restricted local structure read failed; no input details disclosed") from None
            raise
        structure = result["output"]
        src = structure["source"]
        if (src["sha256"] != ref["sha256"] or src["adapter"] != backend or
                result["versions"].get(backend) != src["adapter_version"]):
            raise ValueError("Parsed bytes or parser identity differ from the selected source")
        versions = dict(result["versions"])
        if "core_version" in src:
            versions["pymatgen-core"] = src["core_version"]
        if "symmetry_candidate" in src:
            versions["spglib"] = src["symmetry_candidate"]["spglib_version"]
        parser = {"backend": backend, "versions": versions, "format": fmt, "options": options,
                  "provider_contract": 1}
        src.update(locator=ref["relative_path"], dataset_id=dataset_id, structure_id=structure_id,
                   source_revision=entry["revision"], access_policy=entry["access_policy"],
                   dataset_source=entry["source"], dataset_license=entry["license"], parser_information=parser)
        # Bind the actual parser output, options and versions after the verified read.
        # IDs such as "site1" consequently remain local to exactly this parsed revision.
        structure["revision"] = parse_revision(structure)
        crystal_structure.validate_structure(structure)
        return {"dataset_entry": entry, "source_reference": ref, "crystal_structure": structure,
                "parser_information": parser,
                "validation_summary": {"catalog_audit": validation_of(entry), "source_sha256_verified": True,
                                       "crystal_v1_validated": True, "scientific_review": "pending"}}

    def resolve_atom(self, structure, atom_id, image_shift=(0, 0, 0)):
        source = structure["source"]
        self._authorize(source["dataset_id"])
        if self._audience != "local_program":
            raise PermissionError("Resolving atom coordinates requires a local program")
        entry = self._get(source["dataset_id"], source["structure_id"])
        if (entry["sha256"] != source["sha256"] or entry["revision"] != source["source_revision"]
                or structure["crystal_id"] != "crystal-" + digest([entry["dataset_id"], entry["structure_id"]])
                or structure["revision"] != parse_revision(structure)):
            raise ValueError("Atom reference does not identify this catalog source revision")
        resolved = crystal_structure.resolve_atom(structure, crystal_id=structure["crystal_id"],
                                                  revision=structure["revision"], atom_id=atom_id,
                                                  image_shift=image_shift)
        return dict(resolved, dataset_id=source["dataset_id"], structure_id=source["structure_id"],
                    source_revision=source["source_revision"], source_sha256=source["sha256"],
                    crystal_id=structure["crystal_id"], crystal_revision=structure["revision"],
                    parent_atom_id=atom_id, image_shift=list(image_shift))

    def match_atom(self, previous, current, atom_id):
        """Map an atom only with same-input evidence; retain uncertainty across revisions."""
        self.resolve_atom(previous, atom_id)
        self._authorize(current["source"]["dataset_id"])
        crystal_structure.validate_structure(current)
        if current["revision"] != parse_revision(current):
            raise ValueError("Target scientific record differs from its parsed revision")
        scope = ("dataset_id", "structure_id", "source_revision", "sha256")
        if any(previous["source"][k] != current["source"][k] for k in scope):
            return {"status": "ambiguous", "candidates": [], "reason": "different source revision"}
        if previous["revision"] == current["revision"]:
            self.resolve_atom(current, atom_id)
            return {"status": "resolved", "candidates": [atom_id], "reason": "same parse revision"}
        old = next(s for s in previous["atomic_sites"] if s["atom_id"] == atom_id)
        declarations = Counter(previous["source"].get("asymmetric_unit_labels", []))
        other = Counter(current["source"].get("asymmetric_unit_labels", []))
        labels = labels_of(old, declarations)
        def linked(structure, names):
            return [s for s in structure["atomic_sites"] if labels_of(s, names) & labels]
        before, after = linked(previous,declarations), linked(current,other)
        ids = [site["atom_id"] for site in after]
        if (labels and all(declarations[k] == other[k] == 1 for k in labels)
                and len(before) == len(after) == 1 and labels_of(after[0],other) == labels
                and same_cif_site(old, after[0])):
            return {"status": "resolved", "candidates": ids, "reason": "unique original CIF labels"}
        return {"status": "ambiguous", "candidates": ids, "reason": "no unique shared source labels"}
