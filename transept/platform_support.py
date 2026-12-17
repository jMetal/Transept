"""Operating system facilities shared by detached workers."""

import errno
import os
import time
from typing import IO


def cpu_limit() -> int:
    """Respect the process affinity where supported, even in a restricted container."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError, NotImplementedError):
        try:
            return max(1, os.cpu_count() or 1)
        except (OSError, NotImplementedError):
            return 1


def lock_file(file: IO, *, blocking: bool = True) -> None:
    """Lock until close. All workers use the same first byte on Windows."""
    if os.name != "nt":
        import fcntl

        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(file, flags)
        return

    import msvcrt

    file.seek(0)
    while True:
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            if not blocking:
                raise BlockingIOError("Worker lock is busy") from error
            time.sleep(0.1)


WORKER_NOTICE = (
    "Detached jobs require POSIX file descriptors and process groups. "
    "On Windows, run Transept in WSL or a Linux Docker container."
)


def workers_supported() -> bool:
    return os.name == "posix" and hasattr(os, "killpg")


def require_workers() -> None:
    if not workers_supported():
        raise OSError(WORKER_NOTICE)


def platform_notice() -> str:
    """Describe the runtime, not the browser host or the availability of individual tools."""
    import platform
    from pathlib import Path

    system = platform.system()
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    label = {"Darwin": "macOS"}.get(system, system)
    if system == "Linux":
        if Path("/.dockerenv").exists() or os.getenv("TRANSEPT_CONTAINER") == "docker":
            label = "Docker · Linux"
        elif os.getenv("WSL_DISTRO_NAME") or "microsoft" in platform.release().lower():
            label = "WSL · Linux"
    if label == "Docker · Linux":
        installation = "The standard image omits aligners. Provide them inside the container."
    elif system == "Linux" and arch == "x86_64":
        installation = "The optional make install-aligners recipe targets this platform."
    else:
        installation = "Automatic installation is unavailable for this platform."
    return f"{label} · {arch or 'unknown architecture'}. {installation}"
