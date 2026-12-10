# Structural preparation

Structural preparation extends the FASTA draft at
`.staging/.fasta-preparations/<dataset UUID>/structures/`. Acquisition workers save
original candidates, model and chain evidence, topology bundle identity, and accepted
selections. Replacing a selection leaves earlier candidates available. Generation
uses a temporary directory and publishes a completed revision after core verification.
Ordinary reruns read summaries. The structure plot and sampled distance heatmap are on demand.

| Provider | Interface |
|---|---|
| AlphaFold DB | `GET /api/prediction/<verified UniProt accession>` on `alphafold.ebi.ac.uk`, with coordinate and optional PAE URLs from model metadata |
| RCSB search | `POST /rcsbsearch/v2/query` on `search.rcsb.org` for experimental polymer entities, up to 100 hits inspected and ten new entities per protein per search |
| RCSB metadata and download | `GET /rest/v1/core/polymer_entity/<entry>/<entity>`, `GET /rest/v1/core/entry/<entry>`, chain instance metadata, and original `/download/<entry>.cif` |

A shared file lock serializes structural provider jobs on the Transept host. Requests use
bounded input sizes, timeouts, and a provider host allowlist. Metadata
is cached for one day. Original downloads are cached by URL and model version.
Unversioned downloads are refreshed after one day.
Mapping evidence is keyed by sequence and original file checksums, format, topology,
and confidence policy. Matrix reuse depends on the normalized PDB and numerical
conventions. Scientific revisions retain their own copies of original model files.
[AlphaFold DB API](https://alphafold.ebi.ac.uk/api-docs) · [RCSB Search API](https://search.rcsb.org/) ·
[RCSB Data API](https://data.rcsb.org/)

## Correspondence and coordinates

Biopython parses models and author chains independently. Deposited polymer and observed
coordinate sequences are distinct. The validator compares the earliest and latest
exact ordered embeddings. Agreement proves a unique mapping for the accepted residues.
When a deposited sequence is available, both the polymer-to-FASTA and coordinate-to-polymer
correspondence must pass. Without a deposited sequence, partial identity is based on the
observed residues alone and requires an explicit choice. Repeats, unknown observed residue
identities, and mismatches can require a different structure. There is no percent identity
threshold for accepting variants or homologs.

The normalized PDB is a chain A Cα trace numbered by one-based FASTA positions.
This keeps gaps at unresolved positions and preserves original model, author chain,
residue numbers, insertion codes, and chosen alternate locations in the exported
mapping. Alternate atoms use highest occupancy with deterministic tie-breaking.
Recognized modified residues map to their supported parent amino acid. Coordinates are
rounded to PDB's three decimal places. B-factors are interpreted as pLDDT only with applicable
AlphaFold or ColabFold provenance.

Matrix rows follow the normalized Cα order. `_idx.csv` lists one-based FASTA residue numbers,
one per row, and matrix row indices are zero-based in mapping evidence. `_D.csv` stores
Euclidean distances in Å, capped at 50, with four decimal places. Generation writes blocks
of 128 rows to bound working memory. Disk size remains quadratic. The Java loader
and a small internal-seed run verify normalized numbering, coverage, and comparable
contacts before publication. Java retains its existing mapping behavior for older datasets.

Publication exposes the topology last and retains the preparation UUID in the managed
identity sidecar. The existing structural directories keep their legacy names. Scientific
source is recorded in `structure_provenance/<dataset>/`. The provenance directory includes
original structures, residue and helix tables, and the verified engine input revision.
Structural and TM coverage describe coordinate availability. Aligned-pair coverage and lDDT
retain their existing definitions.

## References

- Jumper et al. (2021), AlphaFold. [Nature](https://doi.org/10.1038/s41586-021-03819-2)
- Varadi et al. (2022), AlphaFold Protein Structure Database. [Nucleic Acids Research](https://doi.org/10.1093/nar/gkab1061)
- Berman et al. (2000), Protein Data Bank. [Nucleic Acids Research](https://doi.org/10.1093/nar/28.1.235)
- Steinegger and Söding (2017), MMseqs2. [Nature Biotechnology](https://doi.org/10.1038/nbt.3988)
- Cock et al. (2009), Biopython. [Bioinformatics](https://doi.org/10.1093/bioinformatics/btp163)
- Hallgren et al. (2022), DeepTMHMM preprint. [bioRxiv](https://doi.org/10.1101/2022.04.08.487609)
- Mariani et al. (2013), lDDT. [Bioinformatics](https://doi.org/10.1093/bioinformatics/btt473)
