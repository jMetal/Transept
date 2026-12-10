"""Import and save reviewed topology in the FASTA draft, ahead of structural preparation."""

from __future__ import annotations

import csv
import io
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from transept import content_cache, datasets, identification_jobs
from transept import fasta_preparation as preparation
from transept import topology_jobs as jobs
from transept import topology_predictions as predictions

SUMMARY_FIELDS = (
    "proteinId",
    "uniprotAccession",
    "length",
    "classification",
    "tmSegments",
    "tmResidues",
    "tmPercent",
    "signalPeptide",
    "insideResidues",
    "outsideResidues",
    "compatibility",
    "cached",
)
SEGMENT_FIELDS = (
    "proteinId",
    "segment",
    "start",
    "end",
    "length",
    "orientation",
    "predictor",
    "version",
    "mode",
)


def import_file(
    root: Path,
    data: bytes,
    reports: dict[str, bytes] | None = None,
    *,
    version: str = "",
    justification: str = "",
) -> None:
    """Preserve an upload and merge sequence-checked records into the current draft."""
    with jobs.locked(root, selection=True):
        manifest, proteins, fasta = jobs.selected(root)
        job = {"datasetId": manifest["datasetId"], "jobId": str(uuid4())}
        imports = jobs.topology_dir(root) / "uploads"
        imports.mkdir(exist_ok=True)
        directory = imports / job["jobId"]
        source = {
            "predictor": "Researcher annotation" if justification else "DeepTMHMM (reported)",
            "version": version.strip() or None,
            "mode": "corrected annotation" if justification else "upload",
            "justification": justification.strip() or None,
            "importedAt": jobs.now(),
            "originJobId": job["jobId"],
            "originDatasetId": job["datasetId"],
            "rawSha256": jobs.digest(data),
            "nativeFile": str(directory / "predicted_topologies.3line"),
        }
        try:
            parsed = predictions.parse(data, predictions.upload_aliases(proteins))
        except ValueError as error:
            _archive_upload(
                imports,
                directory,
                data,
                reports or {},
                {
                    **job,
                    "source": source,
                    "inputSha256": jobs.digest(fasta),
                    "error": str(error),
                },
            )
            raise
        identity = identification_jobs.results(root)
        records = {
            key: jobs.evidence(
                job,
                proteins[key],
                key,
                {
                    "prediction": asdict(prediction),
                    "source": source,
                },
                identity,
                cached=False,
                annotation=bool(justification),
            )
            for key, prediction in parsed.items()
        }
        _archive_upload(
            imports,
            directory,
            data,
            reports or {},
            {
                **job,
                "source": source,
                "inputSha256": jobs.digest(fasta),
                "missing": [key for key in proteins if key not in parsed],
                "results": records,
            },
        )
        preparation.write(jobs.topology_dir(root) / jobs.RESULTS, {**jobs.results(root), **records})


def _archive_upload(parent: Path, target: Path, data: bytes, reports: dict, metadata: dict) -> None:
    with TemporaryDirectory(dir=parent) as temporary:
        partial = Path(temporary) / target.name
        partial.mkdir()
        (partial / "predicted_topologies.3line").write_bytes(data)
        if reports:
            attachments = partial / "reports"
            attachments.mkdir()
            for filename, contents in reports.items():
                if not filename or Path(filename).name != filename or filename in {".", ".."}:
                    raise ValueError("Invalid prediction report filename.")
                (attachments / filename).write_bytes(contents)
        preparation.write(partial / "metadata.json", metadata)
        partial.rename(target)


def _csv(fields: tuple[str, ...], rows) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def summary(proteins: dict, records: dict, identity: dict) -> list[dict]:
    return [
        {
            **records.get(key, {}),
            "proteinId": key,
            "length": len(protein["sequence"]),
            "uniprotAccession": identity.get(key, {}).get("accession"),
            "compatibility": records.get(key, {}).get("compatibility", "pending"),
            "tmSegments": len(records[key]["segments"]) if key in records else None,
        }
        for key, protein in proteins.items()
    ]


def segment_report(proteins: dict, records: dict) -> str:
    return _csv(
        SEGMENT_FIELDS,
        (
            {**record["source"], **segment, "proteinId": key}
            for key in proteins
            if (record := records.get(key))
            for segment in record["segments"]
        ),
    )


def compatible(proteins: dict, records: dict) -> bool:
    return len(proteins) >= 2 and all(
        records.get(key, {}).get("validatedTopology")
        and records[key]["sequenceSha256"] == protein["sha256"]
        for key, protein in proteins.items()
    )


