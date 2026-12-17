"""Streamlit controls for sequence-first dataset preparation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from transept import content_cache, disclosure
from transept import fasta_preparation as preparation
from transept import identification_jobs as jobs
from transept.protein_identification import Status

RECOGNIZED = {Status.EXACT_MATCH, Status.ISOFORM_MATCH}


@st.cache_data(max_entries=4, show_spinner=False)
def _validate(data: bytes) -> preparation.FastaCheck:
    return preparation.check_fasta(data)


@st.cache_data(max_entries=8, show_spinner=False)
def _manifest(path: Path, stamp: content_cache.FileStamp | None) -> dict:
    return preparation.read(path)


def _start(root: Path, method: str, targets: dict, authorized: bool = False, email: str = ""):
    try:
        disclosure.consume()
        jobs.start(root, method, targets, authorized=authorized, email=email)
    except (OSError, ValueError) as error:
        st.error(str(error))
    else:
        st.rerun()


def _progress(root: Path, job: dict, active: bool) -> None:
    if not job:
        return
    total = len(job["targets"])
    completed = len(job["done"])
    interrupted = not active and job["state"] in {"queued", "running"}
    state = "interrupted" if interrupted else job["state"]
    current = f" · {job['current']}" if active and job.get("current") else ""
    st.progress(completed / total, text=f"Identification {state}: {completed} of {total}{current}")
    if active:
        columns = st.columns(2)
        if columns[0].button("Refresh identification"):
            st.rerun()
        if columns[1].button("Cancel identification"):
            jobs.cancel(root)
            st.rerun()
        return
    evidence = jobs.results(root)
    failed = any(
        evidence.get(key, {}).get("status") == Status.SERVICE_ERROR for key in job["targets"]
    )
    if completed < total or failed:
        email = (
            st.text_input("Contact email for BLASTp retry", key=f"{root.name}:retry-email")
            if job["method"] == "blast"
            else ""
        )
        st.caption("Previous request · " + ", ".join(job["targets"]))
        allowed = disclosure.authorize(
            root, job["method"], [job["targets"], job["done"], email], retry=True
        )
        if st.button("Retry unfinished or failed identifications", disabled=not allowed):
            try:
                disclosure.consume()
                jobs.retry(root, email, authorized=allowed and job["method"] != "lookup")
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.rerun()


def _candidate_order(item: dict) -> tuple:
    """Rank evidence without inventing a probability of biological identity."""
    return (
        item.get("verified") is not True,
        item.get("reviewed") is not True,
        item.get("accession", ""),
    )


def _candidate_name(item: dict) -> str:
    status = item.get("verificationStatus", "Not verified")
    reviewed = " · reviewed" if item.get("reviewed") is True else ""
    species = f" · {item['organism']}" if item.get("organism") else ""
    return f"{item['accession']} · {status}{reviewed}{species}"


@st.dialog("Resolve UniProt identity", width="large")
def _resolve_dialog(root: Path, key: str, evidence: dict) -> None:
    """Review candidates for ONE sequence without extending the wizard page."""
    record = evidence.get(key, {})
    candidates = sorted(record.get("candidates", []), key=_candidate_order)
    st.subheader(f"Protein: {key}")
    st.caption(
        "Only a current exact match of your complete FASTA sequence can be confirmed. "
        "A reviewed entry is preferred for display, not a probabilistic guarantee."
    )
    if record.get("message"):
        st.info(record["message"])
    if candidates:
        by_id = {item["accession"]: item for item in candidates}
        selected = st.radio(
            "Candidate UniProt accessions",
            list(by_id),
            format_func=lambda accession: _candidate_name(by_id[accession]),
            key=f"uniprot-dialog-choice:{root.name}:{key}",
        )
        current = by_id[selected]
        st.write("Protein name:", current.get("description") or "Not available")
        st.write("Organism:", current.get("organism") or "Not available")
        st.write("Archive references:", ", ".join(current.get("archiveReferences", [])) or "None")
        if current.get("verified") is True:
            if st.button("Confirm verified accession", type="primary"):
                try:
                    jobs.select_candidate(root, key, selected)
                except (OSError, ValueError, KeyError) as error:
                    st.error(str(error))
                else:
                    st.rerun()
        else:
            st.warning("This candidate is not verified against the current UniProtKB sequence.")
        identifier_default = selected
    else:
        st.info("No current exact candidates are known. You may verify an accession manually.")
        identifier_default = ""
    st.divider()
    identifier = st.text_input(
        "Verify another accession or entry name", value=identifier_default,
        key=f"uniprot-dialog-identifier:{root.name}:{key}",
    )
    disclosure.notice("lookup")
    if st.button("Verify this identifier", disabled=not identifier.strip()):
        _start(root, "lookup", {key: identifier.strip()})
    st.caption(
        "You may close this window and continue with topology or upload a PDB without UniProt."
    )
    if st.button("Close window"):
        st.rerun()


def _manual(root: Path, unresolved: list[str], evidence: dict) -> None:
    with st.expander("Identify unresolved proteins · advanced options"):
        if not unresolved:
            st.caption("All included proteins have a verified identification.")
            return
        method = st.radio(
            "Identification method",
            ["Manual accession", "Exact sequence search", "BLASTp"],
        )
        if method == "Manual accession":
            _manual_accession(root, unresolved, evidence)
        else:
            _manual_search(root, unresolved, method)


def _manual_accession(root: Path, unresolved: list[str], evidence: dict) -> None:
    key = st.selectbox("Protein", unresolved)
    candidates = evidence.get(key, {}).get("candidates", [])
    options = list(dict.fromkeys(candidate["accession"] for candidate in candidates))
    selected = st.selectbox("Candidate", ["", *options]) if options else ""
    if selected and any(
        c["accession"] == selected and c.get("verified") is True for c in candidates
    ):
        if st.button("Use verified current UniProtKB candidate"):
            try:
                jobs.select_candidate(root, key, selected)
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.rerun()
    identifier = st.text_input("UniProt accession, isoform or entry name", value=selected)
    disclosure.notice("lookup")
    if st.button("Verify identifier", disabled=not identifier.strip()):
        _start(root, "lookup", {key: identifier.strip()})


def _manual_search(root: Path, unresolved: list[str], mode: str) -> None:
    exact = mode == "Exact sequence search"
    all_proteins = st.checkbox("All unresolved proteins")
    selected = unresolved if all_proteins else st.multiselect("Proteins to identify", unresolved)
    email = st.text_input("EMBL-EBI contact email", key=f"{root.name}:email") if not exact else ""
    consent = disclosure.authorize(root, "exact" if exact else "blast", [selected, email])
    if st.button(
        "Start exact search" if exact else "Start BLASTp", disabled=not selected or not consent
    ):
        _start(root, "exact" if exact else "blast", dict.fromkeys(selected, ""), consent, email)


def _show_evidence(proteins: dict, evidence: dict, selection: dict) -> None:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Protein": key,
                    "Original identifier": item["original_id"],
                    "Included": key in selection["included"],
                    "Residues": len(item["sequence"]),
                    "Status": evidence.get(key, {}).get(
                        "status", Status.UNRESOLVED if selection["identify"] else Status.SKIPPED
                    ),
                    "UniProt accession": evidence.get(key, {}).get("accession"),
                }
                for key, item in proteins.items()
            ]
        ),
        hide_index=True,
    )
    detailed = {key: item for key, item in evidence.items() if item.get("provider")}
    if detailed:
        with st.expander("Identification evidence"):
            key = st.selectbox("Protein evidence", list(detailed))
            record = detailed[key]
            if record.get("message"):
                st.warning(record["message"])
            if record.get("candidates"):
                st.dataframe(pd.DataFrame(record["candidates"]), hide_index=True)
            st.json(record, expanded=False)


def _save_selection(root: Path, included: list[str], identify: bool) -> None:
    try:
        jobs.save_selection(root, included, identify)
    except (OSError, ValueError) as error:
        st.error(str(error))
    else:
        st.rerun()


def _selection(root: Path, proteins: dict, selection: dict) -> None:
    with st.form(f"protein-selection:{root.name}"):
        included = st.multiselect(
            "Proteins to include", list(proteins), default=selection["included"]
        )
        identify = st.checkbox(
            "Identify proteins using UniProt (recommended)", selection["identify"]
        )
        save = st.form_submit_button("Save preparation")
    if save:
        if len(included) < 2:
            st.error("Include at least two proteins for dataset preparation.")
        else:
            _save_selection(root, included, identify)


def _identification_actions(root: Path, proteins: dict, selection: dict, evidence: dict) -> None:
    unresolved = [
        key
        for key in selection["included"]
        if evidence.get(key, {}).get("status") not in RECOGNIZED
    ]
    hints = {
        key: proteins[key]["uniprot_hint"] for key in unresolved if proteins[key]["uniprot_hint"]
    }
    if selection["identify"]:
        disclosure.notice("lookup")
    if selection["identify"] and st.button("Look up FASTA identifiers", disabled=not hints):
        _start(root, "lookup", hints)
    to_review = [
        key for key in unresolved if evidence.get(key, {}).get("candidates")
    ]
    if to_review:
        st.markdown("**Review candidate identities**")
        st.caption(
            "Choose a protein to review its candidates in a separate window. "
            "Verified matches appear first; no statistical probabilities are invented."
        )
        for key in to_review:
            match = evidence.get(key, {})
            current = sum(c.get("verified") is True for c in match.get("candidates", []))
            left, right = st.columns([3, 1])
            left.write(f"{key} · {current} current exact matches")
            if right.button("Review candidates", key=f"uniprot-review:{root.name}:{key}"):
                _resolve_dialog(root, key, evidence)
    _manual(root, unresolved, evidence)
    if unresolved and st.button("Continue without identifying unresolved proteins"):
        _save_selection(root, selection["included"], False)


def render_sequences(root: Path) -> None:
    path = root / "preparation.json"
    manifest = _manifest(path, content_cache.file_stamp(path))
    proteins = {p["internal_id"]: p for p in manifest["proteins"]}
    selection = preparation.read(root / "selection.json")
    evidence = jobs.results(root)
    active = jobs.active(root)
    st.subheader(manifest["name"])
    st.caption(f"Dataset UUID: {manifest['datasetId']}")
    st.caption("FASTA imported · Sequences validated")
    if not selection["identify"]:
        st.caption("Protein identification skipped for unresolved proteins.")
    elif all(evidence.get(key, {}).get("status") in RECOGNIZED for key in selection["included"]):
        st.caption("Protein identification completed.")
    else:
        st.caption("Protein identification is optional.")
    for warning in manifest["warnings"]:
        st.warning(warning)
    _show_evidence(proteins, evidence, selection)
    _progress(root, jobs.job_of(root), active)
    if not active:
        _selection(root, proteins, selection)
        _identification_actions(root, proteins, selection, evidence)
    st.download_button(
        "Download original FASTA",
        (root / "original.fasta").read_bytes(),
        file_name=manifest["originalFilename"],
    )
