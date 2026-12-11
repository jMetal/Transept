"""Engine-backed evaluation and optional repair previews for saved alignments."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from transept import baselines, content_cache, datasets, reference_scores, repair
from transept import fasta_preparation as fasta

OBJECTIVES = ("SOPwTP", "lDDT")
REFERENCE_FIELDS = {
    "pair_precision": "Pair precision",
    "pair_recall": "Pair recall",
    "pair_f1": "Pair F1",
    "tm_pair_f1": "TM-pair F1",
    "tm_gap_count": "TM gaps",
    "tm_gap_rate": "TM-gap rate",
}


def evaluate(
    jar: str,
    base: str,
    name: str,
    folder: Path,
    alignment: Path,
    *,
    schedule: bool = True,
) -> dict:
    paths = [*baselines._dataset_files(base, name), alignment]
    core = baselines.jar_fingerprint(jar)

    def identity():
        return content_cache.fingerprint("external-seed-objectives", [core], paths)

    key = identity()
    report = folder / f"{key}.csv"
    if schedule:
        content_cache.compute_report(
            report,
            lambda output: [
                *baselines.command(jar, base, name, "VERIFIED", output),
                "--alignments",
                str(alignment),
            ],
            baselines.TIMEOUT_SECONDS,
            lambda: key == identity(),
        )
    result = _metrics(report, {key: key for key in OBJECTIVES})
    if reference_scores.has_reference(base, name):
        result.update(_reference(jar, base, name, folder, alignment, schedule))
    return result


def _metrics(report: Path, fields: dict[str, str]) -> dict:
    if not report.is_file():
        return {}
    values = pd.read_csv(report)
    passed = values.loc[values["status"] == "ok"]
    if passed.empty:
        return {}
    return {label: passed.iloc[0][key] for key, label in fields.items() if key in passed.columns}


def _reference(jar, base, name, folder, alignment, schedule) -> dict:
    files = [datasets.reference_file(base, name), datasets.topology_file(base, name), alignment]

    def identity():
        return content_cache.fingerprint(
            "external-seed-reference", [baselines.jar_fingerprint(jar)], files
        )

    key = identity()
    report = folder / f"{key}.csv"
    if schedule:
        content_cache.compute_report(
            report,
            lambda output: reference_scores.command(
                jar,
                base,
                name,
                alignment.parent,
                alignment.name,
                output,
            ),
            reference_scores.TIMEOUT_SECONDS,
            lambda: key == identity(),
        )
    return _metrics(report, REFERENCE_FIELDS)


def repair_report(jar: str, base: str, name: str, folder: Path, alignment: Path) -> Path:
    files = [*baselines._dataset_files(base, name), datasets.reference_file(base, name), alignment]
    key = content_cache.fingerprint("external-seed-repair", [baselines.jar_fingerprint(jar)], files)
    return folder / key / "preview.json"


def repair_preview(jar: str, base: str, name: str, folder: Path, alignment: Path) -> Path:
    """Save a separate core repair with its inputs, output, and before/after scores."""
    topology = datasets.topology_file(base, name)
    core = baselines.jar_fingerprint(jar)
    evidence = repair_report(jar, base, name, folder, alignment)
    destination = evidence.parent
    key = destination.name
    folder.mkdir(parents=True, exist_ok=True)
    if evidence.is_file():
        record = fasta.read(evidence)
        if (
            content_cache.file_digest(destination / record["repairedFile"])
            == record["repairedSha256"]
        ):
            return evidence
        raise ValueError("The saved repair preview changed. Inspect its provenance files.")
    with TemporaryDirectory(dir=folder) as temporary:
        stage = Path(temporary) / key
        stage.mkdir()
        preview = repair.repair(jar, topology, alignment, stage)
        if evidence != repair_report(jar, base, name, folder, alignment):
            raise ValueError("The alignment or topology changed during repair.")
        before = evaluate(jar, base, name, folder, alignment)
        after = evaluate(jar, base, name, folder, preview.repaired)
        if evidence != repair_report(jar, base, name, folder, alignment):
            raise ValueError("The alignment or topology changed during evaluation.")
        record = {
            "coreSha256": core,
            "topologySha256": content_cache.file_digest(topology),
            "originalSha256": content_cache.file_digest(alignment),
            "repairedSha256": content_cache.file_digest(preview.repaired),
            "repairedFile": preview.repaired.name,
            "configuration": "Transept-core repair defaults",
            "movedRuns": preview.moved_runs,
            "before": _json_numbers(before),
            "after": _json_numbers(after),
        }
        fasta.write(stage / "preview.json", record)
        try:
            stage.rename(destination)
        except OSError:
            if not evidence.is_file():
                raise
    return evidence


def _json_numbers(values: dict) -> dict:
    return {key: float(value) for key, value in values.items() if pd.notna(value)}
