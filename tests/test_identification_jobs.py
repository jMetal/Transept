import json
import os
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from transept import fasta_preparation as fasta
from transept import identification_jobs as jobs
from transept import protein_identification as service
from transept import uniprot_import


@pytest.fixture
def draft(transept_home):
    return fasta.create("proteins", "original.fa", b">P07550\nACD\n>custom\nACD\n", True)


def test_identifier_request_sends_only_identifier_and_checks_exact_sequence(monkeypatch):
    sent = []

    def request(url):
        sent.append(parse_qs(urlsplit(url).query)["query"][0])
        return json.dumps(
            {
                "results": [
                    {
                        "primaryAccession": "P07550",
                        "uniProtkbId": "ADRB2_HUMAN",
                        "sequence": {"value": "ACD"},
                    }
                ]
            }
        ).encode(), {"x-uniprot-release": "2026_04"}

    monkeypatch.setattr(uniprot_import, "request", request)
    assert service.lookup("ADRB2_HUMAN", "ACD")["status"] == service.Status.EXACT_MATCH
    mismatch = service.lookup("P07550", "ACDE")
    assert mismatch["status"] == service.Status.SEQUENCE_MISMATCH
    assert mismatch["accession"] is None
    assert sent == ["id:ADRB2_HUMAN", "accession:P07550"]


def test_isoform_lookup_uses_isoform_record(monkeypatch):
    def request(url):
        assert url.endswith("/P07550-2.fasta")
        return b">sp|P07550-2|ADRB2_HUMAN isoform\nACD\n", {}

    monkeypatch.setattr(uniprot_import, "request", request)
    match = service.lookup("P07550-2", "ACD")
    assert match["status"] == service.Status.ISOFORM_MATCH
    assert match["accession"] == "P07550-2"


def test_exact_search_requires_consent_and_preserves_ambiguity(monkeypatch):
    requests = []

    def request(url):
        requests.append(url)
        return json.dumps(
            {
                "results": [
                    {
                        "uniParcId": "UPI111",
                        "sequence": {"value": "ACD"},
                        "uniProtKBAccessions": ["P07550", "P07550-2"],
                    },
                    {
                        "uniParcId": "UPI222",
                        "sequence": {"value": "AAA"},
                        "uniProtKBAccessions": ["P07551"],
                    },
                ]
            }
        ).encode(), {"x-uniprot-release": "2026_04"}

    monkeypatch.setattr(uniprot_import, "request", request)
    with pytest.raises(PermissionError):
        service.exact("ACD", authorized=False)
    assert not requests
    evidence = service.exact("ACD", authorized=True)
    assert evidence["status"] == service.Status.AMBIGUOUS
    assert evidence["accession"] is None
    assert [item["accession"] for item in evidence["candidates"]] == ["P07550", "P07550-2"]
    assert "ACD" not in parse_qs(urlsplit(requests[0]).query)["query"][0]


def test_blast_metrics_are_evidence_without_identity():
    xml = b"""<result xmlns="http://www.ebi.ac.uk/schema"><hits>
      <hit ac="P07550" length="8"><alignments><alignment><identity>75</identity>
      <expectation>1e-5</expectation><bits>56</bits><querySeq>ACD-E</querySeq>
      <matchSeq>AC-TE</matchSeq></alignment></alignments></hit></hits></result>"""
    evidence = service.parse_blast(xml, 5)
    assert evidence["status"] == service.Status.PARTIAL_MATCH
    assert evidence["candidates"][0] == {
        "accession": "P07550",
        "identity": 75.0,
        "queryCoverage": 80.0,
        "subjectCoverage": 50.0,
        "evalue": 1e-5,
        "bitScore": 56.0,
        "description": None,
        "exact": False,
    }


