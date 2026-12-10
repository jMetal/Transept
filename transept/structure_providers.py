"""Bounded requests to official structure providers."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from transept import fasta_preparation as preparation
from transept import topology_jobs, uniprot_import

HOSTS = {"alphafold.ebi.ac.uk", "search.rcsb.org", "data.rcsb.org", "files.rcsb.org"}
LIMIT = 40 * 1024 * 1024
LEVELS = (1.0, 0.99, 0.95, 0.90, 0.70)


def allowed_url(url: str) -> bool:
    uri = urlsplit(url)
    return uri.scheme == "https" and uri.netloc in HOSTS


def fetch(url: str, payload: dict | None = None) -> bytes:
    if not allowed_url(url):
        raise ValueError("Unsupported structure provider URL.")
    return uniprot_import.request(
        url,
        json.dumps(payload).encode() if payload is not None else None,
        limit=LIMIT,
        allow_url=allowed_url,
        content_type="application/json",
    )[0]


def metadata(url: str, payload: dict | None = None):
    key = topology_jobs.digest(json.dumps([url, payload], sort_keys=True).encode())
    directory = uniprot_import.cache_directory() / "structures"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{key}.json"
    if path.exists() and time.time() - path.stat().st_mtime < 86400:
        return preparation.read(path)["response"]
    raw = fetch(url, payload)
    response = json.loads(raw) if raw else None
    preparation.write(path, {"response": response, "retrievedAt": topology_jobs.now()})
    return response


def alphafold(accession: str, sequence: str):
    """Consider every record and verify metadata before requesting coordinates."""
    if not re.fullmatch(r"[A-Z0-9]+(?:-\d+)?", accession):
        raise ValueError("Invalid verified accession.")
    url = uniprot_import.ALPHAFOLD.format(accession=accession)
    try:
        entries = metadata(url)
    except HTTPError as error:
        if error.code == 404:
            return
        raise
    if not isinstance(entries, list):
        raise ValueError("Unexpected AlphaFold prediction metadata.")
    for entry in entries:
        candidate = _prediction(entry, accession, sequence)
        if candidate:
            yield candidate


def _prediction(entry: dict, accession: str, sequence: str) -> dict | None:
    model_sequence = entry.get("sequence") or entry.get("uniprotSequence", "")
    if not isinstance(model_sequence, str) or not model_sequence:
        return None
    first = entry.get("sequenceStart", entry.get("uniprotStart"))
    last = entry.get("sequenceEnd", entry.get("uniprotEnd"))
    if model_sequence == sequence and isinstance(first, int) and isinstance(last, int):
        if not 1 <= first <= last <= len(sequence):
            return None
        model_sequence = sequence[first - 1 : last]
    model = entry.get("cifUrl") or entry.get("pdbUrl")
    if (
        model_sequence not in sequence
        or not model
        or (urlsplit(model).hostname != "alphafold.ebi.ac.uk" or not allowed_url(model))
    ):
        return None
    return {
        "source": "AlphaFold DB",
        "accession": accession,
        "id": entry.get("entryId"),
        "version": entry.get("latestVersion"),
        "start": first,
        "end": last,
        "modelSequence": model_sequence,
        "url": model,
        "paeUrl": entry.get("paeDocUrl"),
    }


def sequence_request(
    sequence: str,
    identity: float,
    start: int,
    rows: int = 20,
    evalue: float = 1e-5,
) -> dict:
    if not 0 < evalue <= 1:
        raise ValueError("E-value must be positive and at most one.")
    if identity not in LEVELS:
        raise ValueError("Unsupported RCSB discovery threshold.")
    return {
        "query": {
            "type": "terminal",
            "service": "sequence",
            "parameters": {
                "value": sequence,
                "sequence_type": "protein",
                "identity_cutoff": identity,
                "evalue_cutoff": evalue,
            },
        },
        "return_type": "polymer_entity",
        "request_options": {
            "results_content_type": ["experimental"],
            "paginate": {"start": start, "rows": rows},
        },
    }


def rcsb(sequence: str, identity: float, authorized: bool, seen: set[str], evalue=1e-5):
    if not authorized:
        raise PermissionError("Authorize sending the original amino acid sequence to RCSB.")
    return _search(
        lambda start: sequence_request(sequence, identity, start, evalue=evalue), seen, identity
    )


def rcsb_accession(accession: str, seen: set[str]):
    if not re.fullmatch(r"[A-Z0-9]+(?:-\d+)?", accession):
        raise ValueError("Invalid verified accession.")
    prefix = "rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers."

    def query(start: int) -> dict:
        return {
            "query": {
                "type": "group",
                "logical_operator": "and",
                "nodes": [
                    {
                        "type": "terminal",
                        "service": "text",
                        "parameters": {
                            "attribute": prefix + field,
                            "operator": "exact_match",
                            "value": value,
                        },
                    }
                    for field, value in [
                        ("database_accession", accession),
                        ("database_name", "UniProt"),
                    ]
                ],
            },
            "return_type": "polymer_entity",
            "request_options": {
                "results_content_type": ["experimental"],
                "paginate": {"start": start, "rows": 20},
            },
        }

    return _search(query, seen, None)


def _search(query, seen: set[str], identity: float | None):
    url = "https://search.rcsb.org/rcsbsearch/v2/query"
    count = 0
    for start in range(0, 100, 20):
        page = metadata(url, query(start))
        if page is None:
            return
        hits = page["result_set"]
        for hit in hits:
            entity = hit["identifier"]
            if entity in seen or not re.fullmatch(r"[0-9A-Za-z]{4}_[1-9][0-9]*", entity):
                continue
            yield _rcsb_candidate(entity, hit, identity)
            count += 1
            if count >= 10:
                return
        if start + len(hits) >= page["total_count"] or not hits:
            return


def _rcsb_candidate(entity: str, hit: dict, level: float | None) -> dict:
    entry, number = entity.split("_")
    base = "https://data.rcsb.org/rest/v1/core"
    polymer = metadata(f"{base}/polymer_entity/{entry}/{number}")
    details = metadata(f"{base}/entry/{entry}")
    identifiers = polymer.get("rcsb_polymer_entity_container_identifiers", {})
    if not identifiers.get("auth_asym_ids"):
        raise ValueError("RCSB entity has no author chain identifiers.")
    alignment = next(
        (
            context
            for service in hit.get("services", [])
            for node in service.get("nodes", [])
            for context in node.get("match_context", [])
        ),
        {},
    )
    return {
        "source": "RCSB PDB",
        "id": entry,
        "entity": entity,
        "url": f"https://files.rcsb.org/download/{entry}.cif",
        "chains": identifiers.get("auth_asym_ids", []),
        "labelChains": identifiers.get("asym_ids", []),
        "crossReferences": identifiers.get("reference_sequence_identifiers", []),
        "organisms": polymer.get("rcsb_entity_source_organism"),
        "entityAnnotations": polymer.get("rcsb_polymer_entity"),
        "mutation": polymer.get("entity_poly", {}).get("pdbx_mutation"),
        "assemblies": details.get("rcsb_entry_container_identifiers", {}).get("assembly_ids"),
        "modelSequence": polymer.get("entity_poly", {}).get("pdbx_seq_one_letter_code_can"),
        "method": [item["method"] for item in details.get("exptl", [])],
        "resolution": details.get("rcsb_entry_info", {}).get("resolution_combined"),
        "release": details.get("rcsb_accession_info", {}).get("initial_release_date"),
        "version": details.get("rcsb_accession_info", {}).get("revision_date"),
        "instances": _chain_metadata(base, entry, identifiers.get("asym_ids", [])),
        "discoveryThreshold": level,
        "searchIdentity": alignment.get("sequence_identity"),
        "searchAlignment": alignment,
    }


def _chain_metadata(base: str, pdb: str, labels: list[str]) -> list[dict]:
    instances = []
    for label in labels[:8]:
        if not re.fullmatch(r"[a-zA-Z0-9]+", label):
            continue
        try:
            item = metadata(f"{base}/polymer_entity_instance/{pdb}/{label}")
        except HTTPError as error:
            if error.code != 404:
                raise
            continue
        instances.append(
            {
                "labelChain": label,
                "identifiers": item.get("rcsb_polymer_entity_instance_container_identifiers"),
                "features": item.get("rcsb_polymer_instance_feature_summary"),
            }
        )
    return instances


def suffix(candidate: dict) -> str:
    extension = Path(urlsplit(candidate["url"]).path).suffix.lower()
    if extension not in {".pdb", ".cif", ".mmcif"}:
        raise ValueError("Unsupported provider structure format.")
    return extension
