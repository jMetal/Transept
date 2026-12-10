"""Streamlit controls for sequence-first dataset preparation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from transept import content_cache, structure_view, topology_preparation, topology_view
from transept import fasta_preparation as preparation
from transept import identification_jobs as jobs
from transept.protein_identification import Status

DRAFT = "fasta-preparation"
DRAFT_TO_OPEN = "fasta-preparation-to-open"
RECOGNIZED = {Status.EXACT_MATCH, Status.ISOFORM_MATCH}


@st.cache_data(max_entries=4, show_spinner=False)
def _validate(data: bytes) -> preparation.FastaCheck:
    return preparation.check_fasta(data)


@st.cache_data(max_entries=8, show_spinner=False)
def _manifest(path: Path, stamp: content_cache.FileStamp | None) -> dict:
    return preparation.read(path)


def _import(name: str) -> None:
    source = st.file_uploader(
        "Protein FASTA",
        type=["fasta", "fa", "faa", "fas", "fsa", "txt"],
        help=preparation.IDENTIFIER_ADVICE,
    )
    identify = st.checkbox("Identify proteins using UniProt (recommended)", value=True)
    if source is None:
        return
    data = source.getvalue()
    checked = _validate(data)
    for error in checked.errors:
        st.error(error)
    for warning in checked.warnings:
        st.warning(warning)
    if checked.proteins:
        st.caption(f"{len(checked.proteins)} FASTA records read.")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Original identifier": p.original_id,
                        "Internal identifier": p.internal_id,
                        "Residues": len(p.sequence),
                        "UniProt hint": p.uniprot_hint,
                    }
                    for p in checked.proteins
                ]
            ),
            hide_index=True,
        )
    if st.button("Save FASTA preparation", disabled=bool(checked.errors or not name)):
        try:
            root = preparation.create(name, source.name, data, identify)
        except (OSError, ValueError) as error:
            st.error(str(error))
        else:
            st.session_state[DRAFT_TO_OPEN] = root.name
            st.rerun()


def _start(root: Path, method: str, targets: dict, authorized: bool = False, email: str = ""):
    try:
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
        if st.button("Retry unfinished or failed identifications"):
            try:
                jobs.retry(root, email)
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.rerun()


def _manual(root: Path, unresolved: list[str], evidence: dict) -> None:
    with st.expander("Identify unresolved proteins"):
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
    if selected and any(c["accession"] == selected and c["exact"] for c in candidates):
        if st.button("Use verified exact candidate"):
            try:
                jobs.select_candidate(root, key, selected)
            except (OSError, ValueError) as error:
                st.error(str(error))
            else:
                st.rerun()
    identifier = st.text_input("UniProt accession, isoform or entry name", value=selected)
    if st.button("Verify identifier", disabled=not identifier.strip()):
        _start(root, "lookup", {key: identifier.strip()})


def _manual_search(root: Path, unresolved: list[str], mode: str) -> None:
    exact = mode == "Exact sequence search"
    if exact:
        st.caption("UniParc receives a sequence checksum. Transept verifies the returned sequence.")
    else:
        st.caption("BLASTp sends the selected amino acid sequences and contact email to EMBL-EBI.")
    all_proteins = st.checkbox("All unresolved proteins")
    selected = unresolved if all_proteins else st.multiselect("Proteins to identify", unresolved)
    email = st.text_input("EMBL-EBI contact email", key=f"{root.name}:email") if not exact else ""
    consent = st.checkbox(
        "Authorize sending sequence checksums to UniParc"
        if exact
        else "Authorize sending the selected sequences to EMBL-EBI",
        key=f"{root.name}:authorize:{mode}",
    )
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
    if selection["identify"] and st.button("Look up FASTA identifiers", disabled=not hints):
        _start(root, "lookup", hints)
    _manual(root, unresolved, evidence)
    if unresolved and st.button("Continue without identifying unresolved proteins"):
        _save_selection(root, selection["included"], False)


def _draft(root: Path, *, sequences_only: bool = False) -> None:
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
    if sequences_only:
        return
    topology_view.render(
        root,
        manifest,
        proteins,
        selection,
        evidence,
        active,
    )
    if bundle := topology_preparation.saved(root):
        selected = {key: proteins[key] for key in selection["included"]}
        structure_view.render(root, bundle, manifest, selected, evidence)



def render_sequences(root: Path) -> None:
    _draft(root, sequences_only=True)


def render(name: str) -> None:
    st.caption(preparation.IDENTIFIER_ADVICE)
    choices = dict((root.name, (root, label)) for root, label in preparation.preparations())
    pending = st.session_state.pop(DRAFT_TO_OPEN, None)
    if pending in choices:
        st.session_state[DRAFT] = pending
    selected = st.selectbox(
        "FASTA preparation",
        ["", *choices],
        key=DRAFT,
        format_func=lambda key: (
            f"{choices[key][1]} ({key[:8]})" if key in choices else "New FASTA preparation"
        ),
    )
    if selected:
        _draft(choices[selected][0])
    else:
        _import(name)
