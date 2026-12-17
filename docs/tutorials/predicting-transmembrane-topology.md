# Predicting transmembrane topology with DeepTMHMM

| | |
|---|---|
| **Level** | Basic |
| **Version** | Transept development version with topology preparation |
| **Time** | Review depends on cohort size. Hosted prediction time depends on the BioLib queue and input. |
| **Machine** | Ubuntu or WSL2 with Transept installed |
| **Prerequisites** | A saved FASTA preparation with at least two proteins. BioLib credentials, a licensed local installation, or an existing three-line file. |

## 1. Open a FASTA preparation

In **Add your own dataset**, upload a multi-FASTA file with one header and the
unaligned residues for each protein. Save the preparation and select the proteins to include.
[Import protein FASTA](import-protein-fasta.md) covers sequence validation and optional lookup.
Identification helps discover candidate structures later. Both predictor modes use the original
uploaded sequence in uppercase, including mutations and isoforms, and require no UniProt accession.

Download **FASTA for topology** to run the same input independently. The internal IDs in this file
are the IDs expected in downloaded or uploaded predictions.

## 2. Set up BioLib for remote predictions (optional)

1. Open [BioLib](https://biolib.com/) and sign in or create an account.
2. Open [API tokens](https://biolib.com/settings/api-tokens/) in your signed-in account,
   create a token and copy it securely. The [official SDK login guide](https://biolib.com/docs/using-applications/python/#login)
   links to this page. No token is needed for local prediction or offline uploads.
3. From the Transept checkout, install the optional SDK in the same Conda environment used
   by Streamlit. The `biolib` extra pins `pybiolib==1.4.708`; the remote application is pinned
   separately to DeepTMHMM 1.0.24.

   ```bash
   conda activate transept
   cd ~/Transept
   python -m pip install '.[biolib]'
   ```

   For a development checkout, use `python -m pip install -e '.[biolib]'` so detached workers
   started outside the checkout import the current source.
   For standard installation without the SDK, use `python -m pip install .`.
4. In Bash on Ubuntu or WSL2, enter the token without displaying it or writing it into
   shell history. Stop any existing Streamlit server before restarting it.

   ```bash
   read -rsp 'BioLib token: ' BIOLIB_TOKEN
   printf '\n'
   export BIOLIB_TOKEN
   ```

5. Check the SDK and the presence of the environment variable without displaying the token.

   ```bash
   python -c "from importlib.metadata import version; print(version('pybiolib'))"
   python -c 'import os; print("Token configured" if os.getenv("BIOLIB_TOKEN", "").strip() else "Token missing")'
   ```

   Presence does not prove authentication. The first authorized remote request tests access.
6. Start the server from the same terminal with `make run`. Its child prediction workers
   inherit the environment. A different terminal or already-running server does not receive
   the new variable automatically. Configure it again after opening a new shell.
7. In **Add your own dataset**, reopen your preparation, choose
   **Predict with DeepTMHMM — recommended**, check the SDK and token status, authorize the
   sequence transfer and press **Predict transmembrane topology**. Review the job details,
   refresh the status, review the predicted helices and save the topology preparation.

A manual retry of a remote prediction needs fresh authorization. A cancellation request
cannot recall an uploaded FASTA. See [external services](../reference/external-services.md).

### Optional persistent configuration

Prefer an OS secret manager. Alternatively, on a trusted single-user Linux host, store the
raw token in a protected local file outside the checkout (not on a shared Windows mount).
The following commands replace an existing token file; never use them with shell tracing enabled.

```bash
mkdir -p ~/.config/transept
chmod 700 ~/.config/transept
read -rsp 'BioLib token: ' BIOLIB_TOKEN
printf '\n'
(umask 077; touch ~/.config/transept/biolib-token; chmod 600 ~/.config/transept/biolib-token; printf '%s\n' "$BIOLIB_TOKEN" > ~/.config/transept/biolib-token)
unset BIOLIB_TOKEN
```

In a new Bash terminal, load the token without sourcing executable shell code:

```bash
conda activate transept
cd ~/Transept
IFS= read -r BIOLIB_TOKEN < ~/.config/transept/biolib-token
export BIOLIB_TOKEN
make run
```

Do not commit tokens, print them in logs, pass them as command-line arguments, or store them in
scientific metadata. Revoke and replace any exposed token. For a container, the SDK and token
must be available inside the container; the host Conda installation does not install them there.

### Troubleshooting

| Problem | What to do |
| --- | --- |
| SDK missing | Install the `biolib` extra in the server's environment. |
| Token missing | Export `BIOLIB_TOKEN` and restart Streamlit from that shell. |
| Invalid or expired token / authentication failed | Create a valid token and restart the server. |
| Access denied | Check account and application permissions. |
| Streamlit is already running | Stop it and restart it with the configured environment. |
| Rate limit, account quota or provider queue | Check the BioLib account and wait or retry as appropriate. |
| Network or provider failure | Check connectivity and provider status; inspect existing jobs before retrying. |
| No Internet | Upload existing `.3line` predictions. |
| Confidential sequences | Use an authorized local installation or offline upload. |

## 3. Choose where to predict

DeepTMHMM uses a protein language model and a topology model to assign a protein type and a label
to each residue. Select one of these routes in **Transmembrane topology**.

- **Predict with DeepTMHMM — recommended** sends batches to BioLib's DeepTMHMM 1.0.24 app.
  Follow the setup instructions above before starting Streamlit. Review the submission notice
  and check the authorization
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

## 4. Resume a prediction

You can leave the page while a worker runs. Reopen the same FASTA preparation and press
**Refresh topology status**. Progress counts verified sequences across batches. **Retry failed
predictions** skips finished work and can resume waiting for a recorded BioLib job. Use **Cancel
prediction** to stop local work or waiting. For BioLib, select **Also request cancellation on
BioLib** to ask the provider to cancel as well. Check the job details for confirmation.

Identical sequences reuse verified predictions for the same execution mode, model configuration
and release, even across different IDs. Each result identifies its source and cache status.

## 5. Check the proteins and helices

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

## 6. Save the topology preparation

Press **Save topology preparation**, then **Download topology predictions**. The filename is
`<dataset_name>_predicted_topologies.3line`. Every record has an internal ID and classification,
the original uppercase amino acids, and one validated label per residue. **Download TM segment
report** exports counts and orientations for individual helices in CSV.

The saved draft shows **Structures pending**. Continue in **Structural preparation** to acquire and map structures. Structural optimization requires usable, comparable structural information for at
least two distinct proteins.

Hallgren et al. (2022). *DeepTMHMM predicts alpha and beta transmembrane proteins using deep neural
networks*. bioRxiv preprint, article 2022.04.08.487609, posted April 10, 2022.
[DOI 10.1101/2022.04.08.487609](https://doi.org/10.1101/2022.04.08.487609)

Continue with [Preparing protein structures](preparing-protein-structures.md) after saving topology.

Use the [custom dataset wizard](../reference/dataset-wizard.md) to open a saved preparation,
move between steps or create a new revision after publication. The legacy Add dataset route
continues to support checklist imports.
