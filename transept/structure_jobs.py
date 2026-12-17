"""Detached, resumable structural preparation jobs."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Thread
from urllib.error import HTTPError, URLError
from uuid import uuid4

from Bio.PDB.PDBExceptions import PDBConstructionException

from transept import fasta_preparation as preparation
from transept import identification_jobs, platform_support, topology_jobs, uniprot_import
from transept import structure_preparation as workspace
from transept import structure_providers as providers

ACTIVE = {"queued", "running"}


@contextmanager
def lock(root: Path):
    home = workspace.folder(root)
    home.mkdir(exist_ok=True)
    with (home / "worker.lock").open("a") as handle:
        if not identification_jobs._lock(handle):
            raise ValueError("A structure job is already active.")
        yield handle


def status(root: Path) -> dict:
    home = workspace.folder(root)
    pointer = home / "job.json"
    if not pointer.exists():
        return {}
    job = preparation.read(pointer)
    if job["status"] in ACTIVE:
        try:
            with lock(root):
                job = preparation.read(pointer)
                if job["status"] in ACTIVE:
                    job["status"] = "interrupted"
        except ValueError:
            pass
    return job


def cancel(root: Path, key: str) -> None:
    (workspace.folder(root) / "jobs" / key / "cancel").touch()


def start(
    root: Path,
    mode: str,
    targets: list[str],
    options: dict,
    uploads: tuple[tuple[str, str, bytes], ...] = (),
) -> None:
    platform_support.require_workers()
    with lock(root) as handle:
        bundle, manifest, proteins = workspace.source(root)
        if not targets or not set(targets) <= proteins.keys():
            raise ValueError("Choose proteins from the current validated topology.")
        if mode == "rcsb" and not options.get("authorized"):
            raise PermissionError("Authorize sending the original amino acid sequences to RCSB.")
        _start_locked(root, handle, manifest, bundle, mode, targets, options, uploads)


def _start_locked(root, lock_handle, manifest, bundle, mode, targets, options, uploads) -> None:
    home = workspace.folder(root)
    key = str(uuid4())
    work = home / "jobs" / key
    work.mkdir(parents=True)
    files = []
    for index, (protein, filename, data) in enumerate(uploads):
        if protein not in targets or len(data) > providers.LIMIT:
            raise ValueError("Invalid upload association or file exceeds the 40 MiB limit.")
        stored = f"upload-{index}"
        (work / stored).write_bytes(data)
        files.append({"protein": protein, "filename": Path(filename).name, "stored": stored})
    job = {
        "id": key,
        "datasetId": manifest["datasetId"],
        "bundle": bundle.name,
        "status": "queued",
        "mode": mode,
        "targets": targets,
        "options": options,
        "files": files,
        "done": [],
        "errors": {},
        "startedAt": topology_jobs.now(),
    }
    preparation.write(work / "job.json", job)
    preparation.write(home / "job.json", job)
    try:
        with (work / "worker.log").open("a") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "transept.structure_jobs", str(root)],
                pass_fds=(lock_handle.fileno(),),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
    except OSError:
        job["status"] = "interrupted"
        preparation.write(work / "job.json", job)
        preparation.write(home / "job.json", job)
        raise
    Thread(target=process.wait, daemon=True).start()


def retry(root: Path, *, authorized: bool = False) -> None:
    previous = status(root)
    if not previous or previous["status"] in ACTIVE or previous["status"] == "completed":
        raise ValueError("No failed or interrupted job to retry.")
    if workspace.source(root)[0].name != previous["bundle"]:
        raise ValueError("This job belongs to an earlier topology.")
    options = {**previous["options"], "authorized": authorized}
    targets = [key for key in previous["targets"] if key not in previous["done"]]
    work = workspace.folder(root) / "jobs" / previous["id"]
    uploads = tuple(
        (row["protein"], row["filename"], (work / row["stored"]).read_bytes())
        for row in previous["files"]
        if row["protein"] in targets
    )
    start(root, previous["mode"], targets, options, uploads)


def _download(origin: dict) -> bytes:
    cache = uniprot_import.cache_directory() / "structure-downloads"
    cache.mkdir(parents=True, exist_ok=True)
    key = topology_jobs.digest(str([origin["url"], origin.get("version")]).encode())
    path = cache / f"{key}.raw"
    if path.exists() and (origin.get("version") or time.time() - path.stat().st_mtime < 86400):
        return path.read_bytes()
    data = providers.fetch(origin["url"])
    with NamedTemporaryFile(dir=cache, delete=False) as output:
        try:
            output.write(data)
            output.close()
            Path(output.name).replace(path)
        finally:
            Path(output.name).unlink(missing_ok=True)
    return data


def _save_candidate(root, bundle, key, candidates, data, suffix, origin) -> None:
    if any(
        item["structureSha256"] == topology_jobs.digest(data) and item["origin"] == origin
        for item in candidates.values()
    ):
        return
    item = workspace.inspect(root, bundle, key, data, suffix, origin)
    candidates[item["candidate"]] = item


def _remote(job: dict, protein: dict, candidates: dict):
    sequence = protein["sequence"].upper()
    if job["mode"] == "alphafold":
        accession = protein.get("verifiedAccession")
        if not accession:
            raise ValueError("No verified UniProt accession. Use offline upload or RCSB search.")
        return providers.alphafold(accession, sequence)
    seen = {item["origin"].get("entity") for item in candidates.values()}
    if job["mode"] == "rcsb-accession":
        if not (accession := protein.get("verifiedAccession")):
            raise ValueError("No verified UniProt accession. Choose sequence search or upload.")
        return providers.rcsb_accession(accession, seen)
    return providers.rcsb(
        sequence,
        job["options"]["identity"],
        job["options"]["authorized"],
        seen,
        job["options"].get("evalue", 1e-5),
    )


def _acquire(root, bundle, key, protein, job, work, document, cancelled) -> None:
    if job["mode"] == "revalidate":
        _reuse_original(root, bundle, key, job, document)
        return
    candidates = document["candidates"].setdefault(key, {})
    if job["mode"] == "upload":
        for row in job["files"]:
            if row["protein"] == key and not cancelled():
                data = (work / row["stored"]).read_bytes()
                origin = {**job["options"], "filename": row["filename"]}
                _save_candidate(
                    root,
                    bundle,
                    key,
                    candidates,
                    data,
                    Path(row["filename"]).suffix.lower(),
                    origin,
                )
                workspace.update(root, bundle, document)
        return
    for origin in _remote(job, protein, candidates):
        if cancelled():
            return
        _save_candidate(
            root, bundle, key, candidates, _download(origin), providers.suffix(origin), origin
        )
        workspace.update(root, bundle, document)


def _reuse_original(root, bundle, key, job, document) -> None:
    old = job["options"]["candidates"][key]
    directory = workspace.folder(root) / "candidates" / old["candidate"]
    record = preparation.read(directory / "mapping.json")
    data = (directory / f"original{record['suffix']}").read_bytes()
    if topology_jobs.digest(data) != record["structureSha256"]:
        raise ValueError("The saved original structural file changed.")
    item = workspace.inspect(root, bundle, key, data, record["suffix"], record["origin"])
    document["candidates"].setdefault(key, {})[item["candidate"]] = item
    previous = record["choices"][old["chain"]]
    for index, choice in enumerate(item["choices"]):
        if (choice["model"], choice["chain"]) == (previous["model"], previous["chain"]):
            if choice["status"].startswith("Exact"):
                document["selected"][key] = {
                    "candidate": item["candidate"],
                    "chain": index,
                    "at": topology_jobs.now(),
                }
            break
    document.pop("generated", None)
    workspace.update(root, bundle, workspace._check_accessions(root, document))


def _diagnostic(error: Exception) -> str:
    if isinstance(error, HTTPError):
        return f"Structure service returned HTTP {error.code}."
    if isinstance(error, (URLError, TimeoutError)):
        return "The structure request failed or timed out."
    if isinstance(error, (KeyError, TypeError, PDBConstructionException, UnicodeError)):
        return "Malformed provider metadata or structural coordinates."
    return str(error)


def _pae(root, bundle, job, cancelled) -> None:
    key = job["targets"][0]
    candidate = job["options"]["candidate"]
    record = workspace.state(root, bundle)["candidates"][key][candidate]
    url = record["origin"].get("paeUrl")
    if not url or not providers.allowed_url(url):
        raise ValueError("No supported AlphaFold PAE file is available.")
    data = _download({"url": url, "version": record["origin"].get("version")})
    if not cancelled() and workspace.source(root)[0] == bundle:
        path = workspace.folder(root) / "candidates" / candidate / "pae.json"
        preparation.write(path, json.loads(data))


def _work(root, bundle, proteins, job, work, path, cancelled) -> None:
    if job["mode"] == "pae":
        _pae(root, bundle, job, cancelled)
        return
    if job["mode"] == "matrices":
        workspace.generate(root, bundle, cancelled, force=job["options"].get("force", ()))
        return
    if job["mode"] == "validate-matrices":
        workspace.validate_matrices(root, bundle)
        return
    if job["mode"] == "publish":
        if cancelled():
            return
        with topology_jobs.locked(root, selection=True):
            workspace.publish(root, bundle)
        return
    _acquire_all(root, bundle, proteins, job, work, path, cancelled)


def _acquire_all(root, bundle, proteins, job, work, path, cancelled) -> None:
    document = workspace.state(root, bundle)
    identity = identification_jobs.results(root)
    for key in job["targets"]:
        if cancelled():
            break
        protein = dict(proteins[key])
        verified = identity.get(key, {})
        if (
            verified.get("status") in {"EXACT_MATCH", "ISOFORM_MATCH"}
            and verified.get("sequenceSha256") == protein["sha256"]
        ):
            protein["verifiedAccession"] = verified.get("accession")
        try:
            _acquire(root, bundle, key, protein, job, work, document, cancelled)
        except (OSError, ValueError, KeyError, TypeError, PDBConstructionException) as error:
            job["errors"][key] = _diagnostic(error)
        else:
            if not cancelled():
                job["done"].append(key)
        preparation.write(work / "job.json", job)
        preparation.write(path, job)


def _dispatch(root, bundle, proteins, job, work, path, cancelled) -> None:
    if job["mode"] not in {"alphafold", "rcsb", "rcsb-accession", "pae"}:
        _work(root, bundle, proteins, job, work, path, cancelled)
        return
    cache = uniprot_import.cache_directory()
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "structure-provider.lock").open("a") as slot:
        while not identification_jobs._lock(slot):
            if cancelled():
                return
            time.sleep(0.2)
        if cancelled():
            return
        if workspace.source(root)[0] != bundle:
            raise ValueError("Topology changed before the provider request.")
        _work(root, bundle, proteins, job, work, path, cancelled)


def process(root: Path) -> None:
    home = workspace.folder(root)
    path = home / "job.json"
    job = preparation.read(path)
    work = home / "jobs" / job["id"]
    cancelled = (work / "cancel").exists
    job["status"] = "running"
    preparation.write(path, job)
    try:
        bundle, _, proteins = workspace.source(root)
        if bundle.name != job["bundle"]:
            raise ValueError("The topology changed before this job started.")
        with uniprot_import.stop_requests_when(cancelled):
            _dispatch(root, bundle, proteins, job, work, path, cancelled)
        if (
            not cancelled()
            and not job["errors"]
            and job["mode"] in {"matrices", "validate-matrices", "publish", "pae"}
        ):
            job["done"] = job["targets"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        job["errors"]["job"] = _diagnostic(error)
    finally:
        job["status"] = "cancelled" if cancelled() else ("failed" if job["errors"] else "completed")
        job["finishedAt"] = topology_jobs.now()
        preparation.write(work / "job.json", job)
        preparation.write(path, job)


if __name__ == "__main__":
    process(Path(sys.argv[1]))
