import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from transept import fasta_preparation as fasta
from transept import topology_jobs as jobs
from transept import topology_predictor as provider
from transept import uniprot_import


@pytest.fixture
def draft(transept_home):
    return fasta.create(
        "receptors", "raw.fasta", b">p07550-2\nacd\n>mutant\nADD\n>copy\nACD\n", False
    )


@pytest.fixture
def mock_worker(monkeypatch):
    monkeypatch.setattr(jobs, "_launch", lambda *args: None)


@pytest.fixture
def local():
    return provider.Predictor("local", "1.0.24", (sys.executable,), "CPU")


def _run(root, key):
    jobs.process(root, root / "topology" / "jobs" / key)
    return jobs.status(root)


def _fake_prediction(attempt, limit=None):
    lines = (attempt / "topology_input.fasta").read_text().splitlines()
    records = list(zip(lines[::2], lines[1::2], strict=True))
    result = attempt / provider.NATIVE_TOPOLOGY
    result.write_text(
        "".join(
            f"{header} | TM\n{sequence}\nIMO\n" for header, sequence in reversed(records[:limit])
        )
    )
    return result


def test_validates_dependencies_auth_and_local_configuration(draft, monkeypatch):
    with pytest.raises(PermissionError, match="Authorize"):
        jobs.start(draft, provider.Predictor("remote"))
    monkeypatch.setattr(provider.importlib.util, "find_spec", lambda _: None)
    with pytest.raises(ValueError, match="optional BioLib"):
        jobs.start(draft, provider.Predictor("remote"), authorized=True)
    monkeypatch.setattr(provider.importlib.util, "find_spec", lambda _: True)
    monkeypatch.delenv("BIOLIB_TOKEN", raising=False)
    with pytest.raises(ValueError, match="BIOLIB_TOKEN"):
        jobs.start(draft, provider.Predictor("remote"), authorized=True)
    with pytest.raises(ValueError, match="executable"):
        jobs.start(draft, provider.Predictor("local", command=("/does/not/exist",)))
    with pytest.raises(ValueError, match="1.x"):
        jobs.start(draft, provider.Predictor("local", version="2.0.0"))
    assert not jobs.status(draft)


def test_persists_job_batch_mapping_and_retries_only_missing(
    draft, mock_worker, local, monkeypatch
):
    submitted = []

    def run(config, attempt, timeout, cancelled):
        submitted.append((attempt / "topology_input.fasta").read_text())
        return _fake_prediction(attempt, 1)

    monkeypatch.setattr(provider, "run", run)
    job_id = jobs.start(draft, local)
    assert jobs.start(draft, local) == job_id
    assert jobs.status(draft)["state"] == "interrupted"  # Simulate a lost worker.
    partial = _run(draft, job_id)
    assert partial["state"] == "partially completed"
    assert partial["batches"][0]["failures"] == ["mutant"]
    jobs.retry(draft)
    finished = _run(draft, job_id)
    assert finished["state"] == "completed"
    assert finished["completedAt"]
    assert finished["batches"][0]["attempts"][0]["members"] == ["p07550-2", "mutant"]
    assert submitted == [">p07550-2\nACD\n>mutant\nADD\n", ">mutant\nADD\n"]
    assert jobs.results(draft)["copy"]["sameSequenceReuse"]
    assert not jobs.results(draft)["copy"]["cached"]
    assert jobs.results(draft)["copy"]["proteinId"] == "copy"


def test_cache_is_verified_and_scoped_by_sequence_version_and_configuration(
    draft, mock_worker, local, monkeypatch
):
    sent = []

    def run(config, attempt, timeout, cancelled):
        sent.append((attempt / "topology_input.fasta").read_text())
        return _fake_prediction(attempt)

    def second(name, sequences, config):
        root = fasta.create(name, "test.fa", sequences, False)
        _run(root, jobs.start(root, config))
        return root

    monkeypatch.setattr(provider, "run", run)
    _run(draft, jobs.start(draft, local))
    cached = second("cached", b">custom\nACD\n>other\nADD\n", local)
    assert len(sent) == 1
    assert jobs.results(cached)["custom"]["source"]["originDatasetId"] == draft.name
    assert jobs.results(cached)["custom"]["cached"]
    second("variant", b">custom\nAFD\n>copy\nACD\n", local)
    assert sent[-1] == ">custom\nAFD\n"
    second(
        "version",
        b">custom\nACD\n>copy\nACD\n",
        provider.Predictor("local", "1.0.25", local.command, "CPU"),
    )
    second(
        "model",
        b">custom\nACD\n>copy\nACD\n",
        provider.Predictor("local", "1.0.24", local.command, "GPU"),
    )
    second(
        "parameter",
        b">custom\nACD\n>copy\nACD\n",
        provider.Predictor("local", "1.0.24", (*local.command, "-B"), "CPU"),
    )
    cache = uniprot_import.cache_directory() / "topology"
    file = jobs._cache_file(cache, local.configuration(), jobs.digest(b"ACD"))
    file.write_text("corrupted")
    second("repair", b">custom\nACD\n>copy\nACD\n", local)
    assert len(sent) == 6


def test_failed_batch_does_not_repeat_successful_batch(draft, mock_worker, local, monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "BATCH_PROTEINS", 1)

    def run(config, attempt, timeout, cancelled):
        calls.append(attempt.parent.name)
        if len(calls) == 1:
            raise ConnectionError("simulated connection failure")
        return _fake_prediction(attempt)

    monkeypatch.setattr(provider, "run", run)
    key = jobs.start(draft, local)
    assert _run(draft, key)["state"] == "partially completed"
    assert "connection failure" in jobs.status(draft)["batches"][0]["error"]
    jobs.retry(draft)
    assert _run(draft, key)["state"] == "completed"
    assert calls == ["batch-0001", "batch-0002", "batch-0001"]


