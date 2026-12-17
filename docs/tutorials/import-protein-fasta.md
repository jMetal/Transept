# Import protein FASTA

| | |
| --- | --- |
| **Level** | Basic |
| **Time** | About 5 minutes to prepare the file. Remote searches may take longer. |
| **Prerequisites** | Transept installed and a protein FASTA file |

Use this workflow when you already have the protein sequences you want to align. It creates a
resumable preparation in Transept. You can verify protein identities or move on with the original
sequences.

## Step 1: prepare a multi-FASTA file

Put each header on a line starting with `>`, followed by the unaligned amino acid sequence.
Include at least two records and give each a distinct identifier. For example, these are
supported header forms:

```text
>P07550
>sp|P07550|ADRB2_HUMAN
>ADRB2_HUMAN
>P07550-2
>protein_001
```

The first two examples refer to the same identifier after normalization. Use only one of those
forms for a given protein. Whenever possible, use UniProt accessions as FASTA sequence identifiers.
This makes identification and retrieval of corresponding AlphaFold DB models easier. Custom
identifiers are supported. Keep alignment gaps out of this input.

## Step 2: upload and save a preparation

Open **Add your own dataset → New dataset**, enter a name, and upload your FASTA.
Read the validation report and press **Save FASTA preparation**. Identical sequences
with distinct identifiers are reported and retained. Transept saves the original file
and shows the internal identifiers used by the tool. Use **Continue preparation** on the
dashboard to resume later.

## Step 3: identify proteins if useful

The **Identify proteins using UniProt (recommended)** checkbox is on by default. Press
**Look up FASTA identifiers** to send recognized identifiers to UniProtKB. The uploaded
sequences stay local during this lookup. A canonical sequence mismatch or an unresolved
identifier leaves the FASTA sequence available for preparation.

Read [what each provider receives](../reference/external-services.md) before sharing
unpublished data. Sequence and checksum searches require a new authorization for each
submission and manual retry. An MD5 checksum may identify a known sequence.

Open **Identify unresolved proteins** to verify a manually supplied accession or entry name.
You can also explicitly authorize a UniParc exact-sequence lookup or a BLASTp similarity search
for selected proteins or all unresolved proteins. UniParc receives a sequence checksum.
EMBL-EBI BLASTp receives the selected amino acid sequences and the contact email you enter.
Searches take time when the provider queues a request. Use **Refresh identification** to see
progress and **Retry unfinished or failed identifications** if needed. An archived version requires a fresh UniProtKB record check: after an authorized UniParc
checksum search, candidate accessions are looked up in UniProtKB. If exactly one current
accession matches the complete uploaded sequence and verification is complete, it is selected
automatically. When several current exact candidates remain, use **Review candidates** to open
the identification dialog. Verified candidates are displayed first, with reviewed entries
preferred only for ordering; reviewed status is not evidence of organism or sample provenance.
You may confirm one current exact accession or verify another identifier. If no accession
can be confirmed, leave the FASTA unresolved and continue: topology prediction and uploading
your own PDB/mmCIF do not require UniProt identification.

Use **Continue without identifying unresolved proteins** when identification is unnecessary.
Save the inclusion choices and download **FASTA for topology**. It uses the selected original
sequences and Transept-compatible identifiers.

## Step 4. Predict and review topology

For hosted prediction, install the optional `biolib` extra and configure `BIOLIB_TOKEN` before
starting Streamlit. See the setup steps in the topology tutorial below; local and offline
routes require neither a BioLib account nor its SDK.

In **Transmembrane topology**, choose BioLib, a local DeepTMHMM installation, or an offline
three-line upload. Review the results against the original FASTA and save a validated topology
preparation. Follow [Predicting transmembrane topology with DeepTMHMM](predicting-transmembrane-topology.md).

In **Structural preparation**, retrieve existing AlphaFold DB models, search for experimental
structures in RCSB PDB, or upload PDB and mmCIF files. A UniProt accession can help locate
an existing model. Upload and sequence-based RCSB discovery also work for unidentified proteins.

A structure from a homologous protein must not automatically be treated as the structure of the
original sequence. Sequence identity, structural coverage and residue correspondence must be
verified before structural information is used. Optimization requires at least two distinct
proteins with usable and comparable structural information.

After saving topology, [prepare protein structures](preparing-protein-structures.md).

Use the [custom dataset wizard](../reference/dataset-wizard.md) to open a saved preparation,
move between steps or create a new revision after publication. The legacy Add dataset route
continues to support checklist imports.
