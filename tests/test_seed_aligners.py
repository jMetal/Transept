"""Optional executables, strict adapter output and durable alignment jobs."""

import hashlib
from subprocess import CompletedProcess, TimeoutExpired

import pytest

from transept import (
    datasets,
    draft_seeds,
    seed_aligners,
    seed_inputs,
    seed_jobs,
    structure_preparation,
    topology_preparation,
    wizard_state,
)
from transept import fasta_preparation as fasta

FASTA = b">one\nAGW\n>two\nAYW\n>three\nACW\n"
NATIVE = ">P0000001\nAGW\n>P0000002\nAYW\n>P0000003\nACW\n"
TOOLS = tuple(seed_aligners.TOOLS)


@pytest.fixture
def seed_draft(transept_home):
    return fasta.create("seed_tests", "test.fasta", FASTA, False)


@pytest.fixture
def seed_structures(seed_draft):
    topology = b">one | TM\nAGW\nIMO\n>two | TM\nAYW\nIMO\n>three | TM\nACW\nIMO\n"
    topology_preparation.import_file(seed_draft, topology)
    bundle = topology_preparation.save(seed_draft)
    structure_preparation.folder(seed_draft).mkdir()
    for key, residue in (("one", "GLY"), ("two", "TYR"), ("three", "CYS")):
        lines = []
        for index, name in enumerate(("ALA", residue, "TRP"), 1):
            for number, atom in enumerate(("N", "CA", "C", "O"), 1):
                lines.append(
                    f"ATOM  {4 * index + number:5d} {atom:^4s} {name} A{index:4d}    "
                    f"{index:8.3f}{number:8.3f}{0:8.3f}{1:6.2f}{90:6.2f}"
                    f"           {atom[0]}\n"
                )
        document = structure_preparation.state(seed_draft, bundle)
        item = structure_preparation.inspect(
            seed_draft,
            bundle,
            key,
            "".join(lines).encode(),
            ".pdb",
            {"source": "Fixture"},
        )
        document["candidates"][key] = {item["candidate"]: item}
        structure_preparation.update(seed_draft, bundle, document)
        structure_preparation.accept(seed_draft, bundle, key, item["candidate"], 0)
    return seed_draft


def test_discovery_validates_output_and_caches_probe(tmp_path, monkeypatch):
    binary = tmp_path / "muscle"
    binary.touch(mode=0o755)
    calls = []

    def probe(argv, **kwargs):
        calls.append(argv)
        return CompletedProcess(argv, 0, "muscle 5.3.linux64")

    monkeypatch.setattr(seed_aligners.subprocess, "run", probe)
    found = seed_aligners._discover("muscle5", "", str(tmp_path))
    assert found.status == "Available"
    assert found.version == "5.3"
    assert seed_aligners._discover("muscle5", "", str(tmp_path)) == found
    assert calls == [[str(binary), "-version"]]
    seed_aligners.refresh()
    seed_aligners._discover("muscle5", "", str(tmp_path))
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("banner", "code", "status"),
    [
        ("MUSCLE v3.8.31", 0, "Unsupported version"),
        ("Unknown executable", 0, "Compatibility unknown"),
        ("muscle 5.3.linux64", 99, "Compatibility unknown"),
    ],
)
def test_discovery_rejects_unsupported_executables(tmp_path, monkeypatch, banner, code, status):
    binary = tmp_path / "muscle"
    binary.touch(mode=0o755)
    monkeypatch.setattr(
        seed_aligners.subprocess,
        "run",
        lambda *args, **kwargs: CompletedProcess(args, code, banner),
    )
    assert seed_aligners._discover("muscle5", str(binary), "").status == status


def test_missing_and_broken_probes(tmp_path, monkeypatch):
    assert seed_aligners._discover("mafft", "", str(tmp_path)).status == "Not installed"
    binary = tmp_path / "noexec"
    binary.touch()
    assert seed_aligners._discover("mafft", str(binary), "").status == "Not executable"
    binary.chmod(0o755)
    seed_aligners.refresh()

    def timeout(*args, **kwargs):
        raise TimeoutExpired(args, 1)

    monkeypatch.setattr(seed_aligners.subprocess, "run", timeout)
    assert seed_aligners._discover("mafft", str(binary), "").status == "Compatibility unknown"


