# Topology preparation reference

Phase 4 adds a `topology/` subtree to each existing
`.staging/.fasta-preparations/<dataset UUID>/` draft. Phase 3 drafts can use it immediately.

| Location relative to `topology/` | Contents |
|---|---|
| `jobs/<job ID>/` | Input FASTA snapshot, job state, input and per-sequence SHA-256, batch membership, attempts, timestamps and worker log |
| `jobs/<job ID>/batch-*/attempt-*/` | Actual submitted FASTA, native outputs in `raw/`, and BioLib job ID and resolved app release when available |
| `uploads/<upload ID>/` | Original three-line upload, supplied reports and import evidence |
| `results.json` | Current evidence per protein, including original headers, raw and validated labels, compatibility, checksums and source |
| `validated/<bundle ID>/` | Saved FASTA, summary, segment report, per-protein evidence and export at `sequences/tmregions/<dataset_name>_predicted_topologies.3line` |
| `metadata.json` | Pointer to the current validated revision, tied to the selection and result files |

## Installation and credentials

The optional `biolib` extra in `pyproject.toml` pins `pybiolib==1.4.708`. Install it in the
server environment with `python -m pip install '.[biolib]'` (or `-e '.[biolib]'` for development).
The SDK and `BIOLIB_TOKEN` are not required for the local or offline modes. Create a token from
[BioLib account settings](https://biolib.com/settings/api-tokens/); consult the
[official SDK guide](https://biolib.com/docs/using-applications/python/).
The server and detached worker inherit the variable from the launch environment. Restart the
server after configuring or rotating it. The UI checks SDK discovery and token presence locally,
without network access or showing the value. These checks do not establish authentication.
See the [topology tutorial](../tutorials/predicting-transmembrane-topology.md) for the complete
configuration and troubleshooting procedure. Structured authentication, access, rate-limit and
service errors are mapped to fixed diagnostic messages when a status code is available; other
SDK failures use a generic safe message. Provider exception text is not published.

## Prediction and validation

The remote adapter uses the optional `pybiolib` Python SDK and targets
`DTU/DeepTMHMM:1.0.24`. It checks the release returned by BioLib and records the release ID
with the remote job ID. It reads `BIOLIB_TOKEN` from the service environment. Credentials
are kept out of metadata and provider stdout and stderr are excluded from local logs. Prediction
inputs, result evidence and cache entries contain sequence data on the Transept host.

The DeepTMHMM preprint describes a maximum of 10,000 sequences per hosted submission at publication.
Transept uses a conservative operational limit of 100 distinct sequences and 100,000 residues per
batch, with oversized individual sequences submitted alone and intact. Account and execution
limits can vary by provider. The DTU server documents the 20 canonical input residues. Transept
preserves the original residues supported by FASTA preparation and reports provider rejection
if an installation cannot process a particular input. [DeepTMHMM preprint](https://doi.org/10.1101/2022.04.08.487609) · [DTU DeepTMHMM](https://services.healthtech.dtu.dk/services/DeepTMHMM-1.0/)

The required native output is `predicted_topologies.3line`. Associated files may include
`TMRs.gff3`, the Markdown result report, probabilities or plots. The available files are
archived as returned. Confidence is not interpreted from supplementary predictor files in this
release. [NIH DeepTMHMM native output example](https://helixweb.nih.gov/apps/deeptmhmm.html)

The local adapter executes a configured command without a shell and appends absolute input
and output paths. Configure the working environment in the wrapper. The timeout applies to
each batch, and local cancellation stops the client process group. No models are bundled.

Automatic results must use submitted IDs. Offline uploads can also use unambiguous original
FASTA IDs. The complete sequence and topology length are checked. A structural error such as
a malformed header, duplicate ID or unexpected ID rejects the file. Missing or mismatched
proteins require resolution. Compatible records from a partial file can be retained. Compatible
`M`, `I`, `O` and `S` labels pass through unchanged. `B`, `P`, `U` and other labels are
reported without remapping. The validated export requires all included proteins to be compatible,
with at least two selected. Models and distances are still required for optimization.

## Jobs and cache

Workers are detached from the browser and persist results after each batch using atomic file
replacement. A workspace lock serializes operations that change its topology state. A shared
worker lock limits active batch processing on the Transept host. A BioLib job may continue
remotely after a local stop or disconnection. A retry can resume from the saved BioLib ID,
subject to the provider retaining the job. If the link fails before the client learns the job
ID, check the BioLib account for an accepted job before retrying.

The disk cache under `downloads/topology/predictions/` uses sequence SHA-256, predictor,
release, execution mode and model parameters. Cache hits verify the stored record and sequence,
rebind to the current internal ID and retain the original source. Uploads and corrected
annotations do not seed the predictor cache. The cache does not store plots or full native
output trees. Workspace and cache retention follow the local research project's storage policy.

Structural preparation locates the current validated bundle through
`topology_preparation.saved(root)` and use its original sequences and topology for residue
mapping. Its managed publishing flow preserves the FASTA preparation UUID and applies
the existing structural readiness check.

The [structural preparation reference](structural-preparation.md) describes model acquisition and publication.
