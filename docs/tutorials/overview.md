# Overview

Transept aligns transmembrane proteins, such as G protein-coupled receptors (GPCRs), taking into
account their topology and their 3D structures. This page explains when it is useful, what it gives
you that other aligners do not, everything you can do with it, and the usual ways of working with
it. You do not need the command line.

## The problem

A multiple sequence alignment places equivalent residues of several proteins in the same column. It
is the starting point of many analyses: finding conserved positions, transferring annotations,
building phylogenies or designing mutants.

Usual aligners rely mostly on the sequence. In transmembrane proteins this has limits: sequences can
be very divergent while their structures stay similar, and an aligner can open gaps inside a
transmembrane helix, which is rarely meaningful in biological terms. They also give you a single
alignment, with no indication of which parts of it you can trust.

## What Transept does

Transept does not start from scratch: it **refines** alignments, those of tools such as MAFFT or
T-Coffee, or others it computes itself. It searches for better ones with evolutionary algorithms,
guided by:

| Criterion | What it means |
| --- | --- |
| **Topology** | Its operators never open a gap inside a transmembrane helix (gaps that the seed alignments already have there are kept) |
| **Sequence** (SOPwTP) | A sum of pairs that takes the topology into account |
| **Structure** (lDDT) | Whether aligned residues keep similar distances in the 3D structures, for example those of AlphaFold |

Sequence and structure can pull in different directions, so the search ends with **a set of
alternative alignments** that trade one for the other.

![How Transept works: seed alignments are refined by a search that never opens a gap inside a helix, guided by sequence and structure; from the set of trade-off alignments it gives a recommended alignment and a reliability map](images/workflow.svg)

## What you get that other aligners do not give you

| | What it means for you |
| --- | --- |
| **No gaps inside helices** | The search never opens a gap inside a transmembrane helix, and by default **Repair the seeds** in **New run** moves those of the seed alignments out before the search. If you turn it off, the gaps of the seeds are kept, and Results shows them in red |
| **Structure taken into account** | The AlphaFold2 (or experimental) structures guide the search, and you can see the structures superposed according to the alignment |
| **Better than its starting point** | The search starts from the alignments of other tools and keeps improving them; Results draws those seed alignments beside the result, so you see what was gained |
| **A recommended alignment** | You do not have to choose among the alignments found: the **knee**, a balanced point of the trade-off, is a good default |
| **A reliability map** | For every column, how robust it is (**support**), how reliable the structures are there (AlphaFold **pLDDT**) and how conserved it is. Columns with low support were almost never right on the GPCR benchmark |
| **An independent check for GPCRs** | The alignment checked against the GPCRdb generic numbers of the receptors: the x.50 position of every helix and the motifs DRY, CWxP, NPxxY and PIF |
| **Ready for the next step** | Downloads for Jalview (with the helices marked), ChimeraX and PyMOL (structures superposed), and a FASTA without the unreliable columns, for a tree |
| **No programming, reproducible** | Everything from the browser; every run records its options, so the same seed repeats it exactly; New run shows the equivalent command line, to run it elsewhere |
| **Your data stay with you** | Transept runs on your computer: there are no queues and no size limits, and nothing is sent anywhere except the identifiers you choose to look up |

### Why a set of alignments and not one?

A tool such as ClustalW or MAFFT gives you one alignment, and no way of telling which parts of it
to trust. You do not have to choose among the alignments of Transept either: **Results** recommends
one, the knee. The set is what lets Transept tell you more:

- **How much the choice matters.** Results says how much the alignments of the set agree. On the
  GPCR benchmark they usually share 95–99 % of their residue pairs and align the helices almost
  identically: they are one answer in the helices, with variants in the loops. When they disagree
  more, as with long extracellular domains, Results says so and compares the knee with the
  **medoid**, the alignment that agrees most with all the others.
- **Which columns not to trust.** The **Support** track gives, for every column, how many of the other
  alignments keep its residues together. It is a warning, not a measure of correctness: on the GPCR
  benchmark, columns with support below 0.5 were almost never right according to the reference
  alignment, but those of 0.9 or more were right in only about 60 % of cases. You can download the
  alignment without its unreliable columns, for a tree for instance.

[Why several objectives?](why-several-objectives.md) explains the idea without mathematics, and
[Is my alignment reliable?](is-my-alignment-reliable.md) shows how to read these measures.

## Who it is for

- **Biologists** who want to align a family of transmembrane proteins and explore the result, helix
  by helix, without programming.
- **Bioinformaticians** who need reproducible alignments, want to compare them with those of other
  tools, or want to export them to other programs.
- **Researchers in alignment methods**, who can choose objectives, algorithms, operators and their
  parameters, repeat runs and evaluate them against a reference.

It is less suitable if you have no structures for most of your proteins, because the structural
criterion would then have little to work with, or if your proteins are not transmembrane.

## What you need

| | |
| --- | --- |
| **Sequences and topology** | Which residues of each protein are transmembrane. For proteins in UniProt, Transept gets them from their accessions; otherwise, a three-line file |
| **Structures** | One PDB file per protein. For proteins in UniProt, Transept downloads their AlphaFold2 models |
| **Seed alignments** | Optional: Transept computes its own |
| **Reference alignment** | Optional: only needed to evaluate the results against it |