@pytest.mark.parametrize(
    ("tool", "expected"),
    [
        (
            "kalign",
            ["-i", "input.fasta", "-o", "alignment.fasta", "--type", "protein", "--nthreads", "2"],
        ),
        ("mafft", ["--amino", "--thread", "2", "input.fasta"]),
        ("muscle5", ["-align", "input.fasta", "-output", "alignment.fasta", "-threads", "2"]),
        (
            "clustalw",
            ["-INFILE=input.fasta", "-TYPE=PROTEIN", "-OUTPUT=FASTA", "-OUTFILE=alignment.fasta"],
        ),
        ("foldmason", ["easy-msa", "structures", "alignment", "temporary", "--threads", "2"]),
        (
            "usalign",
            [
                "-dir",
                "structures/",
                "chains.txt",
                "-suffix",
                ".pdb",
                "-mm",
                "4",
                "-mol",
                "prot",
                "-outfmt",
                "1",
            ],
        ),
        ("mtmalign", ["-i", "structures.txt"]),
        ("mustang", ["-i", "structures/P0000001.pdb", "-o", "alignment", "-F", "fasta"]),
    ],
)
def test_commands_use_native_modes_with_integration_arguments(tool, expected):
    assert seed_aligners.command(tool, "/aligner", {}, 2, ["P0000001"]) == ["/aligner", *expected]


@pytest.mark.parametrize(
    ("tool", "option", "value", "argument"),
    [
        ("kalign", "mode", "fast", "--mode"),
        ("mafft", "strategy", "Auto", "--auto"),
        ("muscle5", "mode", "super5", "-super5"),
        ("clustalw", "clustering", "UPGMA", "-CLUSTERING=UPGMA"),
        ("foldmason", "refinement", 1, "--refine-iters"),
        ("mustang", "superposition", "OFF", "-s"),
        ("usalign", "mode", "Fast", "-fast"),
        ("mtmalign", "superposition", "superposition.pdb", "-o"),
    ],
)
def test_documented_custom_options(tool, option, value, argument):
    assert argument in seed_aligners.command(tool, "/aligner", {option: value}, 1, [])
    with pytest.raises(ValueError, match="Invalid"):
        seed_aligners.command(tool, "/aligner", {option: "; arbitrary command"}, 1, [])


@pytest.mark.parametrize(
    ("contents", "diagnostic"),
    [
        (NATIVE.replace(">P0000003\nACW\n", ""), "Missing output rows"),
        (NATIVE + ">P0000001\nAGW\n", "Duplicate"),
        (NATIVE.replace("P0000003", "unknown"), "Unexpected"),
        (NATIVE.replace("ACW", "ACW-"), "aligned length"),
        (NATIVE.replace("ACW", "AC"), "aligned length"),
        (NATIVE.replace("ACW", "AC-"), "has 2 residues"),
        (NATIVE.replace("ACW", "ACWW"), "aligned length"),
        (NATIVE.replace("ACW", "CAW"), "residue 1"),
        (NATIVE.replace("ACW", "A?W"), "Invalid FASTA"),
        (NATIVE.replace("ACW", "AVW"), "residue 2"),
    ],
)
def test_normalization_rejects_scientific_differences(seed_draft, tmp_path, contents, diagnostic):
    proteins = wizard_state.restore(seed_draft).proteins
    raw = tmp_path / "raw.fasta"
    raw.write_text(contents)
    aliases = {f"P{index:07d}": key for index, key in enumerate(proteins, 1)}
    with pytest.raises(ValueError, match=diagnostic):
        seed_inputs.normalize(raw, tmp_path / "aligned.fasta", aliases, proteins, "kalign")


def _installation(tmp_path):
    binary = tmp_path / "aligner"
    binary.write_bytes(b"test executable")
    return seed_aligners.Installation(
        "Available",
        str(binary),
        "test",
        hashlib.sha256(binary.read_bytes()).hexdigest(),
    )


def _queued(monkeypatch, root, tool, tmp_path, **config):
    installation = _installation(tmp_path)
    monkeypatch.setattr(seed_aligners, "discover", lambda: {tool: installation})

    def launch(root, records, parallel):
        batch = root / "alignments" / "jobs" / "batch"
        for job in records:
            work = batch / job["id"]
            work.mkdir(parents=True)
            fasta.write(work / "job.json", job)

    monkeypatch.setattr(seed_jobs, "_launch", launch)
    assert seed_jobs.start(root, {tool: config}, 1, 1, 60) == 1
    return next((root / "alignments" / "jobs").glob("*/*/job.json")).parent


