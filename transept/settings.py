"""Where Transept keeps its settings and runs, and where the core jar and the data are."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from transept import content_cache, dataset_identity

HOME_VARIABLE = "TRANSEPT_HOME"
JAR_VARIABLE = "TRANSEPT_CORE_JAR"
# make copies the jar to lib/ under a name without version; Maven names it with its version
JAR_NAME = "transept-core.jar"
BUILT_JAR_PATTERN = "transept-core-*-jar-with-dependencies.jar"
SETTINGS_FILE_NAME = "settings.json"

# An early hint: in 155 benchmark runs of 50,000 evaluations, 10 generations of 100 without
# improvement came for the first time after a median of 5,900, with 0.004 of lDDT still to gain.
# The notice goes away when a best value improves again.
DEFAULT_PATIENCE = 10
REPOSITORY = Path(__file__).resolve().parent.parent
EXAMPLES = REPOSITORY / "examples" / "Data"
EXAMPLES_NAME = "Examples"
MY_DATASETS_NAME = "My datasets"
BENCHMARK_FOLDER = "GPCRdb"


def transept_home() -> Path:
    """Returns the directory of Transept: the repository, or TRANSEPT_HOME if it is set."""
    override = os.environ.get(HOME_VARIABLE)
    return Path(override) if override else REPOSITORY


def datasets_root() -> Path:
    """Returns the repository of the datasets added in Transept."""
    return transept_home() / "datasets"


def staging_root() -> Path:
    """Returns where a dataset is laid out and checked before it joins the repository."""
    return transept_home() / ".staging"


def runs_root() -> Path:
    """Returns the root of the runs: the tool writes to runs/ejecuciones/<dataset>/<run-id>/."""
    return transept_home() / "runs"


@dataclass(slots=True, frozen=True)
class Repository:
    """A directory of datasets, with the layout of GPCRdb.

    Attributes:
        name: Its name in the interface.
        path: The directory: the GPCRdb folder of the benchmark dataset, or your own.
    """

    name: str
    path: str


@dataclass(slots=True)
class Settings:
    """Paths Transept needs.

    Attributes:
        jar: The Transept core jar with dependencies.
        repositories: The repositories the user added; the examples are always available too.
        expert_mode: Whether every algorithm and formulation is offered, or only the recommended
            ones.
        patience: Generations without improvement before Monitor says so.
    """

    jar: str
    repositories: list[Repository] = field(default_factory=list)
    expert_mode: bool = False
    patience: int = DEFAULT_PATIENCE


def _newest_built(folder: Path) -> list[Path]:
    """The most recent jar built by Maven in a folder, whatever its version, if there is one."""
    built = sorted(folder.glob(BUILT_JAR_PATTERN), key=lambda path: path.stat().st_mtime)
    return built[-1:]


def jar_candidates() -> list[Path]:
    """Places where the jar is looked for, in order: lib/ (under the name given by make, or as
    Maven names it) and a sibling Transept core build."""
    parent = REPOSITORY.parent
    return [
        REPOSITORY / "lib" / JAR_NAME,
        *_newest_built(REPOSITORY / "lib"),
        *_newest_built(parent / "transept-core" / "target"),
        *_newest_built(parent / "Transept-core" / "target"),
    ]


def default_jar() -> str:
    """TRANSEPT_CORE_JAR if it is set, else the first candidate that exists, else lib/."""
    override = os.environ.get(JAR_VARIABLE)
    if override:
        return override
    for candidate in jar_candidates():
        if candidate.is_file():
            return str(candidate)
    return str(jar_candidates()[0])


def default_settings() -> Settings:
    """The jar found by default_jar and no repository besides the examples."""
    return Settings(jar=default_jar())


def settings_file() -> Path:
    """Returns the file where the settings are saved."""
    return transept_home() / SETTINGS_FILE_NAME


def is_repository(path: Path | str) -> bool:
    """Tells whether a directory has the layout of a repository of datasets."""
    return (Path(path) / "sequences" / "tmregions").is_dir()


def all_repositories(settings: Settings) -> list[Repository]:
    """Returns the examples, the datasets added in Transept, if any, and the other repositories."""
    built_in = [Repository(EXAMPLES_NAME, str(EXAMPLES))]
    if is_repository(datasets_root()):
        built_in.append(Repository(MY_DATASETS_NAME, str(datasets_root())))
    return [*built_in, *settings.repositories]


def is_built_in(repository: Repository) -> bool:
    """Tells whether a repository belongs to Transept, so that it cannot be removed."""
    return repository.name in (EXAMPLES_NAME, MY_DATASETS_NAME)


def default_repository_name(path: Path | str) -> str:
    """Names a repository after its folder, or after the parent of a folder called GPCRdb."""
    directory = Path(path)
    return directory.parent.name if directory.name in (BENCHMARK_FOLDER, "Data") else directory.name


def add_repository(settings: Settings, path: str, name: str = "") -> Settings:
    """Returns the settings with one more repository.

    Raises:
        ValueError: If the directory is not a repository, or its path or name is already in use.
    """
    path = path.strip()
    if not path:
        raise ValueError("Enter the path of a directory.")
    directory = Path(path).expanduser()
    if not is_repository(directory):
        raise ValueError(
            f"{path} does not look like a data directory: it has no sequences/tmregions/ folder."
        )
    name = name.strip() or default_repository_name(directory)
    if name in (EXAMPLES_NAME, MY_DATASETS_NAME):
        raise ValueError(f"{name} is the name of a repository of Transept: choose another name.")
    for existing in all_repositories(settings):
        if Path(existing.path).resolve() == directory.resolve():
            raise ValueError(f"This directory is already the repository {existing.name}.")
        if existing.name == name:
            raise ValueError(f"There is already a repository called {name}: choose another name.")
    added = Repository(name, str(directory))
    return replace(settings, repositories=[*settings.repositories, added])


def remove_repository(settings: Settings, path: str) -> Settings:
    """Returns the settings without a repository; its files are not touched."""
    kept = [repository for repository in settings.repositories if repository.path != path]
    return replace(settings, repositories=kept)


def _saved_repositories(saved: dict) -> list[Repository]:
    """The repositories of a settings file; `data_root`, of earlier versions, becomes one."""
    repositories = [
        Repository(entry["name"], entry["path"]) for entry in saved.get("repositories", [])
    ]
    earlier = saved.get("data_root")
    if earlier and Path(earlier).resolve() not in (
        EXAMPLES.resolve(), (REPOSITORY / "examples" / "GPCRdb").resolve()
    ):
        known = [Path(repository.path).resolve() for repository in repositories]
        if Path(earlier).resolve() not in known:
            repositories.append(Repository(default_repository_name(earlier), earlier))
    return repositories


def _saved_jar(saved: dict) -> str:
    """The saved jar, or the default one if none is saved or it is in lib/, which make updates
    (an older version of the jar, for instance)."""
    jar = saved.get("jar")
    if not jar or Path(jar).parent == REPOSITORY / "lib":
        return default_jar()
    return jar


def _saved_patience(saved: dict) -> int:
    value = saved.get("patience", DEFAULT_PATIENCE)
    return value if isinstance(value, int) and value >= 1 else DEFAULT_PATIENCE


def load_settings() -> Settings:
    """Loads the saved settings, or the defaults if there are none."""
    path = settings_file()
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8"))
        return Settings(
            _saved_jar(saved),
            _saved_repositories(saved),
            bool(saved.get("expert_mode", False)),
            _saved_patience(saved),
        )
    return default_settings()


def save_settings(settings: Settings) -> None:
    """Saves the settings."""
    settings_file().write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")


def java_command() -> str:
    """Returns the Java executable: $JAVA_HOME/bin/java if it exists, else java on the PATH.

    The Java of the Conda environment sets JAVA_HOME but is not on the PATH.
    """
    home = os.environ.get("JAVA_HOME")
    if home:
        candidate = Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java")
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which("java") or "java"


def java_version() -> str | None:
    """Returns the first line of `java -version`, or None if Java is not available."""
    java = java_command()
    if shutil.which(java) is None:
        return None
    return _java_version(java, content_cache.file_stamp(Path(java)))


@lru_cache(maxsize=8)
def _java_version(java: str, stamp: content_cache.FileStamp | None) -> str:
    result = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=30)
    lines = (result.stderr or result.stdout).strip().splitlines()
    return lines[0] if lines else "java"


def problems(settings: Settings) -> list[str]:
    """Lists what prevents running the tool with these settings; empty if nothing does."""
    found = []
    if java_version() is None:
        found.append(
            "Java was not found (neither in JAVA_HOME nor on the PATH): run `make setup`, or "
            "install Java 21 or newer."
        )
    if not Path(settings.jar).is_file():
        found.append(
            f"The jar was not found at {settings.jar}. Clone Transept-core next to this "
            "repository and run `make setup`, or run `make setup JAR=<path to the jar>`, or set "
            "its path below."
        )
    if not any(is_repository(repository.path) for repository in all_repositories(settings)):
        found.append(
            "No data directory is available: add one in Explore > Datasets, for example the "
            "GPCRdb folder of the benchmark dataset."
        )
    return found


def data_root_of_run(
    settings: Settings, recorded: str | None, dataset: str, revision: dict | None = None
) -> str:
    """Returns the data directory of a run: the one it recorded, if it still exists.

    For recorded revisions, only exact input matches can be used. Older runs may use the
    unique repository with the recorded dataset name.
    """
    if revision is not None:
        active = {Path(repo.path).resolve(): repo.path for repo in all_repositories(settings)}
        original = Path(recorded).resolve() if recorded else None
        if original in active and dataset_identity.revision_matches(original, dataset, revision):
            return recorded
        matches = [
            path for root, path in active.items()
            if root != original and dataset_identity.revision_matches(root, dataset, revision)
        ]
        if len(matches) == 1:
            return matches[0]
        if original is not None and original not in active:
            if dataset_identity.revision_matches(original, dataset, revision):
                return recorded
        return ""
    if recorded and is_repository(recorded):
        return recorded
    matches = [
        repository.path for repository in all_repositories(settings)
        if (Path(repository.path) / "sequences" / "tmregions"
            / f"{dataset}_predicted_topologies.3line").is_file()
    ]
    return matches[0] if len(matches) == 1 else recorded or ""
