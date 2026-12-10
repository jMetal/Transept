from uuid import UUID

import pytest

from transept import dataset_check, datasets, settings, uniprot_import
from transept import fasta_preparation as fasta
from transept import identification_jobs as jobs


def test_accepts_recognized_headers_and_custom_ids():
    report = fasta.check_fasta(
        b">P07550\nACD\n>sp|Q9Y6K9|IKBKG_HUMAN description\nac\nfg\n"
        b">ADRB2_HUMAN description\nACDE\n>P07550-2\nWYX\n>protein_001 free text\nACD\n"
    )
    assert not report.errors
    assert [item.uniprot_hint for item in report.proteins] == [
        "P07550",
        "Q9Y6K9",
        "ADRB2_HUMAN",
        "P07550-2",
        None,
    ]
    assert report.proteins[1].header == "sp|Q9Y6K9|IKBKG_HUMAN description"
    assert report.proteins[1].sequence == "acfg"
    assert len(report.warnings) == 1
    assert "protein_001" in report.warnings[0]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (b"", "At least two"),
        (b">one\nND\n", "At least two"),
        (b"AC\n>other\nAC", "before a FASTA header"),
        (b">one\n>other\nAC", "empty sequence"),
        (b">one\nA.C-\n>two\nAC", "gaps"),
        (b">one\nA4*\n>two\nAC", "invalid amino acid"),
        (b">one\nAC\n>one\nCD", "duplicate identifier"),
        (b">P07550\nAC\n>sp|P07550|ADRB2_HUMAN\nCD", "identifier collision"),
        (b">a/b\nAC\n>a?b\nCD", "identifier collision"),
        (b">sample.cif\nAC\n>sample\nCD", "identifier collision"),
        (b">sp|\nAC\n>one\nCD", "malformed UniProt header"),
        (b">\nAC\n>one\nCD", "empty header"),
        (b">one\nAC\n>two\n\xff", "UTF-8"),
    ],
)
def test_rejects_invalid_fasta(text, error):
    assert any(error in message for message in fasta.check_fasta(text).errors)


def test_saves_original_bytes_and_keeps_unprepared_dataset_out_of_catalogue(transept_home):
    raw = b">P07550 original\r\nac\r\nD\r\n>protein_001\r\nACDE\r\n"
    root = fasta.create("receptors", "my.fasta", raw, identify=False)
    saved = fasta.read(root / "preparation.json")
    assert str(UUID(saved["datasetId"])) == root.name
    assert (root / "original.fasta").read_bytes() == raw
    assert (root / "normalized.fasta").read_text() == ">p07550\nACD\n>protein_001\nACDE\n"
    assert fasta.topology_input(root, ["protein_001"]) == ">protein_001\nACDE\n"
    assert saved["topology"] == saved["structures"] == "pending"
    assert not fasta.read(root / "selection.json")["identify"]
    assert fasta.preparations() == [(root, "receptors")]
    assert not datasets.list_datasets(settings.datasets_root())
    assert not dataset_check.catalogue([settings.Repository("My data", str(root))])


def test_selection_is_persistent(transept_home):
    root = fasta.create("three", "my.fasta", b">a\nAC\n>b\nDC\n>c\nCA", True)
    jobs.save_selection(root, ["a", "c"], False)
    assert fasta.read(root / "selection.json") == {"included": ["a", "c"], "identify": False}
    with pytest.raises(ValueError):
        jobs.save_selection(root, ["a"], False)


@pytest.mark.parametrize("text", ["P07550", "ADRB2_HUMAN", "P07550-2", "A0A0B4J2F0", "FOO_ECOL6"])
def test_recognizes_uniprot_identifier_forms(text):
    assert uniprot_import.recognize(text) == text


def test_skips_custom_identifier():
    assert uniprot_import.recognize("protein_001") is None
