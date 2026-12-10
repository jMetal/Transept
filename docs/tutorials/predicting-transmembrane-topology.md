# Predicting transmembrane topology with DeepTMHMM

| | |
|---|---|
| **Level** | Basic |
| **Version** | Transept development version with topology preparation |
| **Time** | Review depends on cohort size. Hosted prediction time depends on the BioLib queue and input. |
| **Machine** | Ubuntu or WSL2 with Transept installed |
| **Prerequisites** | A saved FASTA preparation with at least two proteins. BioLib credentials, a licensed local installation, or an existing three-line file. |

## 1. Open a FASTA preparation

In **Add dataset → From FASTA sequences**, upload a multi-FASTA file with one header and the
unaligned residues for each protein. Save the preparation and select the proteins to include.
[Import protein FASTA](import-protein-fasta.md) covers sequence validation and optional lookup.
Identification helps discover candidate structures later. Both predictor modes use the original
uploaded sequence in uppercase, including mutations and isoforms, and require no UniProt accession.

Download **FASTA for topology** to run the same input independently. The internal IDs in this file
are the IDs expected in downloaded or uploaded predictions.

## 2. Choose where to predict

DeepTMHMM uses a protein language model and a topology model to assign a protein type and a label
to each residue. Select one of these routes in **Transmembrane topology**.

- **Predict with DeepTMHMM — recommended** sends batches to BioLib's DeepTMHMM 1.0.24 app. Install
  the optional SDK in the environment that runs Streamlit:

  ```sh
  conda activate transept
  python -m pip install -e '.[biolib]'
  ```

  Supply `BIOLIB_TOKEN` through the environment or your secret manager before starting Streamlit.
  Use a token from your BioLib account. Review the submission notice and check the authorization
  checkbox before pressing **Predict transmembrane topology**. BioLib receives the sequences and
  internal IDs and applies its own retention, usage and account policies. For confidential or
  unpublished sequences, consider the two offline routes. [BioLib Python SDK](https://biolib.com/docs/using-applications/python/) · [BioLib data security](https://biolib.com/docs/using-applications/data-security/)
- **Use local DeepTMHMM installation** calls the licensed wrapper executable on the machine running
  Streamlit, inside the container if using Docker. Enter the command, installed 1.x version, model
  configuration, and batch time limit. The wrapper receives two final arguments, the input FASTA
  path and an output directory path. It should create that directory and save the unmodified
  native results there. For an installation with the
  [NIH example's CLI](https://hpc.nih.gov/apps/deeptmhmm.html), the wrapper can use
  `exec /path/to/DeepTMHMM --fasta "$1" --output-dir "$2"`. Use absolute paths to local scripts,
  or use a container wrapper with the appropriate mounts. Use the selected hardware in that wrapper and record
  it in the configuration. DTU lists separate licensing requirements for commercial on-premises
  use. [DTU service and licensing](https://services.healthtech.dtu.dk/services/DeepTMHMM-1.0/)
- **Upload existing topology predictions (.3line)** works offline. Run DeepTMHMM independently using
  the downloaded FASTA, then upload `predicted_topologies.3line`. You can include optional
  reports such as `TMRs.gff3` and report the version if you know it. Press **Validate uploaded
  topology**. A prediction must identify the same original protein and reproduce its full sequence.

## 3. Resume a prediction

You can leave the page while a worker runs. Reopen the same FASTA preparation and press
**Refresh topology status**. Progress counts verified sequences across batches. **Retry failed
predictions** skips finished work and can resume waiting for a recorded BioLib job. Use **Cancel
prediction** to stop local work or waiting. For BioLib, select **Also request cancellation on
BioLib** to ask the provider to cancel as well. Check the job details for confirmation.

Identical sequences reuse verified predictions for the same execution mode, model configuration
and release, even across different IDs. Each result identifies its source and cache status.

## 4. Check the proteins and helices

| Label | Meaning |
|---|---|
| `M` | Alpha-helical transmembrane residues |
| `I` | Intracellular or inside |
| `O` | Extracellular, luminal or outside |
| `S` | Signal peptide |
| `B` | Beta transmembrane strand |
| `P` | Periplasmic region |

Review the protein summary. Use **Review protein** to display one topology, its raw and validated
labels, provenance, and contiguous `M` segments. The coordinates are one-based and inclusive.
The orientation uses the adjacent inside/outside labels when both are available and indicate
opposite sides.

`TM` and `SP+TM` can pass validation with at least one helix. `SP` indicates a signal peptide
without a helix, and `GLOB` indicates a globular prediction. `BETA`, `B`, and `P` require
review because Transept's optimization treats alpha helices as the transmembrane unit. Unknown
labels and unsupported classifications also need review. Use **Exclude selected protein** or
upload a corrected annotation with its scientific justification. At least two compatible proteins
must remain. Predicted labels and boundaries are hypotheses about the supplied sequence and
may differ from experimental or benchmark annotations.

## 5. Save the topology preparation

Press **Save topology preparation**, then **Download topology predictions**. The filename is
`<dataset_name>_predicted_topologies.3line`. Every record has an internal ID and classification,
the original uppercase amino acids, and one validated label per residue. **Download TM segment
report** exports counts and orientations for individual helices in CSV.

The saved draft shows **Structures pending**. The FASTA workflow will acquire and map structures
in Phase 5. Structural optimization requires usable, comparable structural information for at
least two distinct proteins.

Hallgren et al. (2022). *DeepTMHMM predicts alpha and beta transmembrane proteins using deep neural
networks*. bioRxiv preprint, article 2022.04.08.487609, posted April 10, 2022.
[DOI 10.1101/2022.04.08.487609](https://doi.org/10.1101/2022.04.08.487609)
