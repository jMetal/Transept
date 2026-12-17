"""Simulate available OS facilities without changing the host platform."""

import os
import subprocess
import sys

import pytest

from transept import platform_support


@pytest.mark.parametrize(
    "affinity,count,expected",
    [
        pytest.param({2, 3}, 12, 2, id="linux-restricted"),
        pytest.param(None, 8, 8, id="macos-no-affinity"),
        pytest.param(None, 12, 12, id="windows-no-affinity"),
        pytest.param(None, None, 1, id="unknown-count"),
        pytest.param(OSError(), 4, 4, id="affinity-failed"),
        pytest.param(NotImplementedError(), 3, 3, id="unsupported"),
        pytest.param({0}, 8, 1, id="single-cpu"),
        pytest.param(set(), 0, 1, id="empty-affinity"),
    ],
)
def test_cpu_limit(monkeypatch, affinity, count, expected):
    def query(pid):
        assert pid == 0
        if isinstance(affinity, Exception):
            raise affinity
        return affinity

    monkeypatch.setattr(os, "cpu_count", lambda: count)
    if affinity is None:
        monkeypatch.delattr(os, "sched_getaffinity", raising=False)
    else:
        monkeypatch.setattr(os, "sched_getaffinity", query, raising=False)
    assert platform_support.cpu_limit() == expected


def test_wizard_import_without_affinity_or_posix_locks():
    code = """
import os, sys
if hasattr(os, 'sched_getaffinity'):
    del os.sched_getaffinity
os.cpu_count = lambda: None
sys.modules['fcntl'] = None
from transept import seed_jobs, seed_view, wizard_steps, wizard_view
assert seed_jobs.CPU_LIMIT == 1
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=20)


def test_failed_fallback_still_allows_one_cpu(monkeypatch):
    def unavailable():
        raise OSError("CPU information unavailable")

    monkeypatch.delattr(os, "sched_getaffinity", raising=False)
    monkeypatch.setattr(os, "cpu_count", unavailable)
    assert platform_support.cpu_limit() == 1


def test_windows_lock_simulation(tmp_path, monkeypatch):
    import errno
    from types import SimpleNamespace
    from unittest.mock import Mock

    busy = PermissionError(errno.EACCES, "busy")
    locking = Mock(side_effect=[busy, busy, None])
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(locking=locking, LK_NBLCK=2))
    monkeypatch.setattr(platform_support, "os", SimpleNamespace(name="nt"))
    with (tmp_path / "worker.lock").open("a") as lock:
        with pytest.raises(BlockingIOError):
            platform_support.lock_file(lock, blocking=False)
        platform_support.lock_file(lock)
        locking.assert_called_with(lock.fileno(), 2, 1)
        assert locking.call_count == 3


@pytest.mark.parametrize(
    "system,machine,environment,expected,recipe",
    [
        ("Linux", "x86_64", "", "Linux · x86_64", True),
        ("Linux", "aarch64", "", "Linux · arm64", False),
        ("Darwin", "x86_64", "", "macOS · x86_64", False),
        ("Darwin", "arm64", "", "macOS · arm64", False),
        ("Windows", "AMD64", "", "Windows · x86_64", False),
        ("Linux", "x86_64", "WSL", "WSL · Linux", True),
        ("Linux", "x86_64", "docker", "Docker · Linux", False),
        ("Linux", "aarch64", "docker", "Docker · Linux", False),
    ],
)
def test_platform_guidance(monkeypatch, system, machine, environment, expected, recipe):
    import platform
    from pathlib import Path

    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    monkeypatch.setattr(platform, "release", lambda: "microsoft" if environment == "WSL" else "")
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    monkeypatch.setenv("TRANSEPT_CONTAINER", environment)
    monkeypatch.setattr(Path, "exists", lambda self: False)
    message = platform_support.platform_notice()
    assert expected in message
    assert ("make install-aligners" in message) is recipe


def test_native_windows_does_not_signal_or_queue_jobs(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from transept import identification_jobs, runner, seed_jobs, structure_jobs, topology_jobs

    monkeypatch.setattr(platform_support, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("unsafe signal"))
    assert not runner.is_alive(123)
    for launch in (
        lambda: runner.cancel(tmp_path),
        lambda: identification_jobs.start(tmp_path, "lookup", {"a": ""}),
        lambda: seed_jobs.start(tmp_path, {}, 1, 1, 1),
        lambda: structure_jobs.start(tmp_path, "rcsb", ["a"], {}),
        lambda: topology_jobs.start(tmp_path, None),
    ):
        with pytest.raises(OSError, match="WSL"):
            launch()
    assert not list(tmp_path.iterdir())