Transept includes a small example, 19 bitter taste receptors, so you can try it right away; the
tutorial on your own proteins adds eight aquaporins from their UniProt accessions.

## The sections of Transept

The home page leads to every section and shows the latest result, the runs in progress and what
Transept has to offer.

![The home page: the example in one click, the latest result and what Transept offers](images/home.png)

| Section | Page | What you do there |
| --- | --- | --- |
| **Explore** | **Datasets** | See the datasets of your data directories and whether they are ready; add directories, such as the GPCR structural benchmark |
| | **Add dataset** | Add your own proteins, from their UniProt accessions or from your files, guided by a checklist |
| | **Algorithms** | See NSGA-II and its parameters, the objectives and the operators; in expert mode, every algorithm |
| **Optimize** | **New run** | Choose a dataset and seed alignments and launch the search, once or several times; its settings are optional, and the expert mode adds objectives and algorithms |
| | **Monitor** | Follow runs live; stop one early keeping what it found, or cancel it |
| | **History** | Every run and series of runs; move them to the trash and restore them |
| **Analyze** | **Results** | Explore, check and download the alignments of a run (see below) |
| **Learn** | **Tutorials** | These guides |

## What you can do in Results

At the top, the **front**: every alignment found, plotted by its two objectives (or in 3D with
three), with the knee, the best alignment of each objective and, if you want, the seed alignments.
Above the chart, a sentence says how much the alignments agree. Click a point, or a row of the
table, to open its alignment; a slider finds the compromise that weighs sequence and structure as
you prefer.

![The front of the example: the 80 alignments found (blue line) far above the seed alignments of six tools (squares), with the knee (star) and the sentence that says how much they agree](images/front.png)

Below, the chosen alignment, in tabs:

| Tab | What it shows |
| --- | --- |
| **Alignment** | The alignment, helix by helix, with the gaps that break a helix in red and tracks of TM consensus, support, pLDDT, conservation and consensus residue. Colour the residues by topology, support, AlphaFold confidence or conservation |
| **Per protein** | For every protein: its length, its gaps and runs of gaps, those inside its helices, its mean identity with the others and the state of its structure |
| **Per helix** | Whether every helix is intact, broken or displaced in each protein, with the mean support, pLDDT and conservation of the helix |
| **GPCRdb** | For receptors, how many residues of the helices are in the column of their generic number, the x.50 position of every helix and the conserved motifs. GPCRdb is only asked when you press the button |
| **Compare** | What changes between this alignment and a seed alignment or another alignment of the run, column by column |
| **3D** | The structures superposed according to the alignment, with the residues of a column marked, to see whether they really sit together |

![The Alignment tab: the tracks above the proteins, around the third and fourth helices of the example](images/alignment.png)

And downloads: FASTA, Clustal, Stockholm with the topology, Jalview features, the FASTA without the
columns of low support, the structures superposed for ChimeraX and PyMOL, and a zip with the
highlighted alignments (extremes, knee, medoid, compromise).

With a reference alignment, every alignment also shows how close it is to it (see Workflow 4).

## Workflow 1: your first alignment

About five minutes, with the included example.

1. On the home page, press **Run the example**. **Monitor** follows the run, which takes one or
   two minutes.
2. Press **Open the results of this run**. Every dot of the chart is an alignment, and the knee is already
   open below.
3. Browse its alignment helix by helix: press **TM1**, **TM2**… Gaps that break a helix appear in
   red. The seed alignments in the chart show where the search started.
4. Look at the **Support** track: dark columns are the same in every alignment found; light ones
   depend on the trade-off.
5. Download it, as FASTA, Clustal or Stockholm. To see it in 3D outside Transept, download
   **Structures for ChimeraX and PyMOL**: the structures come superposed according to the
   alignment, with a script that opens them with the helices coloured.

**New run** lets you choose the dataset and the settings of the search, and displays the
automatically discovered seed candidates;
**Expert mode**, at the top of the page, adds what to optimise and the algorithm.

## Workflow 2: your own proteins

1. In **Add dataset**, give a name and the UniProt accessions of your proteins, and press **Get
   them**: Transept downloads their sequences, their topology and their AlphaFold2 models. If they
   are not in UniProt, give your sequences with their topology and your PDB files instead.
2. Press **Check the files**: a checklist says what is ready and what is missing. Transept computes
   the distances from the structures.
3. Press **Add to My datasets**, and then **Optimize this dataset**.
4. Continue as in the first workflow. If you have no seed alignments, Transept computes its own.

The tutorial [Add your own proteins](add-your-own-proteins.md) explains each step.

## Workflow 3: more confidence with independent runs

The search is stochastic, so two runs do not give exactly the same alignments. Repeating it shows
how stable the results are, and together the runs can find better alignments than one.

1. In **New run**, set **Independent runs**, for example to 10. Transept decides how they share the
   computer.
