import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import copytree
from threading import Barrier

from transept import (
    baselines,
    content_cache,
    dataset_identity,
    datasets,
    reference_scores,
    runs,
    settings,
)


def test_should_keep_distinct_persistent_ids_for_homonyms(tmp_path: Path):
    registry = tmp_path / "registry"

    def identify(root):
        return dataset_identity.identity(registry, root, "toy", managed=False)

    with ThreadPoolExecutor(max_workers=4) as executor:
        ids = set(executor.map(identify, [tmp_path / "one"] * 8))
    assert len(ids) == 1
    assert identify(tmp_path / "two") not in ids


def test_should_only_resolve_the_exact_revision_after_relocation(data_root, tmp_path):
    moved = copytree(data_root, tmp_path / "moved")
    files = {"topology": datasets.topology_file(data_root, "toy"), "reference": data_root / "none"}
    for protein in datasets.read_topology(files["topology"]):
        folder = data_root / "distances" / "toy"
        files[f"distances/{protein.id}"] = folder / f"{protein.id}_D.csv"
        files[f"indices/{protein.id}"] = folder / f"{protein.id}_idx.csv"
        files[f"pdb/{protein.id}"] = datasets.structure_model_file(data_root, "toy", protein.id)
    hashes = {role: content_cache.file_digest(path) for role, path in files.items()}
    revision = {
        "format": dataset_identity.FORMAT,
        "sha256": dataset_identity.revision_digest(hashes),
        "files": hashes,
    }
    configured = settings.Settings("tool.jar", [settings.Repository("Moved", str(moved))])
    assert settings.data_root_of_run(configured, "/gone", "toy", revision) == str(moved)
    datasets.topology_file(moved, "toy").write_text(">p1\nAC\nMM\n")
    assert settings.data_root_of_run(configured, "/gone", "toy", revision) == ""


def test_should_invalidate_caches_when_bytes_change_with_the_same_size_and_time(tmp_path):
    root = tmp_path / "root"
    topology = datasets.topology_file(root, "toy")
    topology.parent.mkdir(parents=True)
    topology.write_text(">p1\nAC\nMM\n")
    stat = topology.stat()
    jar = "tool.jar"

    def keys():
        return (
            baselines.cache_file(tmp_path, str(root), "toy", "VERIFIED", jar),
            reference_scores._fingerprint(jar, str(root), "toy", tmp_path, "*.fasta"),
            dataset_identity.seed_cache_root(tmp_path, jar, root, "toy"),
        )

    original = keys()
    assert keys() == original
    topology.write_text(">p1\nAC\nSS\n")
    os.utime(topology, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert all(changed != initial for changed, initial in zip(keys(), original, strict=True))


def test_should_link_a_moved_external_dataset_without_replacing_an_existing_id(tmp_path):
    registry = tmp_path / "dataset-identities"
    original, relocated, other = (tmp_path / name for name in ("original", "relocated", "other"))
    dataset_id = dataset_identity.identity(registry, original, "toy", managed=False)
    other_id = dataset_identity.identity(registry, other, "toy", managed=False)
    assert dataset_identity.bind_external(registry, relocated, "toy", dataset_id)
    assert dataset_identity.identity(registry, relocated, "toy", managed=False) == dataset_id
    assert not dataset_identity.bind_external(registry, other, "toy", dataset_id)
    assert dataset_identity.identity(registry, other, "toy", managed=False) == other_id

    history = runs.run_of(tmp_path, "toy", "finished")
    history.results.mkdir(parents=True)
    (history.results / "metadata.json").write_text(json.dumps({"datasetId": dataset_id}))
    (history.results / "config.json").write_text(json.dumps({"dataRoot": str(original)}))
    assert runs.finished_runs_of(tmp_path, "toy", str(relocated)) == [history]
    assert runs.finished_runs_of(tmp_path, "toy", str(other)) == []


def test_should_publish_complete_reports_for_concurrent_requests(tmp_path):
    report = tmp_path / "reports" / "score.csv"
    barrier = Barrier(2)

    def command(output):
        return [sys.executable, "-c", "from pathlib import Path; import sys; "
                "Path(sys.argv[1]).write_text('valid')", str(output)]

    def request(_):
        barrier.wait(timeout=10)
        return content_cache.compute_report(report, command, 10, lambda: True)

    with ThreadPoolExecutor(max_workers=2) as executor:
        successes = list(executor.map(
            request,
            range(2),
        ))

    assert all(successes)
    assert report.read_text() == "valid"
    assert list(report.parent.glob("*.csv")) == [report]


def test_revision_vector_in_java_string_order():
    import hashlib

    # U+10000 starts with D800 in UTF-16, before U+E000 despite its larger code point.
    files = {"pdb/\ue000": "-", "pdb/\U00010000": hashlib.sha256(b"").hexdigest()}
    payload = (
        b"transept-dataset-v1\n"
        b"7064622ff0908080\te3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855\n"
        b"7064622fee8080\t-\n"
    )
    expected = hashlib.sha256(payload).hexdigest()
    assert dataset_identity.revision_digest(files) == expected
    assert dataset_identity.revision_digest(dict(reversed(files.items()))) == expected
    assert dataset_identity.revision_digest({"pdb/é": "-"}) != dataset_identity.revision_digest(
        {"pdb/e\u0301": "-"}
    )
