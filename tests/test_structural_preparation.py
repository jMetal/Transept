"""Deterministic coordinate fixtures for preparation and provider contract tests."""

from io import StringIO
from pathlib import Path

import numpy as np
import pytest
from Bio.PDB import MMCIFIO, PDBParser

from transept import dataset_identity, datasets, distances, structure_mapping, structure_providers
from transept import fasta_preparation as fasta
from transept import structure_jobs as jobs
from transept import structure_preparation as structures
from transept import topology_preparation as topology


def _pdb(chain="B"):
    return "".join(
        f"ATOM  {i:5d}  CA  {res} {chain}{i:4d}    "
        f"{x:8.3f}{0:8.3f}{0:8.3f}{1:6.2f}{90:6.2f}           C\n"
        for i, (res, x) in enumerate([("ALA", 0), ("GLY", 1.234), ("TRP", 55)], 1)
    )


@pytest.fixture
def draft(monkeypatch, tmp_path):
    monkeypatch.setenv("TRANSEPT_HOME", str(tmp_path))
    root = fasta.create("specimen", "original.fa", b">one\nAGW\n>two\nAYW\n>three\nAGW\n", False)
    topology.import_file(root, b">one | TM\nAGW\nIMO\n>two | TM\nAYW\nIMO\n>three | TM\nAGW\nIMO\n")
    return root, topology.save(root)


@pytest.mark.parametrize(
    ("sequence", "observed", "expected"),
    [
        ("AGW", "AGW", [1, 2, 3]),
        ("CDAGWE", "AGW", [3, 4, 5]),
        ("ACGDW", "AGW", [1, 3, 5]),
    ],
)
def test_exact_unique_correspondence(sequence, observed, expected):
    assert structure_mapping.exact_positions(sequence, observed) == expected


@pytest.mark.parametrize(("sequence", "message"), [("AGWAGW", "Ambiguous"), ("AHW", "mismatch")])
def test_rejects_ambiguous_and_mutated_correspondence(sequence, message):
    with pytest.raises(ValueError, match=message):
        structure_mapping.exact_positions(sequence, "AGW")


def test_chain_selection_mmcif_author_id_and_confidence(tmp_path):
    wrong = _pdb("A").replace("GLY", "TYR")
    right = _pdb("B")
    model = PDBParser(QUIET=True).get_structure("fixture", StringIO(wrong + right))
    model[0]["B"].id = "author-chain-B"
    path = tmp_path / "fixture.cif"
    writer = MMCIFIO()
    writer.set_structure(model)
    writer.save(str(path))
    rejected, chosen = structure_mapping.inspect(path.read_bytes(), ".cif", "AGW", "IMO", True)
    assert rejected["status"] == "Review required"
    assert chosen["chain"] == "author-chain-B"
    assert chosen["confidence"]["fractions"]["very high"] == 1
    normalized = structure_mapping.normalized(chosen)
    assert all(line[21] == "A" for line in normalized.splitlines()[:-1])
    assert "   1.234" in normalized


def test_partial_coverage_and_pdb_distance_order(tmp_path):
    (choice,) = structure_mapping.inspect(_pdb().encode(), ".pdb", "ATGFW", "IMMMO", False)
    assert choice["status"] == "Exact partial match"
    assert choice["coverage"] == 0.6
    assert choice["tmCoverage"] == pytest.approx(1 / 3)
    assert choice["confidence"] is None
    assert choice["helices"] == [{"start": 2, "end": 4, "mapped": 1, "length": 3}]
    model = tmp_path / "chain.pdb"
    model.write_text(structure_mapping.normalized(choice))
    distances.write_distances(model, tmp_path, "protein")
    matrix, indices = distances.read_distances(
        tmp_path / "protein_D.csv", tmp_path / "protein_idx.csv"
    )
    assert indices.tolist() == [1, 3, 5]
    assert np.array_equal(matrix, matrix.T)
    assert np.diag(matrix).tolist() == [0, 0, 0]
    assert matrix[0, 1] == pytest.approx(1.234)
    assert matrix[0, 2] == 50


def test_invalid_coordinate_is_reported():
    data = _pdb().replace("   1.234", "     nan").encode()
    (choice,) = structure_mapping.inspect(data, ".pdb", "AGW", "IMO", False)
    assert choice["status"] == "Review required"
    assert "Nonfinite" in choice["warning"]


