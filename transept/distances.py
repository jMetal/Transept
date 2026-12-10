"""Cα distance matrices of structure models, in the format Transept core reads."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

MAX_DISTANCE = 50.0
SYMMETRY_TOLERANCE = 1e-3


class StructureError(ValueError):
    """A structure model or its structural files cannot be read."""


def calpha_lines(text: str) -> list[str]:
    """Select the same Cα records as PdbChainReader: first model, A if present, first altloc."""
    candidates = []
    for line in text.splitlines():
        if line.startswith("ENDMDL"):
            break
        if line.startswith("ATOM") and len(line) >= 27 and line[12:16].strip() == "CA":
            candidates.append(line)
    if not candidates:
        raise StructureError("No C-alpha atoms")
    chain = "A" if any(line[21] == "A" for line in candidates) else candidates[0][21]
    seen = set()
    result = []
    for line in candidates:
        key = line[22:27]
        if line[21] == chain and key not in seen:
            result.append(line)
            seen.add(key)
    return result


def read_calpha(model: Path) -> tuple[np.ndarray, np.ndarray]:
    """Read selected coordinates and PDB residue numbers in file order."""
    try:
        lines = calpha_lines(model.read_text(encoding="utf-8"))
        coordinates = np.array(
            [[float(line[30:38]), float(line[38:46]), float(line[46:54])] for line in lines],
            dtype=np.float64,
        )
        numbers = np.array([int(line[22:26]) for line in lines], dtype=np.int64)
    except (OSError, UnicodeError, ValueError) as error:
        raise StructureError(f"{model.name} cannot be read: {error}") from error
    if not np.isfinite(coordinates).all():
        raise StructureError(f"{model.name} has non-finite C-alpha coordinates")
    return coordinates, numbers


def write_distances(model: Path, directory: Path, protein: str) -> None:
    """Write distances in Å (four decimals, capped at 50 Å) and the selected PDB numbers."""
    coordinates, numbers = read_calpha(model)
    if np.any(numbers <= 0) or np.any(np.diff(numbers) < 0):
        raise StructureError(f"{model.name} has invalid residue numbering")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"{protein}_D.csv").open("w", encoding="ascii") as output:
        for start in range(0, len(numbers), 128):
            block = coordinates[start:start + 128, None, :] - coordinates[None, :, :]
            matrix = np.linalg.norm(block, axis=2)
            np.minimum(matrix, MAX_DISTANCE, out=matrix)
            np.savetxt(output, matrix, fmt="%.4f", delimiter=",")
    np.savetxt(directory / f"{protein}_idx.csv", numbers, fmt="%d")


def read_distances(matrix_file: Path, index_file: Path) -> tuple[np.ndarray, np.ndarray]:
    """Validate structural files with the same numerical conventions as StructureDataReader."""
    try:
        matrix = np.loadtxt(matrix_file, delimiter=",", ndmin=2, comments=None)
        numbers = np.array(
            [
                int(value)
                for value in re.split(
                    r"[,\s]+", index_file.read_text(encoding="utf-8").strip()
                )
            ],
            dtype=np.int64,
        )
    except (OSError, UnicodeError, ValueError, OverflowError) as error:
        raise StructureError(f"Invalid structural files: {error}") from error
    if matrix.shape != (len(numbers), len(numbers)) or not len(numbers):
        raise StructureError("Distance matrix dimensions and residue numbers do not match")
    if not np.isfinite(matrix).all() or np.any(matrix < 0):
        raise StructureError("Distances must be finite and non-negative")
    if np.any(np.abs(np.diag(matrix)) > SYMMETRY_TOLERANCE):
        raise StructureError("Distance matrix has a non-zero diagonal")
    if not np.allclose(matrix, matrix.T, atol=SYMMETRY_TOLERANCE, rtol=0):
        raise StructureError("Distance matrix is not symmetric")
    if np.any(numbers <= 0) or np.any(np.diff(numbers) < 0):
        raise StructureError("Residue numbers must be positive and non-decreasing")
    return matrix, numbers


def structure_problem(matrix_file: Path, index_file: Path, model: Path, length: int) -> str | None:
    """Check files before launch; Java verifies the residue identity and actual seed contacts."""
    try:
        _, numbers = read_distances(matrix_file, index_file)
        if model.is_file():
            _, pdb_numbers = read_calpha(model)
            if not np.array_equal(numbers, pdb_numbers):
                return "PDB C-alpha residue numbers do not match the matrix indices"
        elif np.any(numbers > length):
            return "Residue numbers exceed the sequence length"
        if len(numbers) < 2:
            return "Fewer than two structural residues"
        if not model.is_file() and len(set(numbers)) < 2:
            return "Fewer than two distinct structural residue numbers"
    except StructureError as error:
        return str(error)
    return None
