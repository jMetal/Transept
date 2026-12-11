# Custom dataset preparation wizard

**Add your own dataset** is the independent entry point for sequence-first
preparation. **Add dataset** continues to offer the legacy checklist imports.
The catalogue continues to list published datasets.

| Step | Saved inputs and checks |
|---|---|
| Sequences and UniProt | Original and normalized FASTA, per-protein checksums, cohort selection and optional identification evidence |
| Transmembrane topology | Saved topology bundle, exact cohort input checksum and validated file checksum |
| Protein structures | Selected candidates, original coordinate files, model and chain, residue mapping, and accession provenance |
| Distance matrices | Core-validated normalized structures, matrices and index files, each matched against the recorded core input revision |
| Seed alignments | Generated or imported external alignments, execution provenance, and internal seeds |
| Review and publication | Current preparation states, provenance exports and publication through the existing dataset builder |

## Storage and resuming

The wizard reads the existing `.staging/.fasta-preparations/<UUID>/` workspace. It
restores one screen at a time. Opening a saved preparation performs local file and
metadata checks, reusing file digests while their timestamps are unchanged.
Provider requests, matrix generation and explicit core validation are user actions
or background jobs. Job status and results persist independently of the browser.
Use **Save** to bookmark the current screen, **Edit** to open that bookmark, or
**Continue preparation** to open the next actionable step.

The shared layout displays dataset identity, selected protein count, revision, last
file-save time, and save status. Its horizontal stepper separates the selected screen
from scientific completion: a completed step retains its checkmark when reopened, and
the progress indicator counts only steps restored as completed from validated artifacts.
Pending, running, review-required, outdated, and failed states have distinct indicators
and labels. Dataset UUID and workspace path are available in the expandable dataset
information section. **Previous**, **Save**, and **Next** stay below the active screen.

Opening or navigating between steps does not start provider requests or scientific jobs.
The active preparation screen is rendered conditionally; the wizard does not render all
six workflows at once.

## Editing and revision dependencies

Changing the display name preserves the dataset UUID, file paths and scientific
results. Replacing FASTA creates an editable draft below `revisions/` under the
same UUID. The previous FASTA stays available. Identification and topology
predictions follow a protein only while its sequence checksum matches. Cohort
changes invalidate cohort-level topology and alignments. Compatible structural
selections carry forward when both sequence and topology match. AlphaFold DB
associations also require the verified accession to remain current.

Different topology labels require updated structural coverage. Use **Revalidate saved original
structures** to reuse the original file and its model and chain. Unchanged normalized
coordinates can reuse matrix cache entries. A changed structural
selection invalidates its matrix preparation and imported structure-based seeds.
Sequence-based seeds depend on the original sequence cohort. Altered matrices
or residue indices require regeneration before publication.

Published inputs open read-only. **Create editable revision** assigns a new
publication name under the same dataset identity. A verified published matrix
set can be reused for an unchanged revision. Both publication names retain their
own topology, structure, distance and provenance paths. Use **View** to inspect
earlier draft revisions.

## Seed alignments

The seed screen imports precomputed alignments for Kalign, MAFFT, MUSCLE5,
ClustalW, FoldMason, US-align, mTM-align and MUSTANG. Imported alignments are
validated against the selected original sequences. Internal seeds are available
through the existing Transept-core workflow. Structure-based imports also record
the selected structural candidates as a dependency.

Each external tool has a persistent selection, detected version, and a collapsed
advanced configuration section. Generate compatible alignments in detached jobs,
inspect the original outputs, and choose the active validated variant for publication.
See the [external aligner reference](seed-aligners.md) and the
[automatic generation tutorial](../tutorials/generating-seed-alignments.md).
