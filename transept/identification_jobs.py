"""Detached identification jobs and persistent per-protein results."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from xml.etree.ElementTree import ParseError

from transept import fasta_preparation as preparation
from transept import platform_support, uniprot_import
from transept import protein_identification as service

JOB = "identification-job.json"
EVIDENCE = "identification.json"
LOCK = "identification.lock"
CANCEL = "identification.cancel"
CACHE_TTL = 7 * 24 * 60 * 60
POLL_SECONDS = 5
POLL_LIMIT = 120


class Cancelled(Exception):
    """Local processing was cancelled by the researcher."""


def _lock(file) -> bool:
    try:
        platform_support.lock_file(file, blocking=False)
        return True
    except BlockingIOError:
        return False


def active(root: Path) -> bool:
    """A detached process owns the preparation lock, even if the browser closed."""
    with (root / LOCK).open("a") as lock:
        return not _lock(lock)


def job_of(root: Path) -> dict:
    path = root / JOB
    return preparation.read(path) if path.is_file() else {}


def results(root: Path) -> dict:
    path = root / EVIDENCE
    evidence = preparation.read(path) if path.is_file() else {}
    # Old UniParc-only exact flags did not verify the active UniProtKB record.
    # Never feed a legacy archival-only identity to AlphaFold DB as verified.
    for item in evidence.values():
        if item.get("provider") == "UniParc" and item.get("status") in {
            service.Status.EXACT_MATCH, service.Status.ISOFORM_MATCH
        }:
            item["accession"] = None
            item["status"] = service.Status.UNRESOLVED
            item["message"] = (
                "This legacy UniParc identity needs current UniProtKB verification. "
                "Run the exact search again or verify an accession manually."
            )
    return evidence


def save_selection(root: Path, included: list[str], identify: bool) -> None:
    """Save inclusion choices without racing a job submission."""
    known = {p["internal_id"] for p in preparation.read(root / "preparation.json")["proteins"]}
    if len(set(included)) < 2 or not set(included) <= known:
        raise ValueError("Include at least two proteins from this preparation.")
    with (root / LOCK).open("a") as lock:
        if not _lock(lock):
            raise ValueError("Wait for the running identification job.")
        preparation.write(root / "selection.json", {"included": included, "identify": identify})
        evidence = results(root)
        for record in evidence.values():
            if not record.get("provider"):
                record["status"] = service.Status.UNRESOLVED if identify else service.Status.SKIPPED
        preparation.write(root / EVIDENCE, evidence)


def start(
    root: Path,
    method: str,
    targets: dict[str, str],
    *,
    authorized: bool = False,
    email: str = "",
) -> None:
    """Record a request before starting a detached worker."""
    platform_support.require_workers()
    if method not in {"lookup", "exact", "blast"}:
        raise ValueError("Unknown identification method.")
    if method != "lookup" and not authorized:
        raise PermissionError("Authorize this search before submitting it.")
    if method == "blast" and not service.valid_email(email):
        raise ValueError("Enter a valid contact email for EMBL-EBI.")
    for identifier in targets.values():
        if identifier and uniprot_import.recognize(identifier) is None:
            raise ValueError(f"Invalid UniProt identifier: {identifier}")
    with (root / LOCK).open("a") as lock:
        if not _lock(lock):
            raise ValueError("An identification job is already active for this preparation.")
        selection = preparation.read(root / "selection.json")["included"]
        if not targets or not set(targets) <= set(selection):
            raise ValueError("Select at least one included protein.")
        previous = job_of(root)
        remote = previous.get("remote", {}) if method == previous.get("method") else {}
        (root / CANCEL).unlink(missing_ok=True)
        document = {
            "inputDigest": hashlib.sha256((root / "preparation.json").read_bytes()).hexdigest(),
            "state": "queued",
            "method": method,
            "targets": targets,
            "authorized": authorized,
            "done": [],
            "remote": remote,
        }
        preparation.write(root / JOB, document)
        try:
            _spawn(root, lock.fileno(), email)
        except OSError:
            preparation.write(root / JOB, {**document, "state": "interrupted"})
            raise


def _spawn(root: Path, descriptor: int, email: str) -> None:
    # The inherited descriptor keeps the lock held from submission through worker exit.
    env = {**os.environ, "TRANSEPT_IDENTIFICATION_EMAIL": email}
    with (root / "identification.log").open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "transept.identification_jobs", str(root), str(descriptor)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
            pass_fds=(descriptor,),
            env=env,
        )
    threading.Thread(target=process.wait, daemon=True).start()


def cancel(root: Path) -> None:
    (root / CANCEL).touch()


def retry(root: Path, email: str = "", *, authorized: bool = False) -> None:
    previous = job_of(root)
    evidence = results(root)
    targets = {
        key: hint
        for key, hint in previous.get("targets", {}).items()
        if key not in previous["done"]
        or evidence.get(key, {}).get("status") == service.Status.SERVICE_ERROR
    }
    start(root, previous["method"], targets, authorized=authorized, email=email)


def _cancelled(root: Path) -> None:
    if (root / CANCEL).exists():
        raise Cancelled


def _persist_result(root: Path, key: str, current: dict) -> None:
    found = results(root)
    previous = found.get(key)
    if previous:
        history = previous.get("previousEvidence", [])
        current = {
            **current,
            "previousEvidence": [
                *history,
                {k: v for k, v in previous.items() if k != "previousEvidence"},
            ],
        }
    found[key] = current
    preparation.write(root / EVIDENCE, found)


def select_candidate(root: Path, key: str, accession: str) -> None:
    """Accept a current exact candidate while retaining the original search evidence."""
    with (root / LOCK).open("a") as lock:
        if not _lock(lock):
            raise ValueError("Wait for the running identification job.")
        evidence = results(root)[key]
        proteins = {
            item["internal_id"]: item
            for item in preparation.read(root / "preparation.json")["proteins"]
        }
        original_digest = proteins[key]["sha256"]
        if evidence.get("sequenceSha256") not in (None, original_digest):
            raise ValueError("FASTA sequence has changed; search again.")
        candidate = next(
            (
                item for item in evidence.get("candidates", [])
                if item.get("accession") == accession
                and item.get("verified") is True
                and item.get("verificationStatus") == "Current exact match"
                and item.get("verifiedAccession")
            ),
            None,
        )
        if candidate is None:
            raise ValueError("Only a live UniProtKB exact-sequence match can be accepted.")
        chosen = candidate["verifiedAccession"]
        evidence["accession"] = chosen
        evidence["status"] = (
            service.Status.ISOFORM_MATCH if "-" in chosen else service.Status.EXACT_MATCH
        )
        evidence["selectedByResearcher"] = True
        evidence["selectionMethod"] = "researcher-current-exact"
        _persist_result(root, key, evidence)


def _cached_search(root: Path, job: dict, protein: dict, hint: str, email: str) -> dict:
    method = job["method"]
    provider = {"lookup": "UniProtKB", "exact": "UniParc", "blast": "EMBL-EBI BLASTp"}[method]
    parameters = service.BLAST_PARAMETERS if method == "blast" else {}
    identity = [
        2 if method == "exact" else 1, provider, method, protein["sha256"],
        hint, parameters,
    ]
    query_key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    cache = uniprot_import.cache_directory() / "identification" / query_key
    paths = sorted(cache.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
    if paths and time.time() - paths[0].stat().st_mtime < CACHE_TTL:
        return preparation.read(paths[0])
    evidence = service.search(
        method,
        protein,
        hint,
        job["authorized"],
        email,
        lambda sequence, address, consent: _blast(root, job, query_key, sequence, address, consent),
    )
    cache.mkdir(parents=True, exist_ok=True)
    evidence = {**evidence, "sequenceSha256": protein["sha256"], "cachedAt": time.time()}
    version = hashlib.sha256(str(evidence.get("release") or "unreported").encode()).hexdigest()
    preparation.write(cache / f"{version}.json", evidence)
    return evidence


def _blast(root: Path, job: dict, key: str, sequence: str, email: str, consent: bool) -> dict:
    if not consent:
        raise PermissionError("Authorize sending the sequence to EMBL-EBI first.")
    remote = job["remote"].get(key)
    if remote is None:
        _cancelled(root)
        remote = service.submit_blast(sequence, email, authorized=consent)
        job["remote"][key] = remote
        preparation.write(root / JOB, job)
    for _ in range(POLL_LIMIT):
        _cancelled(root)
        try:
            status = service.blast_status(remote)
            if status == "FINISHED":
                return service.blast_result(remote, len(sequence))
        except HTTPError as error:
            if error.code == 404:
                job["remote"].pop(key)
                preparation.write(root / JOB, job)
            raise
        if status not in {"RUNNING", "QUEUED", "PENDING"}:
            job["remote"].pop(key)
            preparation.write(root / JOB, job)
            raise ValueError(f"EMBL-EBI job ended with status {status}.")
        time.sleep(POLL_SECONDS)
    raise TimeoutError("EMBL-EBI is still processing. Retry to resume polling.")


def process(root: Path, email: str = "") -> None:
    """Run one job at a time across the app, writing progress after each protein."""
    cache = uniprot_import.cache_directory()
    cache.mkdir(parents=True, exist_ok=True)
    job = job_of(root)
    try:
        with (cache / "identification-worker.lock").open("a") as lock:
            while not _lock(lock):
                _cancelled(root)
                time.sleep(1)
            job["state"] = "running"
            preparation.write(root / JOB, job)
            _cancelled(root)
            data = (root / "preparation.json").read_bytes()
            if job["method"] != "lookup" and (
                not job["authorized"] or job.get("inputDigest") != hashlib.sha256(data).hexdigest()
            ):
                raise PermissionError("The preparation changed. Authorize a new search.")
            proteins = {
                p["internal_id"]: p for p in json.loads(data)["proteins"]
            }
            for key, hint in job["targets"].items():
                _cancelled(root)
                with uniprot_import.stop_requests_when((root / CANCEL).exists):
                    _process_protein(root, job, proteins[key], hint, email)
        job["state"] = "finished"
    except Cancelled:
        job["state"] = "cancelled"
    except Exception:
        job["state"] = "interrupted"
        raise
    finally:
        preparation.write(root / JOB, job)


def _process_protein(root: Path, job: dict, protein: dict, hint: str, email: str) -> None:
    key = protein["internal_id"]
    job["current"] = key
    preparation.write(root / JOB, job)
    try:
        evidence = _cached_search(root, job, protein, hint, email)
    except (OSError, ValueError, KeyError, TypeError, ParseError) as error:
        evidence = service.result(
            service.Status.SERVICE_ERROR,
            job["method"],
            message=str(error),
            sequenceSha256=protein["sha256"],
        )
    _cancelled(root)
    _persist_result(root, key, evidence)
    job["done"].append(key)
    job.pop("current")
    preparation.write(root / JOB, job)


if __name__ == "__main__":
    with os.fdopen(int(sys.argv[2]), "a") as inherited:
        process(Path(sys.argv[1]), os.environ.pop("TRANSEPT_IDENTIFICATION_EMAIL", ""))
