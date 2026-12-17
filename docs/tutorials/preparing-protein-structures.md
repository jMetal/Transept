# Preparing protein structures

| | |
|---|---|
| **Level** | Intermediate |
| **Version** | Development |
| **Prerequisites** | A saved FASTA preparation with validated topology and a working Java core JAR |

## 1. Open the saved preparation

Open **Add your own dataset** and select your saved preparation.
The **Structural preparation** section appears below topology. Keep the original FASTA
and its validated topology as the reference for every candidate.

## 2. Acquire structures

Choose a method per protein. You can mix sources and request structures for missing
proteins, the entire cohort, or a selected subset.

Review [external processing and cancellation](../reference/external-services.md).
Check the targets and thresholds before authorizing an RCSB sequence search. A manual
retry uses its own authorization, independent of the current search controls.

- **Retrieve from AlphaFold DB** uses verified UniProt accessions from the identification
  step. Review available predictions and their versions. An accession is a starting point
  for discovery. The validator still checks the original sequence and actual coordinates.
  For an unidentified protein, use optional UniProt identification, the official
  AlphaFold DB search page, or another acquisition route. [AlphaFold DB](https://alphafold.ebi.ac.uk/)
- **Upload your own structures** accepts multiple PDB or mmCIF files. Select an origin
  and associate every file with a FASTA protein. A matching filename is a suggestion.
  The original file is retained. This route works offline and requires no UniProt ID.
- **Search experimental structures in RCSB PDB** sends the selected original amino acid
  sequences after you authorize the transfer. Begin at 100% discovery identity and lower it
  explicitly if needed. RCSB runs MMseqs2. Discovery identity describes a search alignment.
  Coordinate-level checks apply separately. You can also search by a verified UniProt
  accession, which sends only that identifier. [RCSB Search API](https://search.rcsb.org/) ·
  [MMseqs2 paper](https://doi.org/10.1038/nbt.3988)

Jobs persist in the preparation directory. Refresh to see progress. Cancellation takes
effect between processing steps. Failed jobs can be retried. A retry of an RCSB sequence
search requires authorization.

## 3. Review the model and chain

Choose a protein under **Review structural candidates for**, then choose the model and
author chain. Review the coverage and warnings. A complete exact match or an unambiguous
exact partial match can be accepted explicitly. Mutated, ambiguous, and homologous
candidates cannot be accepted through manual confirmation alone.

Structural coverage is the fraction of original residues with a mapped usable Cα
coordinate. TM coverage uses only original residues marked `M` in its denominator.
Inspect individual residue positions and helix coverage using the detail control.
For applicable predictions, pLDDT estimates local confidence in the model. It does
not measure agreement with an experimental structure. Request AlphaFold PAE separately
if the candidate advertises a downloadable file.

Results and structural validation read the per-protein `coverage` field in `metadata.json`.
Older results with only `structuralCoverage` remain readable. If the two values disagree,
Transept logs a warning and uses `coverage`, including zero. Missing coverage appears
blank in Results and cannot verify a new preparation. The aligned-pair coverage
objective and TM coverage are separate measures.

## 4. Generate, verify, and publish

Accept at least two structures belonging to distinct proteins. Press **Generate distance
matrices**. Transept writes normalized PDB, distance matrices in Å, and residue-number
indices. The existing Java engine checks the structural data with internal seeds. If it
reports no comparable contacts, review the selected structures and coverage.

After successful validation, press **Publish validated dataset**. Find it in **My datasets**
with the UUID assigned at the FASTA step. Download the structural summary, residue mapping,
TM coverage, and provenance from the preparation. A high lDDT based on a limited structural
subset describes only the available comparable contacts. Reference alignments are optional.

## 5. Prepare missing sequences externally

Download **sequences for external structure prediction** to obtain the original sequences
that still lack an accepted structure. Use a suitable service independently and import its
results through the upload route. Automated structure prediction is planned for Phase 5E.
[ColabFold](https://github.com/sokrypton/ColabFold) · [AlphaFold](https://github.com/deepmind/alphafold)

Use the [custom dataset wizard](../reference/dataset-wizard.md) to open a saved preparation,
move between steps or create a new revision after publication. The legacy Add dataset route
continues to support checklist imports.
