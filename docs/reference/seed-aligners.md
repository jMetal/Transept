# External seed aligners

## Platforms and discovery

The runtime is the system hosting Streamlit. The browser may be on a different machine.

| Runtime | Pinned installation | Local executables and workers |
| --- | --- | --- |
| Linux x86-64 | `make plan-aligners` and `make install-aligners` | POSIX workers, with optional Linux `prlimit` |
| Linux ARM64 | No pinned recipe | Supply compatible ARM64 builds and check each version |
| macOS Intel or Apple Silicon | No pinned recipe | Supply compatible local builds. CPU counts fall back to the system count. |
| WSL | Linux recipe on x86-64 | Use tools accessible inside the Linux distribution |
| Windows native | No pinned recipe | Use WSL or Linux Docker for detached work |
| Docker | No external tools in the standard image | Supply binaries inside the container for its architecture. The example below targets Linux AMD64. |

Use the existing wizard adapters for local external seeds. A nonempty
`TRANSEPT_ALIGNER_<TOOL_ID_IN_UPPERCASE>` overrides PATH. Use an absolute executable
path, without flags. An invalid override is reported so the user can correct it.
Only configure trusted executables. Opening the alignment controls probes local versions
without sending sequences. Refresh after a change to a wrapper or its dependencies.

- **Available** means the version probe matched a supported interface. Input checks
  still apply. Missing tools do not disable other aligners.
- **Not installed** means no executable was found or the override path is missing.
- **Not executable** indicates a permission or executable format problem.
- **Incompatible architecture** indicates an OS architecture error or a failed launch
  with a recognized ELF machine mismatch. A missing recipe alone never causes this status.
- **Compatibility unknown** means the probe failed, timed out or returned an unexpected
  banner. Check the configured path and shared libraries. **Unsupported version** means
  the version was recognized but falls outside the adapter's accepted range.

Workers inherit locked file descriptors through `pass_fds` and use separate sessions
and process groups for cancellation. Keep logs and lock files on writable mounted
storage. A worker that loses its lock can be reported as interrupted. Check its log
before retrying. CPU detection and file locking alone do not provide native Windows
support for this process model.

## Executables and parameters

The Linux x86-64 package file pins CLI builds from conda-forge and Bioconda.
Use the native default mode to pass only integration arguments such as the input path,
protein mode, output representation and CPU allocation. Each tool's custom options are
validated against the detected interface version.

| Tool ID | Conda package and build | Executable and reported version | Default alignment | Custom options |
| --- | --- | --- | --- | --- |
| `kalign` | `kalign3=3.6.0=py312he424501_1`, CLI `kalign=3.6.0=py312hbc31894_1` | `kalign` 3.6.0 | Protein alignment with consistency anchors | Default, fast, recall or accurate mode |
| `mafft` | `mafft=7.526=h4bc722e_0` | `mafft` 7.526 | FFT-NS-2 in amino acid mode | Auto, L-INS-i, G-INS-i or E-INS-i, gap opening and offset. E-INS-i uses the documented zero offset unless overridden. |
| `muscle5` | `muscle=5.3=h9948957_3` | `muscle` 5.3 | Standard alignment with no permutation or perturbation | Super5, guide tree permutation, perturbation seed |
| `clustalw` | `clustalw=2.1=hc52dbad_13` | `clustalw` or `clustalw2` 2.1 | Protein mode, Gonnet matrix and neighbor joining | Native protein matrices, neighbor joining or UPGMA |
| `foldmason` | `foldmason=4.dd3c235=h5021889_0` | `foldmason` 4.dd3c235 | Progressive `easy-msa` with zero refinement iterations | Refinement iterations, refinement seed and optional HTML or JSON confidence report. Custom refinement uses seed 0 unless overridden. |
| `usalign` | `usalign=20241201=h503566f_0` | `USalign` 20241108 | Sequential multiple monomer alignment (`-mm 4`) | Fast mode |
| `mtmalign` | `mtm-align=20220104=h9948957_3` | `mtm-align` 20220104 from its help banner | Native multiple structural alignment | Superposition output filename |
| `mustang` | `mustang=3.2.4=h9948957_0` | `mustang` 3.2.4 | Native alignment with structure superposition | Superposed PDB and RMSD report output switches |

Kalign, MAFFT, MUSCLE5 and FoldMason receive a thread allocation. Each other adapter counts
as one job without passing a native thread argument. Use **Execution limits** to control
parallelism within a batch. One batch at a time uses resources in a Transept home. Each
tool runs in its own process group, with a timeout and cancellation of its descendants.
The CPU allocation is a scheduling budget. Native threads can depend on the tool's build.
A Linux `prlimit` limit applies to each process's virtual address space.

