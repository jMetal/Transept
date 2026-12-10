import pytest

from transept import datasets, identification_jobs, settings
from transept import fasta_preparation as fasta
from transept import topology_jobs as jobs
from transept import topology_predictions as prediction
from transept import topology_preparation as topology


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "three non-empty"),
        (b"a\nACD\nIMO", "Malformed"),
        (b">a\nACD", "three non-empty"),
        (b">\nACD\nIMO", "Invalid topology identifier"),
        (b">a\nACD\nIMO\n>a | TM\nACD\nIMO", "Duplicate"),
        (b">b\nACD\nIMO", "Unexpected"),
        (b">a\nAC-\nIMO", "gapped"),
        (b">a\nACD\n\xff", "decode"),
    ],
)
def test_rejects_malformed_or_unexpected_files(data, message):
    with pytest.raises(ValueError, match=message):
        prediction.parse(data, {"a": "a"})


@pytest.mark.parametrize(
    ("classification", "raw", "status", "helices"),
    [
        ("TM", "IMMOOO", "compatible", 1),
        ("TM", "IMOMIO", "compatible", 2),
        ("SP+TM", "SSOMMI", "compatible", 1),
        ("SP", "SSOOOO", "unsupported", 0),
        ("GLOB", "OOOOOO", "unsupported", 0),
        ("BETA", "OBBPOO", "unsupported", 0),
        ("TM", "IMMPPO", "unsupported", 1),
        ("TM", "IMMUOO", "unsupported", 1),
        ("TM", "IMM-OO", "unsupported", 1),
        ("TM", "Immooo", "unsupported", 0),
        ("TM", "IMMO*O", "unsupported", 1),
        ("TM", "OOOOOO", "invalid", 0),
        ("TM", "SSOMMI", "invalid", 1),
        ("SP+TM", "SIMMSO", "invalid", 1),
        ("SP", "SSOMMI", "invalid", 1),
        ("Alpha TM", "IMMMOO", "unsupported", 1),
        (None, "IMMMOO", "unsupported", 1),
        ("TM", "IMO", "invalid", 0),
    ],
)
def test_checks_scientific_compatibility(classification, raw, status, helices):
    result = prediction.evaluate(
        prediction.Prediction("a", classification, "ACDEFG", raw), "ACDEFG"
    )
    assert result["compatibility"] == status
    assert result["validatedTopology"] == (raw if status == "compatible" else None)
    assert len(result["segments"]) == helices
    if status == "compatible":
        assert result["tmResidues"] == raw.count("M")
        assert result["signalPeptide"] == ("S" in raw)
        assert result["insideResidues"] == raw.count("I")
        assert result["outsideResidues"] == raw.count("O")


def test_coordinates_are_inclusive_and_orientation_uses_immediate_flanks():
    assert prediction.tm_segments("OMMIIMMOOM") == [
        {"segment": "TM1", "start": 2, "end": 3, "length": 2, "orientation": "outside to inside"},
        {"segment": "TM2", "start": 6, "end": 7, "length": 2, "orientation": "inside to outside"},
        {"segment": "TM3", "start": 10, "end": 10, "length": 1, "orientation": None},
    ]


def test_upload_partial_and_save_in_fasta_order_without_publishing(transept_home):
    source = b">sp|P07550-2|test isoform\nacd\n>mutant original\nADD\n>custom\nADF\n"
    root = fasta.create("sample", "original.fasta", source, identify=False)
    data = b">mutant | TM\nADD\nIMO\n>sp|P07550-2|test | TM\nACD\nIMO\n"
    topology.import_file(root, data, {"TMRs.gff3": b"raw report"}, version="1.0.24")
    found = jobs.results(root)
    assert found["p07550-2"]["originalHeader"] == "sp|P07550-2|test isoform"
    assert found["p07550-2"]["source"]["rawSha256"] == jobs.digest(data)
    upload = next((root / "topology" / "uploads").iterdir())
    assert (upload / "predicted_topologies.3line").read_bytes() == data
    assert (upload / "reports" / "TMRs.gff3").read_bytes() == b"raw report"
    assert (root / "original.fasta").read_bytes() == source
    with pytest.raises(ValueError, match="explicitly exclude"):
        topology.save(root)
    identification_jobs.save_selection(root, ["mutant", "p07550-2"], False)
    bundle = topology.save(root)
    assert topology.saved(root) == bundle
    assert fasta.read(bundle / "metadata.json")["datasetId"] == root.name
    assert (bundle / "topology_input.fasta").read_bytes() == b">p07550-2\nACD\n>mutant\nADD\n"
    assert datasets.topology_file(bundle, "sample").read_text() == (
        ">p07550-2 | TM\nACD\nIMO\n>mutant | TM\nADD\nIMO\n"
    )
    assert "inside to outside" in (bundle / "tm_segments.csv").read_text()
    assert not datasets.list_datasets(settings.datasets_root())
    identification_jobs.save_selection(root, ["mutant", "p07550-2", "custom"], False)
    assert topology.saved(root) is None


def test_mismatch_does_not_expose_validated_topology_and_can_be_corrected(transept_home):
    root = fasta.create("sample", "original.fa", b">a\nACD\n>b\nADD\n", False)
    topology.import_file(root, b">a | TM\nAFD\nIMO\n>b | TM\nADD\nIMO\n")
    record = jobs.results(root)["a"]
    assert record["compatibility"] == "invalid"
    assert record["validatedTopology"] is None
    assert not record["segments"]
    topology.import_file(root, b">a\nACD\nIMO\n", justification="Curated annotation fixture")
    record = jobs.results(root)["a"]
    assert record["compatibility"] == "compatible"
    assert record["source"]["mode"] == "corrected annotation"
    assert record["originalClassification"] is None
    assert topology.save(root).is_dir()