def saved(root: Path) -> Path | None:
    """Find the current saved bundle for the same selected FASTA and prediction evidence."""
    folder = jobs.topology_dir(root)
    pointer = folder / "metadata.json"
    if not pointer.exists():
        return None
    record = preparation.read(pointer)
    if record["selectionSha256"] != content_cache.file_digest(root / "selection.json"):
        if record.get("inputSha256") != jobs.digest(jobs.selected(root)[2]):
            return None
    if record["resultsSha256"] != content_cache.file_digest(folder / jobs.RESULTS):
        return None
    directory = folder / "validated" / record["bundleId"]
    if not directory.is_dir():
        return None
    manifest = preparation.read(root / "preparation.json")
    evidence = preparation.read(directory / "metadata.json")
    path = datasets.topology_file(directory, evidence.get("datasetName", manifest["name"]))
    if content_cache.file_digest(path) != evidence.get("topologySha256"):
        return None
    return directory


def file_in(bundle: Path, name: str) -> Path:
    """Locate the original saved filename after an editable revision is renamed."""
    evidence = preparation.read(bundle / "metadata.json")
    return datasets.topology_file(bundle, evidence.get("datasetName", name))


def save(root: Path) -> Path:
    """Publish a revision atomically inside the draft, using the future dataset layout."""
    with jobs.locked(root, selection=True):
        if current := saved(root):
            return current
        manifest, proteins, fasta = jobs.selected(root)
        records = jobs.results(root)
        if not compatible(proteins, records):
            raise ValueError("Resolve or explicitly exclude every pending or incompatible protein.")
        for key, protein in proteins.items():
            _verify_export(key, protein, records[key])
        folder = jobs.topology_dir(root)
        parent = folder / "validated"
        parent.mkdir(exist_ok=True)
        target = parent / str(uuid4())
        record = {
            "format": 1,
            "bundleId": target.name,
            "datasetName": manifest["name"],
            "datasetId": manifest["datasetId"],
            "inputSha256": jobs.digest(fasta),
            "savedAt": jobs.now(),
            "selectionSha256": content_cache.file_digest(root / "selection.json"),
            "resultsSha256": content_cache.file_digest(folder / jobs.RESULTS),
            "topology": "validated",
            "structures": "pending",
        }
        with TemporaryDirectory(dir=parent) as building:
            partial = Path(building) / target.name
            partial.mkdir()
            _write_bundle(
                partial,
                manifest["name"],
                proteins,
                records,
                fasta,
                identification_jobs.results(root),
                record,
            )
            partial.rename(target)
        preparation.write(folder / "metadata.json", record)
        return target


def _verify_export(key: str, protein: dict, record: dict) -> None:
    sequence = protein["sequence"].upper()
    raw = record["originalTopology"]
    prediction = predictions.Prediction(key, record["classification"], sequence, raw)
    checked = predictions.evaluate(prediction, sequence)
    if (
        not record.get("sequenceVerified")
        or not checked["validatedTopology"]
        or checked["validatedTopology"] != record["validatedTopology"]
        or jobs.digest(sequence.encode("ascii")) != record["sequenceSha256"]
    ):
        raise ValueError(f"{key}: prediction evidence no longer matches the original sequence.")


def _write_bundle(
    directory: Path,
    name: str,
    proteins: dict,
    records: dict,
    fasta: bytes,
    identity: dict,
    record: dict,
) -> None:
    topology = datasets.topology_file(directory, name)
    topology.parent.mkdir(parents=True)
    topology.write_text(
        "".join(
            f">{key} | {records[key]['classification']}\n{protein['sequence'].upper()}\n"
            f"{records[key]['validatedTopology']}\n"
            for key, protein in proteins.items()
        ),
        encoding="ascii",
    )
    (directory / "topology_input.fasta").write_bytes(fasta)
    (directory / "topology_summary.csv").write_text(
        _csv(SUMMARY_FIELDS, summary(proteins, records, identity)), encoding="utf-8"
    )
    (directory / "tm_segments.csv").write_text(segment_report(proteins, records), encoding="utf-8")
    preparation.write(
        directory / "metadata.json",
        {
            **record,
            "topologySha256": content_cache.file_digest(topology),
            "proteins": {
                key: {**records[key], "uniprotAccession": identity.get(key, {}).get("accession")}
                for key in proteins
            },
        },
    )
