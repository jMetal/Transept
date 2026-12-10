"""Optional DeepTMHMM adapters. Remote transport runs in an interruptible child."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from transept import fasta_preparation as preparation

REMOTE_VERSION = "1.0.24"
NATIVE_TOPOLOGY = "predicted_topologies.3line"


class Cancelled(Exception):
    """The local worker was cancelled."""


@dataclass(frozen=True, slots=True)
class Predictor:
    mode: str
    version: str = REMOTE_VERSION
    command: tuple[str, ...] = ()
    model: str = ""
    timeout: int = 3600

    def check(self, authorized: bool) -> None:
        if not re.fullmatch(r"1\.\d+(?:\.\d+)?(?:[-+][\w.-]+)?", self.version):
            raise ValueError("Specify a DeepTMHMM 1.x version.")
        if self.timeout <= 0:
            raise ValueError("Timeout must be positive.")
        if self.mode == "remote":
            self._check_remote(authorized)
        elif self.mode == "local":
            if not self.command or not shutil.which(self.command[0]):
                raise ValueError("The local DeepTMHMM wrapper executable was not found.")
            if not self.model.strip():
                raise ValueError("Describe the local model configuration for provenance.")
        else:
            raise ValueError("Unknown DeepTMHMM execution mode.")

    def _check_remote(self, authorized: bool) -> None:
        if not authorized:
            raise PermissionError("Authorize transmitting sequences to BioLib first.")
        if self.command or self.model:
            raise ValueError("The BioLib adapter uses the pinned model configuration.")
        if importlib.util.find_spec("biolib") is None:
            raise ValueError("Install the optional BioLib client with pip install '.[biolib]'.")
        if not os.environ.get("BIOLIB_TOKEN", "").strip():
            raise ValueError("Set BIOLIB_TOKEN in the Streamlit server environment.")

    def configuration(self) -> dict:
        executable = shutil.which(self.command[0]) if self.command else None
        return {
            "predictor": "DeepTMHMM",
            "mode": self.mode,
            "version": self.version,
            "parameters": {"app": f"DTU/DeepTMHMM:{self.version}"}
            if self.mode == "remote"
            else {"command": [str(Path(executable).absolute()), *self.command[1:]]},
            "model": self.model,
        }


def run(config: dict, directory: Path, timeout: int, cancelled) -> Path:
    """Run a batch in an isolated directory and preserve its native output tree."""
    directory = directory.absolute()
    fasta = directory / "topology_input.fasta"
    output = directory / "raw"
    if config["mode"] == "remote":
        command = [
            sys.executable,
            "-m",
            "transept.topology_predictor",
            str(directory),
            config["parameters"]["app"],
        ]
        env = dict(os.environ)
    else:
        command = [*config["parameters"]["command"], str(fasta), str(output)]
        env = {key: value for key, value in os.environ.items() if key != "BIOLIB_TOKEN"}
    # Keep provider stdout/stderr out of logs since it can include credentials.
    with subprocess.Popen(
        command,
        cwd=directory,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as process:
        try:
            _wait(process, timeout, cancelled)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
    error = directory / "provider-error.json"
    if process.returncode:
        raise ValueError(
            preparation.read(error)["message"]
            if error.exists()
            else f"DeepTMHMM adapter exited with code {process.returncode}."
        )
    matches = sorted(output.rglob(NATIVE_TOPOLOGY))
    if len(matches) != 1 or not matches[0].resolve().is_relative_to(output.resolve()):
        raise ValueError(f"Expected exactly one native {NATIVE_TOPOLOGY} in the output directory.")
    return matches[0]


def _wait(process, timeout, cancelled) -> None:
    import time

    deadline = time.monotonic() + timeout
    while process.poll() is None:
        if cancelled():
            raise Cancelled
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("DeepTMHMM exceeded the configured wait time.")
        try:
            process.wait(timeout=min(0.25, remaining))
        except subprocess.TimeoutExpired:
            continue


def fetch_remote(directory: Path, app: str) -> None:
    import biolib

    remote = directory / "remote.json"
    if remote.exists():
        job = biolib.get_job(preparation.read(remote)["id"])
    else:
        application = biolib.load(app)
        version = ".".join(str(application.version[key]) for key in ("major", "minor", "patch"))
        if version != app.rsplit(":", 1)[-1]:
            preparation.write(
                directory / "provider-error.json",
                {"message": f"BioLib resolved an unexpected release ({version})."},
            )
            raise ValueError("Unexpected BioLib release.")
        job = application.cli(args="--fasta topology_input.fasta", blocking=False)
        preparation.write(
            remote,
            {"id": str(job.id), "version": version, "releaseId": application.version["public_id"]},
        )
    job.wait()
    state = job.get_status()
    if state in {"failed", "cancelled"}:
        preparation.write(
            directory / "provider-error.json",
            {
                "message": f"BioLib prediction {state}.",
                "terminal": True,
            },
        )
        raise ValueError(f"BioLib prediction {state}.")
    exit_code = job.get_exit_code()
    if exit_code != 0:
        preparation.write(
            directory / "provider-error.json",
            {"message": f"BioLib DeepTMHMM exited with code {exit_code}.", "terminal": True},
        )
        raise ValueError("BioLib prediction failed.")
    # A retry downloads into a fresh directory if an earlier transfer was interrupted.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(dir=directory) as scratch:
        job.save_files(output_dir=scratch)
        output = directory / "raw"
        if not output.exists():
            Path(scratch).rename(output)


def request_remote_cancel(directory: Path) -> str:
    """Request BioLib cancellation outside the local wait, then record confirmation."""
    if not (directory / "remote.json").exists():
        return "No BioLib job ID was available. Check your BioLib account."
    try:
        subprocess.run(
            [sys.executable, "-m", "transept.topology_predictor", str(directory), "--cancel"],
            check=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return "BioLib cancellation was not confirmed. Check your BioLib account."
    return "BioLib confirmed cancellation."


def _cancel_remote(directory: Path) -> None:
    import biolib

    job = biolib.get_job(preparation.read(directory / "remote.json")["id"])
    job.cancel()
    if job.get_status() != "cancelled":
        raise ValueError("BioLib did not confirm cancellation.")
    preparation.write(
        directory / "provider-error.json",
        {
            "message": "BioLib confirmed cancellation.",
            "terminal": True,
        },
    )


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    try:
        if sys.argv[2] == "--cancel":
            _cancel_remote(directory)
        else:
            fetch_remote(directory, sys.argv[2])
    except Exception as error:
        if not (directory / "provider-error.json").exists():
            preparation.write(
                directory / "provider-error.json",
                {
                    "message": f"BioLib client failed ({type(error).__name__}). "
                    "Check authentication, account limits and network connectivity."
                },
            )
        sys.exit(1)
