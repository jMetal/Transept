"""Content-addressed cache keys and atomic publication of reports."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from tempfile import TemporaryDirectory


def file_digest(path: Path) -> str:
    """Return a SHA-256 digest or an explicit marker for an absent file."""
    try:
        with path.open("rb") as source:
            return hashlib.file_digest(source, "sha256").hexdigest()
    except (FileNotFoundError, IsADirectoryError):
        return "-"


def fingerprint(scope: str, values: Iterable[str], files: Iterable[Path]) -> str:
    """Hash configuration and the names and bytes of the files used by an operation."""
    payload = (
        "transept-cache-v1",
        scope,
        list(values),
        [(file.name, file_digest(file)) for file in files],
    )
    return hashlib.sha256(json.dumps(payload, ensure_ascii=True).encode()).hexdigest()


def compute_report(
    report: Path,
    command: Callable[[Path], list[str]],
    timeout: int,
    inputs_unchanged: Callable[[], bool],
) -> bool:
    """Publish a complete report if its inputs still match the original key."""
    if report.is_file():
        return True
    report.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=report.parent) as scratch:
        partial = Path(scratch) / "report.csv"
        try:
            subprocess.run(command(partial), capture_output=True, timeout=timeout, check=True)
        except (OSError, subprocess.SubprocessError):
            return False
        if not partial.is_file() or not inputs_unchanged():
            return False
        partial.replace(report)
    return True
