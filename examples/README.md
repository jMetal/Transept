# Example data

`Data/` holds the **Retinal** panel of Dataset_Structural_GPCRs v2.0.0, with seven receptors
(opn3, opn4, opn5, opsb, opsd, opsg, opsr). It is always available as the built-in **Examples**
repository, without a separate download.

| Path relative to `Data/` | Contents |
| --- | --- |
| `sequences/tmregions/Retinal_predicted_topologies.3line` | Sequences and predicted transmembrane topology |
| `sequences/fasta/Retinal.fasta` | Unaligned sequences |
| `distances/Retinal/` | Seven C-alpha distance matrices and residue-index files |
| `alphafold_pdb/Retinal/` | Seven structure models |
| `precomputed/Retinal/` | Eleven candidate seed alignments |
| `GPCRdb_reference_alignments/Retinal.fasta` | GPCRdb reference alignment |

## Origin and licence

The 35 files are copied unchanged from the [v2.0.0 tag](https://github.com/TM-M2StructAlign/Dataset_Structural_GPCRs/tree/v2.0.0/Data)
(commit `1ef5fb531c19586884dfd84d5e9e66bff1839a26`). The dataset is distributed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), subject to the data providers'
terms of use. The GPL v3.0 software licence does not replace the data licence.
The full benchmark is a separate download; see [Data](../README.md#data).

### Dataset reference

The GPCR structural benchmark used in Transept is described in:

> Zambrano-Vega, C., Cedeño-Muñoz, J., & Nebro, A. J. (2026). A Curated Dataset of Human GPCR
> Sequences, Predicted Structures, Transmembrane Topologies, and Reference Alignments for
> Structural Bioinformatics. *Data in Brief*. Accepted for publication (in press).
>
> Manuscript ID: DIB-D-26-03030. Elsevier production reference: DIB 113570.

Cite the archived data separately:

> Cedeño-Muñoz, J., Zambrano-Vega, C., & Nebro, A. J. (2026). A Curated Dataset of Human GPCR
> Sequences, AlphaFold-Predicted Structures, Transmembrane Topologies, and Reference Alignments
> for Structural Bioinformatics (Version 2.0.0) [Dataset]. Zenodo.
> <https://doi.org/10.5281/zenodo.25472224>

Published December 21, 2026. Open dataset, CC BY 4.0 (respect the upstream data terms).
- [GitHub dataset repository](https://github.com/TM-M2StructAlign/Dataset_Structural_GPCRs)
- [Zenodo record (v2.0.0)](https://zenodo.org/records/25472224)
- [Persistent DOI](https://doi.org/10.5281/zenodo.25472224)
