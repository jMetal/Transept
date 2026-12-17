"""Persistent detached jobs for external alignment and exact seed validation."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

from Bio.PDB.PDBExceptions import PDBException

from transept import (
    content_cache,
    draft_revision,
    draft_seeds,
    identification_jobs,
    platform_support,
    seed_aligners,
    seed_inputs,
    settings,
    structure_preparation,
    topology_jobs,
    topology_preparation,
)
from transept import fasta_preparation as fasta

_ACTIVATION_LOCK = Lock()

ACTIVE = {"Queued", "Running", "Validating"}
CPU_LIMIT = platform_support.cpu_limit()
MEMORY_LIMIT_TOOL = shutil.which("prlimit")


def inputs(root: Path, tool: str) -> tuple[dict, dict, dict, str]:
    manifest, proteins, _ = topology_jobs.selected(root)
    if not fasta.sources_current(root, manifest):
        raise ValueError("The saved FASTA sources do not match the preparation.")
    if len(proteins) < seed_aligners.TOOLS[tool].minimum:
        raise ValueError(f"Requires at least {seed_aligners.TOOLS[tool].minimum} proteins.")
    document = {}
    if seed_aligners.TOOLS[tool].structural:
        bundle = topology_preparation.saved(root)
        if bundle is None:
            raise ValueError("Save topology and accept complete structural models first.")
        document = structure_preparation.state(root, bundle)
        if problem := seed_inputs.structure_problem(root, proteins, document):
            raise ValueError(problem)
    digest = draft_seeds.input_fingerprint(root, proteins, document.get("selected", {}))
    return manifest, proteins, document, digest


def current_status(root: Path, job: dict) -> str:
    if job["status"] != "Validated":
        return job["status"]
    try:
        current = inputs(root, job["tool"])[3]
    except (OSError, ValueError, KeyError):
        return "Outdated"
    return "Validated" if current == job["inputFingerprint"] else "Outdated"


def _jobs(root: Path) -> Path:
    return root / "alignments" / "jobs"


def jobs(root: Path) -> list[tuple[Path, dict]]:
    records = []
    for path in _jobs(root).glob("*/*/job.json"):
        record = fasta.read(path)
        if record["status"] in ACTIVE:
            with (path.parent.parent / "worker.lock").open("a") as lock:
                if identification_jobs._lock(lock):
                    record = fasta.read(path)
                    if record["status"] in ACTIVE:
                        record.update(status="Interrupted", error="The detached worker exited.")
                        fasta.write(path, record)
        records.append((path.parent, record))
    return sorted(records, key=lambda item: item[1]["submittedAt"], reverse=True)


def start(
    root: Path,
    choices: dict,
    budget: int,
    parallel: int,
    timeout: int,
    memory_mib: int = 0,
    *,
    force=False,
) -> int:
    platform_support.require_workers()
    if not choices or not 1 <= parallel <= budget <= CPU_LIMIT or not 1 <= timeout <= 86400:
        raise ValueError("Select aligners and valid execution limits.")
    if not 0 <= memory_mib <= 1048576 or (memory_mib and not MEMORY_LIMIT_TOOL):
        raise ValueError("A memory limit requires Linux prlimit and a valid MiB value.")
    installed = seed_aligners.discover()
    threads = max(1, budget // parallel)
    planned = []
    with draft_revision.editable(root):
        existing = jobs(root)
        for tool, config in choices.items():
            spec = seed_aligners.TOOLS[tool]
            installation = installed[tool]
            if installation.status != "Available":
                raise ValueError(f"{spec.name}: {installation.status}.")
            manifest, proteins, document, digest = inputs(root, tool)
            allocated = threads if spec.thread_flag else 1
            options = config.get("options", {}) if config.get("custom") else {}
            argv = seed_aligners.command(tool, installation.path, options, allocated, [])
            fingerprint = topology_jobs.digest(
                json.dumps(
                    [tool, installation.version, installation.checksum, digest, options, allocated],
                    sort_keys=True,
                ).encode()
            )
            matches = [(path, job) for path, job in existing if job["fingerprint"] == fingerprint]
            if any(job["status"] in ACTIVE for _, job in matches):
                continue
            cached = next(
                ((path, job) for path, job in matches if _valid_output(path, job)),
                None,
            )
            if cached and not force:
                if not _has_current(root, tool, proteins, document):
                    _activate(root, tool, *cached)
                continue
            planned.append(
                {
                    "id": str(uuid4()),
                    "datasetId": manifest["datasetId"],
                    "revision": manifest.get("revision") or manifest["datasetId"],
                    "tool": tool,
                    "name": spec.name,
                    "installation": asdict(installation),
                    "inputFingerprint": digest,
                    "fingerprint": fingerprint,
                    "status": "Queued",
                    "submittedAt": topology_jobs.now(),
                    "cohort": list(proteins),
                    "options": options,
                    "custom": bool(config.get("custom")),
                    "threads": allocated,
                    "timeout": timeout,
                    "memoryMiB": memory_mib,
                    "command": argv,
                }
            )
        if planned:
            _launch(root, planned, parallel)
    return len(planned)


def _launch(root: Path, planned: list[dict], parallel: int) -> None:
    batch = _jobs(root) / str(uuid4())
    batch.mkdir(parents=True)
    with (batch / "worker.lock").open("a") as lock:
        platform_support.lock_file(lock)
        for job in planned:
            work = batch / job["id"]
            work.mkdir()
            fasta.write(work / "job.json", job)
        with (batch / "worker.log").open("a") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "transept.seed_jobs", str(root), str(batch), str(parallel)],
                pass_fds=(lock.fileno(),),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
    Thread(target=process.wait, daemon=True).start()


def _valid_output(work: Path, job: dict) -> bool:
    return (
        job["status"] == "Validated"
        and content_cache.file_digest(work / "validated.fasta") == job["validatedSha256"]
    )


def _activate(root: Path, tool: str, work: Path, job: dict) -> None:
    _, proteins, document, digest = inputs(root, tool)
    if job["inputFingerprint"] != digest or not _valid_output(work, job):
        raise ValueError("The alignment no longer matches the current preparation.")
    draft_seeds.save(
        root,
        tool,
        (work / "validated.fasta").read_bytes(),
        proteins,
        document.get("selected", {}),
        provenance={**job, "jobDirectory": str(work.relative_to(root))},
    )


def activate(root: Path, work: Path) -> None:
    with draft_revision.editable(root):
        job = fasta.read(work / "job.json")
        _activate(root, job["tool"], work, job)


def cancel(work: Path) -> None:
    (work / "cancel").touch()


def retry(root: Path, work: Path, *limits) -> int:
    job = fasta.read(work / "job.json")
    return start(root, {job["tool"]: job}, *limits, force=True)


def _run(work: Path, job: dict) -> int:
    env = {
        **seed_aligners.local_environment(),
        "OMP_NUM_THREADS": str(job["threads"]),
        "OMP_THREAD_LIMIT": str(job["threads"]),
    }
    argv = job["command"]
    if memory := job.get("memoryMiB"):
        argv = [MEMORY_LIMIT_TOOL, f"--as={memory * 1024 * 1024}", "--", *argv]
    job["processCommand"] = argv
    fasta.write(work / "job.json", job)
    with (work / "stdout.log").open("wb") as out, (work / "stderr.log").open("wb") as err:
        child = subprocess.Popen(
            argv,
            cwd=work,
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
        )
        deadline = time.monotonic() + job["timeout"]
        try:
            while child.poll() is None:
                if (work / "cancel").exists():
                    raise InterruptedError("Cancelled by researcher.")
                if time.monotonic() >= deadline:
                    raise TimeoutError("The execution time limit was reached.")
                time.sleep(0.1)
        except (InterruptedError, TimeoutError):
            try:
                if hasattr(os, "killpg"):
                    os.killpg(child.pid, signal.SIGKILL)
                else:
                    child.kill()
            except ProcessLookupError:
                pass
            job["exitStatus"] = child.wait()
            raise
        return child.returncode


def execute(root: Path, work: Path) -> None:
    path = work / "job.json"
    job = fasta.read(path)
    if (work / "cancel").exists():
        fasta.write(path, {**job, "status": "Cancelled", "completedAt": topology_jobs.now()})
        return
    started = time.monotonic()
    job.update(
        status="Running", startedAt=topology_jobs.now(), stdout="stdout.log", stderr="stderr.log"
    )
    fasta.write(path, job)
    try:
        _execute(root, work, job)
    except InterruptedError as error:
        job.update(status="Cancelled", error=str(error))
    except (OSError, ValueError, KeyError, PDBException) as error:
        status = job["status"]
        job.update(
            status={"Validating": "Incompatible", "Outdated": "Outdated"}.get(status, "Failed"),
            error=str(error),
        )
    job.update(completedAt=topology_jobs.now(), seconds=time.monotonic() - started)
    fasta.write(path, job)
    if job["status"] == "Validated":
        _activate_first(root, work, job)


def _activate_first(root: Path, work: Path, job: dict) -> None:
    tool = job["tool"]
    try:
        with _ACTIVATION_LOCK, draft_revision.editable(root):
            _, proteins, document, _ = inputs(root, tool)
            if not _has_current(root, tool, proteins, document):
                _activate(root, tool, work, job)
    except (OSError, ValueError, KeyError) as error:
        fasta.write(work / "job.json", {**job, "activationError": str(error)})


def _has_current(root, tool, proteins, document) -> bool:
    entries = draft_seeds.entries(root, proteins, document.get("selected", {}))
    return any(name == tool and status == "Completed" for name, status, _ in entries)


def _execute(root: Path, work: Path, job: dict) -> None:
    tool = job["tool"]
    installation = job["installation"]
    path = work / "job.json"
    proteins, document = _current_inputs(root, job)
    if content_cache.file_digest(Path(installation["path"])) != installation["checksum"]:
        raise ValueError("The executable changed. Refresh installed aligners and retry.")
    phase = time.monotonic()
    aliases = seed_inputs.prepare(work, root, proteins, document, tool)
    job.update(
        preparationSeconds=time.monotonic() - phase,
        inputFastaSha256=content_cache.file_digest(work / "input.fasta"),
        inputs=fasta.read(work / "inputs.json"),
        command=seed_aligners.command(
            tool, installation["path"], job["options"], job["threads"], list(aliases)
        ),
    )
    fasta.write(path, job)
    phase = time.monotonic()
    job["exitStatus"] = _run(work, job)
    job["executionSeconds"] = time.monotonic() - phase
    if job["exitStatus"]:
        raise ValueError(f"Aligner exited with status {job['exitStatus']}. See the execution logs.")
    spec = seed_aligners.TOOLS[tool]
    raw = work / spec.output
    if not raw.is_file() or not raw.stat().st_size:
        raise ValueError(f"The aligner did not write {raw.relative_to(work)}.")
    job.update(
        status="Validating",
        raw=str(raw.relative_to(work)),
        rawSha256=content_cache.file_digest(raw),
        supplementary={
            name: content_cache.file_digest(work / name)
            for name in spec.supplementary
            if (work / name).is_file()
        },
    )
    fasta.write(path, job)
    target = work / "validated.fasta"
    phase = time.monotonic()
    job["length"] = seed_inputs.normalize(raw, target, aliases, proteins, tool)
    job["validationSeconds"] = time.monotonic() - phase
    if (work / "cancel").exists():
        raise InterruptedError("Cancelled by researcher.")
    _current_inputs(root, job)
    job.update(
        status="Validated",
        validatedSha256=content_cache.file_digest(target),
        validation="Exact complete cohort",
        normalization=[
            "Restored identifiers and cohort order",
            "Uppercase residues",
            "Dot to gap",
            *(["Removed US-align diagnostic trailer"] if tool == "usalign" else []),
        ],
    )


def _current_inputs(root, job) -> tuple[dict, dict]:
    try:
        _, proteins, document, digest = inputs(root, job["tool"])
    except (OSError, ValueError, KeyError) as error:
        job["status"] = "Outdated"
        raise ValueError(f"The job's input is no longer current. {error}") from error
    if job["inputFingerprint"] != digest:
        job["status"] = "Outdated"
        raise ValueError("The job's input changed.")
    return proteins, document


def _batch(root: Path, batch: Path, parallel: int) -> None:
    home = settings.staging_root()
    home.mkdir(parents=True, exist_ok=True)
    with (home / "external-aligners.lock").open("a") as lock:
        platform_support.lock_file(lock)
        with ThreadPoolExecutor(max_workers=parallel) as workers:
            list(
                workers.map(
                    lambda work: execute(root, work),
                    [path.parent for path in sorted(batch.glob("*/job.json"))],
                )
            )


if __name__ == "__main__":
    _batch(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
