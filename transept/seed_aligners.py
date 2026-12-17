"""Discovery and command interfaces for optional local seed aligners."""

from __future__ import annotations

import errno
import json
import math
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from transept import content_cache


@dataclass(frozen=True)
class Parameter:
    label: str
    flag: str
    default: str | int | float
    choices: tuple[str, ...] = ()
    maximum: int = 10000

    def valid(self, value) -> bool:
        if self.choices:
            return value in self.choices
        return (
            type(value) in ({int} if type(self.default) is int else {int, float})
            and math.isfinite(value)
            and 0 <= value <= self.maximum
        )


@dataclass(frozen=True)
class Aligner:
    name: str
    package: str
    executables: tuple[str, ...]
    probe: str
    version_pattern: str
    supported: str
    defaults: str
    output: str
    thread_flag: str = ""
    structural: bool = False
    minimum: int = 2
    parameters: dict[str, Parameter] = field(default_factory=dict)
    probe_exits: tuple[int, ...] = (0,)
    supplementary: tuple[str, ...] = ()

    @property
    def input_format(self) -> str:
        return "PDB" if self.structural else "FASTA"


TOOLS = {
    "kalign": Aligner(
        "Kalign",
        "kalign3",
        ("kalign",),
        "--help",
        r"Kalign \(([\d.]+)\)",
        r"3\.6\.0",
        "Protein mode, default consistency anchors",
        "alignment.fasta",
        "--nthreads",
        parameters={
            "mode": Parameter(
                "Mode", "--mode", "default", ("default", "fast", "recall", "accurate")
            )
        },
    ),
    "mafft": Aligner(
        "MAFFT",
        "mafft",
        ("mafft",),
        "--version",
        r"v([\d.]+)",
        r"7\.526",
        "FFT-NS-2 (native default)",
        "stdout.log",
        "--thread",
        parameters={
            "strategy": Parameter(
                "Strategy", "", "Native", ("Native", "Auto", "L-INS-i", "G-INS-i", "E-INS-i")
            ),
            "opening": Parameter("Gap opening penalty", "--op", 1.53),
            "offset": Parameter("Offset", "--ep", 0.123),
        },
    ),
    "muscle5": Aligner(
        "MUSCLE5",
        "muscle",
        ("muscle",),
        "-version",
        r"muscle\s+v?(\d+(?:\.\d+)+)",
        r"5\.3",
        "Standard alignment, no perturbation",
        "alignment.fasta",
        "-threads",
        parameters={
            "mode": Parameter("Mode", "", "align", ("align", "super5")),
            "permutation": Parameter(
                "Guide tree permutation", "-perm", "none", ("none", "abc", "acb", "bca")
            ),
            "seed": Parameter("Perturbation seed", "-perturb", 0, maximum=2147483647),
        },
    ),
    "clustalw": Aligner(
        "ClustalW",
        "clustalw",
        ("clustalw", "clustalw2"),
        "-help",
        r"CLUSTAL ([\d.]+)",
        r"2\.1",
        "Protein mode, Gonnet matrix and neighbor joining",
        "alignment.fasta",
        parameters={
            "clustering": Parameter("Clustering", "-CLUSTERING=", "NJ", ("NJ", "UPGMA")),
            "matrix": Parameter(
                "Protein matrix", "-MATRIX=", "GONNET", ("GONNET", "BLOSUM", "PAM", "ID")
            ),
        },
        probe_exits=(0, 1),
    ),
    "foldmason": Aligner(
        "FoldMason",
        "foldmason",
        ("foldmason",),
        "version",
        r"^([\d]+\.[0-9a-f]+)$",
        r"4\.dd3c235",
        "Default progressive alignment, no refinement",
        "alignment_aa.fa",
        "--threads",
        structural=True,
        supplementary=("alignment_3di.fa", "alignment.nw", "alignment.html", "alignment.json"),
        parameters={
            "refinement": Parameter("Refinement iterations", "--refine-iters", 0),
            "seed": Parameter("Refinement seed", "--refine-seed", 0, maximum=2147483647),
            "report": Parameter("Confidence report", "--report-mode", "0", ("0", "1", "2")),
        },
    ),
    "usalign": Aligner(
        "US-align",
        "usalign",
        ("USalign", "usalign"),
        "-v",
        r"Version (\d{8})",
        r"20241108|20241201",
        "Sequential monomer multiple alignment",
        "stdout.log",
        structural=True,
        minimum=3,
        parameters={"mode": Parameter("Alignment mode", "", "Standard", ("Standard", "Fast"))},
        probe_exits=(0, 1),
    ),
    "mtmalign": Aligner(
        "mTM-align",
        "mtm-align",
        ("mtm-align",),
        "-h",
        r"Version (\d{8})",
        r"20220104",
        "Native multiple structural alignment",
        "mTM_result/result.fasta",
        structural=True,
        supplementary=(
            "mTM_result/result.pdb",
            "mTM_result/superposition.pdb",
            "mTM_result/pairwise_rmsd.txt",
            "mTM_result/pairwise_TMscore.txt",
        ),
        parameters={
            "superposition": Parameter(
                "Superposition filename",
                "-o",
                "result.pdb",
                ("result.pdb", "superposition.pdb"),
            )
        },
    ),
    "mustang": Aligner(
        "MUSTANG",
        "mustang",
        ("mustang",),
        "--version",
        r"MUSTANG \(v([\d.]+)\)",
        r"3\.2\.4",
        "Native structural alignment with superposition",
        "alignment.afasta",
        structural=True,
        supplementary=("alignment.pdb",),
        parameters={
            "superposition": Parameter("Write superposed PDB", "-s", "ON", ("ON", "OFF")),
            "rmsd": Parameter("Write RMSD report", "-r", "OFF", ("ON", "OFF")),
        },
    ),
}


