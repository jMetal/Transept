"""AppTest coverage of optional external seed preparation."""

import pytest
from test_custom_dataset_wizard import FASTA, _app, _click

from transept import draft_seeds, seed_aligners, seed_jobs, wizard_state
from transept import fasta_preparation as fasta


@pytest.fixture
def draft(transept_home):
    return fasta.create("wizard_sample", "test.fasta", FASTA, False)


def test_seed_controls_restore_custom_options_and_require_explicit_generation(draft, monkeypatch):
    available = seed_aligners.Installation("Available", "/tool", "test")
    missing = seed_aligners.Installation("Not installed")
    monkeypatch.setattr(
        seed_aligners,
        "discover",
        lambda: {tool: available if tool != "kalign" else missing for tool in seed_aligners.TOOLS},
    )
    submissions = []
    monkeypatch.setattr(seed_jobs, "start", lambda *args, **kwargs: submissions.append(args))
    app = _app()
    _click(app, "Edit")
    _click(app, "Alignments")
    assert sum(box.label == "Advanced configuration" for box in app.expander) == 8
    boxes = {box.label: box for box in app.checkbox}
    assert boxes["Kalign"].disabled
    assert boxes["FoldMason"].disabled
    assert boxes["MAFFT"].value and not boxes["MAFFT"].disabled
    _click(app, "Clear selection")
    assert not next(box for box in app.checkbox if box.label == "MAFFT").value
    _click(app, "Select all compatible aligners")
    assert next(box for box in app.checkbox if box.label == "MAFFT").value
    radio = next(widget for widget in app.radio if "options:mafft:mode" in widget.key)
    radio.set_value("Custom parameters").run()
    next(box for box in app.checkbox if box.label == "Override strategy").check().run()
    next(widget for widget in app.selectbox if widget.label == "Strategy").select("Auto").run()
    assert not app.exception
    assert not submissions
    _click(app, "Generate selected alignments")
    assert len(submissions) == 1
    assert submissions[0][1]["mafft"]["options"] == {"strategy": "Auto"}
    _click(app, "Save")
    reopened = _app()
    _click(reopened, "Edit")
    strategy = next(widget for widget in reopened.selectbox if widget.label == "Strategy")
    assert strategy.value == "Auto"
    next(
        button for button in reopened.button if button.key and "reset:mafft" in button.key
    ).click().run()
    assert fasta.read(draft / "seed-configurations.json")["mafft"] == {}
    assert len(submissions) == 1
    assert not reopened.exception


def test_seed_screen_inspects_and_downloads_existing_alignment(draft, monkeypatch):
    monkeypatch.setattr(
        seed_aligners,
        "discover",
        lambda: {tool: seed_aligners.Installation("Not installed") for tool in seed_aligners.TOOLS},
    )
    monkeypatch.setattr(seed_jobs, "start", lambda *args: pytest.fail("No execution requested"))
    state = wizard_state.restore(draft)
    draft_seeds.save(draft, "mafft", FASTA, state.proteins, {})
    app = _app()
    _click(app, "Edit")
    _click(app, "Alignments")
    assert any("Existing validated alignment detected" in item.value for item in app.caption)
    assert any(item.label == "Download MAFFT alignment" for item in app.get("download_button"))
    next(box for box in app.checkbox if box.label == "Inspect MAFFT alignment").check().run()
    assert any(">one Original" in item.value for item in app.code)
    _click(app, "Review")
    assert any("Step 6. Review and publication" in item.value for item in app.markdown)
    assert not app.exception


def test_platform_without_installer_keeps_available_tools(draft, monkeypatch):
    from transept import platform_support

    message = "macOS · arm64. Automatic installation is unavailable for this platform."
    monkeypatch.setattr(platform_support, "platform_notice", lambda: message)
    installations = {
        key: seed_aligners.Installation("Not installed") for key in seed_aligners.TOOLS
    }
    installations["mafft"] = seed_aligners.Installation("Available", "/mock/mafft", "7.526")
    installations["kalign"] = seed_aligners.Installation("Incompatible architecture")
    monkeypatch.setattr(seed_aligners, "discover", lambda: installations)
    monkeypatch.setattr(seed_jobs, "start", lambda *_: pytest.fail("Unexpected submission"))
    app = _app()
    _click(app, "Edit")
    _click(app, "Alignments")
    assert not app.exception
    assert any(c.value == message for c in app.caption)
    assert any("Incompatible architecture" in c.value for c in app.caption)
    tools = {box.label: box for box in app.checkbox}
    assert tools["Kalign"].disabled
    assert not tools["MAFFT"].disabled