def test_job_recovers_after_failure_and_does_not_repeat_success(draft, monkeypatch):
    launches, requested = [], []
    monkeypatch.setattr(jobs, "_spawn", lambda *args: launches.append(args))
    failed = {"P07550"}

    def remote(identifier, sequence):
        requested.append(identifier)
        if identifier in failed:
            raise TimeoutError("read timed out")
        return service.result(service.Status.EXACT_MATCH, "mock", accession=identifier)

    monkeypatch.setattr(service, "lookup", remote)
    jobs.start(draft, "lookup", {"p07550": "P07550", "custom": "P07551"})
    assert jobs.job_of(draft)["state"] == "queued"
    jobs.process(draft)
    assert jobs.results(draft)["p07550"]["status"] == service.Status.SERVICE_ERROR
    failed.clear()
    jobs.retry(draft)
    jobs.process(draft)
    assert requested == ["P07550", "P07551", "P07550"]
    assert len(launches) == 2
    assert jobs.results(draft)["p07550"]["status"] == service.Status.EXACT_MATCH


def test_explicit_job_reuses_cache_across_identical_sequences_and_expires(draft, monkeypatch):
    monkeypatch.setattr(jobs, "_spawn", lambda *args: None)
    calls = []

    def exact(sequence, *, authorized):
        assert authorized
        calls.append(sequence)
        return service.result(service.Status.NOT_FOUND, "mock", release="first")

    monkeypatch.setattr(service, "exact", exact)
    with pytest.raises(PermissionError):
        jobs.start(draft, "exact", {"custom": ""})
    jobs.start(draft, "exact", {"p07550": "", "custom": ""}, authorized=True)
    jobs.process(draft)
    assert calls == ["ACD"]
    assert len(jobs.results(draft)) == 2
    cached = next(uniprot_import.cache_directory().glob("identification/*/*.json"))
    expired = time.time() - jobs.CACHE_TTL - 10
    os.utime(cached, (expired, expired))
    jobs.start(draft, "exact", {"custom": ""}, authorized=True)
    jobs.process(draft)
    assert calls == ["ACD", "ACD"]


def test_cancelled_blast_can_resume_with_its_remote_job_id(draft, monkeypatch):
    monkeypatch.setattr(jobs, "_spawn", lambda *args: None)
    submitted = []

    def submit(sequence, email, *, authorized):
        assert authorized
        assert email == "author@example.org"
        submitted.append(sequence)
        jobs.cancel(draft)
        return "ncbiblast-test"

    monkeypatch.setattr(service, "submit_blast", submit)
    monkeypatch.setattr(service, "blast_status", lambda job: "FINISHED")
    monkeypatch.setattr(
        service,
        "blast_result",
        lambda job, length: service.result(
            service.Status.PARTIAL_MATCH,
            "mock",
            remoteJob=job,
        ),
    )
    jobs.start(draft, "blast", {"custom": ""}, authorized=True, email="author@example.org")
    jobs.process(draft, "author@example.org")
    assert jobs.job_of(draft)["state"] == "cancelled"
    assert jobs.job_of(draft)["remote"]
    assert "@" not in (draft / jobs.JOB).read_text()
    with pytest.raises(PermissionError):
        jobs.retry(draft, "author@example.org")
    jobs.retry(draft, "author@example.org", authorized=True)
    jobs.process(draft, "author@example.org")
    assert submitted == ["ACD"]
    assert jobs.results(draft)["custom"]["remoteJob"] == "ncbiblast-test"


def test_detached_worker_skips_unrecognized_id_without_network(draft):
    jobs.start(draft, "lookup", {"custom": ""})
    deadline = time.monotonic() + 10
    while jobs.active(draft) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert jobs.job_of(draft)["state"] == "finished"
    assert jobs.results(draft)["custom"]["status"] == service.Status.UNRESOLVED


def test_lookup_distinguishes_missing_from_service_error(monkeypatch):
    def get(url):
        raise HTTPError(url, 404, "missing", {}, None)

    monkeypatch.setattr(uniprot_import, "request", get)
    assert service.lookup("P07550", "ACD")["status"] == service.Status.NOT_FOUND


