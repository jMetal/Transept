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
    """Compare a UniProt record to the exact uploaded residues."""
    record, release = uniprot_import.identification_record(identifier)
    if record is None:
        return result(Status.NOT_FOUND, "UniProtKB", identifier=identifier, release=release)
    accession = record["primaryAccession"]
    reference = record["sequence"]["value"].upper()
    status = Status.SEQUENCE_MISMATCH
    if reference == sequence:
        status = Status.ISOFORM_MATCH if "-" in accession else Status.EXACT_MATCH
    names = record.get("proteinDescription", {}).get("recommendedName", {})
    return result(
        status,
        "UniProtKB",
        identifier=identifier,
        release=release,
        entry=record.get("uniProtkbId"),
        accession=accession if reference == sequence else None,
        candidates=[
            {
                "accession": accession,
                "exact": reference == sequence,
                "length": len(reference),
                "sha256": hashlib.sha256(reference.encode()).hexdigest(),
                "description": names.get("fullName", {}).get("value"),
                "organism": record.get("organism", {}).get("scientificName"),
            }
        ],
    )


def exact(sequence: str, *, authorized: bool) -> dict:
    """Find an archived exact sequence, using MD5 only for the provider's lookup protocol."""
    if not authorized:
        raise PermissionError("Authorize the UniParc checksum lookup first.")
    checksum = hashlib.md5(sequence.encode("ascii"), usedforsecurity=False).hexdigest().upper()
    query = urllib.parse.urlencode({"query": f"checksum:{checksum}", "size": 500})
    payload, headers = uniprot_import.request(f"{UNIPARC}?{query}")
    matches = [
        item
        for item in json.loads(payload)["results"]
        if item["sequence"]["value"].upper() == sequence
    ]
    candidates = {}
    for match in matches:
        for key in match.get("uniProtKBAccessions", []):
            accession = key.split(".")[0]
            if uniprot_import.ACCESSION.fullmatch(accession):
                prior = candidates.get(accession, {})
                candidates[accession] = {
                    "accession": accession,
                    "exact": key == accession or prior.get("exact", False),
                    "archiveReferences": sorted({*prior.get("archiveReferences", []), key}),
                }
    accession = None
    if len(candidates) > 1:
        status = Status.AMBIGUOUS
    elif candidates and next(iter(candidates.values()))["exact"]:
        accession = next(iter(candidates))
        status = Status.ISOFORM_MATCH if "-" in accession else Status.EXACT_MATCH
    else:
        status = Status.UNRESOLVED if matches else Status.NOT_FOUND
    return result(
        status,
        "UniParc",
        release=headers.get("x-uniprot-release"),
        archiveIds=[item["uniParcId"] for item in matches],
        accession=accession,
        candidates=[candidates[key] for key in sorted(candidates)],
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
