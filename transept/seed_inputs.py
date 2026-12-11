"""Prepare exact, reversible sequence and structure inputs for external aligners."""

from __future__ import annotations

import math
import re
from io import StringIO
from pathlib import Path

from Bio.PDB import PDBIO, MMCIFParser, PDBParser
from Bio.PDB.Chain import Chain
from Bio.PDB.Residue import Residue

from transept import content_cache, datasets, structure_mapping, structure_preparation
from transept import fasta_preparation as fasta


def structure_problem(root: Path, proteins: dict, document: dict) -> str:
    for key, protein in proteins.items():
        selection = document["selected"].get(key)
        if selection is None:
            return f"No accepted structure for {key}."
        item = document["candidates"][key][selection["candidate"]]
        choice = item["choices"][selection["chain"]]
        if item["sequenceSha256"] != protein["sha256"] or not choice["status"] == "Exact match":
            return f"{key} lacks complete, exact structural coverage."
        if not structure_preparation.candidate_current(root, item):
            return f"The accepted structure or mapping for {key} changed."
    return ""


def _backbone(source: Path, choice: dict, target: Path) -> None:
    parser = (
        PDBParser(QUIET=True, PERMISSIVE=False)
        if source.suffix == ".pdb"
        else MMCIFParser(QUIET=True)
    )
    structure = parser.get_structure("source", StringIO(source.read_text()))
    (model,) = [m for m in structure if str(m.serial_num or m.id + 1) == choice["model"]]
    chain = model[choice["chain"]]
    residues = {
        (r.id[1], r.id[2].strip()): r for r in chain if r.resname in structure_mapping.MODIFIED
    }
    normalized = Chain("A")
    for row in choice["residues"]:
        original = residues[row["number"], row["insertion"]]
        if original.resname != row["name"]:
            raise ValueError("The accepted model does not match the residue mapping.")
        residue = Residue(
            (" ", row["position"], " "), structure_mapping.CANONICAL[row["residue"]], ""
        )
        for name in ("N", "CA", "C", "O"):
            if name not in original:
                raise ValueError(f"Missing backbone atom {name} at residue {row['position']}.")
            atom = original[name]
            alternatives = atom.disordered_get_list() if atom.is_disordered() else [atom]
            matching = [a for a in alternatives if a.altloc.strip() in {"", row["altloc"]}]
            if not matching:
                raise ValueError(
                    f"No consistent backbone alternate location at residue {row['position']}."
                )
            atom = max(matching, key=lambda a: a.altloc.strip() == row["altloc"]).copy()
            if not all(math.isfinite(value) and len(f"{value:8.3f}") == 8 for value in atom.coord):
                raise ValueError("Invalid backbone coordinates for PDB export.")
            if name == "CA" and list(map(float, atom.coord)) != row["xyz"]:
                raise ValueError(
                    "The accepted C-alpha coordinates do not match the selected model."
                )
            atom.set_altloc(" ")
            atom.disordered_flag = 0
            residue.add(atom)
        normalized.add(residue)
    writer = PDBIO()
    writer.set_structure(normalized)
    writer.save(str(target))


def prepare(work: Path, root: Path, proteins: dict, document: dict, tool: str) -> dict[str, str]:
    aliases = {f"P{index:07d}": key for index, key in enumerate(proteins, 1)}
    (work / "input.fasta").write_text(
        "".join(
            f">{alias}\n{proteins[key]['sequence'].upper()}\n" for alias, key in aliases.items()
        ),
        encoding="ascii",
    )
    evidence = {"aliases": aliases, "structures": {}}
    if document:
        if problem := structure_problem(root, proteins, document):
            raise ValueError(problem)
        (work / "structures").mkdir()
        for alias, key in aliases.items():
            selected = document["selected"][key]
            source = root / "structures" / "candidates" / selected["candidate"]
            mapping = fasta.read(source / "mapping.json")
            choice = mapping["choices"][selected["chain"]]
            rows = choice["residues"]
            sequence = proteins[key]["sequence"].upper()
            if (
                mapping["protein"] != key
                or mapping["sequenceSha256"] != proteins[key]["sha256"]
                or [row["position"] for row in rows] != list(range(1, len(sequence) + 1))
                or "".join(row["residue"] for row in rows) != sequence
                or not all(math.isfinite(value) for row in rows for value in row["xyz"])
            ):
                raise ValueError(f"Structural residue mapping does not match {key}.")
            target = work / "structures" / f"{alias}.pdb"
            if tool in {"foldmason", "mustang"}:
                _backbone(source / f"original{mapping['suffix']}", choice, target)
            else:
                target.write_text(structure_mapping.normalized(choice), encoding="ascii")
            evidence["structures"][alias] = {
                "sourceSha256": mapping["structureSha256"],
                "mappingSha256": content_cache.file_digest(source / "mapping.json"),
                "inputSha256": content_cache.file_digest(target),
                "model": choice["model"],
                "chain": choice["chain"],
            }
        (work / "chains.txt").write_text("".join(f"{alias}\n" for alias in aliases))
        (work / "structures.txt").write_text(
            "".join(f"structures/{alias}.pdb\n" for alias in aliases)
        )
    fasta.write(work / "inputs.json", evidence)
    return aliases


def normalize(raw: Path, target: Path, aliases: dict, proteins: dict, tool: str) -> int:
    text = raw.read_text(encoding="ascii")
    if tool == "usalign":
        text = text.split("\n# Lali=", 1)[0]
    rows = {}
    header = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(">"):
            token = line[1:].split(maxsplit=1)
            identifier = datasets.normalize_id(token[0]) if token else ""
            header = identifier.upper()
            if header not in aliases:
                raise ValueError(f"Unexpected output identifier {identifier!r}.")
            if header in rows:
                raise ValueError(f"Duplicate output identifier {identifier!r}.")
            rows[header] = []
        elif line:
            if header is None or not re.fullmatch(r"[A-Za-z.\-]+", line):
                raise ValueError("Invalid FASTA sequence data in aligner output.")
            rows[header].append(line.upper().replace(".", "-"))
    missing = [key for alias, key in aliases.items() if not rows.get(alias)]
    if missing:
        raise ValueError(f"Missing output rows: {', '.join(missing)}.")
    ordered = {key: "".join(rows[alias]) for alias, key in aliases.items()}
    target.write_text("".join(f">{key}\n{row}\n" for key, row in ordered.items()), encoding="ascii")
    originals = [
        datasets.Protein(key, item["sequence"].upper(), "") for key, item in proteins.items()
    ]
    if problem := datasets.seed_problem(target, originals):
        raise ValueError(problem)
    return len(next(iter(ordered.values())))
