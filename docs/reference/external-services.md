# External services and local files

Opening the wizard, uploading FASTA or saving a draft does not submit a provider request.
Review the recipient and data before pressing the action button. Use external services
for confidential or unpublished material only with permission. A protein identifier or
sequence checksum can also disclose which protein you are studying.

| Action | External service | Data sent |
| --- | --- | --- |
| Retrieve sequences, look up FASTA identifiers, verify or replace an accession | UniProtKB | Accession, isoform or entry name and requested record fields. Transept checks the original sequence locally. |
| Get them in Add dataset | UniProtKB and AlphaFold DB | Protein identifiers, then accessions and model file requests |
| Start exact search | UniParc and UniProtKB | MD5 checksum of each selected full sequence and query parameters to UniParc; candidate accessions are subsequently queried in UniProtKB to verify the current full sequence locally. |
| Start BLASTp | EMBL-EBI | Full selected amino acid sequences without FASTA headers, email and search settings. Polling and result downloads use a job ID. |
| Predict transmembrane topology with BioLib | BioLib DeepTMHMM | FASTA with full sequences and internal identifiers, submitted in batches with account authentication and the configured app release. Resuming or requesting cancellation uses a job ID. |
| Retrieve AlphaFold DB models or PAE | AlphaFold DB | Verified accession or model-specific file request, including the selected predicted error file when requested |
| Search experimental structures by accession | RCSB PDB | Verified UniProt accession and search settings, then PDB entry, entity, chain and coordinate requests |
| Search experimental structures by sequence | RCSB PDB | Full original sequences, identity and E-value thresholds, pagination and matching structure requests |
| Get the GPCRdb numbering in Results | GPCRdb | Receptor identifiers for uncached entries |

Transept sends no partial query sequences in these workflows. The services process requests
outside your installation. As with other network clients, servers can observe connection
metadata such as the source IP and client headers. Keep the BioLib token out of draft
files and logs.

## Authorizing a request

Check the authorization box for UniParc, BLASTp, BioLib or RCSB sequence searches, then
press the corresponding action button. Each submission covers the selected proteins and
the requests needed to complete that job, including pagination, polling and automatic
transport retries. A manual retry requires a new confirmation for that service.
An identifier lookup requires the button press alone.

Uncheck authorization before submitting if you change your mind. A detached job can
continue after the page closes. Cancel it from the job controls to stop remaining work.
Cancellation cannot retract data already sent or guarantee that a remote service stops
an accepted job. For BioLib, requesting remote cancellation is a separate choice.
A cached answer may satisfy a request locally.

## Working offline

Enter or upload sequences, skip identification, import topology predictions, provide
PDB or mmCIF files and import alignments. Choose only trusted local tools. Exporting a
FASTA file for use elsewhere leaves submission to you. Transept retains preparation
files, downloaded evidence and reports locally. Protect the Transept home directory
and mounted volumes according to the sensitivity of your data.
