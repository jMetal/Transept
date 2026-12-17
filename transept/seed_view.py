"""External aligner controls and results for Step 5 of the dataset wizard."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from transept import (
    alignment,
    content_cache,
    dataset_identity,
    datasets,
    draft_revision,
    draft_seeds,
    internal_seeds,
    platform_support,
    repair,
    seed_aligners,
    seed_jobs,
    seed_reports,
    settings,
    topology_preparation,
)
from transept import fasta_preparation as fasta
from transept import wizard_state as wizard


def _action(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except (OSError, ValueError, KeyError) as error:
        st.error(str(error))
    else:
        st.rerun()


def _key(data: wizard.Preparation, label: str) -> str:
    return f"external-seed:{data.root.name}:{label}"


def _read(data: wizard.Preparation, filename: str) -> dict:
    path = data.root / filename
    return fasta.read(path) if path.is_file() else {}


def _setting(data, filename, name, value):
    with draft_revision.editable(data.root):
        document = _read(data, filename)
        fasta.write(data.root / filename, {**document, name: value})


def _compatibility(data, installations):
    status = {}
    for tool, installation in installations.items():
        if installation.status != "Available":
            status[tool] = installation.status
            continue
        try:
            seed_jobs.inputs(data.root, tool)
        except (OSError, ValueError, KeyError) as error:
            status[tool] = f"Incompatible input · {error}"
    return status


def _selection(data, unavailable, read_only):
    selection = _read(data, "seed-plan.json")
    if not selection and not read_only:
        selection = {tool: tool not in unavailable for tool in seed_aligners.TOOLS}
        try:
            with draft_revision.editable(data.root):
                fasta.write(data.root / "seed-plan.json", selection)
        except (OSError, ValueError) as error:
            st.error(str(error))
    return selection


def _select_group(data, mode, unavailable):
    with draft_revision.editable(data.root):
        selection = {
            tool: tool not in unavailable
            and (mode == "all" or mode == ("structural" if spec.structural else "sequence"))
            for tool, spec in seed_aligners.TOOLS.items()
        }
        fasta.write(data.root / "seed-plan.json", selection)
        for tool in selection:
            st.session_state.pop(_key(data, f"select:{tool}"), None)


def _limits(data, read_only):
    saved = _read(data, "seed-resources.json")
    with st.expander("Execution limits"):
        budget = st.number_input(
            "CPU thread budget",
            1,
            seed_jobs.CPU_LIMIT,
            min(saved.get("cpu", 2), seed_jobs.CPU_LIMIT),
            key=_key(data, "cpu"),
            disabled=read_only,
        )
        maximum = st.number_input(
            "Maximum concurrent jobs",
            1,
            budget,
            min(saved.get("parallel", 1), budget),
            key=_key(data, f"parallel:{budget}"),
            disabled=read_only,
        )
        timeout = st.number_input(
            "Timeout per aligner (seconds)",
            1,
            86400,
            saved.get("timeout", 1800),
            key=_key(data, "timeout"),
            disabled=read_only,
        )
        memory = st.number_input(
            "Virtual memory per job (MiB, 0 for unlimited)",
            0,
            1048576,
            saved.get("memory", 0) if seed_jobs.MEMORY_LIMIT_TOOL else 0,
            key=_key(data, "memory"),
            disabled=read_only or not seed_jobs.MEMORY_LIMIT_TOOL,
        )
    current = {"cpu": budget, "parallel": maximum, "timeout": timeout, "memory": memory}
    if current != saved and not read_only:
        try:
            with draft_revision.editable(data.root):
                fasta.write(data.root / "seed-resources.json", current)
        except (OSError, ValueError) as error:
            st.error(str(error))
    return budget, maximum, timeout, memory


def _reset(data, tool):
    _setting(data, "seed-configurations.json", tool, {})
    prefix = _key(data, f"options:{tool}:")
    for key in list(st.session_state):
        if key.startswith(prefix):
            del st.session_state[key]


def _advanced(data, tool, config, read_only):
    spec = seed_aligners.TOOLS[tool]
    with st.expander("Advanced configuration"):
        st.caption(f"{spec.input_format} input · FASTA alignment output")
        if not spec.parameters:
            st.caption("This adapter uses the documented multiple alignment mode.")
            return config
        if read_only:
            st.write(config or "Default parameters")
            return config
        if st.button("Reset to defaults", key=_key(data, f"reset:{tool}")):
            _action(_reset, data, tool)
        key = _key(data, f"options:{tool}:")
        mode = st.radio(
            "Parameter mode",
            ("Default parameters", "Custom parameters"),
            index=int(bool(config.get("custom"))),
            key=key + "mode",
        )
        custom = mode == "Custom parameters"
        options = (
            {
                name: _parameter(param, config.get("options", {}).get(name), key + name)
                for name, param in spec.parameters.items()
            }
            if custom
            else config.get("options", {})
        )
        current = {"custom": custom, "options": {k: v for k, v in options.items() if v is not None}}
        if current != config and (custom or config):
            try:
                _setting(data, "seed-configurations.json", tool, current)
            except (OSError, ValueError) as error:
                st.error(str(error))
        return current


def _parameter(param, value, key):
    if not st.checkbox(
        f"Override {param.label.lower()}", value=value is not None, key=key + ":use"
    ):
        return None
    if param.choices:
        return st.selectbox(
            param.label,
            param.choices,
            index=param.choices.index(param.default if value is None else value),
            key=key,
        )
    return st.number_input(
        param.label,
        min_value=type(param.default)(0),
        max_value=type(param.default)(param.maximum),
        value=param.default if value is None else value,
        key=key,
    )


def _internal(data, read_only):
    st.subheader("Internal seeds")
    if not data.matrix_root or data.status[3] != wizard.COMPLETE:
        st.caption("Validate distance matrices to prepare Transept-core internal seeds.")
        return
    jar = settings.load_settings().jar
    name = data.manifest["name"]
    root = dataset_identity.seed_cache_root(settings.runs_root(), jar, data.matrix_root, name)
    ready = internal_seeds.ready(root, name)
    live = internal_seeds.computing(root, name)
    st.caption(
        f"{ready} internal seeds saved" if ready else "Transept-core internal seeds on demand"
    )
    if live:
        st.caption("Internal seed generation is running.")
    if not read_only and st.button("Prepare internal seeds", disabled=live):
        _action(internal_seeds.launch, jar, str(data.matrix_root), root, name)


def _import(data, tool, uploaded):
    with draft_revision.editable(data.root):
        draft_seeds.save(
            data.root,
            tool,
            uploaded.getvalue(),
            data.proteins,
            data.structures["selected"],
        )


def _file(data, path, label, key):
    if path.is_file():
        if st.checkbox(f"Inspect {label}", key=_key(data, key + ":inspect")):
            with path.open(encoding="utf-8", errors="replace") as source:
                preview = source.read(20000)
                truncated = bool(source.read(1))
            st.code(preview, language=None)
            if truncated:
                st.caption("Download the file to inspect the full contents.")
        st.download_button(
            f"Download {label}",
            path.read_bytes,
            file_name=path.name,
            key=_key(data, key),
        )


def _card(data, tool, installation, unavailable, selected, config, existing, recent, read_only):
    spec = seed_aligners.TOOLS[tool]
    with st.container(border=True):
        disabled = read_only or tool in unavailable
        choice = st.checkbox(
            spec.name,
            value=selected,
            disabled=disabled,
            key=_key(data, f"select:{tool}"),
        )
        if choice != selected and not disabled:
            try:
                _setting(data, "seed-plan.json", tool, choice)
            except (OSError, ValueError) as error:
                st.error(str(error))
        st.caption(
            f"{unavailable.get(tool, 'Available')} · Version {installation.version or 'unknown'}"
        )
        if installation.status != "Available":
            st.caption(f"Check TRANSEPT_ALIGNER_{tool.upper()} or PATH. {installation.detail}")
        if recent:
            st.caption(f"{recent['status']} · {recent.get('completedAt', recent['submittedAt'])}")
        if existing:
            state, path = existing
            provenance = draft_seeds.record(data.root, tool).get("provenance", {})
            st.caption(
                "Existing validated alignment detected. No new execution is required."
                if state == wizard.COMPLETE
                else state
            )
            version = provenance.get("installation", {}).get("version", "unknown")
            st.caption(
                f"Saved alignment version {version}"
                f" · Parameters {provenance.get('options', 'unknown')}"
            )
            _existing_file(data, tool, path, state)
        st.caption(spec.defaults)
        current = _advanced(data, tool, config, read_only or installation.status != "Available")
        if not read_only:
            with st.expander("Import precomputed alignment"):
                uploaded = st.file_uploader(
                    "Alignment FASTA",
                    type=["fa", "fasta", "aln"],
                    key=_key(data, f"upload:{tool}"),
                )
                if st.button(
                    "Validate and save alignment",
                    key=_key(data, f"import:{tool}"),
                    disabled=uploaded is None,
                ):
                    _action(_import, data, tool, uploaded)
        return choice and not disabled, current


def _existing_file(data, tool, path, state):
    name = seed_aligners.TOOLS[tool].name
    _file(data, path, f"{name} alignment", f"active:{tool}")
    if not (data.bundle and state == wizard.COMPLETE and path.is_file()):
        return
    if st.checkbox(f"Show {name} alignment with topology", key=_key(data, f"topology:{tool}")):
        topology = topology_preparation.file_in(data.bundle, data.manifest["name"])
        proteins = {protein.id: protein for protein in datasets.read_topology(topology)}
        rows = alignment.read_fasta(path)
        width = max(len(row.aligned) for row in rows)
        start = st.number_input(
            "First column",
            1,
            width,
            key=_key(data, f"first-column:{tool}:{width}"),
        )
        st.html(alignment.render_html(rows, proteins, start - 1, 80))


def configure(data, read_only):
    st.caption(platform_support.platform_notice())
    st.caption(
        "Each tool is checked independently. Set `TRANSEPT_ALIGNER_<TOOL_ID>` or add its "
        "executable to PATH on the machine running Transept, then refresh."
    )
    if not platform_support.workers_supported():
        st.warning(platform_support.WORKER_NOTICE)
        read_only = True
    if st.button("Refresh installed aligners"):
        seed_aligners.refresh()
    installations = seed_aligners.discover()
    unavailable = _compatibility(data, installations)
    selected = _selection(data, unavailable, read_only)
    configs = _read(data, "seed-configurations.json")
    existing = {tool: (status, path) for tool, status, path in data.seeds}
    job_rows = seed_jobs.jobs(data.root)
    limits = _limits(data, read_only)
    if not read_only:
        columns = st.columns(4)
        for column, (label, mode) in zip(
            columns,
            (
                ("Select all compatible aligners", "all"),
                ("Select sequence aligners", "sequence"),
                ("Select structural aligners", "structural"),
                ("Clear selection", ""),
            ),
            strict=True,
        ):
            if column.button(label):
                _action(_select_group, data, mode, unavailable)
    choices = _aligner_cards(
        data, installations, unavailable, selected, configs, existing, job_rows, read_only
    )
    _internal(data, read_only)
    if not read_only:
        _generate(data, choices, existing, limits)


def _aligner_cards(
    data, installations, unavailable, selected, configs, existing, job_rows, read_only
):
    choices = {}
    for structural, heading in ((False, "Sequence aligners"), (True, "Structural aligners")):
        st.subheader(heading)
        for tool, spec in seed_aligners.TOOLS.items():
            if spec.structural != structural:
                continue
            recent = next((row for _, row in job_rows if row["tool"] == tool), {})
            checked, config = _card(
                data,
                tool,
                installations[tool],
                unavailable,
                selected.get(tool, False),
                configs.get(tool, {}),
                existing.get(tool),
                recent,
                read_only,
            )
            if checked and tool not in unavailable:
                choices[tool] = config
    return choices


def _generate(data, choices, existing, limits):
    missing = {
        tool: config
        for tool, config in choices.items()
        if existing.get(tool, ("",))[0] != wizard.COMPLETE
    }
    columns = st.columns(3)
    if columns[0].button("Generate selected alignments", disabled=not choices):
        _action(seed_jobs.start, data.root, choices, *limits)
    if columns[1].button("Generate missing alignments", disabled=not missing):
        _action(seed_jobs.start, data.root, missing, *limits)
    if columns[2].button("Regenerate selected alignments", disabled=not choices):
        _action(seed_jobs.start, data.root, choices, *limits, force=True)


def execution(data, read_only):
    st.button("Refresh execution status")
    limits = _limits(data, read_only)
    rows = seed_jobs.jobs(data.root)
    if not rows:
        st.info("No external alignment jobs have been submitted.")
    for work, job in rows:
        _job(data, work, job, read_only, limits)


def _job(data, work, job, read_only, limits):
    status = seed_jobs.current_status(data.root, job)
    with st.expander(f"{job['name']} · {status} · {job['submittedAt']}"):
        if job.get("error"):
            st.write(job["error"])
        if job.get("activationError"):
            st.write(job["activationError"])
        seconds = job.get("seconds")
        if seconds is None and job.get("startedAt"):
            seconds = (datetime.now(UTC) - datetime.fromisoformat(job["startedAt"])).total_seconds()
        if seconds is not None:
            st.caption(f"{seconds:.1f} seconds elapsed")
        if st.checkbox("Show execution provenance", key=_key(data, job["id"] + ":provenance")):
            st.json(job, expanded=False)
        for field in ("stderr", "stdout", "raw"):
            if job.get(field):
                _file(data, work / job[field], field, f"{job['id']}:{field}")
        _job_outputs(data, work, job)
        if not read_only:
            _job_actions(data, work, job, status, limits)


def _job_outputs(data, work, job):
    if job["status"] == "Validated":
        _file(data, work / "validated.fasta", "validated alignment", job["id"])
    if job.get("supplementary") and st.checkbox(
        "Show supplementary output",
        key=_key(data, job["id"] + ":extra"),
    ):
        name = st.selectbox(
            "Output file",
            list(job["supplementary"]),
            key=_key(data, job["id"] + ":output"),
        )
        _file(data, work / name, name, f"{job['id']}:{name}")


def _job_actions(data, work, job, status, limits):
    if job["status"] in seed_jobs.ACTIVE:
        if st.button("Cancel", key=_key(data, job["id"] + ":cancel")):
            _action(seed_jobs.cancel, work)
    elif status == "Validated":
        if st.button("Use this variant for publication", key=_key(data, job["id"] + ":use")):
            _action(seed_jobs.activate, data.root, work)
    elif st.button("Retry aligner", key=_key(data, job["id"] + ":retry")):
        _action(seed_jobs.retry, data.root, work, *limits)


def _evaluation(data, path: Path, schedule: bool) -> tuple[dict, set]:
    with content_cache.background_reports() as states:
        result = seed_reports.evaluate(
            settings.load_settings().jar,
            str(data.matrix_root),
            data.manifest["name"],
            data.root / "alignments" / "reports",
            path,
            schedule=schedule,
        )
    return result, states


def _repair(data, available):
    if not available:
        return
    with st.expander("Preview core seed repair"):
        tools = {tool: path for tool, status, path in available if status == wizard.COMPLETE}
        tool = st.selectbox("Alignment to preview", list(tools), disabled=not tools)
        if not tool:
            return
        args = (
            settings.load_settings().jar,
            str(data.matrix_root),
            data.manifest["name"],
            data.root / "alignments" / "repairs",
            tools[tool],
        )
        path = seed_reports.repair_report(*args)
        if st.button("Evaluate repaired copy"):
            try:
                seed_reports.repair_preview(*args)
            except (repair.RepairError, OSError, ValueError) as error:
                st.error(str(error))
                return
        if path.is_file():
            record = fasta.read(path)
            st.caption(f"{record['movedRuns']} gap runs moved")
            st.dataframe(
                pd.DataFrame([record["before"], record["after"]], index=["Original", "Repaired"])
            )
            _file(data, path.parent / record["repairedFile"], "repaired preview", "repair-copy")


def results(data, files_only=False):
    if not data.seeds:
        st.info("No saved external alignments are available yet.")
        return
    ready = data.matrix_root and data.status[3] == wizard.COMPLETE
    if ready and not files_only:
        evaluate = st.checkbox("Compute and show core evaluation")
        if evaluate and st.button("Refresh evaluation"):
            content_cache.retry_reports()
    else:
        evaluate = False
    rows = []
    pending = set()
    for tool, status, path in data.seeds:
        job = draft_seeds.record(data.root, tool).get("provenance", {})
        spec = seed_aligners.TOOLS.get(tool)
        name = spec.name if spec else tool
        row = {
            "Aligner": name,
            "Status": status,
            "Version": job.get("installation", {}).get("version"),
            "Type": ("Structure" if spec.structural else "Sequence") if spec else None,
            "Parameters": ("Custom" if job["custom"] else "Default") if job else "Unknown",
            "Length": job.get("length"),
            "Seconds": job.get("seconds"),
        }
        if ready and not files_only and status == wizard.COMPLETE:
            scores, states = _evaluation(data, path, evaluate)
            row.update(scores)
            pending.update(states)
        rows.append(row)
        if files_only:
            _file(data, path, f"{name} alignment", f"saved:{tool}")
    if not files_only:
        _comparison(data, rows, ready)
        if "pending" in pending:
            st.caption("Evaluation is running. Refresh to check progress.")
        if "failed" in pending:
            st.warning("A core evaluation failed. Refresh evaluation to retry.")


def _comparison(data, rows, ready):
    table = pd.DataFrame(rows)
    st.dataframe(table, hide_index=True)
    if set(seed_reports.OBJECTIVES) <= set(table.columns) and st.checkbox("Show objective plot"):
        st.scatter_chart(table, x="SOPwTP", y="lDDT", color="Aligner")
    if ready:
        _repair(data, data.seeds)
