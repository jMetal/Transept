"""Streamlit topology controls for a sequence-first FASTA preparation."""

from __future__ import annotations

import shlex
from functools import partial
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from transept import branding, content_cache, disclosure, identification_jobs
from transept import fasta_preparation as preparation
from transept import topology_jobs as jobs
from transept import topology_predictions as predictions
from transept import topology_predictor as provider
from transept import topology_preparation as topology

REMOTE = "Predict with DeepTMHMM — recommended"
LOCAL = "Use local DeepTMHMM installation"
UPLOAD = "Upload existing topology predictions (.3line)"
LABELS = {
    "M": ("Transmembrane helix", branding.BLUE),
    "I": ("Intracellular", branding.NAVY),
    "O": ("Extracellular", "#7FA6D6"),
    "S": ("Signal peptide", branding.YELLOW),
}
UNSUPPORTED = ("Unsupported or unknown", branding.RED)


@st.cache_data(max_entries=4, show_spinner=False)
def _read(path: Path, stamp: content_cache.FileStamp | None) -> dict:
    return preparation.read(path) if stamp else {}


@st.cache_data(max_entries=4, show_spinner=False)
def _prediction_input(root: Path, included: tuple[str, ...], stamp: content_cache.FileStamp | None):
    fasta = preparation.topology_input(root, included)
    return fasta, jobs.digest(fasta.encode("ascii"))


def _act(action, *args, **kwargs) -> None:
    try:
        action(*args, **kwargs)
    except (OSError, ValueError) as error:
        st.error(str(error))
    else:
        st.rerun()


def _upload(root: Path) -> None:
    source = st.file_uploader("Topology file (.3line)", type=["3line"], key=f"{root.name}:3line")
    reports = st.file_uploader(
        "Prediction reports (optional)", accept_multiple_files=True, key=f"{root.name}:reports"
    )
    version = st.text_input("Reported predictor version (optional)", key=f"{root.name}:upload-v")
    corrected = st.checkbox(
        "Researcher-provided corrected annotation", key=f"{root.name}:corrected"
    )
    justification = st.text_area("Scientific justification") if corrected else ""
    if st.button(
        "Validate uploaded topology", disabled=not source or corrected and not justification.strip()
    ):
        attachments = {report.name: report.getvalue() for report in reports}
        if len(attachments) != len(reports):
            st.error("Use distinct names for prediction reports.")
        else:
            _act(
                topology.import_file,
                root,
                source.getvalue(),
                attachments,
                version=version,
                justification=justification,
            )


def _remote_ready() -> bool:
    installed, configured = provider.biolib_readiness()
    st.caption(f"DeepTMHMM BioLib application release {provider.REMOTE_VERSION}.")
    st.caption("BioLib SDK installed." if installed else "BioLib SDK missing.")
    if configured:
        st.caption("BIOLIB_TOKEN configured (authentication not yet verified).")
    else:
        st.warning("BIOLIB_TOKEN missing from the Streamlit server environment.")
    if not installed:
        st.warning("Install the optional SDK in the environment running Streamlit.")
        st.code("python -m pip install '.[biolib]'", language="bash")
    if not configured:
        st.code(
            "conda activate transept\ncd ~/Transept\n"
            "read -rsp 'BioLib token: ' BIOLIB_TOKEN\nprintf '\\n'\n"
            "export BIOLIB_TOKEN\nmake run",
            language="bash",
        )
        st.caption(
            "Stop an existing server and restart from this terminal. Never paste a token here."
        )
    st.markdown(
        "[BioLib account](https://biolib.com/) · "
        "[Create an API token](https://biolib.com/settings/api-tokens/) · "
        "[Official SDK setup](https://biolib.com/docs/using-applications/python/) · "
        "[DeepTMHMM](https://dtu.biolib.com/DeepTMHMM)"
    )
    st.caption("In Learn, open Predicting transmembrane topology with DeepTMHMM for the tutorial.")
    return installed and configured


