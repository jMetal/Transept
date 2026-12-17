"""Structure acquisition and publication controls for a FASTA draft."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from transept import datasets, disclosure, distances, structure_chart
from transept import fasta_preparation as preparation
from transept import structure_jobs as jobs
from transept import structure_preparation as workspace
from transept import structure_providers as providers
from transept.superposition import PlacedStructure, Structure

ALPHAFOLD = "Retrieve from AlphaFold DB — recommended"
UPLOAD = "Upload your own structures"
RCSB = "Search experimental structures in RCSB PDB"
EXPORT = "Export sequences for external structure prediction"


def _action(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except (ValueError, OSError) as error:
        st.error(str(error))
    else:
        st.rerun()


def _acquire(
    root: Path, mode: str, proteins: dict, document: dict, targets: list[str] | None = None
) -> None:
    if mode == EXPORT:
        st.markdown(
            "Use [ColabFold](https://github.com/sokrypton/ColabFold) or "
            "[AlphaFold](https://github.com/deepmind/alphafold) independently. "
            "Return the resulting models through **Upload your own structures**."
        )
        return
    if mode == UPLOAD:
        _upload(root, proteins if targets is None else {key: proteins[key] for key in targets})
        return
    if targets is None:
        scope = st.radio("Proteins to acquire", ["Missing only", "All", "Choose proteins"])
        missing = [key for key in proteins if key not in document["selected"]]
        targets = (
            st.multiselect("Target proteins", list(proteins))
            if scope == "Choose proteins"
            else list(proteins)
            if scope == "All"
            else missing
        )
    if mode == RCSB:
        _rcsb_controls(root, targets)
        return
    disclosure.notice("alphafold")
    if st.button("Retrieve AlphaFold DB models", disabled=not targets):
        _action(jobs.start, root, "alphafold", targets, {})


def _rcsb_controls(root: Path, targets: list[str]) -> None:
    method = st.radio("RCSB discovery input", ["Original sequence", "Verified UniProt accession"])
    if method == "Verified UniProt accession":
        disclosure.notice("rcsb-accession")
        if st.button("Search experimental structures", disabled=not targets):
            _action(jobs.start, root, "rcsb-accession", targets, {})
        return
    level = st.selectbox("Discovery identity cutoff", providers.LEVELS, format_func="{:.0%}".format)
    evalue = st.number_input(
        "Maximum E-value", min_value=1e-100, max_value=1.0, value=1e-5, format="%.2e"
    )
    authorized = disclosure.authorize(root, "rcsb", [targets, level, evalue])
    if st.button("Search experimental structures", disabled=not targets or not authorized):
        disclosure.consume()
        _action(
            jobs.start,
            root,
            "rcsb",
            targets,
            {"authorized": authorized, "identity": level, "evalue": evalue},
        )


def _upload(root: Path, proteins: dict) -> None:
    files = st.file_uploader(
        "Structural files",
        type=["pdb", "cif", "mmcif"],
        accept_multiple_files=True,
        key=f"{root.name}:structures",
    )
    if not files:
        return
    origin = st.selectbox(
        "Structural source",
        [
            "Unknown source",
            "Experimental structure",
            "AlphaFold prediction",
            "ColabFold prediction",
            "Other predicted structure",
        ],
    )
    notes = st.text_input("Optional provenance (accession, DOI, model version, or notes)")
    associations = []
    ids = ["", *proteins]
    for index, file in enumerate(files):
        proposed = datasets.normalize_id(Path(file.name).stem)
        key = st.selectbox(
            f"Protein for {file.name}",
            ids,
            index=ids.index(proposed) if proposed in ids else 0,
            key=f"{root.name}:association:{index}:{file.name}",
        )
        associations.append(key)
    if st.button("Validate uploaded structures", disabled=not all(associations)):
        transfers = tuple(
            (key, file.name, file.getvalue()) for key, file in zip(associations, files, strict=True)
        )
        _action(
            jobs.start,
            root,
            "upload",
            list(dict.fromkeys(associations)),
            {"source": origin, "notes": notes},
            transfers,
        )



def _acquisition_targets(root: Path, proteins: dict, document: dict) -> list[str]:
    """Display targets and their structural status in the left column."""
    st.markdown("**1. Select proteins**")
    st.caption("Select one protein or several for a batch request.")
    select_all, missing_only = st.columns(2)
    if select_all.button("Select all", key=f"{root.name}:structure-all"):
        for key in proteins:
            st.session_state[f"structure-target:{root.name}:{key}"] = True
        st.rerun()
    if missing_only.button("Missing only", key=f"{root.name}:structure-missing"):
        for key in proteins:
            st.session_state[f"structure-target:{root.name}:{key}"] = (
                key not in document["selected"]
            )
        st.rerun()
    targets = []
    for key, protein in proteins.items():
        accepted = key in document["selected"]
        candidate = bool(document["candidates"].get(key))
        status = "Accepted" if accepted else "Review required" if candidate else "Missing"
        checked = st.checkbox(
            f"{key} · {len(protein['sequence'])} aa · {status}",
            value=not accepted,
            key=f"structure-target:{root.name}:{key}",
        )
        if checked:
            targets.append(key)
    st.caption(f"{len(targets)} selected for acquisition")
    return targets


def _acquisition_source(
    root: Path,
    proteins: dict,
    identity: dict,
    document: dict,
    targets: list[str],
    live: bool,
    published: bool,
) -> None:
    """Show relevant options for the selected structure provider."""
    st.markdown("**2. Choose structure source**")
    mode = st.radio(
        "Source",
        [ALPHAFOLD, RCSB, UPLOAD, EXPORT],
        key=f"{root.name}:structure-source",
    )
    if mode in {ALPHAFOLD, RCSB}:
        st.caption("Existing accepted structures will not be replaced automatically.")
    if mode == ALPHAFOLD:
        from transept.protein_identification import Status

        verified = [
            key for key in targets
            if identity.get(key, {}).get("status")
            in {Status.EXACT_MATCH, Status.ISOFORM_MATCH}
            and identity[key].get("sequenceSha256") == proteins[key]["sha256"]
        ]
        st.caption(f"{len(verified)} of {len(targets)} have verified UniProt accessions.")
        if len(verified) != len(targets):
            st.warning("AlphaFold DB requires verified UniProt accessions for each target.")
    if live:
        st.info("A structure job is running. Review its progress below.")
    elif published:
        st.info("This dataset is published. Create a new revision to acquire structures.")
    else:
        _acquire(root, mode, proteins, document, targets=targets)


def _acquisition_workspace(
    root: Path,
    proteins: dict,
    identity: dict,
    document: dict,
    live: bool,
    published: bool,
) -> None:
    """Arrange protein targeting and provider settings in two columns."""
    st.subheader("Structure acquisition")
    left, right = st.columns([1, 1.15], gap="large")
    with left:
        targets = _acquisition_targets(root, proteins, document)
    with right:
        _acquisition_source(root, proteins, identity, document, targets, live, published)




def _accepted_detail(
    root: Path, bundle: Path, key: str, selected: dict, sequence: str
) -> None:
    """Load complete residue mapping for the accepted candidate."""
    mapping_path = (
        workspace.folder(root) / "candidates"
        / selected["candidate"] / "mapping.json"
    )
    if not mapping_path.is_file():
        st.warning("Residue mapping file is missing. Revalidate this structure.")
        return
    try:
        mapping = preparation.read(mapping_path)
        chain = mapping["choices"][selected["chain"]]
        residues = chain["residues"]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        st.warning("The saved residue mapping is incomplete or unreadable.")
        return
    if not residues:
        st.warning("This accepted chain has no mapped residue coordinates.")
        return
    _detail(bundle, key, chain, sequence)


@st.dialog("Protein structure", width="large")
def _structure_modal(
    root: Path,
    bundle: Path,
    proteins: dict,
    identity: dict,
    document: dict,
    live: bool,
    key: str,
) -> None:
    """Open one structure or its source choices without altering scientific data."""
    protein = proteins[key]
    st.markdown(f"### {key}")
    st.caption(f"{len(protein['sequence'])} amino acids")
    selected = document["selected"].get(key)
    candidates = document["candidates"].get(key, {})
    if not selected and not candidates:
        st.info("This protein does not have a downloaded structural candidate.")
        _acquisition_source(
            root, proteins, identity, document, [key], live, bool(document.get("published"))
        )
        return
    if selected:
        candidate = candidates.get(selected["candidate"])
        choices = candidate.get("choices", []) if candidate else []
        index = selected["chain"]
        if not candidate or not 0 <= index < len(choices):
            st.warning("The accepted model or chain is no longer available.")
            return
        chain = choices[index]
        origin = candidate.get("origin", {})
        st.success("Accepted structural model")
        st.dataframe(
            pd.DataFrame([{
                "Source": origin.get("source"),
                "Structure": origin.get("id") or origin.get("filename"),
                "Method": ", ".join(origin.get("method", [])),
                "Resolution": origin.get("resolution"),
                "Model": chain.get("model"),
                "Chain": chain.get("chain"),
                "Identity": chain.get("identity"),
                "Coverage": chain.get("coverage"),
                "TM coverage": chain.get("tmCoverage"),
                "Mean pLDDT": (chain.get("confidence") or {}).get("mean"),
            }]),
            hide_index=True,
            use_container_width=True,
        )
        _accepted_detail(root, bundle, key, selected, protein["sequence"])
        if not live and not document.get("published"):
            if st.button("Remove accepted structure", key=f"{root.name}:modal-remove"):
                _select(root, bundle, key, selected["candidate"], None)
        if len(candidates) > 1 and not document.get("published"):
            with st.expander("Alternative downloaded candidates"):
                _review(root, bundle, document, live, key, protein["sequence"])
        return
    st.warning("A model and chain must be reviewed before accepting the structure.")
    if not document.get("published"):
        _review(root, bundle, document, live, key, protein["sequence"])
    else:
        st.info("Create an editable revision to change structural choices.")


def _structure_table(
    root: Path,
    bundle: Path,
    proteins: dict,
    identity: dict,
    document: dict,
    live: bool,
) -> None:
    """Full-width cohort table; selecting one row opens a detail dialog."""
    st.subheader("Protein structures")
    st.caption(
        "Select a protein row to inspect its 3D structure, review candidates, "
        "or choose a source for a missing structure."
    )
    rows = list(_rows(proteins, document, identity))
    states = [
        "Accepted" if key in document["selected"]
        else "Downloaded · Review required" if document["candidates"].get(key)
        else "Missing"
        for key in proteins
    ]
    frame = pd.DataFrame(rows)
    frame.insert(1, "Acquisition status", states)
    chosen = st.dataframe(
        frame,
        hide_index=True,
        use_container_width=True,
        height=min(620, max(210, 38 * (len(rows) + 1))),
        on_select="rerun",
        selection_mode="single-row",
        key=f"{root.name}:structure-table",
    ).selection.rows
    if chosen:
        _structure_modal(
            root, bundle, proteins, identity, document, live, list(proteins)[chosen[0]]
        )

def _progress(root: Path, job: dict, live: bool) -> None:
    if not job:
        return
    st.caption(
        f"Structure job {job['mode']} · {job['status']} · "
        f"{len(job['done'])}/{len(job['targets'])} proteins"
    )
    for key, message in job["errors"].items():
        st.warning(f"{key} — {message}")
    if live:
        if st.button("Refresh structure job"):
            st.rerun()
        if st.button("Cancel structure job"):
            _action(jobs.cancel, root, job["id"])
    elif job["status"] != "completed":
        remote = job["mode"] in {"rcsb", "rcsb-accession", "alphafold", "pae"}
        allowed = True
        if remote:
            remaining = [key for key in job["targets"] if key not in job["done"]]
            st.caption("Retry proteins · " + ", ".join(remaining))
            allowed = disclosure.authorize(root, job["mode"], [job["id"], remaining], retry=True)
        if st.button("Retry structure job", disabled=not allowed):
            disclosure.consume()
            _action(jobs.retry, root, authorized=allowed and job["mode"] == "rcsb")


def _rows(proteins: dict, document: dict, identity: dict):
    for key in proteins:
        selected = document["selected"].get(key)
        item = document["candidates"].get(key, {})
        candidate = item[selected["candidate"]] if selected else {}
        chain = candidate["choices"][selected["chain"]] if selected else {}
        yield {
            "Protein": key,
            "UniProt": identity.get(key, {}).get("accession"),
            "Source": candidate.get("origin", {}).get("source"),
            "Structure": candidate.get("origin", {}).get("id")
            or candidate.get("origin", {}).get("filename"),
            "Model": chain.get("model"),
            "Chain": chain.get("chain"),
            "Identity": chain.get("identity"),
            "Structural coverage": chain.get("coverage"),
            "TM coverage": chain.get("tmCoverage"),
            "Mean pLDDT": (chain.get("confidence") or {}).get("mean"),
            "Status": chain.get("status") if selected else "Review required" if item else "Missing",
        }


def _review(root: Path, bundle: Path, document: dict, live: bool, key: str, sequence: str) -> None:
    ranked = []
    for item in document["candidates"].get(key, {}).values():
        for index, choice in enumerate(item["choices"]):
            ranked.append((item["candidate"], index, item["origin"], choice))
    ranked.sort(
        key=lambda entry: (
            -(entry[3].get("identity") or 0),
            -(entry[3].get("tmCoverage") or 0),
            -(entry[3].get("coverage") or 0),
            entry[0],
            entry[1],
        )
    )
    selected = document["selected"].get(key)
    if selected and st.button(
        "Remove accepted structure", disabled=live, key=f"{root.name}:remove-from-review"
    ):
        _select(root, bundle, key, selected["candidate"], None)
    if not ranked:
        return
    pick = st.selectbox(
        "Review model and chain",
        [None, *range(len(ranked))],
        format_func=lambda index: _label(ranked[index]) if index is not None else "Choose",
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Candidate": _label(entry),
                    "Method": ", ".join(entry[2].get("method", [])),
                    "Resolution": entry[2].get("resolution"),
                    "Search identity": entry[2].get("searchIdentity"),
                    **{
                        k: entry[3].get(k)
                        for k in ("identity", "coverage", "tmCoverage", "status", "warning")
                    },
                }
                for entry in ranked
            ]
        )
    )
    if pick is None:
        return
    candidate, index, origin, summary = ranked[pick]
    record = preparation.read(workspace.folder(root) / "candidates" / candidate / "mapping.json")
    chain = record["choices"][index]
    st.json(origin, expanded=False)
    if origin.get("paeUrl"):
        _pae_controls(root, key, candidate, live)
    if not summary["status"].startswith("Exact"):
        return
    if st.button("Accept selected structure", disabled=live):
        _select(root, bundle, key, candidate, index)
    if st.checkbox("Show selected structure and residue mapping"):
        _detail(bundle, key, chain, sequence)


def _pae_controls(root: Path, key: str, candidate: str, live: bool) -> None:
    path = workspace.folder(root) / "candidates" / candidate / "pae.json"
    if path.exists():
        st.download_button("Download AlphaFold PAE", path.read_bytes, "pae.json")
        return
    disclosure.notice("pae")
    if st.button("Retrieve AlphaFold PAE", disabled=live):
        _action(jobs.start, root, "pae", [key], {"candidate": candidate})


def _label(entry) -> str:
    _, _, origin, chain = entry
    name = origin.get("id") or origin.get("filename") or origin["source"]
    return f"{name} · model {chain['model']} · chain {chain['chain']}"


def _select(root, bundle, key, candidate, index):
    def change():
        with jobs.lock(root):
            workspace.accept(root, bundle, key, candidate, index)

    _action(change)


def _detail(bundle: Path, key: str, chain: dict, sequence: str) -> None:
    protein = preparation.read(bundle / "metadata.json")["proteins"][key]
    rows = chain["residues"]
    coordinates = {row["position"]: np.array(row["xyz"]) for row in rows}
    columns = {i: row["position"] for i, row in enumerate(rows)}
    tm = {i for i, row in enumerate(rows) if row["topology"] == "M"}
    model = Structure(key, "", coordinates, columns, frozenset(tm))
    st.plotly_chart(
        structure_chart.figure([PlacedStructure(model, np.eye(3), np.zeros(3), 0, 0.0)], None, True)
    )
    with st.expander("Residue mapping and topology details"):
        st.code(sequence.upper(), wrap_lines=True)
        st.code(protein["validatedTopology"], wrap_lines=True)
        st.dataframe(pd.DataFrame(chain["helices"]), hide_index=True)
        st.dataframe(pd.DataFrame(chain["residues"]), hide_index=True)


def _outputs(root, bundle, document, proteins, name, live):
    if st.button(
        "Generate distance matrices",
        disabled=live or len(document["selected"]) < 2 or bool(document.get("published")),
    ):
        _action(jobs.start, root, "matrices", list(proteins), {})
    base = None
    if document.get("published"):
        base = workspace.settings.datasets_root()
        st.success(f"Dataset published in My datasets as {name}. Internal seeds are available.")
    elif document.get("generated"):
        base = workspace.folder(root) / "validated" / document["generated"]
        st.success("Matrices generated and checked by Transept-core. Ready to publish.")
        if st.button("Publish validated dataset", disabled=live):
            _action(jobs.start, root, "publish", list(proteins), {})
    if base:
        path = base / "structure_provenance" / name
        for filename in (
            "structure_summary.csv",
            "residue_mapping.csv",
            "tm_structure_coverage.csv",
            "structure_provenance.json",
        ):
            st.download_button(f"Download {filename}", (path / filename).read_bytes, filename)
        _heatmap(base, name, list(document["selected"]))
    st.caption(f"Structural choices are saved in topology bundle {bundle.name}.")


def _heatmap(base: Path, name: str, keys: list[str]) -> None:
    if st.checkbox("Inspect a distance matrix"):
        import plotly.express as px

        key = st.selectbox("Matrix protein", keys)
        path = base / "distances" / name / f"{key}_D.csv"
        step = max(1, len((path.parent / f"{key}_idx.csv").read_text().splitlines()) // 200 + 1)
        with path.open() as source:
            rows = [
                [float(value) for value in line.split(",")[::step]]
                for index, line in enumerate(source)
                if index % step == 0
            ]
        st.plotly_chart(
            px.imshow(
                rows,
                zmin=0,
                zmax=distances.MAX_DISTANCE,
                labels={"color": "Å", "x": "Sampled column", "y": "Sampled row"},
            )
        )


def render(
    root: Path,
    bundle: Path,
    manifest: dict,
    proteins: dict,
    identity: dict,
    *,
    acquisition_only: bool = False,
    mode_override: str | None = None,
    show_acquisition: bool = True,
) -> None:
    if not acquisition_only:
        st.subheader("Structural preparation")
    document = workspace.state(root, bundle)
    job = jobs.status(root)
    live = job.get("status") in jobs.ACTIVE
    st.caption(
        f"{len(proteins)} selected · {len(document['selected'])} structures accepted. "
        "At least two proteins must have comparable structural data."
    )
    if len(document["selected"]) < len(proteins):
        st.warning("Structural coverage is partial. lDDT describes comparable mapped residues.")
    if acquisition_only:
        _structure_table(root, bundle, proteins, identity, document, live)
    else:
        mode = mode_override or st.radio(
            "Structural acquisition",
            [ALPHAFOLD, UPLOAD, RCSB, EXPORT],
            key=f"{root.name}:structural-mode",
        )
        if show_acquisition and not live and not document.get("published"):
            _acquire(root, mode, proteins, document)
    _progress(root, job, live)
    st.download_button(
        "Download sequences for external structure prediction",
        workspace.missing_fasta(proteins, document["selected"]),
        "missing_structures.fasta",
    )
    if not acquisition_only:
        rows = list(_rows(proteins, document, identity))
        categories = ["All", *sorted({row["Status"] for row in rows})]
        category = st.selectbox("Filter structural status", categories)
        st.dataframe(
            pd.DataFrame([row for row in rows if category in ("All", row["Status"])]),
            hide_index=True,
        )
    if not acquisition_only:
        key = st.selectbox("Review structural candidates for", ["", *proteins])
        if key and not document.get("published"):
            _review(root, bundle, document, live, key, proteins[key]["sequence"])
        _outputs(root, bundle, document, proteins, manifest["name"], live)
