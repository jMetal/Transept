"""Sequence correspondence, topology compatibility and residue coordinates."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from itertools import groupby

from transept import datasets
from transept.fasta_preparation import AMINO_ACIDS

COMPATIBLE = frozenset("MIOS")
CLASS_LABELS = {
    "TM": {"M"},
    "SP+TM": {"M", "S"},
    "SP": {"S"},
    "GLOB": set(),
}


@dataclass(frozen=True, slots=True)
class Prediction:
    identifier: str
    classification: str | None
    sequence: str
    topology: str


def parse(data: bytes, aliases: dict[str, str]) -> dict[str, Prediction]:
    """Read native records and resolve only identifiers belonging to the given input."""
    lines = [line.strip() for line in data.decode("utf-8-sig").splitlines() if line.strip()]
    if not lines or len(lines) % 3:
        raise ValueError("Expected three non-empty lines per topology record.")
    found = {}
    for index in range(0, len(lines), 3):
        header, sequence, topology = lines[index : index + 3]
        if not header.startswith(">") or sequence.startswith(">") or topology.startswith(">"):
            raise ValueError(f"Malformed three-line record at non-empty line {index + 1}.")
        label, classification = _header(header[1:].strip())
        if not label.strip() or label.startswith(">"):
            raise ValueError(f"Invalid topology identifier at non-empty line {index + 1}.")
        identifier = aliases.get(label.strip())
        if identifier is None:
            raise ValueError(f"Unexpected topology identifier {label.strip()!r}.")
        if identifier in found:
            raise ValueError(f"Duplicate topology identifier {identifier!r}.")
        if not sequence.isascii() or set(sequence.upper()) - AMINO_ACIDS:
            raise ValueError(f"{identifier}: invalid or gapped amino acid sequence.")
        found[identifier] = Prediction(
            identifier, classification.strip() or None, sequence.upper(), topology
        )
    return found


def _header(header: str) -> tuple[str, str]:
    # Native output uses a spaced pipe even for UniProt headers that contain unspaced pipes.
    label, delimiter, classification = header.rpartition(" |")
    if delimiter:
        return label.strip(), classification.strip()
    if header.startswith(("sp|", "tr|")):
        return header, ""
    label, _, classification = header.partition("|")
    return label.strip(), classification.strip()


def upload_aliases(proteins: dict[str, dict]) -> dict[str, str]:
    """Allow unambiguous original FASTA IDs in addition to internal identifiers."""
    candidates: dict[str, set[str]] = {}
    for key, protein in proteins.items():
        for alias in (
            key,
            protein["header"].strip(),
            protein["original_id"],
            datasets.normalize_id(protein["original_id"]),
        ):
            candidates.setdefault(alias, set()).add(key)
    return {alias: next(iter(keys)) for alias, keys in candidates.items() if len(keys) == 1}


def runs(topology: str):
    """Yield (label, first, last) with one-based inclusive coordinates."""
    start = 1
    for label, run in groupby(topology):
        length = sum(1 for _ in run)
        yield label, start, start + length - 1
        start += length


def tm_segments(topology: str) -> list[dict]:
    segments = []
    for number, (_, start, end) in enumerate((run for run in runs(topology) if run[0] == "M"), 1):
        before = topology[start - 2] if start > 1 else None
        after = topology[end] if end < len(topology) else None
        orientation = {("I", "O"): "inside to outside", ("O", "I"): "outside to inside"}
        segments.append(
            {
                "segment": f"TM{number}",
                "start": start,
                "end": end,
                "length": end - start + 1,
                "orientation": orientation.get((before, after)),
            }
        )
    return segments


def _compatibility(topology: str, classification: str | None) -> tuple[str, list[str]]:
    labels = set(topology)
    unsupported = labels - COMPATIBLE
    if unsupported or classification == "BETA":
        labels_text = ", ".join(sorted(map(repr, unsupported)))
        warnings = [f"Unsupported topology labels: {labels_text}."] if unsupported else []
        if "B" in labels or classification == "BETA":
            warnings.append("Beta-barrel topology requires researcher review.")
        if "P" in labels:
            warnings.append("Periplasmic topology has no approved mapping.")
        if classification == "BETA" and ("B" not in labels or "M" in labels):
            warnings.append("BETA classification is inconsistent with the topology.")
        return "unsupported", warnings
    if classification not in CLASS_LABELS:
        return "unsupported", [f"Missing or unsupported classification: {classification!r}."]
    if labels & {"M", "S"} != CLASS_LABELS[classification]:
        return "invalid", ["Classification is inconsistent with the topology labels."]
    if "S" in labels and not re.fullmatch(r"S+[IMO]*", topology):
        return "invalid", ["Signal peptide labels must form a single N-terminal segment."]
    if "M" not in labels:
        return "unsupported", ["No predicted transmembrane helix."]
    return "compatible", []


def evaluate(prediction: Prediction, sequence: str, *, annotation: bool = False) -> dict:
    """Validate sequence before interpreting residue topology or reporting coordinates."""
    raw = prediction.topology
    classification = prediction.classification
    if classification is None and annotation:
        classification = next(
            (kind for kind, labels in CLASS_LABELS.items() if labels == set(raw) & {"M", "S"}),
            None,
        )
    record = {
        "originalClassification": prediction.classification,
        "classification": classification,
        "originalTopology": raw,
        "validatedTopology": None,
        "length": len(sequence),
        "segments": [],
    }
    if len(raw) != len(prediction.sequence) or prediction.sequence != sequence:
        return {
            **record,
            "compatibility": "invalid",
            "sequenceVerified": False,
            "warnings": [
                "Prediction must match the original sequence and have one label per residue."
            ],
        }
    compatibility, warnings = _compatibility(raw, classification)
    counts = Counter(raw)
    return {
        **record,
        "compatibility": compatibility,
        "sequenceVerified": True,
        "warnings": warnings,
        "validatedTopology": raw if compatibility == "compatible" else None,
        "segments": tm_segments(raw),
        "tmResidues": counts["M"],
        "tmPercent": 100 * counts["M"] / len(sequence),
        "signalPeptide": bool(counts["S"]),
        "insideResidues": counts["I"],
        "outsideResidues": counts["O"],
    }
