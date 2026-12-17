"""Persistent structural evidence and publication for validated FASTA drafts."""

from __future__ import annotations

import csv
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from transept import (
    content_cache,
    dataset_builder,
    dataset_identity,
    datasets,
    distances,
    draft_seeds,
    settings,
    structure_mapping,
    topology_jobs,
    topology_preparation,
    uniprot_import,
)
from transept import fasta_preparation as preparation


def folder(root: Path) -> Path:
    return root / "structures"


def source(root: Path) -> tuple[Path, dict, dict]:
    bundle = topology_preparation.saved(root)
    if bundle is None:
        raise ValueError("Save the current validated topology before preparing structures.")
    manifest, proteins, fasta = topology_jobs.selected(root)
    evidence = preparation.read(bundle / "metadata.json")
    topology = topology_preparation.file_in(bundle, manifest["name"])
    if (
        evidence.get("datasetId") != manifest["datasetId"]
        or evidence.get("inputSha256") != topology_jobs.digest(fasta)
        or evidence.get("topologySha256") != content_cache.file_digest(topology)
    ):
        raise ValueError("Saved topology does not match the current FASTA preparation.")
    return bundle, manifest, proteins


def state(root: Path, bundle: Path) -> dict:
    path = folder(root) / "metadata.json"
    document = preparation.read(path) if path.exists() else {}
    current = {"bundle": bundle.name, "candidates": {}, "selected": {}}
    if not document.get("bundle"):
        return current
    if document["bundle"] != bundle.name:
        previous = bundle.parent / document["bundle"] / "metadata.json"
        if not previous.is_file():
            return current
        old = preparation.read(previous)["proteins"]
        new = preparation.read(bundle / "metadata.json")["proteins"]
        keep = {
            key
            for key in old.keys() & new.keys()
            if all(
                old[key][field] == new[key][field]
                for field in ("sequenceSha256", "validatedTopology")
            )
        }
        document = {
            **current,
            **{
                field: {key: item for key, item in document.get(field, {}).items() if key in keep}
                for field in ("candidates", "selected")
            },
        }
    return _check_accessions(root, document)


def _check_accessions(root: Path, document: dict) -> dict:
    path = root / "identification.json"
    identity = preparation.read(path) if path.exists() else {}
    for key, selection in list(document["selected"].items()):
        origin = document["candidates"][key][selection["candidate"]]["origin"]
        if origin["source"] == "AlphaFold DB" and origin.get("accession") != identity.get(
            key, {}
        ).get("accession"):
            document["selected"].pop(key)
            document.pop("generated", None)
    return document


def update(root: Path, bundle: Path, document: dict) -> None:
    with topology_jobs.locked(root, selection=True):
        if source(root)[0] != bundle:
            raise ValueError("Topology changed during structural preparation.")
        preparation.write(folder(root) / "metadata.json", document)


def candidate_current(root: Path, item: dict) -> bool:
    directory = folder(root) / "candidates" / item["candidate"]
    original = directory / f"original{item['suffix']}"
    if content_cache.file_digest(original) != item["structureSha256"]:
        return False
    evidence = directory / "mapping.json"
    return evidence.is_file() and (
        not item.get("mappingSha256")
        or content_cache.file_digest(evidence) == item["mappingSha256"]
    )


def missing_fasta(proteins: dict, selected: dict) -> str:
    return "".join(
        f">{key}\n{item['sequence'].upper()}\n"
        for key, item in proteins.items()
        if key not in selected
    )


def inspect(root: Path, bundle: Path, key: str, data: bytes, suffix: str, origin: dict) -> dict:
    _, manifest, proteins = source(root)
    protein = proteins[key]
    topology = preparation.read(bundle / "metadata.json")["proteins"][key]["validatedTopology"]
    source_sha = topology_jobs.digest(data)
    storage = folder(root) / "candidates"
    storage.mkdir(exist_ok=True)
    predicted = origin["source"] in {"AlphaFold DB", "AlphaFold prediction", "ColabFold prediction"}
    if suffix not in {".pdb", ".cif", ".mmcif"}:
        raise ValueError("Only PDB and mmCIF structures are supported.")
    cache = uniprot_import.cache_directory() / "structure-mappings"
    cache.mkdir(parents=True, exist_ok=True)
    identity = content_cache.fingerprint(
        "exact-coordinate-v1",
        [
            protein["sha256"],
            topology,
            source_sha,
            suffix,
            str(predicted),
            origin.get("modelSequence") or "",
        ],
        [],
    )
    cached = cache / f"{identity}.json"
    choices = preparation.read(cached)["choices"] if cached.exists() else None
    if choices is None:
        choices = structure_mapping.inspect(
            data,
            suffix,
            protein["sequence"].upper(),
            topology,
            predicted,
            expected=origin.get("modelSequence"),
        )
        preparation.write(cached, {"choices": choices})
    choices = [
        choice
        for choice in choices
        if not origin.get("chains") or choice["chain"] in origin["chains"]
    ]
    candidate = str(uuid4())
    with TemporaryDirectory(dir=storage) as temporary:
        building = Path(temporary) / candidate
        building.mkdir()
        (building / f"original{suffix}").write_bytes(data)
        record = {
            "candidate": candidate,
            "protein": key,
            "header": protein["header"],
            "datasetId": manifest["datasetId"],
            "bundle": bundle.name,
            "sequenceSha256": protein["sha256"],
            "structureSha256": source_sha,
            "suffix": suffix,
            "origin": origin,
            "time": topology_jobs.now(),
        }
        preparation.write(building / "mapping.json", {**record, "choices": choices})
        building.rename(storage / candidate)
    return {
        **record,
        "mappingSha256": content_cache.file_digest(storage / candidate / "mapping.json"),
        "choices": [
            {
                k: v
                for k, v in choice.items()
                if k
                not in {
                    "residues",
                    "helices",
                    "depositedSequence",
                    "observedSequence",
                    "providerSequence",
                }
            }
            for choice in choices
        ],
    }


