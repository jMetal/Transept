"""Conservative sequence-to-coordinate verification for structural drafts."""

from __future__ import annotations

import io
import logging
import math
import re

from Bio.Data.PDBData import protein_letters_3to1, protein_letters_3to1_extended
from Bio.PDB import MMCIFParser, PDBParser
from Bio.PDB.MMCIF2Dict import MMCIF2Dict

STANDARD = {**protein_letters_3to1, "SEC": "U", "PYL": "O"}
CANONICAL = {letter: name for name, letter in STANDARD.items()}
MODIFIED = {**protein_letters_3to1_extended, **STANDARD}


def structural_coverage(item: dict) -> float | None:
    """Read per-protein mapping coverage, including the historical JSON alias."""
    if "coverage" not in item:
        return item.get("structuralCoverage")
    if "structuralCoverage" in item and item["coverage"] != item["structuralCoverage"]:
        logging.getLogger(__name__).warning(
            "Conflicting coverage and structuralCoverage for %s. Using coverage.",
            item.get("protein", "unknown protein"),
        )
    return item["coverage"]


def exact_positions(sequence: str, observed: str) -> list[int]:
    """An exact ordered embedding is unique iff its earliest and latest positions agree."""
    earliest = _embedding(sequence, observed)
    latest = [len(sequence) + 1 - i for i in reversed(_embedding(sequence[::-1], observed[::-1]))]
    if earliest != latest:
        raise ValueError("Ambiguous residue correspondence.")
    return earliest


def _embedding(sequence: str, observed: str) -> list[int]:
    positions = []
    end = 0
    for residue in observed:
        end = sequence.find(residue, end) + 1
        if end == 0:
            raise ValueError("Sequence mismatch or unmatched structural residues.")
        positions.append(end)
    return positions


def _deposited(text: str, cif: bool) -> dict:
    if not cif:
        chains = {}
        for line in text.splitlines():
            if line.startswith("SEQRES") and len(line) >= 20:
                chains.setdefault(line[11], []).extend(line[19:].split())
        return {key: "".join(MODIFIED.get(v, "X") for v in names) for key, names in chains.items()}
    fields = MMCIF2Dict(io.StringIO(text))
    sequences = {
        key: re.sub(r"\s+", "", value).upper()
        for key, value in zip(
            fields.get("_entity_poly.entity_id", []),
            fields.get("_entity_poly.pdbx_seq_one_letter_code_can", []),
        )
    }
    return {
        chain.strip(): sequences[entity]
        for entity, chains in zip(
            fields.get("_entity_poly.entity_id", []), fields.get("_entity_poly.pdbx_strand_id", [])
        )
        if entity in sequences
        for chain in chains.split(",")
    }


def _observed(chain) -> list[dict]:
    rows = []
    for residue in chain:
        if residue.is_disordered() == 2:
            raise ValueError("Alternative residue identities require review.")
        name = residue.resname
        letter = MODIFIED.get(name)
        if letter is None and residue.id[0] != " ":
            continue
        if "CA" not in residue:
            continue
        atom = residue["CA"]
        alternatives = atom.disordered_get_list() if atom.is_disordered() else [atom]
        atom = min(alternatives, key=lambda a: (-(a.occupancy or 0), a.altloc != " ", a.altloc))
        xyz = [float(value) for value in atom.coord]
        if not all(math.isfinite(value) for value in xyz):
            raise ValueError("Nonfinite C-alpha coordinates.")
        rows.append(
            {
                "number": residue.id[1],
                "insertion": residue.id[2].strip(),
                "altloc": atom.altloc.strip(),
                "name": name,
                "residue": letter or "X",
                "xyz": xyz,
                "bfactor": float(atom.bfactor),
            }
        )
    return rows