def test_alphafold_considers_models_and_uses_advertised_urls(monkeypatch):
    url = "https://alphafold.ebi.ac.uk/files/model.cif"
    monkeypatch.setattr(
        structure_providers,
        "metadata",
        lambda _: [
            {"uniprotSequence": "AYW", "cifUrl": url},
            {"sequence": "AGW", "latestVersion": 7, "cifUrl": url, "entryId": "complete"},
            {
                "sequence": "AGW",
                "sequenceStart": 2,
                "sequenceEnd": 3,
                "cifUrl": url,
                "entryId": "fragment",
            },
            {"sequence": "AGW", "cifUrl": "https://untrusted.invalid/model.cif"},
        ],
    )
    candidates = list(structure_providers.alphafold("P07550-2", "AGW"))
    assert [(c["id"], c["modelSequence"], c["url"]) for c in candidates] == [
        ("complete", "AGW", url),
        ("fragment", "GW", url),
    ]


def test_rcsb_query_paginates_deduplicates_and_accepts_empty_response(monkeypatch):
    calls = []

    def metadata(url, payload):
        calls.append(payload)
        start = payload["request_options"]["paginate"]["start"]
        if not start:
            return {"total_count": 22, "result_set": [{"identifier": "2RH1_1"}] * 20}
        return None

    monkeypatch.setattr(structure_providers, "metadata", metadata)
    monkeypatch.setattr(
        structure_providers, "_rcsb_candidate", lambda entity, hit, level: {"entity": entity}
    )
    assert list(structure_providers.rcsb("AGW", 0.99, True, {"2RH1_1"})) == []
    assert [p["request_options"]["paginate"]["start"] for p in calls] == [0, 20]
    assert calls[0]["query"]["parameters"]["value"] == "AGW"
    assert calls[0]["query"]["parameters"]["identity_cutoff"] == 0.99


def test_rcsb_accession_request_sends_only_the_identifier(monkeypatch):
    requests = []
    monkeypatch.setattr(structure_providers, "metadata", lambda _, body: requests.append(body))
    assert list(structure_providers.rcsb_accession("P07550", set())) == []
    nodes = requests[0]["query"]["nodes"]
    assert [node["parameters"]["value"] for node in nodes] == ["P07550", "UniProt"]
    assert all(node["service"] == "text" for node in nodes)


def test_no_rcsb_request_without_consent(draft, monkeypatch):
    root, _ = draft
    monkeypatch.setattr(
        structure_providers, "metadata", lambda *args: pytest.fail("Network request")
    )
    with pytest.raises(PermissionError):
        list(structure_providers.rcsb("AGW", 1.0, False, set()))
    with pytest.raises(PermissionError):
        jobs.start(root, "rcsb", ["one"], {"authorized": False})


def test_offline_job_preserves_original_and_stale_topology_is_blocked(draft, monkeypatch):
    root, bundle = draft
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda *args, **kw: _Ended())
    content = _pdb().encode()
    jobs.start(
        root,
        "upload",
        ["one", "two"],
        {"source": "Experimental structure"},
        (("one", "manual.pdb", content), ("two", "two.pdb", content)),
    )
    jobs.process(root)
    document = structures.state(root, bundle)
    (key,) = document["candidates"]["one"]
    stored = structures.folder(root) / "candidates" / key / "original.pdb"
    assert stored.read_bytes() == content
    structures.accept(root, bundle, "one", key, 0)
    assert (
        structures.missing_fasta(
            structures.source(root)[2], structures.state(root, bundle)["selected"]
        )
        == ">two\nAYW\n>three\nAGW\n"
    )
    with pytest.raises(ValueError, match="two distinct"):
        structures.generate(root, bundle)
    (bundle / "metadata.json").write_text("{}")
    with pytest.raises((ValueError, KeyError)):
        structures.source(root)


class _Ended:
    def wait(self):
        return 0