@dataclass(frozen=True)
class Installation:
    status: str
    path: str = ""
    version: str = ""
    checksum: str = ""
    detail: str = ""
    package_build: str = ""


def local_environment() -> dict[str, str]:
    """Keep hosted prediction credentials out of third-party executable environments."""
    private = {"BIOLIB_TOKEN", "TRANSEPT_IDENTIFICATION_EMAIL"}
    return {key: value for key, value in os.environ.items() if key not in private}


def _discover(tool: str, override: str, search_path: str) -> Installation:
    spec = TOOLS[tool]
    path = override or next(
        (found for name in spec.executables if (found := shutil.which(name, path=search_path))), ""
    )
    if not path:
        blocked = next(
            (
                Path(folder) / name
                for folder in search_path.split(os.pathsep)
                if folder
                for name in spec.executables
                if (Path(folder) / name).is_file()
            ),
            None,
        )
        if blocked:
            return Installation("Not executable", str(blocked))
        return Installation("Not installed")
    binary = Path(path).absolute()
    if not binary.is_file():
        return Installation("Not installed", str(binary), detail="Check the configured path.")
    if not os.access(binary, os.X_OK):
        return Installation("Not executable", str(binary), detail="Check execute permissions.")
    try:
        return _probe(tool, binary, content_cache.file_stamp(binary))
    except OSError as error:
        return Installation("Compatibility unknown", str(binary), detail=str(error))


def _wrong_architecture(binary: Path, error: OSError) -> bool:
    if error.errno is not None and error.errno == getattr(errno, "EBADARCH", None):
        return True
    if error.errno != errno.ENOEXEC:
        return False
    # An invalid script can also cause ENOEXEC. Only diagnose a known ELF mismatch.
    machines = {"x86_64": 62, "amd64": 62, "aarch64": 183, "arm64": 183}
    host = machines.get(platform.machine().lower())
    with binary.open("rb") as source:
        header = source.read(20)
    if len(header) < 20 or not header.startswith(b"\x7fELF") or header[5] not in (1, 2):
        return False
    machine = int.from_bytes(header[18:20], "little" if header[5] == 1 else "big")
    return host is not None and machine in machines.values() and machine != host