def _start(root: Path, mode: str, authorized: bool, sha256: str) -> None:
    if mode == REMOTE:
        ready = _remote_ready()
        predictor = provider.Predictor("remote")
    else:
        st.caption(
            "Use a licensed local wrapper that accepts two paths: the input FASTA and the "
            "output directory to create. It must write the native DeepTMHMM files there."
        )
        command = st.text_input("Local executable and arguments", key=f"{root.name}:command")
        version = st.text_input("Installed DeepTMHMM version", key=f"{root.name}:local-v")
        model = st.text_input(
            "Local model configuration (including CPU or GPU)", key=f"{root.name}:model"
        )
        timeout = st.number_input("Batch time limit (seconds)", min_value=1, value=3600)
        if st.button("Predict transmembrane topology", disabled=not all((command, version, model))):
            try:
                arguments = tuple(shlex.split(command))
            except ValueError as error:
                st.error(str(error))
            else:
                _act(
                    jobs.start,
                    root,
                    provider.Predictor("local", version, arguments, model, timeout),
                    input_sha256=sha256,
                )
        return
    if st.button("Predict transmembrane topology", disabled=not (authorized and ready)):
        disclosure.consume()
        _act(jobs.start, root, predictor, authorized=authorized, input_sha256=sha256)


def _retry_ready(remote: bool) -> bool:
    ready = all(provider.biolib_readiness()) if remote else True
    if not ready:
        st.warning("Configure the BioLib SDK and BIOLIB_TOKEN before retrying a remote job.")
    return ready


def _job(root: Path, job: dict, live: bool) -> None:
    if not job:
        return
    done = sum(len(batch["done"]) for batch in job["batches"])
    total = sum(len(batch["members"]) for batch in job["batches"])
    current = (
        f" · Batch {job['currentBatch']} of {len(job['batches'])}"
        if job.get("currentBatch")
        else ""
    )
    st.caption(
        f"Topology job {job['state']} · {done} of {total} distinct sequences processed{current}"
    )
    if st.button("Refresh topology status"):
        st.rerun()
    remote = job["config"]["mode"] == "remote"
    if live:
        if remote:
            st.caption("Remote cancellation sends the job ID to BioLib. Uploaded data cannot "
                       "be recalled. Use this external action only with permission.")
        cancel_remote = remote and st.checkbox(
            "Also request cancellation on BioLib", key=f"remote-cancel:{job['jobId']}"
        )
        if st.button("Cancel prediction"):
            jobs.cancel(root, job["jobId"], remote=cancel_remote)
            st.rerun()
        if remote:
            st.caption(
                "Local waiting stops immediately. BioLib cancellation requires confirmation."
            )
    elif job["state"] in jobs.RETRYABLE:
        ready = _retry_ready(remote)
        authorized = remote and disclosure.authorize(
            root, "remote", [job["jobId"], job.get("inputSha256")], retry=True
        )
        if st.button("Retry failed predictions", disabled=remote and not (authorized and ready)):
            disclosure.consume()
            _act(jobs.retry, root, authorized=authorized)
    _job_details(job)


def _job_details(job: dict) -> None:
    with st.expander("Prediction job details"):
        st.write(f"Job ID: {job['jobId']}")
        st.write(f"Log: {job['logFile']}")
        if job.get("remoteCancellation"):
            st.write(job["remoteCancellation"])
        if job.get("error"):
            st.warning(job["error"])
        for number, batch in enumerate(job["batches"], 1):
            if batch.get("error"):
                st.warning(f"Batch {number}: {batch['error']}")
            if batch.get("failures"):
                st.warning(
                    f"Batch {number} has missing or invalid results: {', '.join(batch['failures'])}"
                )


def _plot(raw: str) -> None:
    figure = go.Figure()
    legend = set()
    for label, start, end in predictions.runs(raw):
        name, color = LABELS.get(label, UNSUPPORTED)
        figure.add_bar(
            y=["Topology"],
            x=[end - start + 1],
            base=start - 0.5,
            orientation="h",
            name=name,
            marker_color=color,
            legendgroup=name,
            showlegend=name not in legend,
            customdata=[[label, start, end, end - start + 1]],
            hovertemplate="%{customdata[0]} · %{customdata[1]}–%{customdata[2]}"
            "<br>%{customdata[3]} residues<extra></extra>",
        )
        legend.add(name)
    figure.update_layout(
        barmode="overlay",
        height=170,
        margin=dict(t=10, b=0),
        legend=dict(orientation="h"),
        xaxis_title="Residue position",
    )
    st.plotly_chart(figure, width="stretch")


