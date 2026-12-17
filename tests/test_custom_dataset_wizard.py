"""Persistent wizard state and navigation without external execution."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from transept import (
    content_cache,
    dataset_identity,
    datasets,
    draft_revision,
    draft_seeds,
    identification_jobs,
    settings,
    structure_jobs,
    structure_preparation,
    topology_jobs,
    topology_preparation,
    ui,
    uniprot_import,
    wizard_state,
)
from transept import fasta_preparation as fasta
from transept.wizard_view import OPEN

FASTA = b">one Original\nAGW\n>two\nAYW\n>three\nACW\n"
TOPOLOGY = b">one | TM\nAGW\nIMO\n>two | TM\nAYW\nIMO\n>three | TM\nACW\nIMO\n"
APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def draft(transept_home):
    return fasta.create("wizard_sample", "test.fasta", FASTA, False)


@pytest.fixture
def mapped(draft):
    topology_preparation.import_file(draft, TOPOLOGY)
    bundle = topology_preparation.save(draft)
    structure_preparation.folder(draft).mkdir()
    document = structure_preparation.state(draft, bundle)
    for key, residue in (("one", "GLY"), ("two", "TYR")):
        model = "".join(
            f"ATOM  {i:5d}  CA  {name} A{i:4d}    "
            f"{i:8.3f}{0:8.3f}{0:8.3f}{1:6.2f}{90:6.2f}           C\n"
            for i, name in enumerate(("ALA", residue, "TRP"), 1)
        ).encode()
        item = structure_preparation.inspect(
            draft, bundle, key, model, ".pdb", {"source": "Unknown source"}
        )
        document["candidates"][key] = {item["candidate"]: item}
    structure_preparation.update(draft, bundle, document)
    for key, items in document["candidates"].items():
        structure_preparation.accept(draft, bundle, key, next(iter(items)), 0)
    return draft, bundle


def _check_engine(stage: Path, name: str) -> dict:
    paths = {
        "topology": datasets.topology_file(stage, name),
        "reference": datasets.reference_file(stage, name),
    }
    for key in ("one", "two", "three"):
        paths[f"pdb/{key}"] = datasets.structure_model_file(stage, name, key)
        paths[f"distances/{key}"] = stage / "distances" / name / f"{key}_D.csv"
        paths[f"indices/{key}"] = stage / "distances" / name / f"{key}_idx.csv"
    files = {role: content_cache.file_digest(path) for role, path in paths.items()}
    return {
        "datasetRevision": {
            "files": files,
            "format": dataset_identity.FORMAT,
            "sha256": dataset_identity.revision_digest(files),
        },
        "structures": [
            {
                "protein": key,
                "status": "NUMBERED",
                "identity": 1,
                "structuralCoverage": 1,
                "tmStructuralCoverage": 1,
            }
            for key in ("one", "two")
        ],
    }


def test_sequence_and_identification_results_restore(draft):
    state = wizard_state.restore(draft)
    assert state.status[:3] == ("Completed", "Not started", "Not started")
    evidence = identification_jobs.results(draft)
    evidence["one"].update(status="EXACT_MATCH", accession="P07550", provider="UniProtKB")
    fasta.write(draft / "identification.json", evidence)
    assert wizard_state.restore(draft).identification["one"]["accession"] == "P07550"
    (draft / "normalized.fasta").write_text("corrupt")
    assert wizard_state.restore(draft).status[0] == "Review required"


def test_loaded_topology_survives_identification_toggle_and_detects_damage(draft):
    topology_preparation.import_file(draft, TOPOLOGY)
    bundle = topology_preparation.save(draft)
    assert wizard_state.restore(draft).bundle == bundle
    identification_jobs.save_selection(draft, ["one", "two", "three"], True)
    assert wizard_state.restore(draft).bundle == bundle
    topology_preparation.file_in(bundle, "wizard_sample").write_text("bad")
    assert wizard_state.restore(draft).status[1] == "Review required"


def test_cohort_edit_keeps_compatible_structures_and_invalidates_seed(mapped):
    root, _ = mapped
    before = wizard_state.restore(root)
    draft_seeds.save(root, "mafft", FASTA, before.proteins, before.structures["selected"])
    identification_jobs.save_selection(root, ["one", "two"], False)
    assert wizard_state.restore(root).status[1] == "Outdated"
    topology_preparation.save(root)
    updated = wizard_state.restore(root)
    assert updated.structures["selected"].keys() == {"one", "two"}
    assert updated.seeds[0][1] == "Outdated"


def test_fasta_replacement_reuses_only_unchanged_records_and_archives_original(mapped):
    root, _ = mapped
    evidence = identification_jobs.results(root)
    evidence["two"].update(status="EXACT_MATCH", accession="P07550")
    fasta.write(root / "identification.json", evidence)
    new = draft_revision.replace(root, root, "edited.fasta", FASTA.replace(b"AGW", b"AVW"))
    assert draft_revision.active(root) == new
    assert fasta.read(new / "preparation.json")["datasetId"] == root.name
    assert (root / "original.fasta").read_bytes() == FASTA
    assert topology_jobs.results(new).keys() == {"two", "three"}
    assert identification_jobs.results(new)["two"]["accession"] == "P07550"
    assert wizard_state.restore(new).bundle is None


def test_matrix_corruption_and_existing_validity(mapped, monkeypatch):
    root, bundle = mapped
    monkeypatch.setattr(structure_preparation, "_core_check", _check_engine)
    assert wizard_state.restore(root).status[2:4] == ("Partially completed", "Not started")
    structure_preparation.generate(root, bundle)
    state = wizard_state.restore(root)
    assert state.status[3] == "Completed"
    assert state.matrix_statuses == {"one": "Completed", "two": "Completed", "three": "Not started"}
    (state.matrix_root / "distances" / state.manifest["name"] / "one_idx.csv").write_bytes(b"bad")
    assert wizard_state.restore(root).matrix_statuses["one"] == "Review required"


def test_existing_matrix_validation_checks_current_files_only(mapped, monkeypatch):
    root, bundle = mapped
    monkeypatch.setattr(structure_preparation, "_core_check", _check_engine)
    structure_preparation.generate(root, bundle)
    generated = wizard_state.restore(root).matrix_root
    structure_preparation.validate_matrices(root, bundle)
    assert wizard_state.restore(root).matrix_root == generated
    (generated / "distances" / "wizard_sample" / "two_D.csv").unlink()
    with pytest.raises(ValueError, match="changed"):
        structure_preparation.validate_matrices(root, bundle)


def test_publish_with_seed_and_open_named_revision_without_regeneration(mapped, monkeypatch):
    root, bundle = mapped
    monkeypatch.setattr(structure_preparation, "_core_check", _check_engine)
    state = wizard_state.restore(root)
    draft_seeds.save(root, "kalign", FASTA, state.proteins, state.structures["selected"])
    structure_preparation.generate(root, bundle)
    structure_preparation.publish(root, bundle)
    previous = wizard_state.restore(root)
    assert previous.published
    repo = settings.datasets_root()
    assert datasets.seed_file(repo, "wizard_sample", "kalign").is_file()
    assert dataset_identity.managed_id_file(repo, "wizard_sample").read_text().strip() == root.name
    new = draft_revision.fork(root, root, "wizard_revision")
    current = wizard_state.restore(new)
    assert current.revision == previous.revision
    assert current.status[3] == "Completed"
    assert not current.published
    assert current.manifest["datasetId"] == root.name
    assert (repo / "distances" / "wizard_sample" / "one_D.csv").is_file()
    copied = current.matrix_root / "distances" / "wizard_revision" / "one_D.csv"
    previous_matrix = repo / "distances" / "wizard_sample" / "one_D.csv"
    artifact = copied.read_bytes()
    copied.write_bytes(b"damaged draft")
    assert previous_matrix.read_bytes() == artifact
    assert wizard_state.restore(new).matrix_statuses["one"] == "Review required"
    copied.write_bytes(artifact)
    structure_preparation.publish(new, current.bundle)
    assert (
        dataset_identity.managed_id_file(repo, "wizard_revision").read_text().strip() == root.name
    )
    assert wizard_state.restore(root).revision == previous.revision


def _app():
    return (
        AppTest.from_file(str(APP), default_timeout=25).run().switch_page(ui.CUSTOM_DATASETS).run()
    )


def _click(app, label):
    next(button for button in app.button if button.label == label).click().run()


def test_resume_and_move_between_independent_screens_without_remote_jobs(draft, monkeypatch):
    topology_preparation.import_file(draft, TOPOLOGY)
    topology_preparation.save(draft)

    def forbidden(*args, **kwargs):
        pytest.fail("Navigation must not launch provider requests or structure jobs.")

    monkeypatch.setattr(uniprot_import, "request", forbidden)
    monkeypatch.setattr(structure_jobs, "start", forbidden)
    monkeypatch.setattr(topology_jobs, "start", forbidden)
    app = _app()
    assert app.title[0].value == "Add your own dataset"
    assert app.dataframe[0].value["UUID"].iloc[0] == draft.name
    _click(app, "Continue preparation")
    assert any("Step 3. Protein structures" in x.value for x in app.markdown)
    assert all(x.value != "Transmembrane topology" for x in app.subheader)
    _click(app, "Previous")
    assert any("Existing validated topology detected" in x.value for x in app.success)
    assert any("Step 2. Transmembrane topology" in x.value for x in app.markdown)
    _click(app, "Save")
    assert fasta.read(draft / "wizard-cursor.json")["step"] == 1
    restarted = _app()
    _click(restarted, "Edit")
    assert not restarted.exception
    assert any("Existing validated topology detected" in x.value for x in restarted.success)
    assert restarted.session_state[OPEN] == draft.name


def test_stepper_shows_validated_completion_and_separates_selection(draft):
    topology_preparation.import_file(draft, TOPOLOGY)
    topology_preparation.save(draft)
    app = _app()
    _click(app, "Edit")
    labels = ("Sequences", "Topology", "Structures", "Distances", "Alignments", "Review")
    assert all(any(button.label == label for button in app.button) for label in labels)
    assert any(
        "Dataset preparation progress — 2 of 6 completed" in item.value
        for item in app.caption
    )
    assert any("Step 2: Topology, Completed" in item.value for item in app.markdown)
    _click(app, "Topology")
    assert any("Step 2. Transmembrane topology" in item.value for item in app.markdown)
    assert any("Step 2: Topology, Completed" in item.value for item in app.markdown)


def test_each_wizard_step_uses_its_own_conditional_secondary_navigation(draft, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Opening and switching wizard panels must not launch jobs.")

    monkeypatch.setattr(uniprot_import, "request", forbidden)
    monkeypatch.setattr(structure_jobs, "start", forbidden)
    monkeypatch.setattr(topology_jobs, "start", forbidden)
    app = _app()
    _click(app, "Edit")
    # Structures and Distances now use full-width tables and dialogs instead of
    # their former segmented controls. Navigation must remain side-effect free.
    steps = (
        ("Sequences", "Sequence preparation"),
        ("Topology", "Topology sections"),
        ("Structures", None),
        ("Distances", None),
        ("Alignments", "Seed alignment sections"),
        ("Review", "Review sections"),
    )
    old_panels = {"Structural preparation", "Distance matrix sections"}
    for step, panel in steps:
        _click(app, step)
        if panel is not None:
            assert any(group.label == panel for group in app.button_group)
        else:
            assert not any(group.label in old_panels for group in app.button_group)
        assert not app.exception


def test_create_preparation_from_entered_sequences(transept_home):
    app = _app()
    _click(app, "New dataset")
    app.text_input[0].set_value("entered")
    app.radio[0].set_value("Enter sequences").run()
    app.text_area[0].set_value("AGW\nAYW").run()
    _click(app, "Save FASTA preparation")
    assert not app.exception
    root, _ = fasta.preparations()[0]
    assert (root / "original.fasta").read_text() == ">protein_1\nAGW\n>protein_2\nAYW\n"


def test_revalidate_saved_structure_updates_topology_coverage_without_provider(mapped, monkeypatch):
    root, old = mapped
    original = fasta.read(root / "structures" / "metadata.json")["selected"]
    topology_preparation.import_file(root, TOPOLOGY.replace(b"IMO", b"MMO"))
    bundle = topology_preparation.save(root)
    assert old != bundle
    assert not wizard_state.restore(root).structures["selected"]

    def forbidden(*args, **kwargs):
        pytest.fail("Revalidation must use the saved source file.")

    monkeypatch.setattr(uniprot_import, "request", forbidden)
    monkeypatch.setattr(structure_jobs.subprocess, "Popen", lambda *args, **kwargs: _Exited())
    structure_jobs.start(root, "revalidate", list(original), {"candidates": original})
    structure_jobs.process(root)
    restored = wizard_state.restore(root)
    assert structure_jobs.status(root)["status"] == "completed"
    assert set(restored.structures["selected"]) == {"one", "two"}
    assert restored.status[3] == "Not started"


class _Exited:
    def wait(self):
        return 0


def test_corrupted_pdb_reopens_for_review(mapped, monkeypatch):
    root, bundle = mapped
    monkeypatch.setattr(structure_preparation, "_core_check", _check_engine)
    structure_preparation.generate(root, bundle)
    restored = wizard_state.restore(root)
    candidate = restored.structures["selected"]["one"]["candidate"]
    original = root / "structures" / "candidates" / candidate / "original.pdb"
    original.write_text("corrupted")
    assert wizard_state.restore(root).status[2:4] == ("Review required", "Outdated")
    with pytest.raises(ValueError, match="candidate changed"):
        structure_preparation.publish(root, bundle)


def test_opening_seed_screen_does_not_launch_preparation_jobs(draft, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Opening the seed screen must not launch preparation jobs.")

    monkeypatch.setattr(structure_jobs, "start", forbidden)
    app = _app()
    _click(app, "Edit")
    _click(app, "Alignments")
    assert not app.exception
    assert not (draft / "alignments" / "jobs").exists()


def test_repair_missing_original_with_same_input(draft):
    (draft / "original.fasta").unlink()
    assert wizard_state.restore(draft).status[0] == "Review required"
    restored = draft_revision.replace(draft, draft, "recovered.fasta", FASTA)
    assert restored != draft
    assert (restored / "original.fasta").read_bytes() == FASTA
    assert wizard_state.restore(restored).status[0] == "Completed"


def test_interrupted_background_job_is_restored_without_restarting(draft, monkeypatch):
    topology_preparation.import_file(draft, TOPOLOGY)
    bundle = topology_preparation.save(draft)
    home = structure_preparation.folder(draft)
    home.mkdir()
    fasta.write(
        home / "job.json",
        {
            "id": "saved-job",
            "bundle": bundle.name,
            "status": "running",
            "mode": "alphafold",
            "targets": ["one"],
            "done": [],
            "errors": {},
        },
    )

    def forbidden(*args, **kwargs):
        pytest.fail("The wizard must wait for explicit retry.")

    monkeypatch.setattr(structure_jobs, "start", forbidden)
    state = wizard_state.restore(draft)
    assert state.status[2] == "Failed"
    assert structure_jobs.status(draft)["status"] == "interrupted"
    app = _app()
    _click(app, "Continue preparation")
    assert any(button.label == "Retry structure job" for button in app.button)
    assert not app.exception


def test_structure_changes_only_invalidate_the_structural_seed(mapped):
    root, _ = mapped
    restored = wizard_state.restore(root)
    selected = restored.structures["selected"]
    draft_seeds.save(root, "mafft", FASTA, restored.proteins, selected)
    draft_seeds.save(root, "foldmason", FASTA, restored.proteins, selected)
    candidate = selected["one"]["candidate"]
    (root / "structures" / "candidates" / candidate / "original.pdb").write_text("changed")
    status = {tool: value for tool, value, _ in wizard_state.restore(root).seeds}
    assert status == {"mafft": "Completed", "foldmason": "Outdated"}
