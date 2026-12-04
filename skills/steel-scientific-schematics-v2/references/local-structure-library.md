# LocalStructureProvider

## Architecture review

| Existing capability | Use in the provider |
| --- | --- |
| structure_adapter.read_structure and backend_adapters.invoke | Parse one selected file with explicit ASE or pymatgen. Keep source declarations, occupations, actual program versions and optional pymatgen/spglib candidate analysis. |
| crystal_structure.record, validate_structure and resolve_atom | Keep CrystalStructure v1, row-vector basis, ångström units and integer periodic-image semantics. Scope parser-local atom IDs to the input and parse revision. |
| crystal_symmetry.compare_metadata | Retain file declarations and candidate symmetry separately. Consumers can check an explicitly requested prototype later. |
| interface_adapter.build_atom_lineage | An interface operation can refer back to the parent crystal revision and atom. Importing a file does not create a derived interface or imply a one-to-one relationship across parsers. |
| validate_bundle and frozen schemas | Validate figure contracts at their existing entry points. A catalog associates a file with provenance before figure creation. |
| V1 input and figure manifests | Reuse the convention of recording source bytes and SHA-256. The V1 tools index figure bundles or instrument inputs; they have no three-dataset crystal catalog or archive-member access policy. |

## Index, configuration and access

The M3.5.1 per-file CSVs provide the import authority. CSV works for exchange; JSONL would require a scan or another index for selection. Use one local SQLite index with a composite dataset/structure key and standard-library transactions. Preserve the audit's structure IDs and byte revisions. Keep identity, original filename, relative file or archive/member path, format, size, SHA-256, source, license, access policy, composition, lattice summary, declared space group, site count, occupancy summary, parser and validation status and related structures. Unavailable metadata remains unknown. A symmetry candidate never substitutes for an input declaration.

| Dataset | Access |
| --- | --- |
| steel_alloy | Primary personal library. Only address a selected, registered local input. |
| general_materials | Same explicit local operations with its own manifest and provenance. XSD records permit indexing; a periodic conversion requires another verified tool. |
| csd_mof_2021 | local_only_restricted. Default access is disabled for structure details and bytes. A deterministic local workflow needs explicit permission and a locally enabled policy. No AI-facing route, public export, network lookup or cloud embeddings. |

Keep the machine's roots, local catalog and RAR executable in external configuration. For ordinary inputs use a checked read-only path; for ZIP select exactly one member, for RAR use the existing local reader. Verify the archive identity when applicable and the member's size and SHA-256, use private TEMP for parser input and keep the original locator in the result. Restricted inputs and messages must stay inside their local processing boundary.

| CatalogEntry fields | Meaning |
| --- | --- |
| `dataset_id, structure_id, revision` | Dataset-scoped identity and source-byte revision (`sha256:<digest>`). |
| `original_filename, relative_path, archive_path, archive_member, archive_sha256, file_format, file_size, sha256` | The original locator, byte length and digests. The archive fields are null for a loose file. |
| `source, license, access_policy` | Audited holding/provenance and usage restrictions. Curated inputs require explicit assignment to a personal dataset. |
| `composition, lattice_summary, space_group_declaration, site_count, occupancy_summary` | Available source/reader evidence with its scope. Redacted or missing values stay unknown. `candidate_symmetry` is separate. |
| `parser_status, validation_status, related_structures` | Previous parser outcomes, historical validation and any reported candidate relationships. A candidate does not merge the underlying structures. |

The M3.5.1 packaged personal metadata retains cell dimensions, declaration tag names and counts of elements. It omits the composition values and actual declaration strings. Those catalog fields therefore stay unknown for these inputs. Reading a selected personal file can still provide its observed species and declared symmetry in its CrystalStructure record.

## API and responsibility

LocalStructureProvider exposes list_datasets(), list_structures(), get_structure_reference(), verify_source(), read_structure(), get_validation_status() and resolve_atom(). Read operations return a catalog entry, original reference, CrystalStructure v1, parser information and validation summary. A source hash change invalidates the old reference. A parser/version/options change creates a new parse revision. Keep source CIF labels, parser-local IDs and ambiguous mappings as distinct evidence.

Minimum implementation consists of catalog import/configuration, member access and provider orchestration, their targeted tests, this reference and a discoverable link from the crystal reference. No source structures, operational manifests or local paths belong in version control.

