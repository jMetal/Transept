"""Dashboard and conditional navigation for custom dataset preparations."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pandas as pd
import streamlit as st

from transept import (
    disclosure,
    draft_revision,
    fasta_view,
    identification_jobs,
    structure_view,
    topology_view,
    uniprot_import,
    wizard_layout,
    wizard_state,
)
from transept import fasta_preparation as fasta
from transept import wizard_steps as screens
from transept.protein_identification import Status

OPEN = "custom-dataset-open"
MODE = "custom-dataset-mode"


def _enter(parent: Path, mode: str) -> None:
    st.session_state[OPEN] = parent.name
    st.session_state[MODE] = mode
    st.session_state.pop(f"wizard-step:{draft_revision.active(parent).name}", None)
    st.rerun()


def _dashboard() -> None:
    if st.button("New dataset", type="primary"):
        st.session_state[OPEN] = "new"
        st.rerun()
    entries = {}
    rows = []
    for parent, name in fasta.preparations():
        try:
            draft = draft_revision.active(parent)
            state = wizard_state.restore(draft)
            entries[parent.name] = parent
            rows.append(_dashboard_row(parent, state))
        except (OSError, ValueError, KeyError) as error:
            entries[parent.name] = parent
            rows.append({"Dataset": name, "UUID": parent.name, "Publication": str(error)})
    if not rows:
        st.info("Create a preparation to start from your own protein sequences.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    labels = {row["UUID"]: row["Dataset"] for row in rows}
    choice = st.selectbox("Dataset preparation", list(entries), format_func=lambda k: labels[k])
    for column, action in zip(st.columns(3), ("View", "Edit", "Continue preparation"), strict=True):
        if column.button(action):
            _enter(entries[choice], action)


def _dashboard_row(parent: Path, data: wizard_state.Preparation) -> dict:
    dates = [data.root.stat().st_mtime]
    for relative in (
        "preparation.json",
        "selection.json",
        "identification.json",
        "topology/metadata.json",
        "structures/metadata.json",
        "seed-preparation.json",
    ):
        path = data.root / relative
        if path.exists():
            dates.append(path.stat().st_mtime)
    manifest = data.manifest
    original = parent / "original.fasta"
    created = (
        original.stat().st_mtime
        if original.exists()
        else (parent / "preparation.json").stat().st_mtime
    )
    return {
        "Dataset": manifest.get("displayName", manifest["name"]),
        "UUID": parent.name,
        "Proteins": len(data.proteins),
        "Created": datetime.fromtimestamp(created, UTC),
        "Modified": datetime.fromtimestamp(max(dates), UTC),
        "Revision": data.revision or manifest.get("revision", "Initial draft"),
        "Sequences": data.status[0],
        "UniProt": _id_status(data),
        "Topology": data.status[1],
        "Structures": data.status[2],
        "Matrices": data.status[3],
        "Seeds": data.status[4],
        "Publication": "Published" if data.published else data.status[5],
        "Progress": f"{data.status.count(wizard_state.COMPLETE)}/6",
    }


def _id_status(data: wizard_state.Preparation) -> str:
    count = sum(
        data.identification.get(key, {}).get("status") in fasta_view.RECOGNIZED
        for key in data.proteins
    )
    if count == len(data.proteins):
        return "Completed"
    if not data.selection["identify"] and not count:
        return "Optional · skipped"
    return f"{count}/{len(data.proteins)} identified"


def _input(mode: str) -> tuple[str, bytes]:
    if mode == "Upload FASTA":
        file = st.file_uploader("Protein FASTA", type=["fa", "fasta", "faa", "fas", "txt"])
        return (file.name, file.getvalue()) if file else ("", b"")
    if mode == "Enter sequences":
        value = st.text_area("Protein sequences", help="Use FASTA, or enter one sequence per line.")
        if value.strip() and not value.lstrip().startswith(">"):
            value = "".join(
                f">protein_{i}\n{row.strip()}\n"
                for i, row in enumerate(value.splitlines(), 1)
                if row.strip()
            )
        return "entered.fasta", value.encode()
    accessions = st.text_area("UniProt accessions")
    ids = uniprot_import.parse_identifiers(accessions)
    key = "wizard-uniprot-retrieved"
    disclosure.notice("lookup")
    if st.button("Retrieve sequences from UniProt", disabled=not 2 <= len(ids) <= 25):
        try:
            records = []
            identified = {}
            for accession in ids:
                match, _ = uniprot_import.identification_record(accession)
                if not match:
                    raise ValueError(f"No sequence found for {accession}.")
                records.append(f">{accession}\n{match['sequence']['value']}\n")
                identified[accession.lower()] = match["primaryAccession"]
            st.session_state[key] = (accessions, "".join(records).encode(), identified)
        except (OSError, ValueError, KeyError) as error:
            st.error(str(error))
    previous, raw, _ = st.session_state.get(key, ("", b"", {}))
    return "uniprot.fasta", raw if accessions == previous else b""


def _create() -> None:
    st.subheader(wizard_state.STEPS[0])
    name = st.text_input("Dataset name").strip()
    mode = st.radio(
        "Sequence input", ["Upload FASTA", "Enter sequences", "UniProt accessions"], horizontal=True
    )
    filename, data = _input(mode)
    identify = st.checkbox("Identify proteins using UniProt (recommended)", value=True)
    if not data:
        return
    checked = fasta_view._validate(data)
    st.caption(f"{len(checked.proteins)} protein sequences")
    for error in checked.errors:
        st.error(error)
    if st.button("Save FASTA preparation", disabled=bool(checked.errors) or not name):
        try:
            root = fasta.create(name, filename, data, identify)
            if mode == "UniProt accessions":
                _record_retrieval(root)
                st.session_state.pop("wizard-uniprot-retrieved", None)
        except (OSError, ValueError) as error:
            st.error(str(error))
        else:
            _enter(root, "Edit")


def _record_retrieval(root: Path) -> None:
    _, _, accessions = st.session_state["wizard-uniprot-retrieved"]
    result = identification_jobs.results(root)
    for key, accession in accessions.items():
        if key in result:
            result[key].update(
                accession=accession,
                provider="UniProtKB",
                status=Status.ISOFORM_MATCH if "-" in key else Status.EXACT_MATCH,
            )
    fasta.write(root / "identification.json", result)


def _sequence_editor(parent: Path, data: wizard_state.Preparation) -> None:
    root = data.root
    with st.expander("Edit dataset name or replace FASTA"):
        label = st.text_input(
            "Dataset display name", data.manifest.get("displayName", data.manifest["name"])
        )
        if st.button("Save display name"):
            screens.action(draft_revision.rename, root, label)
        source = st.file_uploader("Replacement FASTA", type=["fasta", "fa", "faa", "txt"])
        if st.button("Save replacement as a draft revision", disabled=not source):
            screens.action(draft_revision.replace, parent, root, source.name, source.getvalue())
    if data.status[0] != wizard_state.COMPLETE:
        st.warning(
            "The stored FASTA files are missing or changed. Restore them with Replacement FASTA."
        )


def _sequence_review(parent: Path, data: wizard_state.Preparation, read_only: bool) -> None:
    panel = st.segmented_control(
        "Sequence preparation",
        ["Protein review", "UniProt identification", "Generated files"]
        if read_only
        else ["Import sequences", "UniProt identification", "Protein review", "Generated files"],
        key=f"wizard-sequences-panel:{data.root.name}",
    )
    panel = panel or ("Protein review" if read_only else "Import sequences")
    if panel == "Import sequences":
        _sequence_editor(parent, data)
    elif panel == "UniProt identification":
        if data.status[0] == wizard_state.COMPLETE:
            fasta_view.render_sequences(data.root)
            if not read_only:
                _replace_accession(data)
        else:
            st.info("Restore a valid FASTA before identifying proteins.")
    elif panel == "Protein review":
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Protein": key,
                        "Original identifier": protein["original_id"],
                        "Included": key in data.selection["included"],
                        "Length": len(protein["sequence"]),
                        "UniProt accession": data.identification.get(key, {}).get("accession"),
                    }
                    for key, protein in data.proteins.items()
                ]
            ),
            hide_index=True,
        )
    else:
        _sequence_files(data)


def _replace_accession(data: wizard_state.Preparation) -> None:
    if identification_jobs.active(data.root):
        return
    with st.expander("Verify a replacement UniProt accession"):
        protein = st.selectbox("Protein for accession verification", list(data.proteins))
        hint = st.text_input("Replacement UniProt accession")
        disclosure.notice("lookup")
        if st.button("Verify replacement accession", disabled=not uniprot_import.recognize(hint)):
            screens.action(identification_jobs.start, data.root, "lookup", {protein: hint.strip()})


def _sequence_files(data: wizard_state.Preparation) -> None:
    with st.expander("Inspect stored sequences"):
        path = data.root / "normalized.fasta"
        if path.is_file():
            if st.checkbox("Show normalized FASTA"):
                st.code(path.read_text(), language=None)
            st.download_button("Download normalized FASTA", path.read_bytes, path.name)
        if data.identification:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Protein": key,
                            "Status": item.get("status"),
                            "UniProt": item.get("accession"),
                        }
                        for key, item in data.identification.items()
                    ]
                ),
                hide_index=True,
            )
        path = data.root / "original.fasta"
        if path.is_file():
            st.download_button(
                "Download stored original FASTA", path.read_bytes, data.manifest["originalFilename"]
            )


def _navigate(data: wizard_state.Preparation, mode: str) -> int:
    key = f"wizard-step:{data.root.name}"
    cursor = data.root / "wizard-cursor.json"
    previous_step = fasta.read(cursor).get("step", 0) if cursor.is_file() else 0
    defaults = data.next_step if mode == "Continue preparation" else previous_step
    chosen = st.session_state.get(key, defaults)
    chosen = wizard_layout.stepper(data.status, chosen, key)
    st.session_state[key] = chosen
    return chosen


def _save_cursor(root: Path, step: int) -> None:
    fasta.write(root / "wizard-cursor.json", {"step": step})


def _render_step(parent: Path, root: Path, data: wizard_state.Preparation, read_only: bool) -> None:
    step = _navigate(data, st.session_state.get(MODE, "Edit"))
    st.divider()
    wizard_layout.step_heading(step, data.status[step])
    if step == 0:
        _sequence_review(parent, data, read_only)
    elif step == 1:
        if data.status[1] in {wizard_state.OLD, wizard_state.REVIEW} and not data.bundle:
            st.warning(
                "Saved topology is missing, changed, or no longer matches this cohort. "
                "Review predictions and save a current validated topology."
            )
        if read_only:
            screens.topology_read_only(data)
        else:
            panel = st.segmented_control(
                "Topology sections",
                ["Prediction", "Results", "Generated files"],
                key=f"wizard-topology-panel:{root.name}",
            ) or "Prediction"
            topology_view.render(
                root,
                data.manifest,
                data.proteins,
                data.selection,
                data.identification,
                identification_jobs.active(root),
                wizard=True,
                wizard_panel=panel,
            )
    elif step == 2:
        _structures(data, read_only)
    elif step == 3:
        panel = st.segmented_control(
            "Distance matrix sections",
            ["Matrix generation", "Matrix review", "Generated files"],
            key=f"wizard-matrices-panel:{root.name}",
        ) or "Matrix generation"
        screens.matrices(data, read_only, panel)
    elif step == 4:
        screens.seeds(data, read_only)
    else:
        panel = st.segmented_control(
            "Review sections",
            ["Validation", "Dataset files", "Publication"],
            key=f"wizard-review-panel:{root.name}",
        ) or "Validation"
        screens.review(data, read_only, panel)
    st.divider()
    following = wizard_layout.navigation(step, step, root, _save_cursor)
    if following != step:
        st.session_state[f"wizard-step:{root.name}"] = following
        st.rerun()


def _wizard(parent: Path) -> None:
    root = draft_revision.active(parent)
    mode = st.session_state.get(MODE, "Edit")
    if mode == "View":
        root = _view_revision(parent, root)
    data = wizard_state.restore(root)
    wizard_layout.dataset_header(data)
    wizard_layout.progress(data.status)
    read_only = mode == "View" or data.published or bool(data.structures.get("published"))
    if data.structures.get("published") and mode != "View":
        name = st.text_input("New revision dataset name", f"{data.manifest['name']}_revision")
        if st.button("Create editable revision"):
            screens.action(draft_revision.fork, parent, root, name)
    _render_step(parent, root, data, read_only)


def _view_revision(parent: Path, current: Path) -> Path:
    alternatives = [parent, *(p.parent for p in (parent / "revisions").glob("*/preparation.json"))]
    if len(alternatives) < 2:
        return current
    labels = {path: fasta.read(path / "preparation.json")["name"] for path in alternatives}
    return st.selectbox(
        "Inspect draft revision",
        alternatives,
        index=alternatives.index(current),
        format_func=lambda path: f"{labels[path]} · {path.name[:8]}",
    )


def _structures(data: wizard_state.Preparation, read_only: bool) -> None:
    panel = st.segmented_control(
        "Structural preparation",
        ["Structural review", "Generated files"]
        if read_only
        else [
            "AlphaFold DB",
            "RCSB PDB",
            "Upload structures",
            "Structural review",
            "Generated files",
        ],
        key=f"wizard-structures-panel:{data.root.name}",
    )
    panel = panel or ("Structural review" if read_only else "AlphaFold DB")
    if not data.bundle:
        st.info("Save a validated topology to prepare structures.")
        return
    if panel == "Generated files":
        screens.structure_files(data)
        return
    if read_only:
        st.dataframe(
            pd.DataFrame(
                list(structure_view._rows(data.proteins, data.structures, data.identification))
            ),
            hide_index=True,
        )
    else:
        screens.revalidate_structures(data)
        modes = {
            "AlphaFold DB": structure_view.ALPHAFOLD,
            "RCSB PDB": structure_view.RCSB,
            "Upload structures": structure_view.UPLOAD,
        }
        structure_view.render(
            data.root,
            data.bundle,
            data.manifest,
            data.proteins,
            data.identification,
            acquisition_only=True,
            mode_override=modes.get(panel),
            show_acquisition=panel in modes,
        )
    screens.structure_files(data)


def render() -> None:
    selected = st.session_state.get(OPEN)
    wizard_layout.page_header(show_back=bool(selected))
    if not selected:
        _dashboard()
        return
    if selected == "new":
        _create()
        return
    try:
        _wizard(fasta.workspace() / str(UUID(selected)))
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Could not restore this preparation. {error}")
