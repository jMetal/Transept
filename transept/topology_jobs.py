"""Persistent, detached topology jobs and sequence-addressed prediction reuse."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from transept import content_cache, identification_jobs, platform_support, uniprot_import
from transept import fasta_preparation as preparation
from transept import topology_predictions as predictions
from transept import topology_predictor as provider

ACTIVE = {"queued", "running"}
RETRYABLE = {"partially completed", "failed", "cancelled", "interrupted"}
BATCH_PROTEINS = 100
BATCH_RESIDUES = 100_000
RESULTS = "results.json"


def now() -> str:
    return datetime.now(UTC).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def topology_dir(root: Path) -> Path:
    return root / "topology"


def _read(path: Path) -> dict:
    return preparation.read(path) if path.is_file() else {}


def results(root: Path) -> dict:
    return _read(topology_dir(root) / RESULTS)


def selected(root: Path) -> tuple[dict, dict, bytes]:
    manifest = preparation.read(root / "preparation.json")
    included = set(preparation.read(root / "selection.json")["included"])
    proteins = {p["internal_id"]: p for p in manifest["proteins"] if p["internal_id"] in included}
    return (
        manifest,
        proteins,
        preparation.topology_input(root, included, manifest=manifest).encode("ascii"),
    )


@contextmanager
def locked(root: Path, *, selection: bool = False):
    folder = topology_dir(root)
    folder.mkdir(exist_ok=True)
    with (folder / "worker.lock").open("a") as lock:
        if not identification_jobs._lock(lock):
            raise ValueError("A topology job is already active for this preparation.")
        if selection:
            with (root / identification_jobs.LOCK).open("a") as choices:
                if not identification_jobs._lock(choices):
                    raise ValueError("Wait for protein identification to finish first.")
                yield lock
        else:
            yield lock


def status(root: Path) -> dict:
    folder = topology_dir(root)
    current = _read(folder / "current.json")
    if not current:
        return {}
    directory = folder / "jobs" / current["jobId"]
    job = preparation.read(directory / "job.json")
    if job["state"] in ACTIVE:
        with (folder / "worker.lock").open("a") as lock:
            if identification_jobs._lock(lock):
                job = preparation.read(directory / "job.json")
                if job["state"] in ACTIVE:
                    job["state"] = "interrupted"
    return job


def _groups(proteins: dict) -> dict:
    groups = defaultdict(list)
    for key, protein in proteins.items():
        groups[protein["sha256"]].append(key)
    return dict(groups)


def _batches(groups: dict, proteins: dict) -> list[dict]:
    batches, members, residues = [], [], 0
    for keys in groups.values():
        size = len(proteins[keys[0]]["sequence"])
        if members and (len(members) >= BATCH_PROTEINS or residues + size > BATCH_RESIDUES):
            batches.append({"members": members, "done": [], "attempts": []})
            members, residues = [], 0
        members.append(keys[0])
        residues += size
    if members:
        batches.append({"members": members, "done": [], "attempts": []})
    return batches


def start(
    root: Path,
    predictor: provider.Predictor,
    *,
    authorized: bool = False,
    input_sha256: str | None = None,
) -> str:
    platform_support.require_workers()
    predictor.check(authorized)
    config = predictor.configuration()
    with locked(root, selection=True) as lock:
        manifest, proteins, fasta = selected(root)
        if input_sha256 is not None and digest(fasta) != input_sha256:
            raise ValueError("Selection changed. Review it before starting a prediction.")
        groups = _groups(proteins)
        folder = topology_dir(root)
        job_id = str(uuid4())
        signature = content_cache.fingerprint(
            "topology-job", [digest(fasta), json.dumps(config, sort_keys=True)], []
        )
        index = folder / "requests"
        index.mkdir(exist_ok=True)
        request = index / f"{signature}.json"
        if request.exists():
            prior = preparation.read(request)["jobId"]
            if (folder / "jobs" / prior / "job.json").exists():
                preparation.write(folder / "current.json", {"jobId": prior})
                return prior
        directory = folder / "jobs" / job_id
        directory.mkdir(parents=True)
        (directory / "topology_input.fasta").write_bytes(fasta)
        job = {
            "jobId": job_id,
            "datasetId": manifest["datasetId"],
            "state": "queued",
            "inputSha256": digest(fasta),
            "fingerprint": signature,
            "submittedAt": now(),
            "completedAt": None,
            "config": config,
            "timeout": predictor.timeout,
            "authorized": authorized,
            "sequences": {key: protein["sha256"] for key, protein in proteins.items()},
            "groups": groups,
            "batches": _batches(groups, proteins),
            "outputDirectory": str(directory),
            "logFile": str(directory / "prediction.log"),
        }
        preparation.write(directory / "job.json", job)
        preparation.write(request, {"jobId": job_id})
        preparation.write(folder / "current.json", {"jobId": job_id})
        _launch(root, directory, job, lock.fileno())
        return job_id


def _launch(root: Path, directory: Path, job: dict, descriptor: int) -> None:
    try:
        with (directory / "prediction.log").open("ab") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "transept.topology_jobs",
                    str(root),
                    str(directory),
                    str(descriptor),
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
                pass_fds=(descriptor,),
            )
        threading.Thread(target=process.wait, daemon=True).start()
    except OSError:
        preparation.write(directory / "job.json", {**job, "state": "interrupted"})
        raise


def cancel(root: Path, job_id: str, *, remote: bool = False) -> None:
    job = status(root)
    if job.get("jobId") == job_id and job["state"] in ACTIVE:
        directory = topology_dir(root) / "jobs" / job_id
        if remote and job["config"]["mode"] == "remote":
            (directory / "cancel-remote").touch()
        (directory / "cancel").touch()


def retry(root: Path, *, authorized: bool = False) -> None:
    platform_support.require_workers()
    job = status(root)
    if job.get("state") not in RETRYABLE:
        raise ValueError("There is no unfinished topology job to retry.")
    config = job["config"]
    provider.Predictor(
        config["mode"],
        config["version"],
        tuple(config["parameters"].get("command", ())),
        config["model"],
        job["timeout"],
    ).check(authorized)
    with locked(root, selection=True) as lock:
        _, _, fasta = selected(root)
        folder = topology_dir(root)
        if digest(fasta) != job["inputSha256"]:
            raise ValueError("Selection changed. Start a prediction for the current FASTA.")
        if preparation.read(folder / "current.json")["jobId"] != job["jobId"]:
            raise ValueError("The active topology request changed. Refresh its status.")
        directory = folder / "jobs" / job["jobId"]
        job = preparation.read(directory / "job.json")
        if job["state"] not in RETRYABLE | ACTIVE:
            raise ValueError("The topology job already finished.")
        (directory / "cancel").unlink(missing_ok=True)
        (directory / "cancel-remote").unlink(missing_ok=True)
        job.pop("remoteCancellation", None)
        job.update(state="queued", completedAt=None, authorized=authorized, retriedAt=now())
        job.pop("error", None)
        preparation.write(directory / "job.json", job)
        _launch(root, directory, job, lock.fileno())


def _cache_file(cache: Path, config: dict, sha256: str) -> Path:
    key = content_cache.fingerprint("deeptmhmm-1", [json.dumps(config, sort_keys=True), sha256], [])
    return cache / "predictions" / key[:2] / f"{key}.json"


def _cached(path: Path, sequence: str) -> dict | None:
    try:
        wrapped = _read(path)
        value = wrapped["result"]
        if wrapped["sha256"] == digest(json.dumps(value, sort_keys=True).encode()):
            prediction = predictions.Prediction(**value["prediction"])
            if predictions.evaluate(prediction, sequence)["compatibility"] != "invalid":
                return value
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None


def _cache_result(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    preparation.write(
        path, {"result": value, "sha256": digest(json.dumps(value, sort_keys=True).encode())}
    )


def evidence(
    job: dict,
    protein: dict,
    key: str,
    value: dict,
    identity: dict,
    *,
    cached: bool,
    annotation: bool = False,
) -> dict:
    prediction = predictions.Prediction(**value["prediction"])
    return {
        **predictions.evaluate(prediction, protein["sequence"].upper(), annotation=annotation),
        "datasetId": job["datasetId"],
        "proteinId": key,
        "originalHeader": protein["header"],
        "sequenceSha256": protein["sha256"],
        "uniprotAccession": identity.get(key, {}).get("accession"),
        "predictionJobId": job["jobId"],
        "source": value["source"],
        "cached": cached,
    }


def _bind(context: dict, key: str, value: dict, *, cached: bool) -> bool:
    job, proteins = context["job"], context["proteins"]
    keys = job["groups"][proteins[key]["sha256"]]
    for member in keys:
        context["results"][member] = evidence(
            job,
            proteins[member],
            member,
            value,
            context["identity"],
            cached=cached,
        )
        context["results"][member]["sameSequenceReuse"] = member != key
    return context["results"][key]["compatibility"] != "invalid"


def _batch_input(context: dict, members: list[str]) -> list[str]:
    pending = []
    for key in members:
        protein = context["proteins"][key]
        path = _cache_file(context["cache"], context["job"]["config"], protein["sha256"])
        value = _cached(path, protein["sequence"].upper())
        if value is None:
            pending.append(key)
        else:
            _bind(context, key, value, cached=True)
    return pending


def _attempt(directory: Path, batch: dict, targets: list[str], context: dict) -> tuple[Path, list]:
    attempts = batch["attempts"]
    if attempts:
        last = attempts[-1]
        old = directory / last["path"]
        error = _read(old / "provider-error.json")
        if (old / "remote.json").exists() and not error.get("terminal") and not last.get("parsed"):
            return old, last["members"]
    attempt = directory / f"batch-{context['number']:04d}" / f"attempt-{len(attempts) + 1:03d}"
    attempt.mkdir(parents=True, exist_ok=True)
    fasta = "".join(f">{key}\n{context['proteins'][key]['sequence'].upper()}\n" for key in targets)
    (attempt / "topology_input.fasta").write_text(fasta, encoding="ascii")
    attempts.append(
        {
            "path": str(attempt.relative_to(directory)),
            "members": targets,
            "inputSha256": digest(fasta.encode("ascii")),
            "submittedAt": now(),
        }
    )
    preparation.write(directory / "job.json", context["job"])
    return attempt, targets


def _predict_batch(directory: Path, batch: dict, context: dict) -> None:
    job = context["job"]
    remaining = [key for key in batch["members"] if key not in batch["done"]]
    targets = _batch_input(context, remaining)
    batch["done"].extend(key for key in remaining if key not in targets)
    if not targets:
        return
    attempt, submitted = _attempt(directory, batch, targets, context)
    native = provider.run(job["config"], attempt, job["timeout"], context["cancelled"])
    data = native.read_bytes()
    batch["attempts"][-1]["parsed"] = True
    records = predictions.parse(data, {key: key for key in submitted})
    source = {
        **job["config"],
        "predictedAt": now(),
        "originJobId": job["jobId"],
        "originDatasetId": job["datasetId"],
        "rawSha256": digest(data),
        "nativeFile": str(native),
        "remote": _read(attempt / "remote.json"),
    }
    for key in targets:
        if key not in records:
            continue
        value = {"prediction": asdict(records[key]), "source": source}
        if _bind(context, key, value, cached=False):
            protein = context["proteins"][key]
            _cache_result(_cache_file(context["cache"], job["config"], protein["sha256"]), value)
            batch["done"].append(key)
    for key in targets:
        if key not in batch["done"]:
            batch.setdefault("failures", []).append(key)


def _remote_pending(directory: Path, batch: dict) -> bool:
    if not batch.get("error") or not batch["attempts"]:
        return False
    last = batch["attempts"][-1]
    attempt = directory / last["path"]
    return (
        (attempt / "remote.json").exists()
        and not last.get("parsed")
        and not _read(attempt / "provider-error.json").get("terminal")
    )


def _work(root: Path, directory: Path, context: dict) -> None:
    job = context["job"]
    job.update(state="running", currentBatch=None)
    for index, batch in enumerate(job["batches"], 1):
        if context["cancelled"]():
            raise provider.Cancelled
        if len(batch["done"]) == len(batch["members"]):
            continue
        job["currentBatch"] = index
        context["number"] = index
        batch.pop("error", None)
        batch.pop("failures", None)
        preparation.write(directory / "job.json", job)
        try:
            _predict_batch(directory, batch, context)
        except (OSError, ValueError) as error:
            batch["error"] = str(error)
        preparation.write(topology_dir(root) / RESULTS, context["results"])
        preparation.write(directory / "job.json", job)
        print(
            f"{now()} Batch {index}: {len(batch['done'])}/{len(batch['members'])} verified.",
            flush=True,
        )
        if _remote_pending(directory, batch):
            break
    finished = sum(len(batch["done"]) for batch in job["batches"])
    total = sum(len(batch["members"]) for batch in job["batches"])
    job["state"] = (
        "completed" if finished == total else ("partially completed" if finished else "failed")
    )


def process(root: Path, directory: Path) -> None:
    job = preparation.read(directory / "job.json")
    manifest = preparation.read(root / "preparation.json")
    cache = uniprot_import.cache_directory() / "topology"
    cancelled = (directory / "cancel").exists
    context = {
        "job": job,
        "cache": cache,
        "cancelled": cancelled,
        "results": results(root),
        "proteins": {p["internal_id"]: p for p in manifest["proteins"]},
        "identity": identification_jobs.results(root),
    }
    try:
        _check_input(directory, job, context["proteins"])
        if job["config"]["mode"] == "remote" and not job["authorized"]:
            raise PermissionError("BioLib authorization was not recorded.")
        cache.mkdir(parents=True, exist_ok=True)
        # Serialize cache misses across workspaces, including BioLib submissions.
        with (cache / "worker.lock").open("a") as lock:
            while not identification_jobs._lock(lock):
                if cancelled():
                    raise provider.Cancelled
                time.sleep(0.25)
            _work(root, directory, context)
    except provider.Cancelled:
        job["state"] = "cancelled"
        if (directory / "cancel-remote").exists() and job.get("currentBatch"):
            attempts = job["batches"][job["currentBatch"] - 1]["attempts"]
            if attempts:
                job["remoteCancellation"] = provider.request_remote_cancel(
                    directory / attempts[-1]["path"]
                )
    except Exception as error:
        job.update(state="failed", error=str(error))
        raise
    finally:
        job.update(completedAt=now(), currentBatch=None)
        preparation.write(directory / "job.json", job)


def _check_input(directory: Path, job: dict, proteins: dict) -> None:
    fasta = "".join(
        f">{key}\n{proteins[key]['sequence'].upper()}\n" for key in job["sequences"]
    ).encode("ascii")
    if digest(fasta) != job["inputSha256"] or (
        content_cache.file_digest(directory / "topology_input.fasta") != job["inputSha256"]
    ):
        raise ValueError("The original residues or topology input changed after submission.")
    if any(
        digest(proteins[key]["sequence"].upper().encode("ascii")) != sha256
        for key, sha256 in job["sequences"].items()
    ):
        raise ValueError("The saved sequence checksums do not match the topology input.")


if __name__ == "__main__":
    with os.fdopen(int(sys.argv[3]), "a"):
        process(Path(sys.argv[1]), Path(sys.argv[2]))