def test_remote_adapter_pins_version_and_resumes_recorded_job(tmp_path, monkeypatch):
    calls = []

    class Result:
        id = "remote-id"

        def wait(self):
            calls.append("wait")

        def get_status(self):
            return "completed"

        def get_exit_code(self):
            return 0

        def save_files(self, output_dir):
            (Path(output_dir) / provider.NATIVE_TOPOLOGY).write_text(">a | TM\nACD\nIMO\n")

    def cli(**kwargs):
        calls.append(kwargs)
        return Result()

    def lookup(job_id):
        calls.append(job_id)
        return Result()

    app = SimpleNamespace(
        cli=cli, version={"major": 1, "minor": 0, "patch": 24, "public_id": "version-id"}
    )
    monkeypatch.setitem(
        sys.modules, "biolib", SimpleNamespace(load=lambda name: app, get_job=lookup)
    )
    provider.fetch_remote(tmp_path, "DTU/DeepTMHMM:1.0.24")
    assert fasta.read(tmp_path / "remote.json")["releaseId"] == "version-id"
    provider.fetch_remote(tmp_path, "DTU/DeepTMHMM:1.0.24")
    assert calls == [
        {"args": "--fasta topology_input.fasta", "blocking": False},
        "wait",
        "remote-id",
        "wait",
    ]


def _wrapper(tmp_path, body):
    script = tmp_path / "mock_deeptmhmm.py"
    script.write_text(body)
    return (sys.executable, str(script))


def _await_state(root, expected):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        state = jobs.status(root)["state"]
        if state == expected:
            return
        time.sleep(0.025)
    pytest.fail(f"Expected {expected}, got {jobs.status(root)}")


def test_detached_local_prediction_runs_once_and_leaves_native_output(draft, tmp_path):
    command = _wrapper(
        tmp_path,
        """
import sys
from pathlib import Path
source, out = map(Path, sys.argv[1:])
lines = source.read_text().splitlines()
out.mkdir()
(out / "predicted_topologies.3line").write_text("".join(
    f"{header} | TM\n{seq}\nIMO\n" for header, seq in zip(lines[::2], lines[1::2])
))
(out / "TMRs.gff3").write_bytes(b"original evidence")
""".replace(" | TM\n{seq}\nIMO\n", " | TM\\n{seq}\\nIMO\\n"),
    )
    key = jobs.start(draft, provider.Predictor("local", command=command, model="CPU"))
    _await_state(draft, "completed")
    assert jobs.status(draft)["jobId"] == key
    record = jobs.results(draft)["mutant"]
    raw = Path(record["source"]["nativeFile"])
    assert raw.with_name("TMRs.gff3").read_bytes() == b"original evidence"
    assert not record["cached"]


@pytest.mark.parametrize("behaviour", ["timeout", "cancel", "bad-exit"])
def test_local_cancellation_timeout_and_failure(draft, tmp_path, behaviour):
    body = "raise SystemExit(23)" if behaviour == "bad-exit" else "import time; time.sleep(30)"
    predictor = provider.Predictor(
        "local",
        command=_wrapper(tmp_path, body),
        model="CPU",
        timeout=10 if behaviour == "cancel" else 1,
    )
    key = jobs.start(draft, predictor)
    if behaviour == "cancel":
        _await_state(draft, "running")
        jobs.cancel(draft, key)
        _await_state(draft, "cancelled")
    else:
        _await_state(draft, "failed")
        expected = "wait time" if behaviour == "timeout" else "code 23"
        assert expected in jobs.status(draft)["batches"][0]["error"]
    assert not jobs.results(draft)


def test_lock_prevents_concurrent_submissions_and_stale_consent(draft, local):
    with jobs.locked(draft), pytest.raises(ValueError, match="already active"):
        jobs.start(draft, local)
    with pytest.raises(ValueError, match="Selection changed"):
        jobs.start(draft, local, input_sha256="stale-selection")


def test_remote_disconnect_resumes_the_same_attempt(draft, mock_worker, monkeypatch):
    calls = []
    monkeypatch.setattr(provider.importlib.util, "find_spec", lambda _: True)
    monkeypatch.setenv("BIOLIB_TOKEN", "mock-token")
    monkeypatch.setattr(jobs, "BATCH_PROTEINS", 1)

    def run(config, attempt, timeout, cancelled):
        calls.append(attempt)
        if len(calls) == 1:
            fasta.write(attempt / "remote.json", {"id": "mock-remote-id"})
            raise TimeoutError("mock connection timeout")
        return _fake_prediction(attempt)

    monkeypatch.setattr(provider, "run", run)
    key = jobs.start(draft, provider.Predictor("remote"), authorized=True)
    assert _run(draft, key)["state"] == "failed"
    assert len(calls) == 1
    with pytest.raises(PermissionError, match="Authorize"):
        jobs.retry(draft)
    jobs.retry(draft, authorized=True)
    assert _run(draft, key)["state"] == "completed"
    assert calls[0] == calls[1] != calls[2]
    assert "mock-token" not in str(jobs.status(draft))


def test_cancelled_remote_never_starts_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(provider.subprocess, "Popen", lambda *_: pytest.fail("remote request"))
    with pytest.raises(provider.Cancelled):
        provider.run({"mode": "remote"}, tmp_path, 5, lambda: True)