@pytest.mark.parametrize("tool", TOOLS)
def test_adapters_validate_and_publish_existing_layout(
    seed_structures, tool, tmp_path, monkeypatch
):
    work = _queued(monkeypatch, seed_structures, tool, tmp_path)

    def fake_process(work, job):
        expected = work / seed_aligners.TOOLS[tool].output
        expected.parent.mkdir(parents=True, exist_ok=True)
        contents = NATIVE
        if tool in ("usalign", "mtmalign", "mustang"):
            contents = contents.replace("\nAGW", ".pdb:A\nagw").replace("\nAYW", ".pdb\nAYW")
        if tool == "usalign":
            contents += "# Lali=3\n$$$$\n"
        expected.write_text(contents)
        return 0

    monkeypatch.setattr(seed_jobs, "_run", fake_process)
    seed_jobs.execute(seed_structures, work)
    record = fasta.read(work / "job.json")
    assert record["status"] == "Validated", record
    assert record["length"] == 3
    assert record["validatedSha256"] == hashlib.sha256(FASTA).hexdigest()
    if seed_aligners.TOOLS[tool].structural:
        manifest = record["inputs"]
        assert manifest["aliases"]["P0000001"] == "one"
        assert manifest["structures"]["P0000001"]["chain"] == "A"
        assert (work / "structures" / "P0000001.pdb").is_file()
    state = wizard_state.restore(seed_structures)
    stage = tmp_path / "stage"
    draft_seeds.install(
        seed_structures, stage, "seed_tests", state.proteins, state.structures["selected"]
    )
    seed = datasets.seed_file(stage, "seed_tests", tool)
    assert seed.read_bytes() == FASTA
    assert not datasets.seed_file(stage, "seed_tests", "internal").exists()
    assert (
        stage / "structure_provenance" / "seed_tests" / "seed_alignments" / f"{tool}.json"
    ).exists()


def test_missing_structures_do_not_disable_sequence_aligners(seed_draft):
    assert len(seed_jobs.inputs(seed_draft, "mafft")[1]) == 3
    for tool in draft_seeds.STRUCTURAL_TOOLS:
        with pytest.raises(ValueError, match="complete structural models"):
            seed_jobs.inputs(seed_draft, tool)


def test_wrong_structural_association_is_rejected(seed_structures, tmp_path):
    _, proteins, state, _ = seed_jobs.inputs(seed_structures, "usalign")
    state["selected"]["one"], state["selected"]["two"] = (
        state["selected"]["two"],
        state["selected"]["one"],
    )
    with pytest.raises((ValueError, KeyError)):
        seed_inputs.prepare(tmp_path, seed_structures, proteins, state, "usalign")


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("cancel", "Cancelled"),
        ("missing", "Failed"),
        ("exit", "Failed"),
        ("partial", "Incompatible"),
    ],
)
def test_job_failure_does_not_register_seed(seed_draft, tmp_path, monkeypatch, mode, expected):
    work = _queued(monkeypatch, seed_draft, "mafft", tmp_path)
    if mode == "cancel":
        seed_jobs.cancel(work)

    def output(work, job):
        if mode == "partial":
            (work / "stdout.log").write_text(">P0000001\nAGW\n")
        return 17 if mode == "exit" else 0

    monkeypatch.setattr(seed_jobs, "_run", output)
    seed_jobs.execute(seed_draft, work)
    assert fasta.read(work / "job.json")["status"] == expected
    assert not draft_seeds.record(seed_draft, "mafft")


def test_timeout_terminates_process_group_and_keeps_logs(tmp_path, monkeypatch):
    class Process:
        pid = 123
        returncode = None

        def poll(self):
            return None

        def wait(self):
            return -9

    calls = []

    def popen(argv, **kwargs):
        calls.append(argv)
        kwargs["stderr"].write(b"tool diagnostic")
        return Process()

    monkeypatch.setattr(seed_jobs.subprocess, "Popen", popen)
    monkeypatch.setattr(seed_jobs.os, "killpg", lambda pid, sig: calls.append((pid, sig)))
    job = {"command": ["/tool", "input.fasta"], "threads": 1, "timeout": 0}
    with pytest.raises(TimeoutError):
        seed_jobs._run(tmp_path, job)
    assert calls == [["/tool", "input.fasta"], (123, seed_jobs.signal.SIGKILL)]
    assert (tmp_path / "stderr.log").read_bytes() == b"tool diagnostic"
    assert job["exitStatus"] == -9


def test_interrupted_worker_recovery_and_retry(seed_draft, tmp_path, monkeypatch):
    work = _queued(monkeypatch, seed_draft, "mafft", tmp_path)
    assert seed_jobs.jobs(seed_draft)[0][1]["status"] == "Interrupted"
    assert seed_jobs.retry(seed_draft, work, 1, 1, 60) == 1
    assert len(seed_jobs.jobs(seed_draft)) == 2