def _review(root: Path, proteins: dict, records: dict, selection: dict, disabled: bool) -> None:
    key = st.selectbox("Review protein", ["", *proteins], key=f"{root.name}:review")
    if not key:
        return
    record = records.get(key)
    st.code(proteins[key]["sequence"], language=None, wrap_lines=True)
    if record:
        for warning in record["warnings"]:
            st.warning(warning)
        raw = record["originalTopology"]
        if record.get("sequenceVerified"):
            _plot(raw)
        st.text("Raw topology")
        st.code(raw, language=None, wrap_lines=True)
        if validated := record["validatedTopology"]:
            st.text("Validated topology")
            st.code(validated, language=None, wrap_lines=True)
        if record["segments"]:
            st.dataframe(pd.DataFrame(record["segments"]), hide_index=True)
        with st.expander("Prediction provenance"):
            st.json(record["source"])
    if st.button("Exclude selected protein", disabled=disabled or len(proteins) <= 2):
        _act(
            identification_jobs.save_selection,
            root,
            [member for member in selection["included"] if member != key],
            selection["identify"],
        )


def _summary(proteins: dict, records: dict, identity: dict, job: dict) -> None:
    rows = topology.summary(proteins, records, identity)
    failed_targets = {
        key
        for batch in job.get("batches", [])
        if batch.get("error") or batch.get("failures")
        for key in batch["members"]
        if key not in batch["done"]
    }
    failed = {
        member
        for members in job.get("groups", {}).values()
        if members[0] in failed_targets
        for member in members
    }
    table = []
    for row in rows:
        status = (
            "Failed"
            if row["compatibility"] == "invalid"
            or (row["compatibility"] == "pending" and row["proteinId"] in failed)
            else ("Pending" if row["compatibility"] == "pending" else "Completed")
        )
        table.append(
            {
                "Protein": row["proteinId"],
                "UniProt accession": row["uniprotAccession"],
                "Length": row["length"],
                "Type": row.get("classification"),
                "TM helices": row["tmSegments"],
                "TM residues (%)": row.get("tmPercent"),
                "Signal peptide": row.get("signalPeptide"),
                "Prediction": status,
                "Compatibility": row["compatibility"],
                "Reuse": (
                    "Disk cache"
                    if row.get("cached")
                    else "Identical sequence"
                    if row.get("sameSequenceReuse")
                    else None
                ),
            }
        )
    st.caption(
        f"{len(rows)} selected · {sum(row['Prediction'] == 'Pending' for row in table)} pending · "
        f"{sum(row['Prediction'] == 'Completed' for row in table)} completed · "
        f"{sum(row['Prediction'] == 'Failed' for row in table)} failed · "
        f"{sum(row['Compatibility'] == 'unsupported' for row in table)} unsupported"
    )
    st.dataframe(pd.DataFrame(table), hide_index=True)


def render(
    root: Path,
    manifest: dict,
    proteins: dict,
    selection: dict,
    identity: dict,
    identification_active: bool,
    *,
    wizard: bool = False,
    wizard_panel: str = "Prediction",
) -> None:
    _heading(wizard)
    selected = set(selection["included"])
    included = {key: protein for key, protein in proteins.items() if key in selected}
    path = jobs.topology_dir(root) / jobs.RESULTS
    records = _read(path, content_cache.file_stamp(path))
    job = jobs.status(root)
    live = job.get("state") in jobs.ACTIVE
    saved = topology.saved(root)
    if wizard and _render_wizard_panel(
        wizard_panel,
        root,
        manifest,
        saved,
        included,
        identity,
        job,
        records,
        selection,
        live or identification_active,
    ):
        return
    _show_status(root, manifest, included, saved, records, live, wizard)
    mode = st.radio("Topology acquisition", [REMOTE, LOCAL, UPLOAD], key=f"{root.name}:topology")
    fasta, sha256 = _prediction_input(
        root, tuple(sorted(selected)), content_cache.file_stamp(root / "preparation.json")
    )
    authorized = (
        disclosure.authorize(root, "remote", sha256) if mode == REMOTE and not live else False
    )
    _prediction_content(
        root,
        manifest,
        included,
        identity,
        selection,
        records,
        saved,
        job,
        live,
        identification_active,
        mode,
        authorized,
        fasta,
        sha256,
        wizard,
    )


