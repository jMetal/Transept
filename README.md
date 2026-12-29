# Transept

_Multiobjective, structure-guided alignment of transmembrane proteins._

Transept aligns transmembrane proteins, such as G protein-coupled receptors (GPCRs), using their
topology and AlphaFold2 structures. It refines the alignments of existing tools (or alignments it
computes itself) with multiobjective evolutionary algorithms, and offers a set of alternative
alignments that trade sequence and structural consistency. This repository is the graphical
interface: launch runs, follow them while they are active, and explore the alignments they find,
without using the command line. The engine is [Transept core](https://github.com/jMetal/Transept-core).

New to Transept? Start with the [Overview](docs/tutorials/overview.md): what it is for, who it is for
and its usual workflows, also available inside the tool.

> **Target version 1.0.0.** For local use. Please report problems and suggestions in the
> [issues](https://github.com/jMetal/Transept/issues).

## What it does

The pages are grouped by what you want to do; the home page has a card for each one.

| Section | Page | |
| --- | --- | --- |
| | **Home** | What Transept offers; checks that Java, the core jar and the data are available, edits the path of the jar, and switches the expert mode |
| **Explore** | **Datasets** | The datasets of your repositories, and whether each one is ready to use (its checklist, proteins and seed alignments); add other data directories, and go straight to optimising a dataset |
| | **Add dataset** | Import proteins from UniProt accessions or existing files using the original checklist-based workflow |
| | **Add your own dataset** | Prepare a new dataset from protein FASTA in six steps; review and resume drafts, generate or import alignments, publish validated datasets and create editable revisions |
| | **Algorithms** | What you can optimise with: NSGA-II with its parameter space and, in expert mode, every algorithm, read from the core jar; the objectives and operators; go straight to using an algorithm |
| **Optimize** | **New run** | Choose a dataset, review its seed alignments and launch one or several independent runs with NSGA-II and its recommended configuration, which can be changed; in expert mode, choose also the objectives and any other algorithm. Shows the equivalent command line |
| | **Monitor** | Follows runs live: the runs in progress in blue and the finished ones in grey; stops them early keeping the results found so far (to analyse a long run without waiting), cancels them, or shows why one failed |
| | **History** | Every run with its state; open one in the monitor or the results, or move runs, or all the independent runs of a launch, to the trash (restorable until it is emptied) |
| **Analyze** | **Results** | The alignments of a finished run with their extremes, knee, medoid and seed alignments, and how much they agree (so the user does not have to choose among them, and sees when the choice matters); pick an alignment from the chart, the table or a list, browse it helix by helix (gaps that break a helix in red) with tracks of how robust each column is across the alignments found (and a download without the unreliable columns), the AlphaFold confidence (pLDDT) where available and the conservation, colouring the residues by any of them, checked against the GPCRdb generic numbers of the receptors (x.50 positions and motifs), compare it with a seed or another solution, and download it as FASTA, Clustal, Stockholm with topology or Jalview features, or with the structure models superposed according to it, ready to open in ChimeraX or PyMOL. The 3D tab draws those structures superposed, to see whether the residues of a column coincide in space. With three objectives, the front is drawn in 3D and in its three two-objective projections. With a reference alignment, every alignment shows its Pair F1, TM-pair F1, TM-gap rate and coverage, beside the seeds |
| | **Results of independent runs** | The fronts of the runs in grey and their aggregate in blue, how much the alignments of the aggregate agree, its knee and medoid (a consensus of the runs), their GPCRdb consistency once fetched, a summary with medians, and the best alignment beside the seeds; the detailed analysis of any alignment of the aggregate (its knee at first), with the support of its columns measured by the other runs, or open it in its run |
| | **Repair alignment** | Moves the gaps that split a transmembrane helix out of an alignment made with another tool (one of the dataset or your own FASTA), without any search; shows the gaps inside helices before and after and, with a reference, how Pair F1, TM-pair F1, TM-gap rate and coverage changed; download the repaired alignment |
| | Compare | Coming soon: compare runs, seed alignments and alignments of other tools |
| **Learn** | One entry per tutorial | Step-by-step guides, including FASTA import, transmembrane topology prediction, structural preparation and seed alignment generation |

## Prepare your own dataset

The **Add your own dataset** workspace guides researchers from raw protein FASTA to a published
dataset available in **Datasets** and **New run**. Choose **New dataset** to begin. UniProt
accessions are recommended as FASTA identifiers, but custom identifiers are supported.
Each step saves its validated artifacts:

| Step | Workflow |
| --- | --- |
| 1. Sequences and UniProt | Upload FASTA, normalize identifiers, choose proteins and optionally verify UniProtKB accessions, search UniParc by checksum and search with EMBL-EBI BLASTp. Unique exact matches are verified against current UniProtKB sequences; ambiguous matches require review. |
| 2. Transmembrane topology | Predict with BioLib DeepTMHMM or a licensed local installation, or import existing three-line predictions offline. Review the original sequence, residue labels and helix segments before validation. |
| 3. Protein structures | Retrieve models from AlphaFold DB, search experimental RCSB PDB structures or upload PDB/mmCIF files. Review candidates, model, chain, residue correspondence and sequence/TM coverage. |
| 4. Distance matrices | Normalize validated Cα coordinates, generate distance matrices and residue indices, inspect a sampled heatmap and verify the inputs with Transept core. |
| 5. Seed alignments | Generate or import Kalign, MAFFT, MUSCLE5, ClustalW, FoldMason, US-align, mTM-align and MUSTANG alignments. Validate the original sequences, compare objective reports, inspect provenance and select the active validated variant of each tool. Internal BioJava seeds are available through the engine when no precomputed alignments exist. |
| 6. Review and publication | Inspect readiness, scientific inputs and provenance; publish the dataset for optimization. |

The dashboard offers **Continue preparation**, **View** and **Edit**. The shared stepper tracks
validated completion independently from the active screen and shows the dataset revision and
last save time. The topology viewer displays predictions for each protein.

Drafts use a persistent UUID, with saved artifacts, detached jobs and resumable steps. A published
revision is read-only and can serve as the starting point for a new editable revision. Changing
sequences, topology or structures invalidates dependent results; compatible inputs and caches
can be reused. Identifiers, prediction inputs, mappings, source structures and selected seeds
remain traceable. Provider requests and computations begin only on explicit actions, not on
opening a screen or navigating between steps.

See the [wizard reference](docs/reference/dataset-wizard.md) and the tutorials on
[FASTA import](docs/tutorials/import-protein-fasta.md),
[topology prediction](docs/tutorials/predicting-transmembrane-topology.md),
[structural preparation](docs/tutorials/preparing-protein-structures.md) and
[external seed generation](docs/tutorials/generating-seed-alignments.md). For file formats and
validation rules, see the [FASTA](docs/reference/fasta-preparation.md),
[topology](docs/reference/topology-preparation.md) and
[structure](docs/reference/structural-preparation.md) references.

### Updated core compatibility and seed behavior

Build Transept core from the corresponding updated repository before launching runs. Transept
checks the JAR's `run --help` for required dataset-identity and internal-seed-directory options.
It records the exact engine digest, persistent dataset UUID and revision, validates inputs
again on launch, and associates results with the recorded input revision.

**Automatic seed discovery:** New run displays the available seed candidates without a manual
selector. Transept core validates all precomputed FASTA files in filename order, removes invalid
and duplicate alignments and uses internal BioJava seeds only if no FASTA files exist.
One valid external seed is sufficient; an all-invalid directory blocks optimization.
Publish a new dataset revision to change the available alignments. Results read the actual
methods from `metadata.json` and retain support for historical configurations.

Results distinguish per-protein structural mapping coverage from TM-only mapping coverage,
aligned-pair coverage and reference pair-count ratio. Historical results using the
`structuralCoverage` alias remain readable. Dataset checks and file digests are cached by
input identity; missing baseline and reference reports are computed in background jobs and
published only when their inputs still match. The Monitor counts generations using the offspring
size and reports unchanged best values as information, without recommending stopping the search.

Read the [dataset validation and caching reference](docs/reference/dataset-caching.md) and
the [core CLI reference](https://github.com/jMetal/Transept-core/blob/main/docs/reference/cli.md)
for the interface contract.

## Installation

### What you need

| | |
| --- | --- |
| **Operating system** | macOS or Linux. On Windows, use [WSL](https://learn.microsoft.com/windows/wsl/install) or [Docker](#running-transept-with-docker) (not tested yet) |
| **git and make** | macOS: `xcode-select --install`. Debian/Ubuntu: `sudo apt install git make` |
| **Conda** | [Miniforge](https://github.com/conda-forge/miniforge) is recommended; Anaconda or Miniconda also work. Conda installs Python, Java and Maven for Transept, in an environment of its own: you do not need to install them yourself |
| **Disk and network** | About 2 GB, downloaded once: the Conda environment and the libraries of Transept core |
| **Web browser** | Any recent one: Transept opens in it |

Nothing else is needed: on a fresh Ubuntu machine with only git, make and Anaconda installed, these
steps are enough. Python, Java and Maven do not have to be installed beforehand, and versions already
on the computer are not touched.

Check that the tools are available (each command prints a version):

```bash
git --version
make --version
conda --version
```

### Steps

1. Get Transept and its engine, [Transept core](https://github.com/jMetal/Transept-core), side
   by side in the same folder:

   ```bash
   git clone https://github.com/jMetal/Transept.git
   git clone https://github.com/jMetal/Transept-core.git
   cd Transept
   ```

2. Install (about five minutes the first time):

   ```bash
   make setup
   ```

   It creates the `transept` Conda environment, builds the core jar in `../Transept-core` with
   the Maven of that environment, and copies it to `lib/`. It ends with
   `Copied ../Transept-core/target/transept-core-<version>-jar-with-dependencies.jar to lib/transept-core.jar`.

3. Start Transept:

   ```bash
   make run
   ```

   The terminal shows `URL: http://localhost:8501` and the browser opens that page (open it by
   hand if it does not). Keep the terminal open while you use Transept; `Ctrl+C` stops it. Runs
   already launched keep running when Transept stops, and it finds them again on the next
   `make run`.

Transept only listens on your own machine (`localhost`): it is not reachable from the network.

To update Transept later, run `git pull` in both folders, then `make setup` (it updates the
environment) and `make core` (it rebuilds the jar) in `Transept`.

If you already have the jar (`transept-core-<version>-jar-with-dependencies.jar`), you do not need
Transept-core: run `make setup JAR=/path/to/the.jar` instead.

### Sharing data with external services

Review [external services and local files](docs/reference/external-services.md) before
working with confidential or unpublished proteins. Requests start from explicit actions.
Sequence submissions and UniParc checksum searches require authorization. Imported
topologies, structures and alignments can be used offline.

### Optional BioLib support for DeepTMHMM

The standard application does not require BioLib (`python -m pip install .` from the checkout).
For hosted topology prediction, install the optional client in the `transept` environment:

```bash
conda activate transept
cd ~/Transept
python -m pip install '.[biolib]'
```

For development, use `python -m pip install -e '.[biolib]'`. This extra pins the SDK to
`pybiolib==1.4.708`. Create a [BioLib account](https://biolib.com/) and obtain an
[API token](https://biolib.com/settings/api-tokens/). Configure it before starting the server:

```bash
read -rsp 'BioLib token: ' BIOLIB_TOKEN
printf '\n'
export BIOLIB_TOKEN
make run
```

Restart any already-running server. Token presence is not proof of authentication. Do not
commit or display credentials. See the [topology tutorial](docs/tutorials/predicting-transmembrane-topology.md)
for verification, secure persistence, troubleshooting and offline alternatives. Local and offline
prediction modes do not need the SDK or a token. Docker users must configure the SDK and token
inside their container; these host Conda commands do not modify the Docker image.

### Optional aligners

On Linux x86-64, run `make plan-aligners` to preview the pinned Conda transaction, then
`make install-aligners` to install the optional external aligners in the existing `transept`
environment. In **Add your own dataset**, open **Alignments** to generate, validate and
compare seed alignments. See [Generating seed alignments automatically](docs/tutorials/generating-seed-alignments.md)
for the workflow and the optional Docker setup.

The pinned install recipe targets Linux x86-64, including x86-64 WSL. On macOS and
Linux ARM64, provide supported local executables on PATH or set the corresponding
`TRANSEPT_ALIGNER_*` variable. The standard Docker image omits the optional binaries.
Detached workers need POSIX process groups and file descriptors. Use WSL or a Linux
container on Windows. See [platform guidance](docs/reference/seed-aligners.md#platforms-and-discovery).

### Your first run

1. **Home** should say _Ready_, with the Java version and _1 dataset in 1 repository_ (the
   example). If it lists problems instead, see [Troubleshooting](#troubleshooting).
2. Open **New run**. The dataset is `Retinal`, the seed alignments are its precomputed ones,
   repaired, and the algorithm is NSGA-II with its recommended configuration and 50 000
   evaluations. Press **Launch**. (The example of **Home** runs the same search with 10 000
   evaluations, as a quick demonstration.)
3. **Monitor** follows the run: evaluations and the best values of both objectives. The duration depends on the evaluation budget and computer.
4. When it finishes, open **Results**: every dot of the chart is an alignment; pick one to see
   it helix by helix, compare it with the seed alignments and download it.

To prepare a different set of external seed alignments, use **Add your own dataset** and publish
a revision with the intended validated FASTA files. See [automatic seed discovery](#updated-core-compatibility-and-seed-behavior).

### Troubleshooting

| Message or problem | What to do |
| --- | --- |
| `conda: command not found` | Install Miniforge, then open a new terminal |
| `make setup` ends with _No jar found_ | Clone Transept-core next to Transept (step 1) and run `make setup` again, or pass a jar with `make setup JAR=/path/to/the.jar` |
| `make setup` fails while building the jar | Check the network connection (Maven downloads the libraries of Transept core) and run `make core` |
| Home: _Java was not found_ | Run `make setup` again, and start Transept with `make run` (it uses the Java of the environment) |
| _This core JAR lacks ..._ or _still uses manual seed selection_ | Check `java -jar lib/transept-core.jar run --help`. All launches need `--dataset-id`. Internal seeds also need `--internal-seeds-directory`. Select a compatible jar in Home settings or update the sibling core and run `make core`. |
| Home: _The jar was not found at ..._ | Run `make setup JAR=...`, or set the path of the jar in the **Settings** of the home page |
| Datasets: _... does not look like a data directory_ | Add a folder with `sequences/tmregions/`, such as the `Data` folder of the v2 benchmark |
| A dataset is _Not usable_ | **Datasets** shows what is wrong in its checklist |
| `Port 8501 is already in use` | Transept (or another Streamlit app) is already running: use that one, or stop it |
| A run fails | The **Monitor** shows why; the full output of the run is in `runs/jobs/<dataset>/<run-id>/log.txt` |

To remove Transept, delete the `Transept` folder and the environment:
`conda env remove -n transept`. Deleting the folder also deletes what you added and computed in it
(`datasets/`, `runs/` and `settings.json`), unless `TRANSEPT_HOME` keeps them elsewhere: copy
anything you want to keep first.

## Running Transept with Docker

Docker runs Transept with its own Python and Java, on Linux, macOS or Windows. You need
[Docker](https://docs.docker.com/get-started/get-docker/) and, for now, the same two repositories
and Conda environment to build the image, because it is not published yet:

```bash
make image       # builds the jar, and then the image
make run-image   # starts it; open http://localhost:8501
```

`make run-image` runs this command:

```bash
docker run --rm -p 127.0.0.1:8501:8501 -v transept-data:/data transept
```

| Part | What it does |
| --- | --- |
| `--rm` | Deletes the container when it stops; your data are not in it |
| `-p 127.0.0.1:8501:8501` | Makes Transept reachable only from your machine |
| `-v transept-data:/data` | Keeps your runs, datasets and settings in a volume called `transept-data` |

Press `Ctrl+C` to stop it. **Stopping the container stops its runs**, unlike closing the browser, so
keep it running until they finish. Results are the same as without Docker.

| To... | Do this |
| --- | --- |
| Use a folder of datasets of your computer | Add `-v /path/to/Dataset_Structural_GPCRs/Data:/datasets:ro` to the command, and add `/datasets` on the **Datasets** page |
| Add your own proteins | Upload the files on the **Add dataset** page; a folder must be mounted as above first |
| Copy your results out | `docker run --rm -v transept-data:/data -v "$PWD":/out --entrypoint cp transept -r /data/runs /out` |
| Delete all your data | `docker volume rm transept-data` |
| Give it more CPU or memory | On macOS and Windows, in **Settings > Resources** of Docker Desktop |
| Use the command line of Transept core | `docker run --rm --entrypoint java transept -jar /app/lib/transept-core.jar --help` |

`make image` builds the image for the architecture of your machine. `make image-multiarch` builds it
for both Intel and ARM machines (`linux/amd64` and `linux/arm64`), emulating the other one, which
takes longer.

On Windows, Docker Desktop needs WSL 2; this has not been tested yet.

## Data

### Included example: no additional download needed

Transept includes `examples/Data/`, containing the **Retinal** panel (seven receptors) copied
unchanged from the v2.0.0 archive. It has sequences, predicted topologies, seven PDB models,
seven distance matrices with residue indices, eleven candidate seed alignments and a GPCRdb
reference alignment. The core validates and deduplicates seeds automatically. The **Examples**
repository and **Run the example** button use this panel. See [example data and licence](examples/README.md).

### Full GPCR benchmark: separate download

For the complete benchmark, download it separately from
[GitHub](https://github.com/TM-M2StructAlign/Dataset_Structural_GPCRs) or
[Zenodo v2.0.0](https://zenodo.org/records/25472224) (approximately 621 MB for the archived ZIP).
Version 2.0.0 includes 316 unique full-sequence GPCRs across 15 biological panels and 28
active/inactive state-specific datasets (14 paired panels), for 43 dataset directories in total. For reproducible experiments use the
archived version; later changes to alignment files on GitHub are not part of that archive.

```bash
git clone --branch v2.0.0 --depth 1 https://github.com/TM-M2StructAlign/Dataset_Structural_GPCRs.git
```

Alternatively, download and extract the ZIP from [Zenodo](https://zenodo.org/records/25472224).
For newer, unarchived changes, use the live `master` branch instead:

```bash
git -C Dataset_Structural_GPCRs fetch origin master:refs/remotes/origin/master
git -C Dataset_Structural_GPCRs switch --track origin/master  # first time
git -C Dataset_Structural_GPCRs pull --ff-only
```

The data root in v2.0.0 is `Dataset_Structural_GPCRs/Data/` (not the v1.0.0 `GPCRdb/` folder).
It contains:

| Path relative to `Data/` | Contents |
| --- | --- |
| `sequences/fasta/` | Unaligned receptor sequences |
| `sequences/tmregions/` | Three-line transmembrane topologies |
| `alphafold_pdb/<dataset>/` | Protein structures |
| `distances/<dataset>/` | C-alpha distance matrices and residue indices |
| `precomputed/<dataset>/` | Candidate seed FASTA alignments, discovered automatically |
| `GPCRdb_reference_alignments/<dataset>.fasta` | Optional reference for evaluation |

The existing `reference_alignments/<dataset>.fasta` path remains supported for custom and legacy
datasets and takes precedence if both reference files exist. Some archived panel references are partial or
truncated; the dataset checklist warns about incompatible references without blocking optimization.
Reference metrics require a compatible reference.

On the **Datasets** page, open **Repositories**, enter the absolute path to the extracted or
cloned `Data/` folder (for example `/home/user/Dataset_Structural_GPCRs/Data`) and press **Add**.
Its datasets appear in **Datasets** and **New run**. For Docker, mount the data root read-only
with `-v /path/to/Dataset_Structural_GPCRs/Data:/datasets:ro`, then register `/datasets`.
No data download or network request is required to use the included example.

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

To align your own proteins, use [Add your own proteins](docs/tutorials/add-your-own-proteins.md)
or the [dataset wizard](docs/reference/dataset-wizard.md). Historical tutorials with numeric
results based on v1.0.0 use the [older archive](https://doi.org/10.5281/zenodo.23243974);
their values do not describe the new example.

## Independent runs

The search is stochastic, so **Independent runs** in **New run** repeats it with consecutive seeds.
Transept decides how they share the computer: a parallel algorithm uses its threads, so its runs go
one after another; an algorithm that evaluates one solution at a time (SMS-EMOA, MOEA/D, PAES) runs
up to as many runs as cores at a time. The results do not depend on this.

## How it works

Transept runs the core jar as a separate process and talks to it only through files:

```text
Transept (Streamlit) ── java -jar transept-core-...jar run ... ──> runs/ejecuciones/<dataset>/<run-id>/
                                                                     config.json, progress.jsonl,
                                                                     FUN.csv, MSASol<i>.fasta,
                                                                     metadata.json or error.json
```

Runs and series are detached processes: closing or reloading the browser does not stop them, and
reopening Transept finds them again. Everything is kept in plain files:

| Path | Contents |
| --- | --- |
| `runs/ejecuciones/` | What the core writes for each run |
| `runs/series/` | What Transept keeps about each launch of independent runs |
| `runs/jobs/` | What Transept keeps about each run: request, process id, log, cancellation mark |
| `runs/trash/` | Deleted runs, until the trash is emptied |
| `runs/baselines/` | Cached objective values of the seed alignments |
| `runs/scores/` | Cached comparisons of alignments with the reference |
| `datasets/` | Published custom and checklist-imported datasets (the repository _My datasets_) |
| `.staging/.fasta-preparations/` | Persistent UUID-scoped preparation drafts, job outputs and revision artifacts |
| `datasets/.dataset-ids/` | Managed dataset identity sidecars |
| `runs/dataset-identities/` | Identity records for external datasets |
| `runs/prepared-seeds/` | Dataset- and engine-scoped internal seed caches |
| `downloads/` | Local provider evidence and cached predictions |
| `settings.json` | The path of the jar and the repositories you added |

`TRANSEPT_HOME` moves the settings and the runs to another directory, and `TRANSEPT_CORE_JAR`
sets the jar.

See the [dataset and report cache reference](docs/reference/dataset-caching.md) for validation,
invalidation and background processing.

## Development

```bash
make lint     # ruff check .
make test     # pytest
```

Read [AGENTS.md](AGENTS.md) and [GIT_GUIDELINES.md](GIT_GUIDELINES.md) before contributing.

## Citation

If you use Transept, please cite it as described in [CITATION.cff](CITATION.cff); GitHub also shows
it under "Cite this repository". The changes of every version are in [CHANGELOG.md](CHANGELOG.md).

## License

Transept is free software, distributed under the
[GNU General Public License v3.0](LICENSE).
