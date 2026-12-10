"""Validated imported seed snapshots for a FASTA preparation."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from transept import content_cache, datasets
from transept import fasta_preparation as fasta

SEQUENCE_TOOLS = ("kalign", "mafft", "muscle5", "clustalw")
STRUCTURAL_TOOLS = ("foldmason", "usalign", "mtmalign", "mustang")


def _read(root: Path) -> dict:
    path = root / "seed-preparation.json"
    return fasta.read(path) if path.is_file() else {}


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


def save(root: Path, tool: str, source: bytes, proteins: dict, structures: dict) -> None:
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
    records[tool] = {"sha256": digest, "inputs": _signature(root, proteins, structures, tool)}
    fasta.write(root / "seed-preparation.json", records)


def entries(root: Path, proteins: dict, structures: dict) -> list[tuple[str, str, Path]]:
    found = []
    for tool, record in _read(root).items():
        path = root / "seed-artifacts" / f"{record['sha256']}.fasta"
        status = (
            "Review required"
            if content_cache.file_digest(path) != record["sha256"]
            else "Outdated"
            if record["inputs"] != _signature(root, proteins, structures, tool)
            else "Completed"
        )
        found.append((tool, status, path))
    return found


def install(root: Path, stage: Path, name: str, proteins: dict, structures: dict) -> None:
    """Materialize valid imported alignments in the existing publication layout."""
    for tool, status, source in entries(root, proteins, structures):
        target = datasets.seed_file(stage, name, tool)
        if status == "Completed":
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        else:
            target.unlink(missing_ok=True)
