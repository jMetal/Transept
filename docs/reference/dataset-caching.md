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
