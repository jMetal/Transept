"""Check consent for distinct submissions without contacting providers."""

from streamlit.testing.v1 import AppTest


def test_permission_tracks_draft_method_selection_and_retry(tmp_path):
    app = AppTest.from_string("""
import streamlit as st
from pathlib import Path
from transept import disclosure
root = Path(st.text_input("Draft"))
method = st.radio("Service", ["exact", "blast", "rcsb", "remote"])
targets = st.text_input("Target", "p1")
allowed = disclosure.authorize(root, method, [targets])
retry = disclosure.authorize(root, method, [targets], retry=True)
if st.button("Submit", disabled=not allowed):
    disclosure.consume()
    st.rerun()
""").run()
    app.text_input[0].set_value(str(tmp_path)).run()
    assert app.button[0].disabled
    for widget, value in [(1, "p2"), (0, str(tmp_path / "other"))]:
        app.checkbox[0].check().run()
        assert not app.button[0].disabled and not app.checkbox[1].value
        app.text_input[widget].set_value(value).run()
        assert app.button[0].disabled
    for method in ("blast", "rcsb", "remote", "exact"):
        app.checkbox[0].check().run()
        app.radio[0].set_value(method).run()
        assert app.button[0].disabled
        assert "confidential" in app.info[0].value
    app.checkbox[0].check().run()
    app.button[0].click().run()
    assert not app.exception and app.button[0].disabled


def test_structure_retry_cannot_use_new_search_consent(tmp_path):
    app = AppTest.from_string("""
import streamlit as st
from pathlib import Path
from transept import structure_view

root = Path(st.text_input("Root"))
structure_view._rcsb_controls(root, ["new"])
job = dict(id="previous", targets=["old"], done=[], mode="rcsb", status="cancelled", errors={})
structure_view._progress(root, job, False)
""").run()
    app.text_input[0].set_value(str(tmp_path)).run()
    app.checkbox[0].check().run()
    assert not app.button[0].disabled and app.button[1].disabled
    app.checkbox[1].check().run()
    assert not app.button[1].disabled
    app.checkbox[1].uncheck().run()
    assert app.button[1].disabled
    app.radio[0].set_value("Verified UniProt accession").run()
    assert "accessions" in app.caption[0].value
    assert not app.exception


def test_imports_do_not_contact_providers_or_start_jobs():
    import subprocess
    import sys

    program = """
import sys
def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'urllib.Request'):
        raise AssertionError('Unexpected provider request')
    if event == 'subprocess.Popen' and 'transept.' in str(args[1]):
        raise AssertionError('Unexpected worker')
sys.addaudithook(guard)
from transept import fasta_view, topology_view, structure_view, seed_view, wizard_view
"""
    subprocess.run([sys.executable, "-c", program], timeout=20, check=True)


def test_blast_retry_is_independent_of_recorded_permission(tmp_path):
    app = AppTest.from_string("""
from pathlib import Path
import streamlit as st
from transept import fasta_view
root = Path(st.text_input("Draft"))
job = dict(method="blast", targets={"one": ""}, done=[], state="cancelled", authorized=True)
fasta_view._progress(root, job, False)
""").run()
    app.text_input[0].set_value(str(tmp_path)).run()
    assert app.button[0].disabled
    assert "contact email" in app.info[0].value
    app.text_input[1].set_value("first@example.org").run()
    app.checkbox[0].check().run()
    assert not app.button[0].disabled
    app.text_input[1].set_value("second@example.org").run()
    assert app.button[0].disabled and not app.exception
