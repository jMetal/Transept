"""Whether a dataset can be used, and what it holds: the report behind Explore > Datasets."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from threading import Lock

from transept import content_cache, datasets, distances, settings

HELIX = re.compile(f"{datasets.TRANSMEMBRANE}+")
MINIMUM_PROTEINS = 2


class Level(Enum):
    """How a check of a dataset turned out."""

    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class Status(Enum):
    """Whether a dataset can be used."""

    PENDING = "Pending validation"
    READY = "Ready"
    WARNINGS = "Ready, with warnings"
    NOT_USABLE = "Not usable"


@dataclass(slots=True, frozen=True)
class Check:
    """One item of the checklist of a dataset.

    Attributes:
        name: What is checked.
        level: How it turned out.
        message: The explanation for the user.
    """

    name: str
    level: Level
    message: str


@dataclass(slots=True, frozen=True)
class ProteinReport:
    """What a dataset has about a protein.

    Attributes:
        id: Its identifier.
        length: Number of residues.
        helices: Number of transmembrane helices in its topology.
        structure: Whether it has a distance matrix and residue numbers (the lDDT needs them).
        model: Whether it has a structure model (PDB).
    """

    id: str
    length: int
    helices: int
    structure: bool
    model: bool
    structure_problem: str | None = None


@dataclass(slots=True, frozen=True)
class SeedReport:
    """A precomputed seed alignment of a dataset.

    Attributes:
        tool: The tool that computed it.
        problem: Why the tool would reject it; None if it is valid.
        known_issue: A known problem of the alignments of this tool, if any.
    """

    tool: str
    problem: str | None
    known_issue: str | None


@dataclass(slots=True, frozen=True)
class DatasetReport:
    """The checklist and the contents of a dataset.

    Attributes:
        name: The name of the dataset.
        checks: The checklist.
        proteins: Its proteins, empty if the topology cannot be read.
        seeds: Its precomputed seed alignments.
        reference: Whether it has a reference alignment.
    """

    name: str
    checks: tuple[Check, ...]
    proteins: tuple[ProteinReport, ...]
    seeds: tuple[SeedReport, ...]
    reference: bool

    @property
    def status(self) -> Status:
        if not self.checks:
            return Status.PENDING
        levels = {check.level for check in self.checks}
        if Level.ERROR in levels:
            return Status.NOT_USABLE
        return Status.WARNINGS if Level.WARNING in levels else Status.READY

    @property
    def structures(self) -> int:
        return sum(protein.structure for protein in self.proteins)

    @property
    def valid_seeds(self) -> int:
        return sum(seed.problem is None for seed in self.seeds)

    @property
    def mean_length(self) -> float:
        lengths = [protein.length for protein in self.proteins]
        return sum(lengths) / len(lengths) if lengths else 0.0

    @property
    def max_length(self) -> int:
        return max((protein.length for protein in self.proteins), default=0)


@dataclass(slots=True, frozen=True)
class DatasetEntry:
    """A dataset of a repository, with its report."""

    repository: settings.Repository
    report: DatasetReport

    @property
    def name(self) -> str:
        return self.report.name


def _read_proteins(
    data_root: Path | str, dataset: str
) -> tuple[list[datasets.Protein], str | None]:
    """Returns the proteins of a dataset, or why they cannot be read."""
    try:
        return datasets.read_topology(datasets.topology_file(data_root, dataset)), None
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return [], str(error)


def _topology_check(proteins: list[datasets.Protein], problem: str | None) -> Check:
    name = "Sequences and topology"
    if problem:
        return Check(name, Level.ERROR, f"The topology file cannot be used: {problem}")
    if len(proteins) < MINIMUM_PROTEINS:
        return Check(
            name, Level.ERROR, f"An alignment needs at least {MINIMUM_PROTEINS} proteins; "
            f"this dataset has {len(proteins)}.",
        )  # fmt: skip
    identifiers = [datasets.normalize_id(protein.id) for protein in proteins]
    if len(set(identifiers)) != len(identifiers):
        return Check(name, Level.ERROR, "Duplicate protein identifiers.")
    return Check(name, Level.OK, f"{len(proteins)} proteins.")


def _structure_check(proteins: tuple[ProteinReport, ...]) -> Check:
    name = "Structures"
    missing = [protein.id for protein in proteins if not protein.structure]
    usable = len(proteins) - len(missing)
    if usable < MINIMUM_PROTEINS:
        return Check(
            name, Level.ERROR, f"lDDT requires at least two usable protein structures; "
            f"found {usable}.",
        )  # fmt: skip
    if missing:
        return Check(
            name, Level.WARNING, f"{len(missing)} of {len(proteins)} proteins have "
            "missing or invalid distances, "
            f"so the lDDT ignores them: {', '.join(missing)}.",
        )  # fmt: skip
    return Check(name, Level.OK, f"Structural files of all {len(proteins)} proteins passed checks.")


def _model_check(proteins: tuple[ProteinReport, ...]) -> Check:
    name = "Structure models"
    missing = [protein.id for protein in proteins if not protein.model]
    if missing:
        return Check(
            name, Level.INFO, f"No PDB for {len(missing)} of {len(proteins)} proteins: the "
            f"numbering of their residues cannot be checked ({', '.join(missing)}).",
        )  # fmt: skip
    return Check(name, Level.OK, f"PDB files of all {len(proteins)} proteins.")


def _seed_check(seeds: tuple[SeedReport, ...]) -> Check:
    name = "Seed alignments"
    invalid = [seed.tool for seed in seeds if seed.problem]
    valid = len(seeds) - len(invalid)
    if not seeds:
        return Check(name, Level.OK, "No FASTA files; internal seeds will be generated or reused.")
    if not valid:
        return Check(name, Level.ERROR, "Precomputed FASTA files exist, but none is valid.")
    available = f"{valid} valid precomputed candidate(s); the core removes duplicates"
    if invalid:
        return Check(
            name, Level.WARNING, f"{available}; {len(invalid)} cannot be used with this dataset: "
            f"{', '.join(invalid)}.",
        )  # fmt: skip
    return Check(name, Level.OK, f"{available}.")


def _reference_check(reference: bool, problem: str | None) -> Check:
    if problem:
        return Check(
            "Reference alignment", Level.WARNING,
            f"Invalid reference: {problem}. Optimization is available without reference scores.",
        )
    if reference:
        return Check("Reference alignment", Level.OK, "Available.")
    return Check(
        "Reference alignment", Level.INFO,
        "None: alignments cannot be evaluated against a reference, which is usual for new data.",
    )  # fmt: skip


def _check_dataset(data_root: Path | str, dataset: str) -> DatasetReport:
    """Checks a dataset and summarises what it holds; it never fails on broken data."""
    proteins, problem = _read_proteins(data_root, dataset)
    directory = Path(data_root) / "distances" / dataset
    problems = {
        protein.id: distances.structure_problem(
            directory / f"{protein.id}_D.csv", directory / f"{protein.id}_idx.csv",
            datasets.structure_model_file(data_root, dataset, protein.id), len(protein.residues),
        )
        for protein in proteins
    }
    protein_reports = tuple(
        ProteinReport(
            protein.id,
            len(protein.residues),
            len(HELIX.findall(protein.topology)),
            problems[protein.id] is None,
            datasets.structure_model_file(data_root, dataset, protein.id).is_file(),
            problems[protein.id],
        )
        for protein in proteins
    )
    seeds = tuple(
        SeedReport(
            datasets.seed_method(path, dataset),
            datasets.seed_problem(path, proteins),
            datasets.KNOWN_ISSUES.get(datasets.seed_method(path, dataset)),
        )
        for path in (datasets.precomputed_files(data_root, dataset) if proteins else [])
    )
    reference_path = datasets.reference_file(data_root, dataset)
    reference = reference_path.exists()
    reference_problem = datasets.seed_problem(reference_path, proteins) if reference else None
    checks = [_topology_check(proteins, problem)]
    if protein_reports:
        checks += [
            _structure_check(protein_reports),
            _model_check(protein_reports),
            _seed_check(seeds),
        ]
    checks.append(_reference_check(reference, reference_problem))
    return DatasetReport(
        dataset, tuple(checks), protein_reports, seeds, reference and reference_problem is None
    )


_REPORTS: dict[tuple[Path, str], tuple[tuple, DatasetReport]] = {}
_REPORT_LOCK = Lock()
_VALIDATION_LOCKS = tuple(Lock() for _ in range(16))
_REPORT_LIMIT = 64


def _inputs(root: Path, dataset: str) -> tuple:
    paths = [datasets.topology_file(root, dataset), datasets.reference_file(root, dataset)]
    for folder, pattern in (("distances", "*.csv"), ("alphafold_pdb", "*.pdb")):
        paths.extend(sorted((root / folder / dataset).glob(pattern)))
    paths.extend(datasets.precomputed_files(root, dataset))
    return tuple((path, content_cache.file_stamp(path)) for path in paths)


def _remembered(root: Path, dataset: str, inputs: tuple) -> DatasetReport | None:
    with _REPORT_LOCK:
        entry = _REPORTS.get((root, dataset))
        return entry[1] if entry and entry[0] == inputs else None


def check_dataset(data_root: Path | str, dataset: str, *, strict: bool = False) -> DatasetReport:
    """Validate one dataset. Reuse its report while its input files have the same stamps."""
    root = Path(data_root).resolve()
    key = (root, dataset)
    with _VALIDATION_LOCKS[hash(key) % len(_VALIDATION_LOCKS)]:
        inputs = _inputs(root, dataset)
        if not strict and (report := _remembered(root, dataset, inputs)) is not None:
            return report
        report = _check_dataset(root, dataset)
        if inputs != _inputs(root, dataset):
            check = Check(
                "Dataset inputs", Level.ERROR, "Files changed during validation. Try again."
            )
            return DatasetReport(dataset, (check,), (), (), False)
        with _REPORT_LOCK:
            _REPORTS.pop(key, None)
            _REPORTS[key] = (inputs, report)
            if len(_REPORTS) > _REPORT_LIMIT:
                _REPORTS.pop(next(iter(_REPORTS)))
        return report


def catalogue(
    repositories: list[settings.Repository], *, show_cached: bool = False
) -> list[DatasetEntry]:
    """Discover datasets without loading matrices. Optionally show current cached reports."""
    found = []
    for repository in repositories:
        root = Path(repository.path).resolve()
        for name in datasets.list_datasets(root):
            report = None
            if show_cached and (root, name) in _REPORTS:
                report = _remembered(root, name, _inputs(root, name))
            found.append(DatasetEntry(
                repository, report or DatasetReport(name, (), (), (), False)
            ))
    return found