def test_versioned_archive_accession_requires_current_record_verification(monkeypatch):
    monkeypatch.setattr(
        uniprot_import,
        "request",
        lambda url: (
            b'{"results":[{"uniParcId":"UPI123","sequence":{"value":"ACD"},'
            b'"uniProtKBAccessions":["Q9BT38.1"]}]}',
            {},
        ),
    )
    evidence = service.exact("ACD", authorized=True)
    assert evidence["status"] == service.Status.AMBIGUOUS
    assert evidence["accession"] is None
    assert evidence["candidates"][0]["accession"] == "Q9BT38"
    assert evidence["candidates"][0]["archiveReferences"] == ["Q9BT38.1"]
    assert not evidence["candidates"][0]["verified"]


def test_throttled_read_retries_after_provider_delay(monkeypatch):
    from io import BytesIO

    requests, waits = [], []

    class Response(BytesIO):
        headers = {"X-UniProt-Release": "2026_04"}

    def open_url(request, timeout):
        requests.append(request.full_url)
        if len(requests) == 1:
            raise HTTPError(request.full_url, 429, "wait", {"Retry-After": "2"}, None)
        return Response(b"{}")

    monkeypatch.setattr(uniprot_import.urllib.request, "urlopen", open_url)
    monkeypatch.setattr(uniprot_import.time, "sleep", waits.append)
    assert uniprot_import.request("https://rest.uniprot.org/") == (
        b"{}",
        {"x-uniprot-release": "2026_04"},
    )
    assert len(requests) == 2
    assert waits == [2]


def test_cancel_before_worker_prevents_submission(draft, monkeypatch):
    monkeypatch.setattr(jobs, "_spawn", lambda *_: None)
    monkeypatch.setattr(service, "search", lambda *_: pytest.fail("cancelled"))
    jobs.start(draft, "exact", {"custom": ""}, authorized=True)
    jobs.cancel(draft)
    jobs.process(draft)
    assert jobs.job_of(draft)["state"] == "cancelled"
    with pytest.raises(PermissionError):
        jobs.retry(draft)


def test_changed_draft_blocks_previously_authorized_job(draft, monkeypatch):
    monkeypatch.setattr(jobs, "_spawn", lambda *_: None)
    monkeypatch.setattr(service, "search", lambda *_: pytest.fail("stale consent"))
    jobs.start(draft, "exact", {"custom": ""}, authorized=True)
    path = draft / "preparation.json"
    path.write_bytes(path.read_bytes().replace(b"ACD", b"AAA"))
    with pytest.raises(PermissionError, match="changed"):
        jobs.process(draft)


def test_cancel_between_http_attempts_stops_retries(monkeypatch):
    calls = []

    def unavailable(request, **kwargs):
        calls.append(request)
        raise TimeoutError

    monkeypatch.setattr(uniprot_import.urllib.request, "urlopen", unavailable)
    monkeypatch.setattr(uniprot_import.time, "sleep", lambda _: None)
    with uniprot_import.stop_requests_when(lambda: bool(calls)):
        with pytest.raises(InterruptedError):
            uniprot_import.request("https://example.invalid/")
    assert len(calls) == 1


def test_blast_requires_permission_and_sends_only_query_fields(monkeypatch):
    sent = []

    def capture(url, data):
        sent.append(parse_qs(data.decode()))
        return b"ncbiblast-test", {}

    monkeypatch.setattr(uniprot_import, "request", capture)
    with pytest.raises(PermissionError):
        service.submit_blast("ACD", "author@example.org", authorized=False)
    assert not sent
    service.submit_blast("ACD", "author@example.org", authorized=True)
    assert sent[0]["sequence"] == ["ACD"]
    assert sent[0]["email"] == ["author@example.org"]
    assert set(sent[0]) == {*service.BLAST_PARAMETERS, "sequence", "email"}


def _archive_request(accessions, sequence="ACD", link=""):
    return (
        json.dumps({"results": [{
            "uniParcId": "UPI123", "sequence": {"value": sequence},
            "uniProtKBAccessions": accessions,
        }]}).encode(),
        {"link": link},
    )


