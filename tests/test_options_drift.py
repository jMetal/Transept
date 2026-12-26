"""Drift detection: the options offered by Transept must match those of the Transept core jar.

The test reads the help of the `run` command of the jar configured for Transept (the sibling
repository or TRANSEPT_CORE_JAR) and is skipped when the jar or Java is not available.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from transept import options, runner, settings, spaces

JAR = settings.default_settings().jar

pytestmark = pytest.mark.skipif(
    not Path(JAR).is_file() or settings.java_version() is None,
    reason="the Transept core jar or Java is not available",
)


@pytest.fixture(scope="module")
def run_help() -> str:
    result = subprocess.run(
        [settings.java_command(), "-jar", JAR, "run", "--help"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    return " ".join(result.stdout.split())


def candidates(text: str, label: str) -> tuple[str, ...]:
    match = re.search(re.escape(label) + r": ([A-Z0-9_]+(?:, [A-Z0-9_]+)*)\.", text)
    assert match, f"'{label}' not found in the help of `run`"
    return tuple(match.group(1).split(", "))


@pytest.mark.parametrize(
    ("label", "offered"),
    [
        ("Search algorithm", options.ALGORITHMS),
        ("Mutation operator", options.MUTATIONS),
        ("Crossover operator", options.CROSSOVERS),
    ],
)
def test_should_offer_exactly_the_values_of_the_tool(run_help, label, offered):
    available = tuple(v for v in candidates(run_help, label) if v not in options.NOT_OFFERED)
    assert offered == available, f"transept/options.py is out of step with the jar for '{label}'"


def test_should_describe_every_value(run_help):
    for value in (
        *options.ALGORITHMS,
        *options.MUTATIONS,
        *options.CROSSOVERS,
    ):
        assert value in options.DESCRIPTIONS


def test_should_pass_only_options_that_the_tool_accepts(run_help):
    request = runner.RunRequest(
        dataset="classF",
        seeds=("mafft", "internal"),
        run_id="r",
        seed=1,
        mutation_probability=0.2,
        crossover="TM_SAFE_UNIFORM",
    )
    arguments = runner.command(
        request, JAR, "data", Path("runs"), "666eaad8-2f69-4c09-9084-a32a4263d85f"
    )
    # Negatable options are shown once, as --[no-]option
    accepted = re.sub(r"--\[no-\](\S+?)(?=[\],\s])", r"--\1 --no-\1", run_help)
    for flag in (argument for argument in arguments if argument.startswith("--")):
        assert re.search(re.escape(flag) + r"\b", accepted), f"the jar does not accept {flag}"


def test_should_find_the_parameter_space_of_every_configurable_algorithm():
    for algorithm in spaces.PARAMETER_SPACES:
        assert spaces.parameter_space(JAR, algorithm), algorithm
        assert spaces.default_configuration(JAR, algorithm), algorithm


def test_should_offer_the_formulations_of_the_tool(run_help):
    assert set(options.OBJECTIVES) == set(candidates(run_help, "Objectives to optimise"))


def test_should_know_the_objectives_each_algorithm_accepts():
    result = subprocess.run(
        [settings.java_command(), "-jar", JAR, "algorithms"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    for algorithm in json.loads(result.stdout):
        if algorithm["name"] in options.NOT_OFFERED:
            continue
        expected = (algorithm["minObjectives"], algorithm["maxObjectives"])
        assert options.objective_range(algorithm["name"]) == expected, algorithm["name"]
        assert (algorithm["parameterSpace"] is not None) == spaces.is_configurable(
            algorithm["name"]
        ), algorithm["name"]


def test_installed_core_accepts_both_launch_options():
    request = runner.RunRequest(dataset="toy", seeds=("internal",), run_id="example", seed=1)
    assert runner.check_core(request, JAR) != "-"


@pytest.mark.parametrize("reference_dir", ["reference_alignments", "GPCRdb_reference_alignments"])
def test_dataset_revision_matches_installed_core(tmp_path, reference_dir):
    """Call the package-private reader in the JAR without starting an experiment."""
    import shutil

    from transept import dataset_identity, datasets

    if not shutil.which("javac"):
        pytest.skip("The Java source launcher requires a JDK")
    topology = datasets.topology_file(tmp_path, "toy")
    topology.parent.mkdir(parents=True)
    identifiers = ["ascii", "café", "p\ue000", "p\U00010000"]
    topology.write_bytes("".join(f">{p} | note\r\nAC\r\nMM\r\n" for p in identifiers).encode())
    folder = tmp_path / "distances" / "toy"
    folder.mkdir(parents=True)
    matrix = folder / "ascii_D.csv"
    matrix.write_bytes(b"0,3\n3,0\n")
    (folder / "ascii_idx.csv").write_bytes(b"1\n2\n")
    model = datasets.structure_model_file(tmp_path, "toy", "café")
    model.parent.mkdir(parents=True)
    model.touch()
    reference = tmp_path / reference_dir / "toy.fasta"
    reference.parent.mkdir()
    reference.write_bytes(b">ascii\nAC\n")
    source = tmp_path / "RevisionProbe.java"
    source.write_text("""
import java.nio.file.Path;
import java.util.List;
import org.transept.algorithm.AlgorithmConfiguration;
import org.transept.io.ThreeLineTopologyReader;
import org.transept.model.ProteinSet;
import org.transept.run.DatasetRevision;
import org.transept.run.RunConfiguration;
import org.transept.structure.MappingPolicy;

class RevisionProbe {
    public static void main(String[] args) throws Exception {
        Path root = Path.of(args[0]);
        var config = new RunConfiguration(root, "toy", List.of("left"), root.resolve("unused"),
            1L, AlgorithmConfiguration.withDefaults(100, 10, 1), MappingPolicy.VERIFIED, 15f, 10);
        var proteins = new ThreeLineTopologyReader().read(config.topologyFile());
        var read = DatasetRevision.class.getDeclaredMethod(
            "read", RunConfiguration.class, ProteinSet.class);
        read.setAccessible(true);
        var revision = (DatasetRevision) read.invoke(null, config, proteins);
        System.out.println(revision.sha256());
        revision.files().forEach((role, value) -> System.out.println(role + "\\t" + value));
    }
}
""", encoding="utf-8")
    output = subprocess.run(
        [settings.java_command(), "-cp", str(Path(JAR).resolve()), str(source), str(tmp_path)],
        check=True, capture_output=True, encoding="utf-8", timeout=20, cwd=tmp_path,
    )
    digest, *entries = output.stdout.splitlines()
    files = dict(line.split("\t") for line in entries)
    revision = {"format": "transept-dataset-v1", "sha256": digest, "files": files}
    assert dataset_identity.revision_digest(files) == digest
    assert dataset_identity.revision_matches(tmp_path, "toy", revision)
    matrix.write_bytes(b"0,4\n4,0\n")
    assert not dataset_identity.revision_matches(tmp_path, "toy", revision)
    assert not (tmp_path / "unused").exists()
