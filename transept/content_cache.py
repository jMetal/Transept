"""Content-addressed cache keys and atomic publication of reports."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from transept import platform_support

FileStamp = tuple[int, int, int, int, int]
STRICT = ContextVar("strict_content_hashes", default=False)
_OBSERVED: ContextVar[dict[Path, FileStamp | None] | None] = ContextVar(
    "observed_files", default=None
)
_HASH_LOCKS = tuple(Lock() for _ in range(32))


class InputChangedError(OSError):
    """An input changed during a read."""


def _stamp(info) -> FileStamp:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def file_stamp(path: Path) -> FileStamp | None:
    """Observe a regular file's identity and timestamps, including metadata changes."""
    try:
        info = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return _stamp(info) if stat.S_ISREG(info.st_mode) else None


def file_stamps(paths: Iterable[Path]) -> tuple[FileStamp | None, ...]:
    """Return a cache key for the current state of an ordered set of file inputs."""
    return tuple(file_stamp(path) for path in paths)


def _read_digest(path: Path, expected: FileStamp) -> str:
    with path.open("rb") as source:
        if _stamp(os.fstat(source.fileno())) != expected:
            raise InputChangedError(f"File changed before hashing: {path}")
        digest = hashlib.file_digest(source, "sha256").hexdigest()
        if _stamp(os.fstat(source.fileno())) != expected or file_stamp(path) != expected:
            raise InputChangedError(f"File changed while hashing: {path}")
    return digest


@lru_cache(maxsize=4096)
def _cached_digest(path: Path, stamp: FileStamp) -> str:
    return _read_digest(path, stamp)


@contextmanager
def strict_hashes():
    """Read file bytes for decisions that require a fresh cryptographic verification."""
    token = STRICT.set(True)
    try:
        yield
    finally:
        STRICT.reset(token)


def file_digest(path: Path) -> str:
    """Return the content SHA-256 or an explicit marker for an absent file."""
    path = path.absolute()
    with _HASH_LOCKS[hash(path) % len(_HASH_LOCKS)]:
        stamp = file_stamp(path)
        observed = _OBSERVED.get()
        if observed is not None and observed.setdefault(path, stamp) != stamp:
            raise InputChangedError(f"Input changed during processing: {path}")
        if stamp is None:
            return "-"
        try:
            digest = _read_digest(path, stamp) if STRICT.get() else _cached_digest(path, stamp)
        except (FileNotFoundError, IsADirectoryError) as error:
            raise InputChangedError(f"File replaced while hashing: {path}") from error
        if file_stamp(path) != stamp:
            raise InputChangedError(f"File changed while hashing: {path}")
        return digest


def fingerprint(scope: str, values: Iterable[str], files: Iterable[Path]) -> str:
    """Hash configuration and the names and bytes of the files used by an operation."""
    payload = (
        "transept-cache-v1",
        scope,
        list(values),
        [(file.name, file_digest(file)) for file in files],
    )
    return hashlib.sha256(json.dumps(payload, ensure_ascii=True).encode()).hexdigest()


_BACKGROUND = ContextVar("background_reports", default=None)
_REPORT_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="transept-report")
_REPORT_JOBS: dict[Path, Future] = {}
_REPORT_LOCK = Lock()
_REPORT_LIMIT = 32


@contextmanager
def background_reports():
    """Schedule cache misses without blocking the caller and collect their status."""
    states: set[str] = set()
    token = _BACKGROUND.set(states)
    try:
        yield states
    finally:
        _BACKGROUND.reset(token)


def retry_reports() -> None:
    """Allow failed or interrupted reports to be scheduled again."""
    with _REPORT_LOCK:
        for path in [path for path, job in _REPORT_JOBS.items() if job.done()]:
            del _REPORT_JOBS[path]


def _schedule(report, command, timeout, inputs_unchanged) -> str:
    with _REPORT_LOCK:
        for path in [path for path, job in _REPORT_JOBS.items() if job.done() and path.is_file()]:
            del _REPORT_JOBS[path]
        job = _REPORT_JOBS.get(report)
        if job is not None:
            return "failed" if job.done() else "pending"
        if len(_REPORT_JOBS) >= _REPORT_LIMIT:
            expired = next((path for path, job in _REPORT_JOBS.items() if job.done()), None)
            if expired is None:
                return "pending"
            del _REPORT_JOBS[expired]
        _REPORT_JOBS[report] = _REPORT_EXECUTOR.submit(
            _compute_report, report, command, timeout, inputs_unchanged
        )
    return "pending"


def compute_report(
    report: Path,
    command: Callable[[Path], list[str]],
    timeout: int,
    inputs_unchanged: Callable[[], bool],
) -> bool:
    """Reuse an existing result or compute it once, optionally in the background."""
    if report.is_file():
        return True
    states = _BACKGROUND.get()
    if states is not None:
        states.add(_schedule(report.absolute(), command, timeout, inputs_unchanged))
        return False
    return _compute_report(report, command, timeout, inputs_unchanged)


def _compute_report(report, command, timeout, inputs_unchanged) -> bool:
    try:
        report.parent.mkdir(parents=True, exist_ok=True)
        with report.with_suffix(".lock").open("a") as lock:
            platform_support.lock_file(lock)
            if report.is_file():
                return True
            return _publish(report, command, timeout, inputs_unchanged)
    except (OSError, subprocess.SubprocessError):
        return False


def _publish(report, command, timeout, inputs_unchanged) -> bool:
    observed: dict[Path, FileStamp | None] = {}
    token = _OBSERVED.set(observed)
    try:
        with strict_hashes(), TemporaryDirectory(dir=report.parent) as scratch:
            if not inputs_unchanged():
                return False
            partial = Path(scratch) / "report.csv"
            subprocess.run(command(partial), capture_output=True, timeout=timeout, check=True)
            if not partial.is_file() or not inputs_unchanged():
                return False
            if any(file_stamp(path) != stamp for path, stamp in observed.items()):
                return False
            partial.replace(report)
    finally:
        _OBSERVED.reset(token)
    return True
