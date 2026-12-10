"""Shared visual layout for the persistent custom dataset wizard."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import streamlit as st

from transept import wizard_state

STEP_DETAILS = (
    ("Sequences", "FASTA & UniProt", ":material/biotech:"),
    ("Topology", "DeepTMHMM", ":material/ssid_chart:"),
    ("Structures", "AlphaFold & PDB", ":material/account_tree:"),
    ("Distances", "Distance matrices", ":material/grid_on:"),
    ("Alignments", "Seed alignments", ":material/align_horizontal_left:"),
    ("Review", "Validation & publish", ":material/fact_check:"),
)
STEP_DESCRIPTIONS = (
    "Import and validate protein sequences, then optionally identify them with UniProt.",
    "Predict, upload and review transmembrane topology annotations.",
    "Retrieve or upload models and verify sequence-to-structure correspondence.",
    "Generate and inspect validated Cα distance matrices and residue indices.",
    "Inspect imported alignments and configure internal seed preparation.",
    "Review scientific readiness, provenance and dataset publication.",
)
STATUS_COLORS = {
    wizard_state.COMPLETE: "#15803D",
    wizard_state.PENDING: "#94A3B8",
    wizard_state.PARTIAL: "#D97706",
    wizard_state.REVIEW: "#D97706",
    wizard_state.OLD: "#D97706",
    wizard_state.FAILED: "#DC2626",
    wizard_state.BUSY: "#0891B2",
}
STATUS_ICONS = {
    wizard_state.COMPLETE: "✓",
    wizard_state.PENDING: "{number}",
    wizard_state.PARTIAL: "!",
    wizard_state.REVIEW: "!",
    wizard_state.OLD: "↻",
    wizard_state.FAILED: "×",
    wizard_state.BUSY: "…",
}


def page_header(show_back: bool = False) -> None:
    """Render the shared page-level heading."""
    title, back = st.columns([5, 1])
    title.title("Add your own dataset")
    title.caption("Create, edit and resume your protein dataset.")
    if show_back and back.button("Back to datasets", use_container_width=True):
        st.session_state.pop("custom-dataset-open", None)
        st.rerun()


def dataset_header(data: wizard_state.Preparation) -> None:
    """Show compact dataset identity and persistent save information."""
    name = data.manifest.get("displayName", data.manifest["name"])
    last_saved = _last_saved(data.root)
    saved = last_saved.strftime("%Y-%m-%d %H:%M UTC") if last_saved else "Not saved"
    columns = st.columns([3, 1, 1, 1])
    columns[0].markdown(f"**{name}**")
    columns[0].caption(f"{len(data.selection['included'])} selected proteins")
    columns[1].caption("Revision")
    columns[1].write(data.revision[:10] if data.revision else "Draft")
    columns[2].caption("Last saved")
    columns[2].write(saved)
    columns[3].caption("Save status")
    columns[3].markdown("🟢 **Saved**" if last_saved else "⚪ Not saved")
    with st.expander("Dataset information"):
        st.caption(f"Dataset UUID · {data.manifest['datasetId']}")
        st.caption(f"Workspace · {data.root}")


def progress(status: tuple[str, ...]) -> None:
    """Display progress derived only from restored validated step states."""
    completed = status.count(wizard_state.COMPLETE)
    ratio = completed / len(wizard_state.STEPS)
    st.caption(f"Dataset preparation progress — {completed} of 6 completed")
    st.markdown(
        "<div role='progressbar' aria-label='Dataset preparation progress' "
        f"aria-valuemin='0' aria-valuemax='6' aria-valuenow='{completed}' "
        "style='height:7px;background:#94A3B8;border-radius:8px;overflow:hidden;'>"
        f"<div style='height:100%;width:{ratio:.1%};background:#15803D;'></div></div>",
        unsafe_allow_html=True,
    )


def stepper(status: tuple[str, ...], selected: int, key: str) -> int:
    """Render six equal-width, keyboard-accessible step controls."""
    layout = st.columns([1, 0.3, 1, 0.3, 1, 0.3, 1, 0.3, 1, 0.3, 1], gap="small")
    columns = layout[::2]
    chosen = selected
    for index, (column, (label, subtitle, _icon)) in enumerate(zip(columns, STEP_DETAILS)):
        state = status[index]
        color = STATUS_COLORS.get(state, "#94A3B8")
        display_color = (
            "#2563EB" if index == selected and state == wizard_state.PENDING else color
        )
        symbol = STATUS_ICONS.get(state, "{number}").format(number=index + 1)
        ring = "0 0 0 4px rgba(37, 99, 235, .18)" if index == selected else "none"
        title_color = (
            "#2563EB"
            if index == selected
            else color
            if state == wizard_state.COMPLETE
            else "inherit"
        )
        circle = (
            f'<span title="{state}" aria-label="Step {index + 1}: {label}, {state}" '
            f'style="display:inline-flex;align-items:center;justify-content:center;'
            f'width:34px;height:34px;border-radius:50%;background:{display_color};color:#fff;'
            f'font-weight:700;box-shadow:{ring};">{symbol}</span>'
        )
        column.markdown(f"<div style='text-align:center'>{circle}</div>", unsafe_allow_html=True)
        if column.button(
            label,
            key=f"{key}:step:{index}",
            type="primary" if index == selected else "secondary",
            use_container_width=True,
            help=f"{subtitle} · {state}",
        ):
            chosen = index
        column.markdown(
            "<div style='text-align:center;font-size:.75rem;"
            f"color:{title_color};'>{subtitle}</div>",
            unsafe_allow_html=True,
        )
        if index < len(STEP_DETAILS) - 1:
            next_state = status[index + 1]
            connector = (
                "#15803D"
                if state == wizard_state.COMPLETE and next_state == wizard_state.COMPLETE
                else "#94A3B8"
            )
            layout[index * 2 + 1].markdown(
                f"<div aria-hidden='true' style='height:2px;margin-top:16px;"
                f"background:{connector};border-radius:2px;'></div>",
                unsafe_allow_html=True,
            )
    return chosen


def step_heading(step: int, status: str) -> None:
    """Render one concise heading for the active preparation screen."""
    label, _subtitle, icon = STEP_DETAILS[step]
    heading, state = st.columns([5, 1])
    heading.markdown(f"### {icon} Step {step + 1}. {wizard_state.STEPS[step]}")
    heading.caption(STEP_DESCRIPTIONS[step])
    state.markdown(f"**{status}**")


def navigation(step: int, active: int, root: Path, save_action) -> int:
    """Render consistent bottom navigation and persist the active cursor."""
    previous, save, following = st.columns([1, 1, 1])
    selected = active
    if previous.button("Previous", disabled=active == 0, use_container_width=True):
        selected = active - 1
    if save.button("Save", use_container_width=True):
        save_action(root, step)
        st.toast("Preparation saved", icon="✅")
    if following.button(
        "Finish" if active == 5 else "Next",
        disabled=active == 5,
        type="primary",
        use_container_width=True,
    ):
        selected = active + 1
    return selected


def _last_saved(root: Path) -> datetime | None:
    candidates = [root / name for name in ("preparation.json", "selection.json")]
    candidates.extend(
        root / name
        for name in (
            "identification.json",
            "topology/metadata.json",
            "structures/metadata.json",
            "seed-preparation.json",
            "wizard-cursor.json",
        )
    )
    timestamps = [path.stat().st_mtime for path in candidates if path.is_file()]
    return datetime.fromtimestamp(max(timestamps), UTC) if timestamps else None