def test_cache_reuse_and_duplicate_prevention(seed_draft, tmp_path, monkeypatch):
    work = _queued(monkeypatch, seed_draft, "mafft", tmp_path)
    queued = fasta.read(work / "job.json")
    with monkeypatch.context() as patch:
        patch.setattr(seed_jobs, "jobs", lambda root: [(work, queued)])
        assert seed_jobs.start(seed_draft, {"mafft": {}}, 1, 1, 60) == 0

    def output(work, job):
        (work / "stdout.log").write_text(NATIVE)
        return 0

    monkeypatch.setattr(seed_jobs, "_run", output)
    seed_jobs.execute(seed_draft, work)
    assert seed_jobs.start(seed_draft, {"mafft": {}}, 1, 1, 60) == 0
    assert (
        seed_jobs.start(
            seed_draft, {"mafft": {"custom": True, "options": {"strategy": "Auto"}}}, 1, 1, 60
        )
        == 1
    )
    assert len(seed_jobs.jobs(seed_draft)) == 2


def test_revalidated_topology_annotations_do_not_change_structural_fingerprint(seed_structures):
    _, proteins, doc, original = seed_jobs.inputs(seed_structures, "usalign")
    selected = doc["selected"]
    choice = selected["one"]
    mapping = seed_structures / "structures" / "candidates" / choice["candidate"] / "mapping.json"
    record = fasta.read(mapping)
    record["bundle"] = "updated topology"
    for row in record["choices"][0]["residues"]:
        row["topology"] = "O"
    fasta.write(mapping, record)
    assert draft_seeds.input_fingerprint(seed_structures, proteins, selected) == original
    record["choices"][0]["residues"][0]["xyz"][0] += 1
    fasta.write(mapping, record)
    assert draft_seeds.input_fingerprint(seed_structures, proteins, selected) != original


def test_changed_cohort_marks_queued_output_outdated(seed_draft, tmp_path, monkeypatch):
    work = _queued(monkeypatch, seed_draft, "mafft", tmp_path)
    selection = fasta.read(seed_draft / "selection.json")
    selection["included"] = ["one", "two"]
    fasta.write(seed_draft / "selection.json", selection)
    monkeypatch.setattr(seed_jobs, "_run", lambda *args: pytest.fail("The cohort changed"))
    seed_jobs.execute(seed_draft, work)
    assert fasta.read(work / "job.json")["status"] == "Outdated"
    assert not draft_seeds.record(seed_draft, "mafft")


@pytest.mark.parametrize(
    "machine,status", [("arm64", "Incompatible architecture"), ("x86_64", "Not executable")]
)
def test_failed_elf_probe_distinguishes_architecture(tmp_path, monkeypatch, machine, status):
    import errno

    binary = tmp_path / "muscle"
    binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00")
    binary.chmod(0o755)
    monkeypatch.setattr(seed_aligners.platform, "machine", lambda: machine)

    def incompatible(*args, **kwargs):
        raise OSError(errno.ENOEXEC, "Cannot execute")

    monkeypatch.setattr(seed_aligners.subprocess, "run", incompatible)
    assert seed_aligners._discover("muscle5", "", str(tmp_path)).status == status


def test_discovery_uses_local_overrides_independently_of_recipe(tmp_path, monkeypatch):
    for tool in TOOLS:
        monkeypatch.delenv(f"TRANSEPT_ALIGNER_{tool.upper()}", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(seed_aligners.platform, "machine", lambda: "arm64")
    local = tmp_path / "my-muscle"
    local.touch(mode=0o755)
    monkeypatch.setenv("TRANSEPT_ALIGNER_MUSCLE5", str(local))
    (tmp_path / "mafft").touch(mode=0o644)
    calls = []

    def probe(argv, **kwargs):
        calls.append(argv)
        return CompletedProcess(argv, 0, "muscle 5.3")

    monkeypatch.setattr(seed_aligners.subprocess, "run", probe)
    found = seed_aligners.discover()
    assert found["muscle5"].status == "Available"
    assert found["mafft"].status == "Not executable"
    assert found["kalign"].status == "Not installed"
    local.write_bytes(b"new build")
    seed_aligners.discover()
    assert len(calls) == 2


def test_local_tools_do_not_inherit_hosted_service_credentials(monkeypatch):
    monkeypatch.setenv("BIOLIB_TOKEN", "mock")
    monkeypatch.setenv("TRANSEPT_IDENTIFICATION_EMAIL", "test@example.org")
    env = seed_aligners.local_environment()
    assert "BIOLIB_TOKEN" not in env
    assert "TRANSEPT_IDENTIFICATION_EMAIL" not in env
    assert "PATH" in env