US-align requires at least three structures for its multiple alignment mode. The structure
manifest records the accepted original file and mapping checksums and the original chain and
model, and binds them to the normalized PDB used for the job. US-align and mTM-align use the
accepted Cα correspondence. FoldMason and MUSTANG receive N, Cα, C and O from the preserved
original model, with the verified residue order and consistent alternate locations. A
Cα-only input can therefore satisfy the sequence correspondence check and still lack the
backbone needed by one of these adapters. Such a job reports the missing atom. Transept
adds no coordinates, proteins or residues to complete a seed.

All tools write or emit aligned FASTA. US-align's final diagnostic section is omitted when
converting its alignment. FoldMason's amino acid FASTA is used as the seed and its 3Di FASTA,
guide tree and optional confidence report remain job artifacts. The FoldMason confidence score
is specific to FoldMason. The comparison table computes lDDT with Transept-core.

## Files and dependencies

- `seed-plan.json`, `seed-configurations.json` and `seed-resources.json` store choices under
  the active preparation.
- `alignments/jobs/<batch>/<job>/` preserves the deterministic alias FASTA, any PDBs and input
  lists, a manifest, the stdout and stderr files, original tool outputs and validation.
  If a worker was interrupted, retry to create a new job. Completed outputs survive restarts.
- `seed-artifacts/` and `seed-preparation.json` hold checksum-addressed publication candidates
  and the active variant for each tool. Imported alignments can have unknown executable
  provenance. On publication, `precomputed/<dataset>/<tool>_<dataset>.fasta` holds the
  canonical alignment and generated provenance goes into the dataset's structure provenance.
- `alignments/reports/` holds content-keyed core evaluation reports. Repair previews have
  their own files under `alignments/repairs/`.

An execution cache hit requires the same ordered cohort, sequences, adapter input format,
tool version and identity, parameter overrides and thread allocation. Structural keys also
include the accepted source files and residue mapping. A display name change preserves
the cache. Matrix, reference and topology changes affect evaluation as appropriate.
Opening an alignment configuration performs cached version checks and local file validation.
Generating, comparing and repairing use explicit actions.

Use a named editable revision of a published preparation to change its external seeds.
The previous dataset slug retains its own canonical seed files and run paths. A new
publication retains the dataset UUID and may reuse the same core structure input hash.
The core records the SHA-256 of each selected seed separately in run metadata.

## Optional local Docker image

The standard image can use internal seeds and imported FASTA files. To make the same
Linux x86-64 pins available in a personal image, build a derived image from your local
`transept` image. Use a temporary Docker build directory containing `aligners-linux-64.txt`
and a Dockerfile like this.

```dockerfile
FROM condaforge/miniforge3 AS external
COPY aligners-linux-64.txt /tmp/aligners-linux-64.txt
RUN conda create -y -p /opt/seed-tools --override-channels -c conda-forge -c bioconda \
    --strict-channel-priority --file /tmp/aligners-linux-64.txt

FROM transept
COPY --from=external /opt/seed-tools /opt/seed-tools
ENV PATH="/opt/seed-tools/bin:${PATH}"
```

Build for `linux/amd64` and refresh installed aligners in Step 5. A compatible local Linux
prefix can also be mounted at its installed path with that prefix on the container's PATH.
For explicit paths set `TRANSEPT_ALIGNER_<TOOL_ID_IN_UPPERCASE>` inside the container.
Keep the tool prefix architecture compatible with the image. `prlimit` is optional in the image.

Review the license files of the specific builds before sharing binaries or derived images.
Kalign 3.6 is Apache-2.0, MAFFT is BSD, MUSCLE5 and FoldMason use GPL-3.0, ClustalW's
recipe declares LGPL-3.0-or-later, and MUSTANG provides conditional redistribution terms.
Review US-align's upstream terms. Bioconda lists mTM-align's license as unknown, so
redistribution of that binary requires separate verification.

## Upstream resources

- [Kalign upstream documentation and license](https://github.com/TimoLassmann/kalign)
- [MAFFT manual](https://mafft.cbrc.jp/alignment/software/manual/manual.html)
- [MUSCLE5 documentation](https://drive5.com/muscle5/)
- [ClustalW2 help](https://ftp.ebi.ac.uk/pub/software/clustalw2/clustalw_help.txt)
- [FoldMason documentation and license](https://github.com/steineggerlab/foldmason)
- [US-align upstream source and usage](https://github.com/pylelab/USalign)
- [mTM-align package and upstream distribution information](https://bioconda.github.io/recipes/mtm-align/README.html)
- [MUSTANG source and license](https://lcb.infotech.monash.edu.au/mustang/)