@lru_cache(maxsize=32)
def _probe(tool: str, binary: Path, stamp: content_cache.FileStamp | None) -> Installation:
    spec = TOOLS[tool]
    try:
        probe = subprocess.run(
            [str(binary), spec.probe],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=local_environment(),
            text=True,
            errors="replace",
            timeout=5,
            check=False,
        )
    except PermissionError:
        return Installation("Not executable", str(binary), detail="Check execute permissions.")
    except subprocess.TimeoutExpired:
        return Installation("Compatibility unknown", str(binary), detail="Version check timed out.")
    except OSError as error:
        if _wrong_architecture(binary, error):
            return Installation("Incompatible architecture", str(binary))
        if error.errno == errno.ENOEXEC:
            return Installation("Not executable", str(binary), detail="Check format and CPU type.")
        return Installation("Compatibility unknown", str(binary), detail=str(error))
    match = re.search(spec.version_pattern, probe.stdout, re.IGNORECASE | re.MULTILINE)
    if not match or probe.returncode not in spec.probe_exits:
        return Installation(
            "Compatibility unknown", str(binary), detail="Unexpected version response."
        )
    version = match[1]
    if not re.fullmatch(spec.supported, version):
        return Installation("Unsupported version", str(binary), version)
    return Installation(
        "Available",
        str(binary),
        version,
        content_cache.file_digest(binary),
        package_build=_package_build(binary, spec.package),
    )


def _package_build(binary: Path, package: str) -> str:
    metadata = binary.parent.parent / "conda-meta"
    for path in metadata.glob(f"{package}-*.json"):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("name") == package and "build" in record:
            return f"{package}={record.get('version', 'unknown')}={record['build']}"
    return ""


def discover() -> dict[str, Installation]:
    return {
        tool: _discover(
            tool, os.environ.get(f"TRANSEPT_ALIGNER_{tool.upper()}", ""), os.environ.get("PATH", "")
        )
        for tool in TOOLS
    }


def refresh() -> None:
    _probe.cache_clear()


def command(tool: str, path: str, options: dict, threads: int, aliases: list[str]) -> list[str]:
    spec = TOOLS[tool]
    _validate(spec, options, threads)
    args = {
        "kalign": ["-i", "input.fasta", "-o", "alignment.fasta", "--type", "protein"],
        "mafft": ["--amino"],
        "muscle5": [
            f"-{options.get('mode', 'align')}",
            "input.fasta",
            "-output",
            "alignment.fasta",
        ],
        "clustalw": [
            "-INFILE=input.fasta",
            "-TYPE=PROTEIN",
            "-OUTPUT=FASTA",
            "-OUTFILE=alignment.fasta",
        ],
        "foldmason": ["easy-msa", "structures", "alignment", "temporary"],
        "usalign": [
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
        "mtmalign": ["-i", "structures.txt"],
        "mustang": [
            "-i",
            *(f"structures/{key}.pdb" for key in aliases),
            "-o",
            "alignment",
            "-F",
            "fasta",
        ],
    }[tool]
    if spec.thread_flag:
        args.extend([spec.thread_flag, str(threads)])
    for key, value in options.items():
        flag = spec.parameters[key].flag
        if flag.endswith("="):
            args.append(f"{flag}{value}")
        elif flag:
            args.extend([flag, str(value)])
    if tool == "usalign" and options.get("mode") == "Fast":
        args.append("-fast")
    if tool == "foldmason" and options.get("refinement", 0) and "seed" not in options:
        args.extend(["--refine-seed", "0"])
    if tool == "mafft":
        args.extend(_mafft_strategy(options))
    return [path, *args]


def _validate(spec: Aligner, options: dict, threads: int) -> None:
    for key, value in options.items():
        if key not in spec.parameters or not spec.parameters[key].valid(value):
            raise ValueError(f"Invalid {spec.name} parameter: {key}.")
    if type(threads) is not int or threads < 1:
        raise ValueError("Thread allocation must be a positive integer.")


def _mafft_strategy(options: dict) -> list[str]:
    strategy = options.get("strategy", "Native")
    modes = {
        "Native": [],
        "Auto": ["--auto"],
        "L-INS-i": ["--localpair", "--maxiterate", "1000"],
        "G-INS-i": ["--globalpair", "--maxiterate", "1000"],
        "E-INS-i": ["--genafpair", "--maxiterate", "1000"],
    }
    defaults = ["--ep", "0"] if strategy == "E-INS-i" and "offset" not in options else []
    return [*modes[strategy], *defaults, "input.fasta"]
