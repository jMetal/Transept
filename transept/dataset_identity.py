"""Persistent identities for datasets and matching of recorded input revisions."""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from transept import content_cache, datasets

FORMAT = "transept-dataset-v1"


def managed_id_file(root: Path, dataset: str) -> Path:
    return root / ".dataset-ids" / f"{dataset}.uuid"


def external_id_file(registry: Path, root: Path, dataset: str) -> Path:
    locator = f"{root.resolve()}\0{dataset}".encode()
    return registry / f"{hashlib.sha256(locator).hexdigest()}.uuid"


def registered_identity(registry: Path, root: Path, dataset: str) -> str | None:
    """Read the identity of a managed or registered external dataset."""
    for path in (managed_id_file(root, dataset), external_id_file(registry, root, dataset)):
        if path.is_file():
            return str(UUID(path.read_text(encoding="ascii").strip()))
    return None


def _register(path: Path, dataset_id: str) -> str:
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as scratch:
            candidate = Path(scratch) / "dataset.uuid"
            candidate.write_text(f"{dataset_id}\n", encoding="ascii")
            try:
                path.hardlink_to(candidate)
            except FileExistsError:
                pass
    return str(UUID(path.read_text(encoding="ascii").strip()))


def identity(registry: Path, root: Path, dataset: str, *, managed: bool) -> str:
    """Get or register the identity, publishing a complete UUID even on concurrent launches."""
    existing = registered_identity(registry, root, dataset)
    if existing:
        return existing
    path = managed_id_file(root, dataset) if managed else external_id_file(registry, root, dataset)
    return _register(path, str(uuid4()))


def bind_external(registry: Path, root: Path, dataset: str, dataset_id: str) -> bool:
    """Associate a verified new location, preserving an identity already assigned there."""
    existing = registered_identity(registry, root, dataset)
    expected = str(UUID(dataset_id))
    return (
        existing or _register(external_id_file(registry, root, dataset), expected)
    ) == expected


def revision_digest(files: dict[str, str]) -> str:
    """Reproduce the engine's versioned SHA-256 over the role-to-digest map."""
    digest = hashlib.sha256(f"{FORMAT}\n".encode())
    for role in sorted(files, key=lambda value: value.encode("utf-16-be")):
        digest.update(f"{role.encode().hex()}\t{files[role]}\n".encode())
    return digest.hexdigest()


def revision_matches(root: Path, dataset: str, revision: dict) -> bool:
    """Check the exact files recorded by the engine, including the absence of optional inputs."""
    if revision.get("format") != FORMAT or not revision.get("sha256"):
        return False
    recorded = revision.get("files")
    if not isinstance(recorded, dict) or revision_digest(recorded) != revision["sha256"]:
        return False
    topology = datasets.topology_file(root, dataset)
    if not topology.is_file():
        return False
    try:
        topology_stamp = content_cache.file_stamp(topology)
        proteins = datasets.read_topology(topology)
        paths = {"topology": topology, "reference": datasets.reference_file(root, dataset)}
        distances = root / "distances" / dataset
        for protein in proteins:
            paths[f"distances/{protein.id}"] = distances / f"{protein.id}_D.csv"
            paths[f"indices/{protein.id}"] = distances / f"{protein.id}_idx.csv"
            paths[f"pdb/{protein.id}"] = datasets.structure_model_file(root, dataset, protein.id)
        stamps = {role: content_cache.file_stamp(path) for role, path in paths.items()}
        hashes = {role: content_cache.file_digest(path) for role, path in paths.items()}
        return (
            recorded == hashes
            and stamps["topology"] == topology_stamp
            and stamps == {role: content_cache.file_stamp(path) for role, path in paths.items()}
        )
    except (OSError, ValueError):
        return False


def confirm_binding(
    registry: Path, root: Path, dataset: str, dataset_id: str, revision: dict
) -> bool:
    """Re-read the archived inputs before assigning the UUID to a new location."""
    with content_cache.strict_hashes():
        return revision_matches(root, dataset, revision) and bind_external(
            registry, root, dataset, dataset_id
        )


def seed_cache_root(runs_root: Path, jar: str, root: Path, dataset: str) -> Path:
    """Scope prepared seeds by location, topology content and the exact engine build."""
    key = content_cache.fingerprint(
        "prepared-seeds",
        [str(root.resolve()), content_cache.file_digest(Path(jar))],
        [datasets.topology_file(root, dataset)],
    )
    return runs_root / "prepared-seeds" / key
