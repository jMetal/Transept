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


def matrices(data: wizard.Preparation, read_only: bool, panel: str = "Matrix generation") -> None:
    if not data.bundle:
        st.info("Save a validated topology and select compatible structures first.")
        return
    if panel == "Generated files":
        _matrix_files(data)
        return
    job = structure_jobs.status(data.root)
    live = job.get("status") in structure_jobs.ACTIVE
    if job.get("mode") in {"matrices", "validate-matrices"}:
        if not read_only:
            structure_view._progress(data.root, job, live, False)
        else:
            st.caption(f"Last matrix job · {job['status']}")
    valid = [key for key, status in data.matrix_statuses.items() if status == wizard.COMPLETE]
    outdated = [key for key, status in data.matrix_statuses.items() if status == wizard.OLD]
    invalid = [key for key, status in data.matrix_statuses.items() if status == wizard.REVIEW]
    selected = list(data.structures["selected"])
    missing = len(data.proteins) - len(valid) - len(outdated) - len(invalid)
    st.caption(f"{len(data.proteins)} proteins · {len(selected)} with structures")
    st.caption(
        f"{len(valid)} validated · {missing} missing · {len(outdated)} outdated · "
        f"{len(invalid)} require review"
    )
    if not read_only and panel == "Matrix generation":
        _matrix_actions(data, selected, live)
    if panel == "Matrix review" and data.matrix_root and (valid or invalid):
        _matrix_inspector(data, valid + invalid, valid)


def _matrix_files(data: wizard.Preparation) -> None:
    if not data.matrix_root:
        st.info("No validated matrix directory is available yet.")
        return
    folder = data.matrix_root / "distances" / data.manifest["name"]
    available = [
        key
        for key, state in data.matrix_statuses.items()
        if state != wizard.PENDING and (folder / f"{key}_D.csv").is_file()
    ]
    if not available:
        st.info("No matrix files are available in the current preparation.")
        return
    key = st.selectbox("Protein matrix files", available)
    status = data.matrix_statuses[key]
    st.caption(f"{status} · {key}")
    _download(folder / f"{key}_D.csv", "Download distance matrix")
    _download(folder / f"{key}_idx.csv", "Download residue indices")


def _matrix_actions(data: wizard.Preparation, selected: list[str], live: bool) -> None:
    sufficient = (
        len({data.proteins[k]["sha256"] for k in selected}) >= 2 and data.status[2] != wizard.REVIEW
    )
    if st.button(
        "Generate missing matrices",
        disabled=live or not sufficient or data.status[3] == wizard.COMPLETE,
    ):
        _launch(data, "matrices")
    with st.expander("Validate or regenerate matrix files"):
        if st.button("Validate existing matrices", disabled=live or data.matrix_root is None):
            _launch(data, "validate-matrices")
        targets = st.multiselect("Proteins to regenerate", selected)
        if st.button(
            "Regenerate selected matrices", disabled=live or not sufficient or not targets
        ):
            _launch(data, "matrices", {"force": targets})


def _matrix_inspector(data: wizard.Preparation, available: list[str], valid: list[str]) -> None:
    with st.expander("Inspect or download matrix files"):
        key = st.selectbox("Matrix file protein", available)
        base = data.matrix_root
        name = data.manifest["name"]
        directory = base / "distances" / name
        matrix, indices = directory / f"{key}_D.csv", directory / f"{key}_idx.csv"
        if indices.is_file() and st.checkbox("Show matrix dimensions"):
            size = len(indices.read_text(encoding="ascii").split())
            st.write(f"Expected square matrix · {size} × {size}")
        _download(matrix, "Download distance matrix")
        _download(indices, "Download residue indices")
        if key in valid:
            structure_view._heatmap(base, name, [key])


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
            structure_view._progress(data.root, job, live, False)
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
