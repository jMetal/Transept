"""Notices and single-submission consent for external processing."""

import hashlib
import json
from pathlib import Path

import streamlit as st

from transept import content_cache

NOTICES = {
    "lookup": "UniProtKB receives the accession or entry name. Sequence checks run locally.",
    "exact": "UniParc receives an MD5 checksum of each full sequence, which may reveal "
        "protein identity. UniProtKB then receives matching candidate accessions "
        "to verify their current sequences. Transept compares residues locally.",
    "blast": "EMBL-EBI BLASTp receives each full selected sequence, search parameters and "
    "your contact email. Follow-up requests use the remote job ID.",
    "alphafold": "AlphaFold DB receives verified UniProt accessions and model requests. "
    "Sequence checks run locally.",
    "pae": "AlphaFold DB receives a request for the selected model's predicted error file.",
    "rcsb-accession": "RCSB PDB receives verified UniProt accessions and structure identifiers. "
    "Sequence checks run locally.",
    "rcsb": "RCSB PDB receives each full selected sequence, the search thresholds and "
    "requests for matching structures.",
    "remote": "BioLib runs DeepTMHMM remotely. It receives full selected amino acid sequences "
    "and internal FASTA identifiers. BioLib applies its own retention and usage policies. "
    "Consider local prediction or offline upload.",
    "import": "UniProtKB and AlphaFold DB receive protein identifiers and model requests.",
    "numbering": "GPCRdb receives receptor identifiers to retrieve generic residue numbers.",
}
LABELS = {
    "exact": "Authorize sending sequence checksums to UniParc",
    "blast": "Authorize sending the selected sequences to EMBL-EBI",
    "rcsb": "Authorize sending sequences to RCSB PDB",
    "remote": "Authorize sending the selected sequences to BioLib",
}
_EPOCH = "_external_request_generation"


def notice(service: str) -> None:
    message = NOTICES[service] + (
        " Processing is external. Share confidential or unpublished information only "
        "with permission."
    )
    if service in LABELS:
        st.info(message)
    else:
        st.caption(message)


def authorize(root: Path, service: str, scope, *, retry: bool = False) -> bool:
    """Bind a checkbox to the provider, draft, current inputs and selected operation."""
    notice(service)
    if service not in LABELS:
        return True
    context = [
        str(root.resolve()),
        content_cache.file_digest(root / "preparation.json"),
        content_cache.file_digest(root / "selection.json"),
        service,
        scope,
        retry,
        st.session_state.get(_EPOCH, 0),
    ]
    digest = hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()
    label = LABELS[service] + (" for this retry" if retry else "")
    return st.checkbox(label, key=f"external:{digest}")


def consume() -> None:
    """A new submission requires a fresh checkbox, including after a failed launch."""
    st.session_state[_EPOCH] = st.session_state.get(_EPOCH, 0) + 1
