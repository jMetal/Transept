# AGENTS.md

Guidance for AI coding assistants (and humans) working on **Transept**, the graphical interface of Transept.

## What this project is

A Streamlit interface for Transept core (a Java tool in its own repository,
<https://github.com/jMetal/Transept-core>). Transept never reimplements the algorithm: it builds
the command line of the core's `run` command,
launches the jar as a detached process, and reads the files the tool writes. Those files and the
command-line options are the contract between both projects; they are documented in
Transept core's `docs/reference/cli.md` and `docs/reference/outputs.md`.

## Layout

| Path | Role |
| --- | --- |
| `app.py` | Navigation shell (`st.navigation`), built from `transept/sections.py` |
| `pages/` | One script per page; only `st.session_state` survives between them |
| `transept/sections.py` | The pages grouped by use case (Explore, Optimize, Analyze, Learn): the single source of the menu and the cards of the home page |
| `transept/settings.py` | Paths of the jar and the runs, and the repositories of datasets (`TRANSEPT_HOME`, `TRANSEPT_CORE_JAR`, `lib/`, `examples/`) |
| `transept/datasets.py` | Datasets, seed tools and topology files of a data directory |
| `transept/dataset_check.py` | The checklist and contents of a dataset, without Streamlit: one report for every page |
| `transept/options.py` | The options of `run` offered by Transept; keep them in step with the CLI |
| `transept/dataset_builder.py`, `distances.py` | A dataset from the files of the user: laid out in `.staging/`, checked, then moved to `datasets/`; distances from PDB files |
| `transept/algorithms.py` | The catalogue of the `algorithms` command of the jar, and what each formulation means |
| `transept/reference_scores.py` | Alignments compared with the reference, by the `score` command of the core; cached in `runs/scores/` |
| `transept/tutorials.py` | The tutorials of `docs/tutorials/`, one entry per tutorial in the Learn section of the menu; a new file there appears without touching the code |
| `transept/runner.py` | Command line, detached launch, cancellation |
| `transept/series.py` | Series of runs: a detached process launches ordinary runs (`<series>_seed_<seed>`), a few at a time |
| `transept/series_analysis.py`, `series_view.py` | What independent runs give together, without Streamlit, and its view in Results |
| `transept/runs.py` | State of a run and reading of its files |
| `transept/front.py`, `charts.py`, `alignment.py` | Non-dominated solutions, figures, alignment viewer |
| `transept/ui.py` | Page paths and the selected run |
| `transept/analysis.py`, `ensemble.py`, `tracks.py` | An alignment per protein and per helix, the alignments of a front taken together (agreement, medoid, support), and the tracks of every column and residue |
| `transept/generic_numbers.py` | GPCRdb generic residue numbers of the receptors, fetched only on request and cached in `gpcrdb/` |
| `transept/uniprot_import.py` | Proteins from UniProt and AlphaFold DB for Add dataset, fetched only on request and kept in `downloads/` |
| `transept/baselines.py`, `internal_seeds.py` | Objective values of the seeds (`baseline` command) and internal seeds (`seeds` command) |
| `transept/repair.py` | The gaps inside helices of any alignment moved out, with the `repair` command |
| `transept/spaces.py`, `parameter_space.py`, `parameter_form.py`, `configuration.py` | The Evolver parameter spaces read from the jar, and the form and strings of a configuration |
| `transept/exports.py`, `superposition.py`, `structure_export.py`, `structure_chart.py` | Downloads in other formats, structures superposed by an alignment, for ChimeraX and PyMOL and in 3D |
| `transept/wizard_view.py`, `wizard_layout.py`, `wizard_state.py`, `wizard_steps.py` | Custom datasets dashboard, navigation and step state restored from preparation files |
| `transept/fasta_preparation.py`, `fasta_view.py`, `draft_revision.py` | FASTA validation, persistent drafts, snapshots and edits |
| `transept/protein_identification.py`, `identification_jobs.py` | User-requested identification with UniProt, UniParc and BLAST, with results saved per protein |
| `transept/topology_preparation.py`, `topology_predictions.py`, `topology_predictor.py`, `topology_jobs.py`, `topology_view.py` | Topology imports, optional DeepTMHMM adapters, detached jobs, sequence checks and review |
| `transept/structure_providers.py`, `structure_mapping.py`, `structure_preparation.py`, `structure_jobs.py`, `structure_view.py` | Requested AlphaFold DB and RCSB searches, residue mapping, coverage compatibility, saved evidence and publication |
| `transept/seed_aligners.py`, `seed_inputs.py`, `seed_jobs.py`, `seed_reports.py`, `seed_view.py`, `draft_seeds.py` | Local aligner discovery, input preparation, detached workers, evaluation, review and validated seed snapshots |
| `transept/dataset_identity.py`, `content_cache.py` | Persistent dataset UUIDs, revision matching, file digests and atomic report publication |
| `transept/disclosure.py` | Provider notices and submission-specific authorization in the wizard and results |
| `transept/platform_support.py` | CPU availability and file locks for local workers |
| `transept/home_panel.py`, `branding.py` | What the home page shows, and the logo |

## Rules

- Restore drafts and worker state from files under `.staging/.fasta-preparations/`. Keep managed
  UUIDs in the repository's `.dataset-ids/` and external ones under `runs/dataset-identities/`.
- Check the configured jar's `run --help` before creating a run or series. Keep the dataset UUID
  and prepared seed directory when required. Test changes to the revision format against the jar.
- Read per-protein mapping coverage through `structure_mapping.structural_coverage`. The aligned
  pair objective has its own meaning.

- The state of a run comes only from files: `metadata.json` (written last by the tool) means
  finished, `error.json` failed; `runs/jobs/<dataset>/<run-id>/` holds the PID, the log and the
  cancellation mark. Never keep run state only in memory.
- The state of a series also comes only from files: `runs/series/<dataset>/<series-id>/` holds what
  it asks for, the PID of its process and the cancellation mark.
- Independent runs must not add decisions for the user: `options.runs_at_a_time` decides how they
  share the cores, and a single run is shown like one run of a series.
- The tool refuses to write into an existing run directory: never create
  `runs/ejecuciones/<dataset>/<run-id>/` from Transept.
- Several repositories can hold datasets with the same name, so a dataset is identified by its name
  and data directory: a run by the `dataRoot` of its `config.json`. Anything cached per dataset must
  also depend on the data directory.
- When Transept core adds or removes an option value, update `transept/options.py`.
  `tests/test_options_drift.py` compares it with the help of the configured jar and fails when
  they differ (it is skipped if the jar is not available).
- Test the logic in `transept/` with pytest, and every page with `streamlit.testing.v1.AppTest`
  (`tests/test_pages.py`). Tests use the fixtures of `tests/conftest.py` (an isolated home,
  a toy data directory, runs in every state); they must not need the real jar or data.
- `make lint` and `make test` must pass before every commit. Follow `GIT_GUIDELINES.md`.
- Work on a branch started from `develop` and merge it through a pull request into `develop`; only
  the maintainers bring `develop` into `main`. Assistants push or open pull requests only when
  asked.
- Keep provider notices beside the action that sends data. Use `disclosure.authorize` for
  sequence and checksum requests, including manual retries. Never restore consent from a
  previous job. Test with mocked transports and temporary synthetic drafts.
- Check worker support before creating job files. Probe aligners independently of the
  platform of the optional installer. Preserve PATH and `TRANSEPT_ALIGNER_*` overrides.
- GPCRdb, UniProt and AlphaFold DB are contacted only when the user presses a button, never on
  page load.
- Code, comments and documentation in English.
- Everything must also work in the Docker image, with no display and with only mounted folders: no
  native dialogs, and files must be reachable by upload or by a typed path. `TRANSEPT_HOME` is `/data`
  there. The image copies only what `.dockerignore` allows, so a new top-level folder must be added.
- Transept runs on the machine of the user: no authentication, no remote execution from the
  interface. Runs that take days are meant to run elsewhere, from a package generated by Transept,
  and their results are imported to analyse them here. So a run must be analysable from its files
  alone, without relying on paths of the machine that ran it.
- `examples/GPCRdb/` holds one small dataset (`classT2_19`) copied from Dataset_Structural_GPCRs
  v1.0.0; keep it small and do not add run outputs or large data to the repository.
- Internal notes and review documents do not belong in this repository.
