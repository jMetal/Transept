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


def _acquire(root: Path, mode: str, proteins: dict, document: dict) -> None:
    if mode == EXPORT:
        st.markdown(
            "Use [ColabFold](https://github.com/sokrypton/ColabFold) or "
            "[AlphaFold](https://github.com/deepmind/alphafold) independently. "
            "Return the resulting models through **Upload your own structures**."
        )
        return
    if mode == UPLOAD:
        _upload(root, proteins)
        return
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
    if selected and st.button("Remove accepted structure", disabled=live):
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
    st.code(sequence.upper(), wrap_lines=True)
    st.code(protein["validatedTopology"], wrap_lines=True)
    st.dataframe(pd.DataFrame(chain["helices"]))
    st.dataframe(pd.DataFrame(chain["residues"]))
    rows = chain["residues"]
    coordinates = {row["position"]: np.array(row["xyz"]) for row in rows}
    columns = {i: row["position"] for i, row in enumerate(rows)}
    tm = {i for i, row in enumerate(rows) if row["topology"] == "M"}
    model = Structure(key, "", coordinates, columns, frozenset(tm))
    st.plotly_chart(
        structure_chart.figure([PlacedStructure(model, np.eye(3), np.zeros(3), 0, 0.0)], None, True)
    )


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
    mode = (
        mode_override
        if mode_override is not None
        else st.radio(
            "Structural acquisition",
            [ALPHAFOLD, UPLOAD, RCSB, EXPORT],
            key=f"{root.name}:structural-mode",
        )
        if show_acquisition
        else None
    )
    if show_acquisition and not live and not document.get("published"):
        _acquire(root, mode, proteins, document)
    _progress(root, job, live)
    st.download_button(
        "Download sequences for external structure prediction",
        workspace.missing_fasta(proteins, document["selected"]),
        "missing_structures.fasta",
    )
    rows = list(_rows(proteins, document, identity))
    categories = ["All", *sorted({row["Status"] for row in rows})]
    category = st.selectbox("Filter structural status", categories)
    st.dataframe(pd.DataFrame([row for row in rows if category in ("All", row["Status"])]))
    key = st.selectbox("Review structural candidates for", ["", *proteins])
    if key and not document.get("published"):
        _review(root, bundle, document, live, key, proteins[key]["sequence"])
    if not acquisition_only:
        _outputs(root, bundle, document, proteins, manifest["name"], live)
