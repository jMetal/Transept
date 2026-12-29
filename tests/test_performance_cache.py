import hashlib
import os
from pathlib import Path
from threading import Event

import numpy as np
import pytest

from transept import baselines, content_cache, dataset_check, dataset_identity, datasets, settings


def test_validation_reuses_reports_and_detects_file_changes(data_root, monkeypatch):
    calls = 0
    loadtxt = np.loadtxt

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        return loadtxt(*args, **kwargs)

    monkeypatch.setattr(np, "loadtxt", count)
    original = dataset_check.check_dataset(data_root, "toy")
    initial_loads = calls
    assert initial_loads > 0
    assert dataset_check.check_dataset(data_root, "toy") == original
    assert calls == initial_loads

    matrix = data_root / "distances/toy/p1_D.csv"
    replacement = matrix.with_suffix(".tmp")
    replacement.write_text("0,-1\n-1,0\n")
    replacement.replace(matrix)
    entries = dataset_check.catalogue(
        [settings.Repository("Toy", str(data_root))], show_cached=True
    )
    assert entries[0].report.status is dataset_check.Status.PENDING
    assert calls == initial_loads
    invalid = dataset_check.check_dataset(data_root, "toy")
    assert calls > initial_loads
    assert invalid.structures < original.structures
    matrix.unlink()
    assert dataset_check.check_dataset(data_root, "toy") != invalid
    matrix.write_text("0,3\n3,0\n")
    assert dataset_check.check_dataset(data_root, "toy") == original


def test_validation_does_not_cache_a_changed_input(data_root, monkeypatch):
    validate = dataset_check._check_dataset
    reference = datasets.reference_file(data_root, "toy")

    def change(*args):
        report = validate(*args)
        reference.parent.mkdir(exist_ok=True)
        reference.write_text(">p1\nA\n")
        return report

    monkeypatch.setattr(dataset_check, "_check_dataset", change)
    report = dataset_check.check_dataset(data_root, "toy")
    assert "changed during validation" in report.checks[0].message
    monkeypatch.setattr(dataset_check, "_check_dataset", validate)
    assert any(
        "Invalid reference" in c.message
        for c in dataset_check.check_dataset(data_root, "toy").checks
    )


def test_file_and_jar_hashes_are_reused_and_invalidated(tmp_path, monkeypatch):
    read = hashlib.file_digest
    reads = []

    def count(source, algorithm):
        reads.append(source.name)
        return read(source, algorithm)

    monkeypatch.setattr(hashlib, "file_digest", count)
    jar = tmp_path / "core.jar"
    jar.write_bytes(b"first")
    before = baselines.jar_fingerprint(str(jar))
    assert baselines.jar_fingerprint(str(jar)) == before
    assert len(reads) == 1
    with content_cache.strict_hashes():
        assert baselines.jar_fingerprint(str(jar)) == before
    stamp = jar.stat()
    jar.write_bytes(b"other")
    os.utime(jar, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert baselines.jar_fingerprint(str(jar)) != before
    jar.unlink()
    assert baselines.jar_fingerprint(str(jar)) == "-"
    jar.write_bytes(b"first")
    assert baselines.jar_fingerprint(str(jar)) == before
    assert len(reads) == 4


def test_hash_rejects_a_file_replaced_during_the_read(tmp_path, monkeypatch):
    source = tmp_path / "data"
    source.write_bytes(b"first")
    read = hashlib.file_digest

    def replace(file, algorithm):
        result = read(file, algorithm)
        newest = tmp_path / "new"
        newest.write_bytes(b"other")
        newest.replace(source)
        return result

    monkeypatch.setattr(hashlib, "file_digest", replace)
    with pytest.raises(content_cache.InputChangedError):
        content_cache.file_digest(source)


def test_digest_cache_has_a_fixed_capacity(monkeypatch):
    monkeypatch.setattr(content_cache, "_read_digest", lambda *args: "digest")
    cache = content_cache._cached_digest
    cache.cache_clear()
    try:
        capacity = cache.cache_info().maxsize
        for index in range(capacity + 1):
            cache(Path(f"test-content-{index}"), (0, index, 0, 0, 0))
        assert cache.cache_info().currsize == capacity
    finally:
        cache.cache_clear()


def test_background_report_returns_promptly_and_publishes_once(tmp_path, monkeypatch):
    report = tmp_path / "scores.csv"
    started, release = Event(), Event()
    commands = []

    def score(args, **kwargs):
        commands.append(args)
        started.set()
        assert release.wait(10)
        Path(args[1]).write_text("complete\n")

    monkeypatch.setattr(content_cache.subprocess, "run", score)

    def command(path):
        return ["java", str(path)]

    with content_cache.background_reports() as states:
        assert not content_cache.compute_report(report, command, 10, lambda: True)
    assert started.wait(10)
    try:
        assert states == {"pending"} and not report.exists()
        with content_cache.background_reports() as repeated:
            assert not content_cache.compute_report(report, command, 10, lambda: True)
        assert repeated == {"pending"}
    finally:
        release.set()
    assert content_cache._REPORT_JOBS[report].result(timeout=10)
    assert len(commands) == 1
    assert report.read_text() == "complete\n"


def test_report_does_not_publish_after_its_input_changes(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.write_text("original")
    report = tmp_path / "report.csv"
    expected = content_cache.file_digest(source)

    def score(args, **kwargs):
        Path(args[1]).write_text("stale")
        source.write_text("new")
        source.write_text("original")

    monkeypatch.setattr(content_cache.subprocess, "run", score)
    assert not content_cache.compute_report(
        report,
        lambda output: ["java", str(output)],
        10,
        lambda: content_cache.file_digest(source) == expected,
    )
    assert not report.exists()


@pytest.mark.usefixtures("transept_home")
def test_resolving_a_relocated_revision_prefers_the_registered_root(tmp_path, monkeypatch):
    archived = tmp_path / "archived"
    registered = tmp_path / "registered"
    checked = []

    def matches(root, dataset, revision):
        checked.append(root)
        return True

    monkeypatch.setattr(dataset_identity, "revision_matches", matches)
    monkeypatch.setattr(settings, "EXAMPLES", registered)
    configured = settings.Settings("tool.jar")
    assert settings.data_root_of_run(configured, str(archived), "toy", {}) == str(registered)
    assert checked == [registered]
