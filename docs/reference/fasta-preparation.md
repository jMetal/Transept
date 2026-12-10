# FASTA preparation and identification

Use UniProt accessions as FASTA identifiers whenever available to simplify identification and
model retrieval. Entry names, isoform accessions, complete UniProt headers and custom identifiers
are supported. Normalization checks identifier collisions before any workspace is saved.

## Workspace and provenance

A preparation lives in `.staging/.fasta-preparations/<dataset UUID>/` under `TRANSEPT_HOME`.
It shares the existing dataset staging area. The workspace holds the original upload byte for
byte, a normalized FASTA, the original headers and residues, sequence SHA-256 checksums,
inclusion choices, identification evidence and pending topology and structure status.
`topology_input()` exports the selected original residues in uppercase under the internal IDs.
A later publishing workflow must keep that UUID in the managed dataset identity sidecar and
publish the usual GPCRdb layout only after validation. The Java command line still uses the
existing topology and structure inputs.

## Search and verification

The UniProtKB identifier route transmits identifiers only. UniProt isoforms are retrieved by
isoform accession. UniParc exact search sends a checksum and compares the full returned
sequence locally. Older sequence versions from the archive require verification against the
current UniProtKB record. Multiple exact accessions require researcher selection.

EMBL-EBI BLASTp searches UniProtKB only after authorization for the selected sequences. It
uses a researcher-supplied email. Each candidate reports the identity, query and subject
coverage, E-value, and bit score of the first reported high-scoring segment. A similarity
hit stays a candidate until a record is retrieved and its full sequence is verified.

Identification jobs run in detached processes. A shared lock limits active remote processing to
one worker. Each result is saved separately from the original inputs. The response cache uses
the sequence SHA-256, provider, search method, parameters and identifier where applicable.
Responses are grouped by provider release when reported and refreshed after seven days.
Transient reads and throttled requests are retried within limits. Jobs retain their progress
and a BLAST job ID where available. Cancellation stops local work and polling. EMBL-EBI may
continue processing an already submitted job, and retry can resume polling it. The contact email
is supplied at submission and is not written to the preparation.

- [UniProt programmatic access](https://www.uniprot.org/help/api_queries)
- [UniParc sequence archive](https://www.uniprot.org/help/uniparc)
- [EMBL-EBI Job Dispatcher web services](https://www.ebi.ac.uk/jdispatcher/docs/webservices/)

## Topology and structure interfaces for later phases

Phase 4 will send the original residues to DeepTMHMM, validate returned labels and record
prediction provenance. Unsupported membrane types and sequences without TM regions will be
reported. Beta-barrel structures need validation before the helix-preserving operators are used.

Phase 5 will acquire existing models from AlphaFold DB, find experimental RCSB PDB models using
accessions or sequences, accept researcher-provided PDBs, and prepare inputs for future
ColabFold or AlphaFold prediction. Downloading a model and predicting a new one are separate
operations. User uploads will accept a mapping from the internal protein ID to the structural
file, model and chain. The original structure, source/accession, selected model and chain,
residue mapping, sequence identity, structural and TM structural coverage, and prediction
confidence where available must be preserved.

A structure from a homologous protein must not automatically be treated as the structure of
the original sequence. Sequence identity, structural coverage and residue correspondence must
be verified before structural information is used. The structural optimization gate requires
at least two distinct proteins with usable and comparable structural information.
