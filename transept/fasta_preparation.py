"""Persistent sequence-first preparations under the existing dataset staging directory."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import UUID, uuid4

from transept import content_cache, dataset_builder, datasets, settings, uniprot_import
from transept.protein_identification import Status

AMINO_ACIDS = frozenset("ACDEFGHIKLMNPQRSTVWYBXZJOU")
IDENTIFIER_ADVICE = (
    "Whenever possible, use UniProt accessions as FASTA sequence identifiers. "
    "This makes identification and retrieval of corresponding AlphaFold DB models easier. "
    "Custom identifiers are also supported."
)


@dataclass(frozen=True, slots=True)
class Protein:
    header: str
    original_id: str
    internal_id: str
    sequence: str
    sha256: str
    uniprot_hint: str | None


@dataclass(frozen=True, slots=True)
class FastaCheck:
    proteins: tuple[Protein, ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...]


def _records(text: str):
    header, parts = None, []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith(">"):
            if header is not None:
                yield header, "".join(parts), None
            header, parts = raw[raw.index(">") + 1 :], []
        elif line:
            if header is None:
                yield "", "", f"Line {number} has sequence data before a FASTA header."
            else:
                parts.append(line)
    if header is not None:
        yield header, "".join(parts), None


def _protein(header: str, sequence: str) -> Protein:
    words = header.split()
    if not words:
        raise ValueError("A FASTA record has an empty header.")
    token = words[0]
    fields = token.split("|")
    if fields[0].lower() in ("sp", "tr") and (len(fields) != 3 or not fields[1] or not fields[2]):
        raise ValueError(f"{token}: malformed UniProt header.")
    identifier = datasets.normalize_id(token)
    internal = re.sub(r"[^a-z0-9_.-]+", "_", identifier).strip("._-")
    internal = re.sub(r"(?:\.(?:pdb|ent|cif|mmcif))+$", "", internal).strip("._-")
    if len(internal) > 100:
        suffix = hashlib.sha256(internal.encode("ascii")).hexdigest()[:12]
        internal = f"{internal[:87]}_{suffix}"
    if not internal:
        raise ValueError(f"{token}: identifier cannot be converted to a safe file name.")
    if not sequence:
        raise ValueError(f"{token}: empty sequence.")
    if set(sequence) & {"-", "."}:
        raise ValueError(f"{token}: gaps are invalid in unaligned FASTA.")
    residues = sequence.upper()
    invalid = set(residues) - AMINO_ACIDS
    if invalid or not sequence.isascii():
        raise ValueError(
            f"{token}: invalid amino acid characters {sorted(invalid or set(sequence))}."
        )
    digest = hashlib.sha256(residues.encode("ascii")).hexdigest()
    hint = fields[1] if fields[0].lower() in ("sp", "tr") else token
    return Protein(header, token, internal, sequence, digest, uniprot_import.recognize(hint))


def check_fasta(data: bytes) -> FastaCheck:
    """Validate protein FASTA and report duplicates without dropping valid records silently."""
    try:
        source = data.decode("utf-8-sig")
    except UnicodeError:
        return FastaCheck((), ("The FASTA file must be UTF-8 or ASCII.",), ())
    errors, proteins = [], []
    seen, internal = set(), set()
    sequences = defaultdict(list)
    for header, sequence, problem in _records(source):
        if problem:
            errors.append(problem)
            continue
        try:
            protein = _protein(header, sequence)
        except ValueError as error:
            errors.append(str(error))
            continue
        if protein.original_id in seen:
            errors.append(f"{protein.original_id}: duplicate identifier.")
        elif protein.internal_id in internal:
            errors.append(f"{protein.original_id}: identifier collision after normalization.")
        seen.add(protein.original_id)
        internal.add(protein.internal_id)
        proteins.append(protein)
        sequences[protein.sha256].append(protein.original_id)
    if len(internal) < 2:
        errors.append("At least two valid proteins with distinct identifiers are required.")
    warnings = tuple(
        f"Identical sequences with distinct identifiers: {', '.join(ids)}."
        for ids in sequences.values()
        if len(set(ids)) > 1
    )
    return FastaCheck(tuple(proteins), tuple(errors), warnings)


def workspace() -> Path:
    return settings.staging_root() / ".fasta-preparations"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, document: dict) -> None:
    """Atomically replace a preparation or job document."""
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(document, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def create(name: str, filename: str, data: bytes, identify: bool) -> Path:
    """Save immutable FASTA sources and assign the future dataset UUID."""
    dataset_builder.check_name(name, settings.datasets_root())
    checked = check_fasta(data)
    if checked.errors:
        raise ValueError(" ".join(checked.errors))
    parent = workspace()
    parent.mkdir(parents=True, exist_ok=True)
    dataset_id = str(uuid4())
    with TemporaryDirectory(dir=parent) as building:
        root = Path(building) / dataset_id
        root.mkdir()
        (root / "original.fasta").write_bytes(data)
        normalized = "".join(f">{p.internal_id}\n{p.sequence.upper()}\n" for p in checked.proteins)
        (root / "normalized.fasta").write_text(normalized, encoding="ascii")
        write(
            root / "preparation.json",
            {
                "format": 1,
                "datasetId": dataset_id,
                "name": name,
                "originalFilename": filename,
                "sourceSha256": hashlib.sha256(data).hexdigest(),
                "proteins": [asdict(p) for p in checked.proteins],
                "warnings": checked.warnings,
                "topology": "pending",
                "structures": "pending",
            },
        )
        write(
            root / "selection.json",
            {
                "included": [p.internal_id for p in checked.proteins],
                "identify": identify,
            },
        )
        write(
            root / "identification.json",
            {
                p.internal_id: {
                    "status": Status.UNRESOLVED if identify else Status.SKIPPED,
                    "sequenceSha256": p.sha256,
                }
                for p in checked.proteins
            },
        )
        root.rename(parent / dataset_id)
    return parent / dataset_id


def preparations() -> list[tuple[Path, str]]:
    """List resumable preparations without opening the FASTA files."""
    found = []
    for root in sorted(
        workspace().glob("*"), key=lambda item: item.stat().st_mtime_ns, reverse=True
    ):
        try:
            UUID(root.name)
            record = read(root / "preparation.json")
            if root.name == record["datasetId"]:
                found.append((root, record["name"]))
        except (OSError, ValueError, KeyError):
            continue
    return found


def topology_input(root: Path, included: Iterable[str], *, manifest: dict | None = None) -> str:
    """Return FASTA using the original residues and selected internal identifiers."""
    selected = set(included)
    return "".join(
        f">{p['internal_id']}\n{p['sequence'].upper()}\n"
        for p in (manifest or read(root / "preparation.json"))["proteins"]
        if p["internal_id"] in selected
    )


def sources_current(root: Path, manifest: dict) -> bool:
    """Verify that the saved original and normalized FASTA agree with the manifest."""
    normalized = "".join(
        f">{row['internal_id']}\n{row['sequence'].upper()}\n" for row in manifest["proteins"]
    )
    return (
        content_cache.file_digest(root / "original.fasta") == manifest["sourceSha256"]
        and content_cache.file_digest(root / "normalized.fasta")
        == hashlib.sha256(normalized.encode("ascii")).hexdigest()
    )
