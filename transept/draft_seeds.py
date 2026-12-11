"""Validated imported and generated seed snapshots for a FASTA preparation."""

from __future__ import annotations

import hashlib
import json
import shutil
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from transept import content_cache, datasets
from transept import fasta_preparation as fasta

SEQUENCE_TOOLS = ("kalign", "mafft", "muscle5", "clustalw")
STRUCTURAL_TOOLS = ("foldmason", "usalign", "mtmalign", "mustang")


def _read(root: Path) -> dict:
    path = root / "seed-preparation.json"
    return fasta.read(path) if path.is_file() else {}


def record(root: Path, tool: str) -> dict:
    """Return evidence for the currently registered variant."""
    return _read(root).get(tool, {})


def _structural_inputs(root: Path, structures: dict) -> list:
    inputs = []
    for key, item in sorted(structures.items()):
        directory = root / "structures" / "candidates" / item["candidate"]
        originals = sorted(directory.glob("original.*"))
        hashes = [(path.name, content_cache.file_digest(path)) for path in originals]
        hashes.append(("mapping.json", content_cache.file_digest(directory / "mapping.json")))
        inputs.append((key, item["candidate"], item["chain"], hashes))
    return inputs


def _signature(root: Path, proteins: dict, structures: dict, tool: str) -> str:
    data = sorted((key, item["sha256"]) for key, item in proteins.items())
    if tool in STRUCTURAL_TOOLS:
        data.append(("structures", _structural_inputs(root, structures)))
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


@lru_cache(maxsize=256)
def _mapped_residues(path: Path, stamp, chain: int) -> tuple[str, str, str]:
    record = fasta.read(path)
    choice = record["choices"][chain]
    residues = [
        [
            row[key]
            for key in ("position", "number", "insertion", "altloc", "name", "residue", "xyz")
        ]
        for row in choice["residues"]
    ]
    digest = hashlib.sha256(json.dumps(residues).encode()).hexdigest()
    return choice["model"], choice["chain"], digest


def input_fingerprint(root: Path, proteins: dict, structures: dict) -> str:
    """Hash ordered original sequences and structural correspondence independently of topology."""
    cohort = [(key, item["sha256"]) for key, item in proteins.items()]
    models = []
    for key, item in sorted(structures.items()):
        directory = root / "structures" / "candidates" / item["candidate"]
        mapping = directory / "mapping.json"
        models.append(
            (
                key,
                _mapped_residues(mapping, content_cache.file_stamp(mapping), item["chain"]),
                [
                    (path.suffix, content_cache.file_digest(path))
                    for path in sorted(directory.glob("original.*"))
                ],
            )
        )
    return hashlib.sha256(json.dumps(["seed-input-v2", cohort, models]).encode()).hexdigest()


def save(
    root: Path,
    tool: str,
    source: bytes,
    proteins: dict,
    structures: dict,
    *,
    provenance: dict | None = None,
) -> None:
    if tool not in (*SEQUENCE_TOOLS, *STRUCTURAL_TOOLS):
        raise ValueError("Unknown seed aligner.")
    if tool in STRUCTURAL_TOOLS and not structures:
        raise ValueError("Select structural inputs before registering a structure-based seed.")
    storage = root / "seed-artifacts"
    storage.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=storage) as temporary:
        path = Path(temporary) / "seed.fasta"
        path.write_bytes(source)
        original = [
            datasets.Protein(key, row["sequence"].upper(), "") for key, row in proteins.items()
        ]
        if problem := datasets.seed_problem(path, original):
            raise ValueError(problem)
        digest = content_cache.file_digest(path)
        path.replace(storage / f"{digest}.fasta")
    records = _read(root)
    inputs = (
        input_fingerprint(root, proteins, structures if tool in STRUCTURAL_TOOLS else {})
        if provenance is not None
        else _signature(root, proteins, structures, tool)
    )
    records[tool] = {"sha256": digest, "inputs": inputs}
    if provenance is not None:
        records[tool]["provenance"] = provenance
    fasta.write(root / "seed-preparation.json", records)


def entries(root: Path, proteins: dict, structures: dict) -> list[tuple[str, str, Path]]:
    found = []
    for tool, record in _read(root).items():
        path = root / "seed-artifacts" / f"{record['sha256']}.fasta"
        status = _status(root, tool, record, path, proteins, structures)
        found.append((tool, status, path))
    return found


def _status(root, tool, record, path, proteins, structures) -> str:
    if content_cache.file_digest(path) != record["sha256"]:
        return "Review required"
    try:
        inputs = (
            input_fingerprint(root, proteins, structures if tool in STRUCTURAL_TOOLS else {})
            if record.get("provenance")
            else _signature(root, proteins, structures, tool)
        )
    except (OSError, ValueError, KeyError, IndexError):
        return "Review required"
    return "Completed" if inputs == record["inputs"] else "Outdated"


def install(root: Path, stage: Path, name: str, proteins: dict, structures: dict) -> None:
    """Materialize valid saved alignments in the existing publication layout."""
    records = _read(root)
    for tool, status, source in entries(root, proteins, structures):
        target = datasets.seed_file(stage, name, tool)
        report = stage / "structure_provenance" / name / "seed_alignments" / f"{tool}.json"
        report.unlink(missing_ok=True)
        if status == "Completed":
            target.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=target.parent) as temporary:
                candidate = Path(temporary) / target.name
                shutil.copyfile(source, candidate)
                if content_cache.file_digest(candidate) != records[tool]["sha256"]:
                    raise ValueError(f"The {tool} alignment changed during publication.")
                candidate.replace(target)
            if provenance := records[tool].get("provenance"):
                report.parent.mkdir(parents=True, exist_ok=True)
                manifest = fasta.read(root / "preparation.json")
                fasta.write(
                    report,
                    {
                        **provenance,
                        "publishedDataset": name,
                        "publishedPreparationRevision": manifest.get("revision"),
                    },
                )
        else:
            target.unlink(missing_ok=True)