def inspect(
    data: bytes,
    suffix: str,
    sequence: str,
    topology: str,
    predicted: bool,
    *,
    expected: str | None = None,
) -> list[dict]:
    """Inspect each model/author chain independently and report rejected candidates."""
    text = data.decode("utf-8")
    cif = suffix in {".cif", ".mmcif"}
    deposited = _deposited(text, cif)
    provider_sequence = re.sub(r"\s+", "", expected).upper() if expected else None
    parser = MMCIFParser(QUIET=True) if cif else PDBParser(QUIET=True, PERMISSIVE=False)
    structure = parser.get_structure("candidate", io.StringIO(text))
    choices = []
    for model in structure:
        for chain in model:
            choice = {
                "model": str(model.serial_num or model.id + 1),
                "chain": chain.id,
                "depositedSequence": deposited.get(chain.id),
                "providerSequence": provider_sequence,
            }
            try:
                choice.update(_inspect_chain(chain, choice, sequence, topology, predicted))
            except ValueError as error:
                choice.update(status="Review required", warning=str(error))
            choices.append(choice)
    if not choices:
        raise ValueError("No structural models or chains found.")
    return choices


def _inspect_chain(chain, choice: dict, sequence: str, topology: str, predicted: bool) -> dict:
    rows = _observed(chain)
    if len(rows) < 2:
        raise ValueError("Fewer than two usable C-alpha atoms.")
    observed = "".join(row["residue"] for row in rows)
    if any(letter not in CANONICAL for letter in observed):
        raise ValueError("An observed residue has no supported amino acid identity.")
    polymer = choice["depositedSequence"] or choice["providerSequence"]
    if choice["depositedSequence"] and choice["providerSequence"]:
        exact_positions(choice["providerSequence"], choice["depositedSequence"])
    if polymer:
        polymer_positions = exact_positions(sequence, polymer)
        positions = [polymer_positions[i - 1] for i in exact_positions(polymer, observed)]
    else:
        positions = exact_positions(sequence, observed)
    if positions[-1] > 9999:
        raise ValueError("Mapped positions exceed normalized PDB residue-number capacity.")
    for index, (row, position) in enumerate(zip(rows, positions, strict=True)):
        row.update(
            position=position,
            index=index,
            aminoAcid=sequence[position - 1],
            topology=topology[position - 1],
        )
    mapped = set(positions)
    helices = [
        {
            "start": span.start() + 1,
            "end": span.end(),
            "mapped": sum(i in mapped for i in range(span.start() + 1, span.end() + 1)),
            "length": len(span[0]),
        }
        for span in re.finditer("M+", topology)
    ]
    return {
        "status": "Exact match" if len(rows) == len(sequence) else "Exact partial match",
        "identity": 1.0,
        "coverage": len(rows) / len(sequence),
        "tmCoverage": sum(row["topology"] == "M" for row in rows) / topology.count("M"),
        "helices": helices,
        "residues": rows,
        "observedSequence": observed,
        "confidence": confidence(rows) if predicted else None,
    }


def confidence(rows: list[dict]) -> dict | None:
    from statistics import mean, median

    values = [row["bfactor"] for row in rows]
    if not values or not all(0 <= value <= 100 for value in values):
        return None
    tm = [row["bfactor"] for row in rows if row["topology"] == "M"]
    outside = [row["bfactor"] for row in rows if row["topology"] != "M"]
    return {
        "mean": mean(values),
        "median": median(values),
        "tmMean": mean(tm) if tm else None,
        "nonTmMean": mean(outside) if outside else None,
        "fractions": {
            label: sum(start <= value < stop for value in values) / len(values)
            for label, start, stop in (
                ("very high", 90, 101),
                ("confident", 70, 90),
                ("low", 50, 70),
                ("very low", 0, 50),
            )
        },
    }


def normalized(choice: dict) -> str:
    """Write only verified Cα atoms, numbered by their 1-based FASTA positions."""
    lines = []
    for serial, row in enumerate(choice["residues"], 1):
        x, y, z = (f"{value:8.3f}" for value in row["xyz"])
        if max(map(len, (x, y, z))) != 8:
            raise ValueError("Coordinates exceed PDB field capacity.")
        name = CANONICAL[row["residue"]]
        bfactor = row["bfactor"]
        if not math.isfinite(bfactor) or len(f"{bfactor:6.2f}") != 6:
            raise ValueError("Invalid B-factor for normalized PDB.")
        lines.append(
            f"ATOM  {serial:5d}  CA  {name} A{row['position']:4d}    "
            f"{x}{y}{z}{1.0:6.2f}{bfactor:6.2f}           C\n"
        )
    return "".join(lines) + "END\n"