def accept(root: Path, bundle: Path, key: str, candidate: str, chain: int | None) -> None:
    document = state(root, bundle)
    if chain is None:
        document["selected"].pop(key, None)
    else:
        if candidate not in document["candidates"].get(key, {}):
            raise ValueError("Candidate does not belong to this protein and topology.")
        item = document["candidates"][key][candidate]
        if not candidate_current(root, item):
            raise ValueError("The original structure or mapping changed. Revalidate the candidate.")
        choice = item["choices"][chain]
        if not choice["status"].startswith("Exact"):
            raise ValueError("Only unambiguous exact residue correspondence can be accepted.")
        document["selected"][key] = {
            "candidate": candidate,
            "chain": chain,
            "at": topology_jobs.now(),
        }
    document.pop("generated", None)
    update(root, bundle, _check_accessions(root, document))


def _model(root: Path, key: str, selection: dict, stage: Path, name: str, force=False) -> dict:
    candidate = folder(root) / "candidates" / selection["candidate"]
    record = preparation.read(candidate / "mapping.json")
    choice = record.pop("choices")[selection["chain"]]
    original = candidate / f"original{record['suffix']}"
    if content_cache.file_digest(original) != record["structureSha256"]:
        raise ValueError("Original structural file changed.")
    path = datasets.structure_model_file(stage, name, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(structure_mapping.normalized(choice), encoding="ascii")
    matrix_dir = stage / "distances" / name
    normalized_sha = content_cache.file_digest(path)
    cache = uniprot_import.cache_directory() / "structure-matrices"
    cache.mkdir(parents=True, exist_ok=True)
    cache_key = content_cache.fingerprint("distances-v1", [normalized_sha, "4", "50"], [])
    target = cache / cache_key
    if force:
        target = stage / ".regenerated" / key
        distances.write_distances(path, target, "model")
    elif not target.exists():
        with TemporaryDirectory(dir=cache) as scratch:
            partial = Path(scratch) / "matrix"
            distances.write_distances(path, partial, "model")
            try:
                partial.rename(target)
            except FileExistsError:
                pass
    matrix_dir.mkdir(parents=True, exist_ok=True)
    checksums = {}
    for suffix in ("_D.csv", "_idx.csv"):
        destination = matrix_dir / f"{key}{suffix}"
        shutil.copyfile(target / f"model{suffix}", destination)
        checksums[suffix] = content_cache.file_digest(destination)
    raw = stage / "structure_provenance" / name / "original"
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, raw / f"{key}{record['suffix']}")
    return {
        **record,
        **choice,
        "selection": selection,
        "normalizedSha256": normalized_sha,
        "normalizedChain": "A",
        "mappingSha256": content_cache.file_digest(candidate / "mapping.json"),
        "alternateLocationPolicy": "Highest occupancy, blank then lexical tie-break",
        "normalizationPolicy": "Verified C-alpha only, numbered by one-based FASTA position",
        "matrixChecksums": checksums,
    }


def _csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]) if rows else [])
        writer.writeheader()
        writer.writerows(rows)


def _reports(path: Path, evidence: dict, proteins: dict) -> None:
    preparation.write(path / "structure_provenance.json", evidence)
    columns = ("model", "chain", "identity", "coverage", "tmCoverage", "status")
    _csv(
        path / "structure_summary.csv",
        [
            {
                "protein": key,
                "length": len(protein["sequence"]),
                "source": evidence.get(key, {}).get("origin", {}).get("source"),
                **{field: evidence.get(key, {}).get(field) for field in columns},
            }
            for key, protein in proteins.items()
        ],
    )
    _csv(
        path / "residue_mapping.csv",
        [
            {
                "protein": key,
                "model": item["model"],
                "chain": item["chain"],
                **{k: v for k, v in row.items() if k != "xyz"},
            }
            for key, item in evidence.items()
            for row in item["residues"]
        ],
    )
    _csv(
        path / "tm_structure_coverage.csv",
        [
            {"protein": key, **helix, "coverage": helix["mapped"] / helix["length"]}
            for key, item in evidence.items()
            for helix in item["helices"]
        ],
    )
    (path / "missing_structures.fasta").write_text(missing_fasta(proteins, evidence))


