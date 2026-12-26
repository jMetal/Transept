# Generating seed alignments automatically

| | |
| --- | --- |
| **Level** | Intermediate |
| **Time** | About 10 minutes to configure, plus the aligners' execution time |
| **Prerequisites** | [A custom FASTA preparation](import-protein-fasta.md). For structural aligners, [accepted protein structures](preparing-protein-structures.md). |
| **You will use** | **Add your own dataset**, **New run** and **Results** |

## 1. Install optional aligners

The standard Transept installation supports internal seeds and imported alignments. On Linux
x86-64, including Ubuntu on WSL2, add the eight external tools to the existing `transept`
environment using the pinned builds in [aligners-linux-64.txt](../../aligners-linux-64.txt).

```bash
conda env export -n transept > transept-before-aligners.yml
conda list -n transept --explicit > transept-before-aligners-explicit.txt
make plan-aligners
make install-aligners
conda list -n transept --show-channel-urls
```

Review the dry run before installing. Check that Python, Java, NumPy, Streamlit, Biopython
and BioLib keep their installed versions. Both Make targets request a frozen solve with
strict priority over conda-forge and Bioconda. The install target displays Conda's
transaction for approval. The package list reports the resulting builds. Keep the exports
outside version control.

Start with `make run` so Transept can find executables in the `transept` environment. For a
separately installed supported binary, set an absolute path in the shell before starting
Transept, for example `TRANSEPT_ALIGNER_USALIGN=/opt/usalign/bin/USalign make run`.
Use [the configuration reference](../reference/seed-aligners.md) for executable names,
supported versions, Docker installation and upstream documentation.

On Linux ARM64 or macOS, omit the Linux x86-64 installation commands. Provide your
own compatible executables. In Docker, configure tools inside the container. On
Windows, use WSL or Linux Docker for detached jobs. Check the runtime shown in
**Alignments** and the [per-tool diagnostics](../reference/seed-aligners.md).
You can use a single available aligner even if the others are missing.

## 2. Select the aligners

Open **Add your own dataset**, choose **Edit** for your preparation and open **Alignments**.
Choose **Refresh installed aligners** after installing or replacing an executable. The screen
shows its detected version. Missing or unsupported installations and incompatible datasets
include a status message next to the tool. A published dataset opens read-only. Use
**Create editable revision** to add or change seeds for a future publication.

Use the checkboxes or **Select all compatible aligners**, **Select sequence aligners**,
**Select structural aligners** or **Clear selection**. Choices persist with the preparation.
Sequence aligners use the original selected sequences. Structural aligners require an
exactly mapped structure for every selected protein. A missing chain, unresolved region or
missing required atom prevents that structural result from becoming a seed. You can keep the
full cohort and use sequence-based or internal seeds.

## 3. Configure and generate

Start with **Default parameters**. Each adapter requests the output format and protein mode
it needs and uses the tool's native alignment settings. In a tool's **Advanced configuration**
section, change to **Custom parameters** and enable the overrides you want. **Reset to defaults**
clears that tool's overrides. For example, MAFFT's **Auto** is an explicit choice under
**Strategy**. The initial MAFFT configuration uses the native FFT-NS-2 strategy.

Expand **Execution limits** to set the CPU thread budget, maximum concurrent jobs and
timeout per aligner. The initial limits allow two threads where available and one concurrent
aligner. On Linux with `prlimit`, a virtual memory limit can be set per child process.

Press **Generate selected alignments**. Matching validated outputs are reused. **Generate
missing alignments** skips tools with an existing validated alignment. **Regenerate selected
alignments** runs the selected tools again and keeps the earlier results. In **Execution jobs**,
use **Refresh execution status** to see each job's state and elapsed time. You can navigate
away and return, inspect the execution arguments and logs, cancel active jobs, or retry an
interrupted or failed job.

## 4. Inspect and compare

An existing validated alignment is available immediately for inspection and download.
A validated candidate contains each selected protein exactly once and preserves its original
ungapped sequence. A failed structural validation may still leave raw output that you can
inspect under **Execution jobs**. Use **Use this variant for publication** to select a
different validated result from the same aligner. The first validated result becomes active
when there is no current valid alignment for that tool.

With validated distance matrices, open **Alignment results** and enable **Compute and show
core evaluation**. Refresh for the Java scores and optionally plot SOPwTP against lDDT.
Where a reference alignment is present, the table can also show pair precision, recall and
F1, TM-pair F1, and the core's TM-gap metrics. Missing reference values are unavailable.
The **Preview core seed repair** action preserves a separate repaired copy and reports
before/after metrics. Compare candidates in the context of your study and choose which
ones to publish. Objective values at initialization are only a starting point for the search.

## 5. Publish and optimize

Continue to **Review**, select **Publication**, then choose **Publish validated dataset**.
Transept copies the active validated alignments into
`precomputed/<dataset>/<aligner>_<dataset>.fasta`. The preparation retains raw output, logs,
the exact command, input and output checksums and every completed variant. The publication
includes generated-seed provenance under `structure_provenance/<dataset>/seed_alignments/`.

In **New run**, choose your dataset. Transept core automatically inspects all precomputed FASTA
files, skips invalid or duplicate alignments and uses BioJava only if no FASTA files exist.
Keep **Repair the seeds** enabled to use the core's usual repair at run time. A single valid
seed is sufficient to fill a larger population with mutated copies. Publish an editable
dataset revision with the desired files to change the starting set. Use **Results** to compare
the run to its starting seeds recorded in metadata.