def _live_record(accession, sequence="ACD", reviewed=True, organism="Homo sapiens"):
    return {
        "primaryAccession": accession,
        "sequence": {"value": sequence},
        "entryType": (
            "UniProtKB reviewed (Swiss-Prot)" if reviewed
            else "UniProtKB unreviewed (TrEMBL)"
        ),
        "proteinDescription": {"recommendedName": {"fullName": {"value": "Example protein"}}},
        "organism": {"scientificName": organism},
    }


def test_unique_current_exact_match_is_selected_without_researcher_intervention(monkeypatch):
    monkeypatch.setattr(uniprot_import, "request", lambda url: _archive_request(["P07550"]))
    monkeypatch.setattr(
        uniprot_import, "identification_record",
        lambda identifier: (_live_record("P07550"), "2026_04"),
    )
    found = service.exact("ACD", authorized=True)
    assert found["status"] == service.Status.EXACT_MATCH
    assert found["accession"] == "P07550"
    assert found["selectionMethod"] == "unique-current-exact"
    assert found["candidates"][0]["verified"] is True


def test_archival_candidate_with_changed_current_sequence_is_not_accepted(monkeypatch):
    monkeypatch.setattr(uniprot_import, "request", lambda url: _archive_request(["P07550"]))
    monkeypatch.setattr(
        uniprot_import, "identification_record",
        lambda identifier: (_live_record("P07550", sequence="ACA"), "2026_04"),
    )
    found = service.exact("ACD", authorized=True)
    assert found["status"] == service.Status.UNRESOLVED
    assert found["accession"] is None
    assert not found["candidates"][0]["verified"]


def test_two_live_exact_candidates_remain_ambiguous_even_if_one_is_reviewed(monkeypatch):
    monkeypatch.setattr(
        uniprot_import, "request", lambda url: _archive_request(["Q9BT38", "P07550"])
    )
    monkeypatch.setattr(
        uniprot_import, "identification_record",
        lambda identifier: (_live_record(identifier, reviewed=identifier == "P07550"), "2026_04"),
    )
    found = service.exact("ACD", authorized=True)
    assert found["status"] == service.Status.AMBIGUOUS
    assert found["accession"] is None
    assert [c["accession"] for c in found["candidates"]] == ["P07550", "Q9BT38"]


def test_partial_provider_results_never_auto_select_candidate(monkeypatch):
    monkeypatch.setattr(
        uniprot_import, "request",
        lambda url: _archive_request(["P07550"], link='<https://example.org>; rel="next"'),
    )
    monkeypatch.setattr(
        uniprot_import, "identification_record",
        lambda identifier: (_live_record(identifier), "2026_04"),
    )
    found = service.exact("ACD", authorized=True)
    assert found["status"] == service.Status.AMBIGUOUS
    assert found["accession"] is None
    assert found["verificationComplete"] is False


def test_historical_exact_flag_cannot_be_confirmed_as_live_identity(draft):
    found = jobs.results(draft)
    found["custom"] = {
        "status": service.Status.AMBIGUOUS,
        "provider": "UniParc",
        "candidates": [{"accession": "P07550", "exact": True}],
    }
    fasta.write(draft / jobs.EVIDENCE, found)
    with pytest.raises(ValueError, match="live UniProtKB"):
        jobs.select_candidate(draft, "custom", "P07550")


def test_confirmed_current_exact_candidate_is_persisted(draft):
    found = jobs.results(draft)
    found["custom"] = {
        "status": service.Status.AMBIGUOUS,
        "provider": "UniParc + UniProtKB",
        "candidates": [
            {"accession": "P07550", "exact": True, "verified": True,
             "verifiedAccession": "P07550", "verificationStatus": "Current exact match"},
        ],
    }
    fasta.write(draft / jobs.EVIDENCE, found)
    jobs.select_candidate(draft, "custom", "P07550")
    assert jobs.results(draft)["custom"]["accession"] == "P07550"
    assert jobs.results(draft)["custom"]["selectedByResearcher"] is True