## Local setup and selection

In PowerShell, set `$audit` to the expanded, full local M3.5.1 audit directory and `$sourceRoot` to the directory holding the original archives. The private review repository contains only aggregate material and cannot rebuild the index. The following paths are relative to the V2 skill directory or come from the current user's environment.

```powershell
$app = Join-Path $env:LOCALAPPDATA ScientificFigureDesigner
$config = Join-Path $app structure-library.json
$index = Join-Path $app structure-library/catalog.sqlite
python -B scripts/local_structure_catalog.py --audit-dir $audit --root $sourceRoot --catalog $index --config $config --unrar $unrar
```

Supply the path to a validated local UnRAR executable when RAR is needed. Omit that option for loose files or ZIP. Build a new index/configuration pair at fresh paths to reindex an existing installation. Keep the old pair as a snapshot. An existing configuration must be preserved and reviewed before switching versions. The default three dataset settings keep CSD structure processing disabled.

Run the following in a local Python program with `scripts` on the import path. Use `SFD_STRUCTURE_PYTHON` to select the installed materials interpreter. Resolve a source locator from a manifest or from a user-selected path, including the exact member name for archives.

```python
from local_structure_provider import LocalStructureProvider

library = LocalStructureProvider(config_path)
datasets = library.list_datasets()   # dataset IDs, policies and counts
ref = library.find_structure_reference(selected_file_or_archive_member)
status = library.get_validation_status(ref["dataset_id"], ref["structure_id"])
result = library.read_structure(ref["dataset_id"], ref["structure_id"], "ase")
crystal = result["crystal_structure"]
image = library.resolve_atom(crystal, crystal["atomic_sites"][0]["atom_id"], [0, 0, 0])
```

When the ID is already known, `get_structure_reference(dataset_id, structure_id)` returns an immutable-source description and `verify_source(ref)` checks the registered bytes. `list_structures(dataset_id, filters)` supports exact metadata filters such as file_format and parse_status. An ambiguous or absent selection requires explicit registration/selection. File names and chemistry never establish dataset provenance.

An explicitly identified personal loose file under its configured root can be added with `local_structure_catalog.register_entries(catalog_path, [entry])`. Supply its dataset, chosen structure ID, relative path, actual format, byte size, SHA-256 and provenance. The batch is atomic. It cannot overwrite an older revision or enroll a restricted source as personal material. When source bytes change, preserve the old index and rebuild a separate verified snapshot. Parsing and verification are read-only operations on the index and the source.

The returned envelope includes `dataset_entry`, `source_reference`, `crystal_structure`, `parser_information` and `validation_summary`. Historical parser results are under `catalog_audit`; current-read SHA and CrystalStructure validation have separate flags. The source SHA and source revision identify the original bytes. The parse revision additionally binds the backend, versions, options, original labels, sites, cell and coordinate conventions. `match_atom(previous, current, atom_id)` requires a unique source witness when crossing parser revisions. Without one, it returns `ambiguous` and the available candidates. Downstream lineage can use the existing crystal ID, parse revision, parent atom ID and integer image shift.

The interface accepts ASE for CIF, explicit-element POSCAR, XYZ and EXTXYZ. Pymatgen accepts CIF and explicit-element POSCAR. Request a symmetry candidate through pymatgen using both `symprec` (ångström) and `angle_tolerance` (degrees). Source declarations and candidate analysis remain separate. XYZ without a cell stays nonperiodic. A structure with an incomplete periodic basis is rejected. PNG/BMP belong to visual reference assets.

### Restricted local processing

An ordinary provider or `audience="ai"` can report dataset counts. CSD listing, per-file validation, reference and structure access require both a trusted local configuration with `local_processing_enabled: true` for that dataset and an explicitly constructed `LocalStructureProvider(config_path, audience="local_program", allow_restricted=True)`. Each restricted entry must also carry a known license and verified archive notice. Tests use explicitly labeled synthetic sources. The installed configuration leaves the setting false. Requesting the opt-in in an AI context cannot enable it. Use that path only from a separately authorized local deterministic job. Keep its returned Python objects and parser output on the same machine. The provider offers no network, vector indexing, prompt integration or publishing API. These application checks rely on the operating system to protect the original files and private catalog from other programs with filesystem access.
