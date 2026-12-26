# Dataset validation and report caching

Home lists repositories and topology filenames. Datasets and New run validate the selected
dataset. Entries without a current validation report are pending. The process keeps at most
64 validation reports keyed by the resolved repository path and dataset name. File stamps
cover the topology, distance matrices, indices, PDBs, seeds and optional reference. They
include the file identity, size, modification time and metadata change time. A change in
the input list or a file stamp invalidates the report. Matrices are discarded after validation.

New run revalidates the dataset on launch. The Java engine still validates structure and
alignment inputs and records SHA-256 input provenance. Cached validation reports serve navigation. Launching a run always requires fresh validation.

## File digests and reproducibility

The process keeps at most 4,096 SHA-256 digests keyed by absolute path and file stamp.
Matching file metadata allows the app to reuse a digest it previously computed from file bytes.
Changes in file identity, size or timestamps invalidate the entry. Reads verify the open file
and its path against the stamp. An uninterrupted verification also checks for changes to its
inputs before producing a result. A file can still change after verification if another program
edits it while work is running. Keep experimental data and the JAR stable for the duration of a run.

Before publishing a score report or confirming the association of a dataset UUID with a relocated
revision, Transept hashes the relevant files again. The GUI records the JAR digest with the run
request. The engine records its build and configuration together with the dataset revision.

## Core compatibility and revision matching

Before writing a job or series, Transept reads `run --help` with a ten-second timeout.
A run uses `--dataset-id` and requests `--internal-seeds-directory` only for internal seeds.
A core that advertises manual `--seeds` selection is incompatible with this automatic workflow.
The interface reads actual seed methods from completed run metadata, with a configuration
fallback for historical runs.
Each process caches up to eight successful help queries by JAR path, SHA-256 and Java
installation. Replacing the engine with a different build triggers a new query.
If a required option is missing, choose a compatible JAR in Home settings and try again.

For `transept-dataset-v1`, the engine hashes the original bytes of the topology, reference,
matrices, indices and PDBs. An absent file has the marker `-`. An empty file has the
SHA-256 of zero bytes. Roles are sorted by UTF-16 code units without Unicode normalization.
The digest starts with the format name and a newline. Each entry contributes the lowercase
hexadecimal UTF-8 bytes of the role, a tab, the file hash or marker, and a newline.

The CLI has no standalone revision command. With a JDK and a configured JAR,
`tests/test_options_drift.py` calls the engine's package-private revision reader from a
temporary Java source file. It compares the file map and digest on synthetic inputs
without launching a search. If that internal API changes, review the probe and the
format before changing Python's matching logic.

## Mapping coverage compatibility

The engine's per-protein `structures[].coverage` is the fraction of residues mapped to a
structure. New Java metadata emits that field without the redundant `structuralCoverage`
alias, while keeping `tmStructuralCoverage` as a separate TM-only metric. Transept prefers
`coverage` and accepts `structuralCoverage` only as a fallback for historical JSON.
When both fields exist but differ, the canonical value wins and a warning is logged.
These mapping measures are distinct from the alignment objective named `coverage`.

## Background reports

Saved objectives and alignments can be explored independently of the baseline and reference
reports. A missing report requested from Results is scheduled on a pool of two workers. At most
32 entries are kept for pending and failed work. Locks prevent two processes from generating
the same report at the same time. The CSV is made visible by atomic replacement after the job
succeeds and fresh hashes still match the original inputs.

Use **Refresh reports** to display completed reports. **Retry reports** clears completed failures
so that they can be requested again. Reports already on disk are reused by later app sessions.
Stopping the app can interrupt report generation. On reopening, an unfinished report is generated
again when needed.
