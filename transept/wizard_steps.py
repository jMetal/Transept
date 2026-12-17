"""Matrix, seed and publication screens for the custom dataset wizard."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from transept import (
    datasets,
    seed_view,
    structure_jobs,
    structure_view,
    topology_preparation,
    topology_view,
)
from transept import fasta_preparation as fasta
from transept import wizard_state as wizard


def action(function, *args, **kwargs) -> None:
    try:
        function(*args, **kwargs)
    except (OSError, ValueError, KeyError) as error:
        st.error(str(error))
    else:
        st.rerun()


def _download(path: Path, label: str, key: str | None = None) -> None:
    if path.is_file():
        st.download_button(label, path.read_bytes, file_name=path.name, key=key)


def topology_read_only(data: wizard.Preparation) -> None:
    if not data.bundle:
        st.info("No current validated topology. Open an editable preparation to resolve it.")
        return
    path = topology_preparation.file_in(data.bundle, data.manifest["name"])
    st.success("Existing validated topology detected. No new prediction is required.")
    st.caption(f"{len(data.proteins)} proteins · {path.name}")
    st.code(str(path), language=None)
    _download(path, "Download validated topology")
    if st.checkbox("Show validated transmembrane regions"):
        key = st.selectbox("Topology protein", list(data.proteins))
        record = fasta.read(data.bundle / "metadata.json")["proteins"][key]
        topology_view._plot(record["validatedTopology"])
        st.code(record["validatedTopology"], language=None)


def structure_files(data: wizard.Preparation) -> None:
    available = list(data.structures["selected"])
    if not available:
        return
    with st.expander("Download selected structural files"):
        key = st.selectbox("Structural file protein", available)
        candidate = data.structures["selected"][key]["candidate"]
        folder = data.root / "structures" / "candidates" / candidate
        record = data.structures["candidates"][key][candidate]
        original = folder / f"original{record['suffix']}"
        _download(original, "Download original structure")
        _download(folder / "mapping.json", "Download residue mapping evidence")
        if data.matrix_root:
            model = datasets.structure_model_file(data.matrix_root, data.manifest["name"], key)
            _download(model, "Download normalized structure")


def revalidate_structures(data: wizard.Preparation) -> None:
    path = data.root / "structures" / "metadata.json"
    if (
        not path.is_file()
        or structure_jobs.status(data.root).get("status") in structure_jobs.ACTIVE
    ):
        return
    old = fasta.read(path)
    if old.get("bundle") == data.bundle.name:
        return
    recover = {
        key: candidate
        for key, candidate in old["selected"].items()
        if key in data.proteins and key not in data.structures["selected"]
    }
    if recover and st.button("Revalidate saved original structures"):
        action(
            structure_jobs.start, data.root, "revalidate", list(recover), {"candidates": recover}
        )


def _launch(data: wizard.Preparation, mode: str, options: dict | None = None) -> None:
    action(structure_jobs.start, data.root, mode, list(data.proteins), options or {})



@st.dialog("Distance matrix result", width="large")
def _matrix_result_dialog(data: wizard.Preparation, key: str, valid: bool) -> None:
    """Inspect a generated distance matrix and offer both actual CSV files."""
    if not data.matrix_root:
        st.warning("No matrix directory exists for this preparation.")
        return
    name = data.manifest["name"]
    base = data.matrix_root
    folder = base / "distances" / name
    matrix = folder / f"{key}_D.csv"
    indices = folder / f"{key}_idx.csv"
    st.subheader(key)
    st.caption("Matrix of Cα distances (Å) and residue-index mapping")
    if indices.is_file():
        size = len(indices.read_text(encoding="ascii").split())
        st.metric("Matrix dimensions", f"{size} × {size}")
    st.write("Matrix file:", matrix.name)
    st.write("Indices file:", indices.name)
    if valid and matrix.is_file() and indices.is_file():
        try:
            structure_view._heatmap(base, name, [key])
        except (OSError, ValueError) as error:
            st.warning(f"Heatmap could not be displayed: {error}")
    else:
        st.info("Validate the matrix to enable the heatmap of verified files.")
    _download(matrix, "Download distance matrix CSV", key=f"matrix-d:{key}")
    _download(indices, "Download residue indices CSV", key=f"matrix-i:{key}")


def _matrix_table(data: wizard.Preparation, read_only: bool, live: bool) -> None:
    """Show every protein and its matrix state with one-click result inspection."""
    st.subheader("Distance matrices")
    accepted = set(data.structures["selected"])
    base = data.matrix_root
    folder = base / "distances" / data.manifest["name"] if base else None
    rows = []
    for key in data.proteins:
        status = data.matrix_statuses.get(key, wizard.PENDING)
        matrix = folder / f"{key}_D.csv" if folder else None
        indices = folder / f"{key}_idx.csv" if folder else None
        exists = bool(matrix and indices and matrix.is_file() and indices.is_file())
        rows.append({
            "Protein": key,
            "Structure": "Accepted" if key in accepted else "Missing",
            "Matrix status": status,
            "Matrix CSV": matrix.name if exists else "—",
            "Indices CSV": indices.name if exists else "—",
            "Result": "View result" if exists else "Not available",
        })
    complete = sum(r["Matrix status"] == wizard.COMPLETE for r in rows)
    st.caption(f"{len(rows)} proteins · {len(accepted)} accepted structures · "
               f"{complete} validated matrices")
    if not read_only:
        targets = st.multiselect(
            "Select proteins for matrix operations",
            [key for key in data.proteins if key in accepted],
            default=[key for key in data.proteins if key in accepted],
            key=f"{data.root.name}:matrix-targets",
        )
        _matrix_buttons(data, targets, live)
    st.caption("Click a row with a result to open the heatmap and download both CSV files.")
    chosen = st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        use_container_width=True,
        height=min(660, max(210, 37 * (len(rows) + 1))),
        on_select="rerun",
        selection_mode="single-row",
        key=f"{data.root.name}:matrix-table",
    ).selection.rows
    if chosen:
        key = rows[chosen[0]]["Protein"]
        if rows[chosen[0]]["Result"] == "View result":
            _matrix_result_dialog(data, key, rows[chosen[0]]["Matrix status"] == wizard.COMPLETE)
        else:
            st.info(f"{key} has no generated distance matrix to inspect yet.")


def _matrix_buttons(data: wizard.Preparation, targets: list[str], live: bool) -> None:
    """Keep the established generation/validation path and selected regeneration."""
    accepted = list(data.structures["selected"])
    sufficient = (
        len({data.proteins[k]["sha256"] for k in accepted}) >= 2
        and data.status[2] != wizard.REVIEW
    )
    generate, validate, regenerate = st.columns(3)
    if generate.button(
        "Generate missing matrices",
        disabled=live or not sufficient or data.status[3] == wizard.COMPLETE,
        use_container_width=True,
    ):
        _launch(data, "matrices")
    if validate.button(
        "Validate matrices",
        disabled=live or data.matrix_root is None,
        use_container_width=True,
    ):
        _launch(data, "validate-matrices")
    if regenerate.button(
        "Regenerate selected",
        disabled=live or not sufficient or not targets,
        use_container_width=True,
    ):
        _launch(data, "matrices", {"force": targets})
    st.caption(
        "Generate creates the missing set for all accepted structures; "
        "the selection determines which files to force-regenerate. "
        "Validate checks existing files without recalculating them."
    )


def matrices(data: wizard.Preparation, read_only: bool, panel: str = "Matrix generation") -> None:
    if not data.bundle:
        st.info("Save validated topology and accept compatible structures first.")
        return
    job = structure_jobs.status(data.root)
    live = job.get("status") in structure_jobs.ACTIVE
    if job.get("mode") in {"matrices", "validate-matrices"}:
        if read_only:
            st.caption(f"Last matrix job · {job['status']}")
        else:
            structure_view._progress(data.root, job, live)
    _matrix_table(data, read_only, live)

def seeds(data: wizard.Preparation, read_only: bool) -> None:
    panel = st.segmented_control(
        "Seed alignment sections",
        ["Configure aligners", "Execution jobs", "Alignment results", "Generated files"],
        key=f"wizard-seeds-panel:{data.root.name}",
    ) or "Configure aligners"
    if panel == "Execution jobs":
        seed_view.execution(data, read_only)
    elif panel in {"Alignment results", "Generated files"}:
        seed_view.results(data, files_only=panel == "Generated files")
    else:
        seed_view.configure(data, read_only)


def review(data: wizard.Preparation, read_only: bool, panel: str = "Validation") -> None:
    if panel == "Dataset files":
        _review_files(data)
    elif panel == "Publication":
        _publication(data, read_only)
    else:
        _validation(data)


def _validation(data: wizard.Preparation) -> None:
    st.dataframe(pd.DataFrame({"Step": wizard.STEPS, "Status": data.status}), hide_index=True)
    identified = sum(bool(item.get("accession")) for item in data.identification.values())
    st.caption(f"UniProt identifications · {identified}")
    if data.revision:
        st.code(data.revision, language=None)
    if data.structures["selected"]:
        st.dataframe(
            pd.DataFrame(
                list(structure_view._rows(data.proteins, data.structures, data.identification))
            ),
            hide_index=True,
        )
    if data.published:
        st.success("Published · Ready for optimization")
    elif data.status[3] == wizard.COMPLETE:
        st.success("Preparation complete · Structural optimization eligible with internal seeds")
    else:
        st.info("Preparation incomplete. Resolve the statuses above before publication.")


def _publication(data: wizard.Preparation, read_only: bool) -> None:
    st.caption(f"Dataset identity · {data.manifest['datasetId']}")
    if data.revision:
        st.caption(f"Input revision · {data.revision}")
    if data.published:
        st.success("Publication verified for this dataset revision.")
    else:
        st.info("Publication runs only after the structural readiness checks pass.")
    job = structure_jobs.status(data.root)
    live = job.get("status") in structure_jobs.ACTIVE
    if job.get("mode") == "publish":
        if not read_only:
            structure_view._progress(data.root, job, live)
        else:
            st.caption(f"Last publication job · {job['status']}")
    if not read_only and st.button(
        "Publish validated dataset", disabled=live or data.status[3] != wizard.COMPLETE
    ):
        _launch(data, "publish")


def _review_files(data: wizard.Preparation) -> None:
    base = data.matrix_root
    if base:
        path = base / "structure_provenance" / data.manifest["name"]
        for name in (
            "structure_summary.csv",
            "structure_provenance.json",
            "residue_mapping.csv",
            "tm_structure_coverage.csv",
        ):
            _download(path / name, f"Download {name}")
    if data.bundle:
        st.download_button(
            "Download sequences for external structure prediction",
            (
                lambda: "".join(
                    f">{key}\n{protein['sequence'].upper()}\n"
                    for key, protein in data.proteins.items()
                    if key not in data.structures["selected"]
                )
            ),
            "missing_structures.fasta",
        )