2. **Monitor** draws the runs in progress in blue and the finished ones in grey.
3. **Results** shows the front of each run in grey and their **aggregate** in blue: the best
   alignments of all the runs together, with their knee and medoid and how much they agree. Below
   them, the knee of the aggregate is analysed in detail, with the same tabs as in a single run;
   choose another alignment in the chart or the table to analyse it instead. Its **Support** track
   comes from the other runs: independent searches, a better guide to which columns are right than
   the run alone. **Open it in its run** shows the alignment among the rest of its run.

## Workflow 4: evaluate against a reference

If your dataset has a reference alignment, such as those of GPCRdb, **Results** shows how close each
alignment is to it:

| Metric | What it tells you |
| --- | --- |
| **Pair F1** | How well the aligned pairs agree with the reference, in the whole protein |
| **TM-pair F1** | The same, only in the transmembrane regions |
| **TM-gap rate** | How often a transmembrane residue faces a gap; lower is better |
| **Coverage** | How many pairs are aligned, relative to the reference |

The seed alignments appear beside them, so you can see what the search has gained. The search never
sees the reference: it is only used to evaluate.

To try it on more proteins, add the
[GPCR structural benchmark v2.0.0](https://doi.org/10.5281/zenodo.25472224) as a separate
download, then register its `Data/` folder on the **Datasets** page.

## Workflow 5: explore the method

For those who study the search itself. Switch on **Expert mode** in **New run** first:

- **What to optimise.** Three formulations: SOPwTP and lDDT (the default), lDDT alone, or both
  with coverage as a third objective, which favours alignments with more aligned pairs.
- **How to search.** NSGA-II (the default), SPEA2, a genetic algorithm, their asynchronous
  versions and others, with two random searches as a baseline. **Algorithms** lists them with
  their parameters, and **New run** lets you set them, or paste a whole configuration;
  [Choose an algorithm](choose-an-algorithm.md) explains them.
- **With what operators.** Crossovers and mutations designed so that none of them opens a gap inside a
  helix;
  [Choose the operators](operators.md) explains them and what we have seen them do.
- **From where.** The seed alignments of any of the tools in the dataset, those Transept computes
  itself, or both.
- **For how long.** A number of evaluations or a time limit; a run can be stopped early, keeping
  what it found.

**New run** shows the equivalent command line, to repeat a run on another computer.

## Good to know

**Datasets** marks entries as **Pending validation** until you select them. After validation,
the checklist is reused while the dataset files stay the same. **New run** checks the selected
dataset and revalidates it when you launch the optimization.

**Results** opens the saved alignments while missing comparisons run in the background. Use
**Refresh reports** to display completed comparisons or **Retry reports** after an error.

Transept records a dataset ID and the input revision for each new run. If you move an external
dataset, add its directory in **Datasets**. **Results** can use a unique matching copy of the
recorded inputs and lets you link the new location to the saved dataset ID. If the original
revision is unavailable, **Results** displays the files saved with the run. Runs created before
this feature can still be opened.


- **Check more than one number.** A higher lDDT is not always a better alignment: the lDDT is a mean
  over the aligned residues, so it does not take into account how many residues are aligned. Look
  also at the coverage and at the gaps, especially in proteins with long regions outside the
  membrane.
- **Support measures agreement, not correctness.** A mistake shared by every alignment of the run is
  still well supported; low support, on the other hand, is a reliable warning.
- **Your work is kept.** Runs go on if you close the browser or Transept, and datasets and results
  stay until you delete them. The same seed and options reproduce a run exactly, except when it stops
  by time or uses an asynchronous algorithm with several threads.
- **Transept runs on your computer.** Your data stay there, and it cannot be reached from the network.
  It only goes online when you press a button to do so: to get proteins from UniProt and AlphaFold
  DB in **Add dataset**, sending their identifiers, and to get the GPCRdb numbering in **Results**,
  sending the names of the receptors.

## The tutorials

| Level | Tutorial | What it covers |
| --- | --- | --- |
| Basic | [Add your own proteins](add-your-own-proteins.md) | Proteins from UniProt or from your files, added, aligned and read, with eight aquaporins |
| Basic | [Is my alignment reliable?](is-my-alignment-reliable.md) | Support, pLDDT, conservation, the GPCRdb check, and how to read them together |
| Basic | [Gaps inside helices, and how to repair them](gaps-inside-helices.md) | Why they are a problem, and how to move them out of an alignment or of the seeds |
| Basic | [Which seed alignments to start from](which-seed-alignments.md) | What changed between the internal seeds and the alignments of other tools, in the datasets studied |
| Intermediate | [Why several objectives?](why-several-objectives.md) | Why sequence and structure are optimised together, the front, and how to choose from it |
| Intermediate | [What Transept optimises](what-transept-optimises.md) | SOPwTP, lDDT and coverage in detail, how to read their values, and what none of them measures |
| Advanced | [Choose an algorithm](choose-an-algorithm.md) | How the search works, NSGA-II and its defaults, the other algorithms and how to configure them |
| Advanced | [Choose the operators](operators.md) | The crossovers and mutations, and when each one helps |

See [Preparing protein structures](preparing-protein-structures.md) for the FASTA-to-dataset workflow.