def test_publication_keeps_uuid_and_original_provenance(draft, monkeypatch):
    root, bundle = draft
    structures.folder(root).mkdir()
    document = structures.state(root, bundle)
    for key in ("one", "two"):
        item = structures.inspect(
            root,
            bundle,
            key,
            (_pdb() if key == "one" else _pdb().replace("GLY", "TYR")).encode(),
            ".pdb",
            {"source": "Unknown source"},
        )
        document["candidates"][key] = {item["candidate"]: item}
    structures.update(root, bundle, document)
    for key, items in document["candidates"].items():
        structures.accept(root, bundle, key, next(iter(items)), 0)

    def engine(stage, name):
        paths = {
            "topology": datasets.topology_file(stage, name),
            "reference": datasets.reference_file(stage, name),
        }
        for key in ("one", "two", "three"):
            paths[f"pdb/{key}"] = datasets.structure_model_file(stage, name, key)
            paths[f"distances/{key}"] = stage / "distances" / name / f"{key}_D.csv"
            paths[f"indices/{key}"] = stage / "distances" / name / f"{key}_idx.csv"
        files = {key: structures.content_cache.file_digest(path) for key, path in paths.items()}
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
                    "coverage": 1,
                    "tmStructuralCoverage": 1,
                }
                for key in ("one", "two")
            ],
        }

    monkeypatch.setattr(structures, "_core_check", engine)
    structures.generate(root, bundle)
    structures.publish(root, bundle)
    repository = structures.settings.datasets_root()
    assert dataset_identity.managed_id_file(repository, "specimen").read_text().strip() == root.name
    assert (repository / "structure_provenance/specimen/original/one.pdb").read_text() == _pdb()
    assert datasets.topology_file(repository, "specimen").exists()
    assert Path(bundle).exists()


@pytest.mark.parametrize(
    "record, expected, conflict",
    [
        ({"coverage": 0.4}, 0.4, False),
        ({"coverage": 0.4, "tmStructuralCoverage": 0.9}, 0.4, False),
        ({"tmStructuralCoverage": 0.9}, None, False),
        ({"structuralCoverage": 0.6}, 0.6, False),
        ({"coverage": 0.5, "structuralCoverage": 0.5}, 0.5, False),
        ({}, None, False),
        ({"coverage": 0}, 0, False),
        ({"coverage": 0, "structuralCoverage": 1}, 0, True),
    ],
)
def test_mapping_coverage_contract(record, expected, conflict, caplog):
    assert structure_mapping.structural_coverage(record) == expected
    assert ("Conflicting coverage" in caplog.text) == conflict


def test_verification_accepts_canonical_only_and_reports_missing_coverage():
    item = {"protein": "p", "status": "NUMBERED", "identity": 1, "tmStructuralCoverage": 1}
    evidence = {"p": {"coverage": 0.8, "tmCoverage": 1}}
    structures._verify_core_mappings({"structures": [dict(item, coverage=0.8)]}, evidence)
    with pytest.raises(ValueError, match="Java did not verify"):
        structures._verify_core_mappings({"structures": [item]}, evidence)


def test_verification_accepts_historical_coverage_alias():
    item = {
        "protein": "p",
        "status": "NUMBERED",
        "identity": 1,
        "structuralCoverage": 0.8,
        "tmStructuralCoverage": 1,
    }
    evidence = {"p": {"coverage": 0.8, "tmCoverage": 1}}
    structures._verify_core_mappings({"structures": [item]}, evidence)


def test_verification_prefers_canonical_coverage_over_conflicting_historical_alias():
    item = {
        "protein": "p",
        "status": "NUMBERED",
        "identity": 1,
        "coverage": 0.4,
        "structuralCoverage": 0.8,
        "tmStructuralCoverage": 1,
    }
    evidence = {"p": {"coverage": 0.8, "tmCoverage": 1}}
    with pytest.raises(ValueError, match="Java did not verify"):
        structures._verify_core_mappings({"structures": [item]}, evidence)


def test_cancelled_structure_job_needs_new_permission_for_retry(draft, monkeypatch):
    root, _ = draft
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda *args, **kwargs: _Ended())
    monkeypatch.setattr(jobs, "_remote", lambda *_: pytest.fail("cancelled RCSB request"))
    jobs.start(root, "rcsb", ["one"], {"authorized": True, "identity": 1.0})
    jobs.cancel(root, jobs.status(root)["id"])
    jobs.process(root)
    assert jobs.status(root)["status"] == "cancelled"
    with pytest.raises(PermissionError):
        jobs.retry(root)
