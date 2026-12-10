"""Matrix, seed and publication screens for the custom dataset wizard."""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import streamlit as st

from transept import (
    datasets,
    draft_revision,
    draft_seeds,
    internal_seeds,
    settings,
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
        st.info(
            "External aligner execution is planned for Phase 6. This screen does not launch "
            "external tools. Internal seed generation remains available below Configure aligners."
        )
        return
    if panel == "Alignment results":
        _seed_results(data)
        return
    if panel == "Generated files":
        _seed_files(data)
        return
    st.caption("Transept-core internal seeds are available for validated structural datasets.")
    if data.matrix_root and data.status[3] == wizard.COMPLETE:
        jar = settings.load_settings().jar
        name = data.manifest["name"]
        # Use the same cache location as New run for the verified input revision.
        from transept import dataset_identity

        root = dataset_identity.seed_cache_root(settings.runs_root(), jar, data.matrix_root, name)
        count = internal_seeds.ready(root, name)
        st.caption(
            f"{count} internal seeds saved" if count else "Internal seeds available on demand"
        )
        live = internal_seeds.computing(root, name)
        if not read_only and st.button("Prepare internal seeds", disabled=live):
            action(internal_seeds.launch, jar, str(data.matrix_root), root, name)
    records = {tool: (state, path) for tool, state, path in data.seeds}
    for heading, tools in (
        ("Sequence-based aligners", draft_seeds.SEQUENCE_TOOLS),
        ("Structure-based aligners", draft_seeds.STRUCTURAL_TOOLS),
    ):
        st.subheader(heading)
        _seed_group(data, tools, records, read_only)


def _seed_results(data: wizard.Preparation) -> None:
    if not data.seeds:
        st.info("No imported seed alignments are available yet.")
        return
    st.dataframe(
        pd.DataFrame(
            [{"Aligner": tool, "Validation status": state, "File": path.name}
             for tool, state, path in data.seeds]
        ),
        hide_index=True,
    )


def _seed_files(data: wizard.Preparation) -> None:
    available = [(tool, path) for tool, _state, path in data.seeds if path.is_file()]
    if not available:
        st.info("No generated or imported alignment files are available.")
        return
    for tool, path in available:
        st.download_button(
            f"Download {NAMES.get(tool, tool)} alignment · {path.name}",
            path.read_bytes,
            file_name=path.name,
            key=f"seed-file:{data.root.name}:{tool}",
        )


NAMES = {
    "kalign": "Kalign",
    "mafft": "MAFFT",
    "muscle5": "MUSCLE5",
    "clustalw": "ClustalW",
    "foldmason": "FoldMason",
    "usalign": "US-align",
    "mtmalign": "mTM-align",
    "mustang": "MUSTANG",
}


def _seed_group(data, tools, records, read_only):
    for tool in tools:
        with st.expander(NAMES[tool]):
            state, path = records.get(tool, (wizard.PENDING, None))
            if path:
                st.caption(f"Imported alignment · {state}")
                _download(path, "Download imported alignment", key=f"download-seed-{tool}")
            if not read_only:
                uploaded = st.file_uploader(
                    "Import a precomputed alignment",
                    type=["fa", "fasta", "aln"],
                    key=f"seed-upload-{tool}",
                )
                if st.button(
                    "Validate and save alignment", key=f"save-seed-{tool}", disabled=not uploaded
                ):
                    _store_seed(data, tool, uploaded.getvalue())
            with st.expander("Advanced configuration"):
                executable = shutil.which(tool)
                st.caption(
                    f"Executable found · {executable}"
                    if executable
                    else "Executable unavailable on PATH"
                )
                st.caption(
                    "Phase 6 will detect the version, expose tool defaults and run this aligner."
                )
                if not read_only:
                    _plan_tool(data.root, tool)


def _plan_tool(root: Path, tool: str) -> None:
    path = root / "seed-plan.json"
    plan = fasta.read(path) if path.is_file() else {}
    desired = st.checkbox(
        "Include in Phase 6 plan", value=plan.get(tool, False), key=f"plan:{root.name}:{tool}"
    )
    if desired != plan.get(tool, False):
        fasta.write(path, {**plan, tool: desired})


def _store_seed(data: wizard.Preparation, tool: str, contents: bytes) -> None:
    def store():
        with draft_revision.editable(data.root):
            draft_seeds.save(data.root, tool, contents, data.proteins, data.structures["selected"])

    action(store)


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
