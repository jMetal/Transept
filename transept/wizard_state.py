"""Restore a custom dataset's step states from preparation files."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from transept import (
    content_cache,
    dataset_identity,
    datasets,
    draft_seeds,
    identification_jobs,
    settings,
    structure_jobs,
    structure_preparation,
    topology_jobs,
    topology_preparation,
)
from transept import fasta_preparation as fasta

STEPS = (
    "Sequences and UniProt",
    "Transmembrane topology",
    "Protein structures",
    "Distance matrices",
    "Seed alignments",
    "Review and publication",
)
COMPLETE = "Completed"
PENDING = "Not started"
PARTIAL = "Partially completed"
REVIEW = "Review required"
OLD = "Outdated"
FAILED = "Failed"
BUSY = "In progress"


@dataclass(frozen=True)
class Preparation:
    root: Path
    manifest: dict
    selection: dict
    proteins: dict
    identification: dict
    bundle: Path | None
    structures: dict
    matrix_root: Path | None
    matrix_statuses: dict[str, str]
    seeds: list[tuple[str, str, Path]]
    status: tuple[str, ...]
    published: bool
    revision: str | None

    @property
    def next_step(self) -> int:
        if self.published:
            return 5
        ready = len({self.proteins[key]["sha256"] for key in self.structures["selected"]}) >= 2
        return next(
            (
                i
                for i, value in enumerate(self.status)
                if value != COMPLETE and not (i == 2 and ready and value == PARTIAL)
            ),
            5,
        )


def _sequences(root: Path, manifest: dict) -> str:
    return COMPLETE if fasta.sources_current(root, manifest) else REVIEW


def _topology(root: Path, bundle: Path | None, job: dict) -> str:
    if job.get("state") in topology_jobs.ACTIVE:
        return BUSY
    if bundle:
        return COMPLETE
    folder = root / "topology"
    if (pointer := folder / "metadata.json").is_file():
        record = fasta.read(pointer)
        if record.get("inputSha256") == topology_jobs.digest(topology_jobs.selected(root)[2]):
            return REVIEW
        return OLD
    if job.get("state") in {"failed", "partially completed", "interrupted"}:
        return FAILED
    return REVIEW if topology_jobs.results(root) else PENDING


def _structure_status(root: Path, document: dict, proteins: dict, job: dict) -> str:
    if job.get("status") in structure_jobs.ACTIVE and job["mode"] not in {"matrices", "publish"}:
        return BUSY
    if any(
        not structure_preparation.candidate_current(
            root, document["candidates"][key][selection["candidate"]]
        )
        for key, selection in document["selected"].items()
    ):
        return REVIEW
    if len(document["selected"]) == len(proteins) and proteins:
        return COMPLETE
    if document["selected"]:
        return PARTIAL
    if document["candidates"]:
        return REVIEW
    path = root / "structures" / "metadata.json"
    if path.exists() and fasta.read(path).get("selected"):
        return OLD
    if job.get("status") in {"failed", "interrupted"}:
        return FAILED
    return PENDING


def _matrices(root: Path, manifest: dict, document: dict, proteins: dict) -> tuple:
    name = manifest["name"]
    published = bool(document.get("published"))
    base = (
        settings.datasets_root()
        if published
        else root / "structures" / "validated" / document["generated"]
        if document.get("generated")
        else None
    )
    if base is None:
        old_stage = root / "structures" / "validated"
        outdated = {
            path.name.removesuffix("_D.csv")
            for path in old_stage.glob(f"*/distances/{name}/*_D.csv")
        }
        return None, {key: OLD if key in outdated else PENDING for key in proteins}, None, False
    evidence = base / "structure_provenance" / name / "core_validation.json"
    revision = fasta.read(evidence).get("datasetRevision", {}) if evidence.exists() else {}
    hashes = revision.get("files", {})
    current = bool(revision) and dataset_identity.revision_matches(base, name, revision)
    found = {key: _matrix_status(base, name, key, hashes) for key in proteins}
    return base, found, revision.get("sha256"), current


def _matrix_status(base: Path, name: str, key: str, hashes: dict) -> str:
    folder = base / "distances" / name
    items = (
        (f"distances/{key}", folder / f"{key}_D.csv"),
        (f"indices/{key}", folder / f"{key}_idx.csv"),
        (f"pdb/{key}", datasets.structure_model_file(base, name, key)),
    )
    stamps = [(role, content_cache.file_digest(path)) for role, path in items]
    if all(digest == "-" for _, digest in stamps):
        return PENDING
    if any(hashes.get(role) != digest or digest == "-" for role, digest in stamps):
        return REVIEW
    return COMPLETE


def restore(root: Path) -> Preparation:
    manifest, proteins, _ = topology_jobs.selected(root)
    selection = fasta.read(root / "selection.json")
    evidence = identification_jobs.results(root)
    sequence_status = _sequences(root, manifest)
    bundle = topology_preparation.saved(root) if sequence_status == COMPLETE else None
    topo_status = _topology(root, bundle, topology_jobs.status(root))
    document = (
        structure_preparation.state(root, bundle) if bundle else {"selected": {}, "candidates": {}}
    )
    job = structure_jobs.status(root)
    structure_status = _structure_status(root, document, proteins, job)
    base, matrices, revision, valid = _matrices(root, manifest, document, proteins)
    if valid and structure_status == REVIEW and not document.get("published"):
        valid = False
        matrices = {key: OLD if value == COMPLETE else value for key, value in matrices.items()}
    seeds = _seed_entries(
        root,
        base,
        manifest["name"],
        proteins,
        document["selected"],
        published=bool(document.get("published")),
    )
    published = (
        bool(document.get("published"))
        and valid
        and (
            dataset_identity.managed_id_file(settings.datasets_root(), manifest["name"]).is_file()
            and dataset_identity.registered_identity(
                settings.datasets_root(), settings.datasets_root(), manifest["name"]
            )
            == manifest["datasetId"]
        )
    )
    states = (
        sequence_status,
        topo_status,
        structure_status,
        _matrix_state(root, job, valid, matrices),
        COMPLETE if valid or any(item[1] == COMPLETE for item in seeds) else PENDING,
        COMPLETE if published else PARTIAL if valid else PENDING,
    )
    return Preparation(
        root,
        manifest,
        selection,
        proteins,
        evidence,
        bundle,
        document,
        base,
        matrices,
        seeds,
        states,
        published,
        revision,
    )


@lru_cache(maxsize=128)
def _checked_seed(path: Path, stamp: tuple, sequences: tuple) -> str:
    return (
        REVIEW
        if datasets.seed_problem(
            path, [datasets.Protein(key, sequence, "") for key, sequence in sequences]
        )
        else COMPLETE
    )


def _seed_entries(
    root: Path, base: Path | None, name: str, proteins: dict, selected: dict, *, published=False
) -> list[tuple[str, str, Path]]:
    entries = draft_seeds.entries(root, proteins, selected)
    if base is None:
        return entries
    if published:
        entries = [
            (
                tool,
                _published_seed_status(root, base, name, tool, status),
                datasets.seed_file(base, name, tool),
            )
            for tool, status, _ in entries
        ]
    known = {tool for tool, _, _ in entries}
    sequences = tuple((key, row["sequence"].upper()) for key, row in proteins.items())
    for tool in datasets.list_seed_tools(base, name):
        if tool not in known:
            path = datasets.seed_file(base, name, tool)
            entries.append(
                (tool, _checked_seed(path, content_cache.file_stamp(path), sequences), path)
            )
    return entries


def _published_seed_status(root, base, name, tool, status) -> str:
    digest = content_cache.file_digest(datasets.seed_file(base, name, tool))
    return status if digest == draft_seeds.record(root, tool)["sha256"] else REVIEW


def _matrix_state(root: Path, job: dict, valid: bool, matrices: dict) -> str:
    if job.get("mode") == "matrices":
        if job.get("status") in structure_jobs.ACTIVE:
            return BUSY
        if job.get("status") in {"failed", "interrupted"} and not valid:
            return FAILED
    if valid:
        return COMPLETE
    if OLD in matrices.values():
        return OLD
    if any(status != PENDING for status in matrices.values()):
        return REVIEW
    if any((root / "structures" / "validated").glob("*/structure_provenance")):
        return OLD
    return PENDING
