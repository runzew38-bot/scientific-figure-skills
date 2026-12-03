"""Compare prototype requirements with source declarations and optional analysis without mutation."""
from dataclasses import dataclass
import math
import re
import unicodedata


@dataclass(frozen=True)
class PrototypeGroup:
    system: str
    number: int
    symbol: str
    full_symbol: str
    hall: str

    @property
    def label(self):
        return f"{self.symbol} ({self.number})"


GROUPS = {
    "bcc": PrototypeGroup("cubic", 229, "Im-3m", "I 4/m -3 2/m", "-I 4 2 3"),
    "fcc": PrototypeGroup("cubic", 225, "Fm-3m", "F 4/m -3 2/m", "-F 4 2 3"),
    "hcp": PrototypeGroup("hexagonal", 194, "P6_3/mmc", "P 6_3/m 2/m 2/c", "-P 6c 2c"),
}

# Preserve all coexisting CIF tags, including conflicting aliases and missing-value markers.
CIF_FIELDS = {
    "_space_group_name_h-m_alt": "hm",
    "_symmetry_space_group_name_h-m": "hm",
    "_space_group_name_h-m_ref": "hm",
    "_space_group_name_h-m_full": "hm",
    "_space_group_it_number": "number",
    "_symmetry_int_tables_number": "number",
    "_space_group_name_hall": "hall",
    "_symmetry_space_group_name_hall": "hall",
    "_space_group_crystal_system": "system",
    "_symmetry_cell_setting": "system",
}
MISSING = {"?", ".", "unknown"}
CRYSTAL_SYSTEMS = {"triclinic", "monoclinic", "orthorhombic", "tetragonal", "trigonal", "hexagonal", "cubic"}


def hm_key(symbol):
    text = unicodedata.normalize("NFKC", symbol).replace("−", "-")
    return re.sub(r"(?<=\d)_(?=\d)", "", "".join(text.split())).lower()


def matches_group(value, kind, expected):
    text = str(value).strip()
    number = str(expected.number)
    if kind == "number" or (kind == "group" and text.isdecimal()):
        return text == number
    # Hall generator boundaries are significant, unlike spacing in an H-M label.
    if kind in ("hall", "group") and " ".join(text.split()) == expected.hall:
        return True
    if kind == "hall":
        return False
    symbol, suffix = text, None
    annotated = re.fullmatch(r"(.+?)\s*\((\d+)\)", text)
    if annotated:
        symbol, suffix = annotated.groups()
    return (suffix in (None, number)
            and hm_key(symbol) in (hm_key(expected.symbol), hm_key(expected.full_symbol)))


def compare_metadata(name, structure, *, require_confirmed=False):
    """Classify the supporting evidence while keeping declarations and analysis independent."""
    expected = GROUPS[name]
    source = structure["source"]
    ideal = structure["structure_type"] == "ideal"
    origin = "ideal definition" if ideal else "file declaration"
    missing = []
    conflicts = []

    def compare(label, value, kind):
        if kind == "system":
            matches = value == expected.system
        else:
            matches = matches_group(value, kind, expected)
        if not matches:
            conflicts.append(f"{label}={value!r}")

    for field, kind in (("crystal_system", "system"), ("space_group", "group")):
        value = structure[field]
        if value.strip().lower() in MISSING:
            missing.append(field)
        else:
            compare(f"{origin}.{field}", value, kind)
            if not ideal and source.get("format") in ("poscar", "xyz", "extxyz"):
                conflicts.append(f"{source['format']} has no native {field} declaration")

    raw_fields = set()
    for entry in source.get("declared_symmetry", ()):
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid CIF symmetry declaration: {entry!r}")
        tag, value = entry.get("tag"), entry.get("value")
        kind = CIF_FIELDS.get(tag.replace(".", "_")) if isinstance(tag, str) else None
        if kind is None or not isinstance(value, str):
            raise ValueError(f"Invalid CIF symmetry declaration: {entry!r}")
        if value.strip().lower() not in MISSING:
            raw_fields.add("crystal_system" if kind == "system" else "space_group")
            compare(tag, value.strip().lower() if kind == "system" else value, kind)
    if "declared_symmetry" in source:
        for field in ("crystal_system", "space_group"):
            if field not in missing and field not in raw_fields:
                conflicts.append(f"{field} has no corresponding original CIF declaration")

    candidate = source.get("symmetry_candidate")
    if candidate is not None:
        if not isinstance(candidate, dict):
            raise ValueError("analysis candidate must be a record")
        for field, kind in (("number", "number"), ("space_group", "hm"), ("crystal_system", "system")):
            compare(f"analysis candidate.{field}", candidate.get(field), kind)
        for field, maximum in (("symprec_angstrom", math.inf), ("angle_tolerance_deg", 180)):
            value = candidate.get(field)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= maximum:
                conflicts.append(f"analysis candidate.{field}={value!r}")
        pymatgen_version = candidate.get("pymatgen_version")
        if pymatgen_version is None and source.get("adapter") == "pymatgen":
            pymatgen_version = source.get("adapter_version")  # M3.1 records
        for tool, version in (("pymatgen", pymatgen_version), ("spglib", candidate.get("spglib_version"))):
            if not isinstance(version, str) or version.strip().lower() in MISSING | {""}:
                conflicts.append(f"analysis candidate missing {tool} version")

    requirement = f"{name.upper()} requires {expected.system}, {expected.label}"
    if conflicts:
        analysis = f"; analysis candidate number={candidate.get('number')!r}" if candidate else ""
        raise ValueError(f"{requirement}; conflicting or unverifiable metadata: {', '.join(conflicts)}{analysis}")
    if missing:
        if not ideal and missing == ["crystal_system"]:
            # An explicit, matched international group identifies its crystal system.
            # Keep the unreported system field unknown in the source record.
            return "declared_group_consistent"
        if not ideal and candidate is not None:
            return "candidate_consistent"
        if ideal or require_confirmed:
            raise ValueError(f"{requirement}; requires_confirmation: {origin} missing {', '.join(missing)}")
        return "requires_confirmation"
    return "matched"
