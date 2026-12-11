"""Revision snapshots and edits within the existing FASTA workspace."""

from __future__ import annotations

import shutil
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from transept import (
    content_cache,
    dataset_builder,
    dataset_identity,
    datasets,
    draft_seeds,
    identification_jobs,
    settings,
    structure_jobs,
    topology_jobs,
)
from transept import fasta_preparation as fasta
from transept.protein_identification import Status

POINTER = "wizard.json"


def info(root: Path) -> dict:
    path = root / POINTER
    return fasta.read(path) if path.is_file() else {}


def active(root: Path) -> Path:
    revision = info(root).get("activeRevision")
    if not revision:
        return root
    return root / "revisions" / str(UUID(revision))


@contextmanager
def editable(root: Path):
    with structure_jobs.lock(root), topology_jobs.locked(root, selection=True):
        document = root / "structures" / "metadata.json"
        if document.is_file() and fasta.read(document).get("published"):
            raise ValueError("Create a new revision to edit a published dataset.")
        yield


def rename(root: Path, label: str) -> None:
    if not label.strip():
        raise ValueError("Enter a dataset display name.")
    with editable(root):
        manifest = fasta.read(root / "preparation.json")
        manifest["displayName"] = label.strip()
        fasta.write(root / "preparation.json", manifest)


def fork(parent: Path, root: Path, name: str) -> Path:
    """Create an editable sibling revision without changing any published inputs."""
    dataset_builder.check_name(name, settings.datasets_root())
    destination = parent / "revisions"
    destination.mkdir(exist_ok=True)
    revision = str(uuid4())
    with structure_jobs.lock(root), topology_jobs.locked(root, selection=True):
        if active(parent) != root:
            raise ValueError("Refresh the dashboard to open the current revision.")
        with TemporaryDirectory(dir=destination) as scratch:
            snapshot = Path(scratch) / revision
            shutil.copytree(
                root,
                snapshot,
                ignore=shutil.ignore_patterns(
                    "revisions",
                    "*.lock",
                    POINTER,
                    "jobs",
                    "job.json",
                    "current.json",
                    "identification-job.json",
                ),
            )
            manifest = fasta.read(snapshot / "preparation.json")
            _rebind(snapshot, manifest["name"], name)
            manifest.update(name=name, displayName=name, revision=revision)
            fasta.write(snapshot / "preparation.json", manifest)
            snapshot.rename(destination / revision)
        fasta.write(parent / POINTER, {**info(parent), "activeRevision": revision})
    return destination / revision


def _rebind(snapshot: Path, old_name: str, name: str) -> None:
    validated = snapshot / "topology" / "validated"
    for bundle in validated.glob("*/metadata.json"):
        meta = fasta.read(bundle)
        meta.setdefault("datasetName", old_name)
        fasta.write(bundle, meta)
    path = snapshot / "structures" / "metadata.json"
    if path.exists():
        state = fasta.read(path)
        published = state.pop("published", None)
        if published:
            state.pop("generated", None)
            _reuse_published(snapshot, published, name, state)
        elif name != old_name:
            state.pop("generated", None)
        fasta.write(path, state)


def _reuse_published(snapshot: Path, previous: str, name: str, state: dict) -> None:
    repository = settings.datasets_root()
    provenance = repository / "structure_provenance" / previous / "core_validation.json"
    if not provenance.is_file():
        return
    revision = fasta.read(provenance)["datasetRevision"]
    if not dataset_identity.revision_matches(repository, previous, revision):
        return
    key = str(uuid4())
    stage = snapshot / "structures" / "validated" / key
    for folder in ("alphafold_pdb", "distances", "structure_provenance"):
        origin = repository / folder / previous
        if origin.is_dir():
            shutil.copytree(origin, stage / folder / name)
    topology = datasets.topology_file(stage, name)
    topology.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(datasets.topology_file(repository, previous), topology)
    reference = datasets.reference_file(repository, previous)
    if reference.is_file():
        target = datasets.reference_file(stage, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(reference, target)
    proteins = datasets.read_topology(topology)
    for tool in datasets.list_seed_tools(repository, previous):
        if tool == "internal" or draft_seeds.record(snapshot, tool):
            continue
        seed = datasets.seed_file(repository, previous, tool)
        if not datasets.seed_problem(seed, proteins):
            target = datasets.seed_file(stage, name, tool)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seed, target)
    state["generated"] = key


def replace(parent: Path, root: Path, filename: str, data: bytes) -> Path:
    """Keep the previous inputs intact and carry forward evidence for identical proteins."""
    checked = fasta.check_fasta(data)
    if checked.errors:
        raise ValueError(" ".join(checked.errors))
    old = fasta.read(root / "preparation.json")
    normalized = "".join(f">{p.internal_id}\n{p.sequence.upper()}\n" for p in checked.proteins)
    if (
        topology_jobs.digest(data) == old["sourceSha256"]
        and content_cache.file_digest(root / "original.fasta") == old["sourceSha256"]
        and content_cache.file_digest(root / "normalized.fasta")
        == topology_jobs.digest(normalized.encode("ascii"))
    ):
        return root
    state = root / "structures" / "metadata.json"
    if state.is_file() and fasta.read(state).get("published"):
        raise ValueError("Create a new revision before replacing published sequences.")
    # A private revision can retain its publication name until publication.
    new = fork(parent, root, old["name"])
    try:
        with editable(new):
            _replace_files(new, checked, filename, data)
    except (OSError, ValueError):
        fasta.write(parent / POINTER, {"activeRevision": root.name if root != parent else None})
        raise
    return new


def _replace_files(root: Path, checked: fasta.FastaCheck, filename: str, data: bytes) -> None:
    manifest = fasta.read(root / "preparation.json")
    selection = fasta.read(root / "selection.json")
    retained = identification_jobs.results(root)
    prediction = topology_jobs.results(root)
    ids = {p.internal_id for p in checked.proteins}
    old = {item["internal_id"] for item in manifest["proteins"]}
    included = [
        p.internal_id
        for p in checked.proteins
        if p.internal_id in selection["included"] or p.internal_id not in old
    ]
    selection["included"] = included if len(included) >= 2 else sorted(ids)
    evidence = {}
    labels = {}
    for protein in checked.proteins:
        key = protein.internal_id
        previous = retained.get(key, {})
        evidence[key] = (
            previous
            if previous.get("sequenceSha256") == protein.sha256
            else {
                "status": Status.UNRESOLVED if selection["identify"] else Status.SKIPPED,
                "sequenceSha256": protein.sha256,
            }
        )
        if prediction.get(key, {}).get("sequenceSha256") == protein.sha256:
            labels[key] = prediction[key]
    normalized = "".join(f">{p.internal_id}\n{p.sequence.upper()}\n" for p in checked.proteins)
    with TemporaryDirectory(dir=root) as base:
        for name, contents in (("original.fasta", data), ("normalized.fasta", normalized.encode())):
            item = Path(base) / name
            item.write_bytes(contents)
            item.replace(root / name)
    manifest.update(
        originalFilename=filename,
        sourceSha256=topology_jobs.digest(data),
        proteins=[asdict(p) for p in checked.proteins],
        warnings=checked.warnings,
    )
    fasta.write(root / "selection.json", selection)
    fasta.write(root / "identification.json", evidence)
    if (folder := root / "topology").exists():
        fasta.write(folder / topology_jobs.RESULTS, labels)
    fasta.write(root / "preparation.json", manifest)