def _core_check(stage: Path, name: str) -> dict:
    """Verify actual loader/seed comparability through the existing CLI and revision report."""
    jar = settings.load_settings().jar
    with TemporaryDirectory() as output:
        command = [
            settings.java_command(),
            "-jar",
            jar,
            "run",
            "--data-root",
            str(stage),
            "--dataset",
            name,
            "--output-root",
            output,
            "--run-id",
            "structure-check",
            "--seeds",
            "internal",
            "--max-evaluations",
            "4",
            "--population-size",
            "4",
            "--threads",
            "1",
            "--seed",
            "1",
        ]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=180)
        directory = Path(output) / "ejecuciones" / name / "structure-check"
        if completed.returncode:
            error = directory / "error.json"
            detail = error.read_text() if error.exists() else completed.stderr[-1200:]
            raise ValueError(f"Transept-core rejected structural readiness: {detail}")
        return preparation.read(directory / "metadata.json")


def _verify_core_mappings(engine: dict, evidence: dict) -> None:
    reports = {item["protein"]: item for item in engine["structures"]}
    for key, expected in evidence.items():
        result = reports[key]
        coverage = structure_mapping.structural_coverage(result)
        if (
            result["status"] != "NUMBERED"
            or result["identity"] != 1
            or coverage is None
            or abs(coverage - expected["coverage"]) > 1e-8
            or abs(result["tmStructuralCoverage"] - expected["tmCoverage"]) > 1e-8
        ):
            raise ValueError(f"Java did not verify the normalized residue mapping of {key}.")


def generate(root: Path, bundle: Path, cancelled=lambda: False, *, force=()) -> None:
    _, manifest, proteins = source(root)
    document = state(root, bundle)
    if len({proteins[key]["sha256"] for key in document["selected"]}) < 2:
        raise ValueError("At least two distinct protein sequences need accepted structures.")
    name = manifest["name"]
    workspace = folder(root) / "validated"
    workspace.mkdir(exist_ok=True)
    final = workspace / str(uuid4())
    with TemporaryDirectory(dir=workspace) as temporary:
        stage = Path(temporary) / final.name
        topology = datasets.topology_file(stage, name)
        topology.parent.mkdir(parents=True)
        shutil.copyfile(topology_preparation.file_in(bundle, name), topology)
        evidence = {}
        for key, selection in document["selected"].items():
            if cancelled():
                return
            evidence[key] = _model(root, key, selection, stage, name, key in force)
        path = stage / "structure_provenance" / name
        _reports(path, evidence, proteins)
        shutil.rmtree(stage / ".regenerated", ignore_errors=True)
        engine = _core_check(stage, name)
        _verify_core_mappings(engine, evidence)
        preparation.write(path / "core_validation.json", engine)
        if cancelled():
            return
        if source(root)[0] != bundle:
            raise ValueError("Topology changed during matrix generation.")
        stage.rename(final)
    document["generated"] = final.name
    update(root, bundle, document)


def validate_matrices(root: Path, bundle: Path) -> None:
    _, manifest, _ = source(root)
    name = manifest["name"]
    document = state(root, bundle)
    if document.get("published"):
        raise ValueError("Published scientific inputs are read-only.")
    if not document.get("generated"):
        raise ValueError("There is no generated matrix set to check.")
    base = folder(root) / "validated" / document["generated"]
    records = base / "structure_provenance" / name
    engine = preparation.read(records / "core_validation.json")
    with content_cache.strict_hashes():
        if not dataset_identity.revision_matches(base, name, engine["datasetRevision"]):
            raise ValueError(
                "Matrix files or associated inputs changed. Regenerate the affected files."
            )
    report = dataset_builder.dataset_check.check_dataset(base, name, strict=True)
    if report.status == dataset_builder.dataset_check.Status.NOT_USABLE:
        raise ValueError("The matrix set did not pass dataset validation.")
    _verify_core_mappings(
        _core_check(base, name), preparation.read(records / "structure_provenance.json")
    )


def publish(root: Path, bundle: Path) -> None:
    _, manifest, proteins = source(root)
    name = manifest["name"]
    document = state(root, bundle)
    if not document.get("generated"):
        raise ValueError("Generate and validate the structural matrices first.")
    if any(
        not candidate_current(root, document["candidates"][key][item["candidate"]])
        for key, item in document["selected"].items()
    ):
        raise ValueError("An accepted structural candidate changed. Revalidate before publication.")
    stage = folder(root) / "validated" / document["generated"]
    provenance = stage / "structure_provenance" / name
    engine = preparation.read(provenance / "core_validation.json")
    revision = engine["datasetRevision"]
    with content_cache.strict_hashes():
        if not dataset_identity.revision_matches(stage, name, revision):
            raise ValueError("Structural inputs changed after core validation.")
        draft_seeds.install(root, stage, name, proteins, document["selected"])
    report = dataset_builder.dataset_check.check_dataset(stage, name, strict=True)
    dataset_builder.publish(
        dataset_builder.StagedDataset(name, stage, report, ()),
        settings.datasets_root(),
        dataset_id=manifest["datasetId"],
        provenance=provenance,
    )
    document["published"] = name
    preparation.write(folder(root) / "metadata.json", document)
