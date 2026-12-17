"""Explicit, evidence-only identification of original protein sequences."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from collections.abc import Callable
from enum import StrEnum
from xml.etree import ElementTree

from transept import uniprot_import

UNIPARC = "https://rest.uniprot.org/uniparc/search"
BLAST = "https://www.ebi.ac.uk/Tools/services/rest/ncbiblast"
BLAST_PARAMETERS = {
    "program": "blastp",
    "database": "uniprotkb",
    "stype": "protein",
    "alignments": "20",
}
JOB_ID = re.compile(r"ncbiblast-[A-Za-z0-9-]+")


class Status(StrEnum):
    EXACT_MATCH = "EXACT_MATCH"
    ISOFORM_MATCH = "ISOFORM_MATCH"
    PARTIAL_MATCH = "PARTIAL_MATCH"
    SEQUENCE_MISMATCH = "SEQUENCE_MISMATCH"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"
    UNRESOLVED = "UNRESOLVED"
    SERVICE_ERROR = "SERVICE_ERROR"
    SKIPPED = "SKIPPED"


def result(status: Status, provider: str, **evidence) -> dict:
    return {"status": status.value, "provider": provider, **evidence}


def lookup(identifier: str, sequence: str) -> dict:
    """Verify an uploaded FASTA against the CURRENT UniProtKB sequence."""
    record, release = uniprot_import.identification_record(identifier)
    if record is None:
        return result(Status.NOT_FOUND, "UniProtKB", identifier=identifier, release=release)
    accession = record["primaryAccession"]
    reference = record["sequence"]["value"].upper()
    verified = reference == sequence.upper()
    status = Status.SEQUENCE_MISMATCH
    if verified:
        status = Status.ISOFORM_MATCH if "-" in accession else Status.EXACT_MATCH
    names = record.get("proteinDescription", {}).get("recommendedName", {})
    entry_type = record.get("entryType", "")
    return result(
        status,
        "UniProtKB",
        identifier=identifier,
        release=release,
        entry=record.get("uniProtkbId"),
        accession=accession if verified else None,
        candidates=[
            {
                "accession": accession,
                "exact": verified,
                "verified": verified,
                "verifiedAccession": accession if verified else None,
                "verificationStatus": (
                    "Current exact match" if verified else "Current sequence differs"
                ),
                "length": len(reference),
                "sha256": hashlib.sha256(reference.encode()).hexdigest(),
                "description": names.get("fullName", {}).get("value"),
                "organism": record.get("organism", {}).get("scientificName"),
                "reviewed": (
                    entry_type.startswith("UniProtKB reviewed") if entry_type else None
                ),
            }
        ],
    )


MAX_CANDIDATE_VERIFICATIONS = 25


def _archived_accessions(matches: list[dict]) -> dict[str, set[str]]:
    """Deduplicate accessions while preserving every UniParc archive reference."""
    archival = {}
    for match in matches:
        for reference in match.get("uniProtKBAccessions", []):
            accession = reference.split(".")[0]
            if uniprot_import.ACCESSION.fullmatch(accession):
                archival.setdefault(accession, set()).add(reference)
    return archival


def _verify_live_candidate(candidate: dict, sequence: str) -> bool:
    """Enrich an archive reference; return False when checking was interrupted."""
    try:
        current = lookup(candidate["accession"], sequence)
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        candidate["verificationStatus"] = "Verification unavailable"
        return False
    if current["status"] in {Status.EXACT_MATCH, Status.ISOFORM_MATCH}:
        live = current["candidates"][0]
        candidate.update(
            exact=True,
            verified=True,
            verifiedAccession=current["accession"],
            verificationStatus="Current exact match",
            description=live.get("description"),
            organism=live.get("organism"),
            reviewed=live.get("reviewed"),
        )
    elif current["status"] == Status.SEQUENCE_MISMATCH:
        candidate["verificationStatus"] = "Current sequence differs"
    else:
        candidate["verificationStatus"] = "Historical or inactive reference"
    return True


def _current_match_status(matches: list[dict], candidates: list[dict], incomplete: bool):
    identifiers = {item["verifiedAccession"] for item in candidates if item["verified"]}
    accession = next(iter(identifiers)) if len(identifiers) == 1 and not incomplete else None
    if accession:
        status = Status.ISOFORM_MATCH if "-" in accession else Status.EXACT_MATCH
    elif len(identifiers) > 1 or (incomplete and bool(candidates)):
        status = Status.AMBIGUOUS
    else:
        status = Status.UNRESOLVED if matches else Status.NOT_FOUND
    return status, accession


def _exact_message(status: Status, incomplete: bool, candidates: list[dict]) -> str | None:
    if incomplete:
        return (
            "Some archived candidates could not be checked against current UniProtKB. "
            "Verify manually or continue without UniProt identification."
        )
    if status == Status.AMBIGUOUS:
        return (
            "Multiple current UniProtKB entries have exactly the uploaded sequence. "
            "Choose using biological provenance; reviewed status is not proof of identity."
        )
    if status == Status.UNRESOLVED and candidates:
        return "Archival references found, but no current exact UniProtKB match was verified."
    return None


def exact(sequence: str, *, authorized: bool) -> dict:
    """Search UniParc, then verify candidates against live UniProtKB records.

    An archived accession or an unversioned UniParc reference is NOT proof that
    the accession's CURRENT sequence still matches the user's original FASTA.
    """
    if not authorized:
        raise PermissionError("Authorize the UniParc checksum lookup first.")
    checksum = hashlib.md5(sequence.encode("ascii"), usedforsecurity=False).hexdigest().upper()
    query = urllib.parse.urlencode({"query": f"checksum:{checksum}", "size": 500})
    payload, headers = uniprot_import.request(f"{UNIPARC}?{query}")
    matches = [
        item for item in json.loads(payload)["results"]
        if item["sequence"]["value"].upper() == sequence
    ]
    archival = _archived_accessions(matches)
    # No automated identity if a page or some verifications are missing.
    incomplete = (
        len(archival) > MAX_CANDIDATE_VERIFICATIONS
        or 'rel="next"' in headers.get("link", "")
    )
    candidates = [
        {
            "accession": accession,
            "archiveReferences": sorted(references),
            "exact": False,
            "verified": False,
            "verifiedAccession": None,
            "verificationStatus": "Not verified",
            "description": None,
            "organism": None,
            "reviewed": None,
        }
        for accession, references in sorted(archival.items())
    ]
    for candidate in candidates[:MAX_CANDIDATE_VERIFICATIONS]:
        if not _verify_live_candidate(candidate, sequence):
            incomplete = True
    candidates.sort(
        key=lambda item: (
            not item["verified"], item["reviewed"] is not True, item["accession"]
        )
    )
    status, accession = _current_match_status(matches, candidates, incomplete)
    return result(
        status,
        "UniParc + UniProtKB",
        release=headers.get("x-uniprot-release"),
        archiveIds=[item["uniParcId"] for item in matches],
        accession=accession,
        candidates=candidates,
        verificationComplete=not incomplete,
        selectionMethod="unique-current-exact" if accession else None,
        message=_exact_message(status, incomplete, candidates),
    )


def valid_email(email: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email))


def submit_blast(sequence: str, email: str, *, authorized: bool) -> str:
    """Submit only the bare residues and the explicitly supplied contact email."""
    if not authorized:
        raise PermissionError("Authorize sending the sequence to EMBL-EBI first.")
    if not valid_email(email):
        raise ValueError("EMBL-EBI requires a valid contact email.")
    data = urllib.parse.urlencode({**BLAST_PARAMETERS, "sequence": sequence, "email": email})
    reply, _ = uniprot_import.request(f"{BLAST}/run", data.encode("ascii"))
    job = reply.decode("ascii").strip()
    if not JOB_ID.fullmatch(job):
        raise ValueError("EMBL-EBI returned an invalid job identifier.")
    return job


def blast_status(job: str) -> str:
    body, _ = uniprot_import.request(f"{BLAST}/status/{job}")
    return body.decode("ascii").strip().upper()


def _blast_hit(hit: ElementTree.Element, query_length: int) -> dict | None:
    accession = hit.get("ac") or hit.get("accession")
    alignment = hit.find(".//alignment")
    if not accession or alignment is None:
        return None
    query = alignment.findtext("querySeq", default="").replace("-", "")
    subject = alignment.findtext("matchSeq", default="").replace("-", "")
    length = int(hit.get("length", "0"))
    if not query or not subject or not length:
        raise ValueError("EMBL-EBI alignment is missing sequence coverage fields.")
    return {
        "accession": accession,
        "description": hit.get("description"),
        "identity": float(alignment.findtext("identity")),
        "queryCoverage": 100 * len(query) / query_length,
        "subjectCoverage": 100 * len(subject) / length,
        "evalue": float(alignment.findtext("expectation")),
        "bitScore": float(alignment.findtext("bits")),
        "exact": False,
    }


def parse_blast(data: bytes, query_length: int) -> dict:
    """Read the first reported HSP per hit. Coverage values are percentages."""
    root = ElementTree.fromstring(data)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    hits = root.find(".//hits")
    if hits is None:
        raise ValueError("Unrecognized EMBL-EBI result XML.")
    candidates = [item for hit in hits.findall("hit") if (item := _blast_hit(hit, query_length))]
    return result(
        Status.PARTIAL_MATCH if candidates else Status.NOT_FOUND,
        "EMBL-EBI BLASTp",
        candidates=candidates,
        parameters=BLAST_PARAMETERS,
    )


def blast_result(job: str, query_length: int) -> dict:
    body, headers = uniprot_import.request(f"{BLAST}/result/{job}/xml")
    return {
        **parse_blast(body, query_length),
        "remoteJob": job,
        "release": headers.get("x-uniprot-release"),
    }


def search(
    method: str,
    protein: dict,
    identifier: str,
    authorized: bool,
    email: str,
    get_blast: Callable[[str, str, bool], dict],
) -> dict:
    sequence = protein["sequence"].upper()
    if method == "lookup":
        return (
            lookup(identifier, sequence) if identifier else result(Status.UNRESOLVED, "UniProtKB")
        )
    if method == "exact":
        return exact(sequence, authorized=authorized)
    if method == "blast":
        return get_blast(sequence, email, authorized)
    raise ValueError("Unknown identification method.")