def _show_status(root, manifest, included, saved, records, live, wizard):
    if live:
        st.info("Topology prediction running.")
    elif saved and wizard:
        st.success("Existing validated topology detected. No new prediction is required.")
        export = topology.file_in(saved, manifest["name"])
        st.caption(f"{export.name} · {len(included)} proteins")
        st.code(str(export), language=None)
    elif saved:
        label = (
            "Topology validated and saved."
            if (root / "structures" / "metadata.json").exists()
            else "Topology validated and saved. Structures pending."
        )
        st.success(label)
    elif records:
        st.info("Topology requires review. Inspect predictions and save the topology preparation.")
    else:
        st.info("Topology preparation: pending.")


def _prediction_content(
    root,
    manifest,
    included,
    identity,
    selection,
    records,
    saved,
    job,
    live,
    identification_active,
    mode,
    authorized,
    fasta,
    sha256,
    wizard,
):
    _job(root, job, live)
    change = not wizard or not saved or st.checkbox("Replace or regenerate topology predictions")
    if not live and not identification_active and change:
        _run_prediction(root, mode, authorized, sha256)
    st.download_button("Download FASTA for topology", fasta, file_name="topology_input.fasta")
    if not wizard:
        _legacy_results(
            root, included, identity, selection, records, job, live, identification_active
        )
    if st.button(
        "Save topology preparation",
        disabled=live or identification_active or not topology.compatible(included, records),
    ):
        _act(topology.save, root)
    if saved:
        export = topology.file_in(saved, manifest["name"])
        st.download_button("Download topology predictions", export.read_bytes, export.name)
    st.caption(
        "Continue with structural preparation after saving topology. Optimization requires usable "
        "and comparable structures for at least two distinct proteins."
    )


def _run_prediction(root, mode, authorized, sha256):
    if mode == UPLOAD:
        _upload(root)
    else:
        _start(root, mode, authorized, sha256)


def _legacy_results(root, included, identity, selection, records, job, live, identification_active):
    _summary(included, records, identity, job)
    _review(root, included, records, selection, live or identification_active)
    if records:
        st.download_button(
            "Download TM segment report",
            partial(topology.segment_report, included, records),
            file_name="tm_segments.csv",
        )


def _render_wizard_panel(
    panel: str,
    root: Path,
    manifest: dict,
    saved: Path | None,
    included: dict,
    identity: dict,
    job: dict,
    records: dict,
    selection: dict,
    disabled: bool,
) -> bool:
    if panel == "Generated files":
        _generated_files(root, manifest, saved, included, records)
        return True
    if panel == "Results":
        _summary(included, records, identity, job)
        _prediction_viewer(included, records)
        _review(root, included, records, selection, disabled)
        if st.button(
            "Save topology preparation",
            disabled=disabled or not topology.compatible(included, records),
        ):
            _act(topology.save, root)
        if saved:
            export = topology.file_in(saved, manifest["name"])
            st.download_button("Download topology predictions", export.read_bytes, export.name)
        if records:
            st.download_button(
                "Download TM segment report",
                partial(topology.segment_report, included, records),
                file_name="tm_segments.csv",
            )
        return True
    return False




def _prediction_viewer(proteins: dict, records: dict) -> None:
    """Display existing verified predictions without re-running DeepTMHMM."""
    from streamlit.components.v1 import html as display_html

    from transept import topology_prediction_viewer as viewer

    items = viewer.viewer_data(proteins, records)
    if items:
        with st.expander("Prediction Viewer — Results", expanded=True):
            display_html(viewer.viewer_html(items), height=690, scrolling=True)
    else:
        st.caption("Prediction Viewer: no sequence-verified topology records available.")


def _generated_files(
    root: Path,
    manifest: dict,
    saved: Path | None,
    proteins: dict,
    records: dict,
) -> None:
    if saved:
        export = topology.file_in(saved, manifest["name"])
        st.success("Existing validated topology detected. No new prediction is required.")
        st.caption(f"{export.name} · {len(proteins)} proteins")
        st.code(str(export), language=None)
        st.download_button("Download topology predictions", export.read_bytes, export.name)
    else:
        st.info("No current validated topology file is available.")
    _prediction_viewer(proteins, records)
    folder = jobs.topology_dir(root)
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".gff3", ".md", ".csv"}:
            st.download_button(
                f"Download {path.name}",
                path.read_bytes,
                file_name=path.name,
                key=f"topology-file:{root.name}:{path.relative_to(folder)}",
            )


def _heading(wizard: bool) -> None:
    if not wizard:
        st.subheader("Transmembrane topology")
