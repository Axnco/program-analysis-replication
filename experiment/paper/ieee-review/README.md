# How Do Composed Semantics-Preserving Transformations Introduce False Positives in Static Analysis?

This directory contains an English program-analysis course paper in the IEEEtran conference two-column layout used as a formatting reference for the course. It uses IEEEtran.bst and BibTeX. No venue, publication number, or copyright statement is supplied. Using this layout does not imply submission or publication.

- [IEEE conference authoring tools and templates](https://conferences.ieeeauthorcenter.ieee.org/write-your-paper/authoring-tools-and-templates/)
- [IEEEtran class and conference examples](https://ctan.org/texarchive/macros/latex/contrib/IEEEtran)
- [IEEEtran bibliography style](https://ctan.org/pkg/ieeetran)
- The conference layout is used only as a formatting reference and is unrelated to the experiment.

## Editing and compilation

In Overleaf, upload the source archive, set `main.tex` as the main file, and select pdfLaTeX. Personal information is kept in `author.tex`. The layout follows the IEEEtran conference class with black headings and plain page numbers. It does not add custom headers, geometry, titlesec, or colored headings. Recheck the final column balance after editing. The artifact and tool-use statement remains at the end of the paper.

On a full local TeX Live installation, run:

    pdflatex main.tex
    bibtex main
    pdflatex main.tex
    pdflatex main.tex

The supplied `IEEEtran.cls` provides the document class and style. The manuscript is English-only and therefore uses pdfLaTeX with standard T1 fonts. Existing figures are supplied as vector PDFs. The migration figure is drawn directly by `migration.tex`, so compiling the paper does not rerun experiments or call a model.

## Contents and materials

- `abstract.tex` contains the abstract. `introduction.tex` contains the research questions and related work.
- `method.tex` and `evaluation.tex` contain the analysis model, equivalence argument, main experiments, diagnostic algorithm, and intervention table. The post-unblinding threshold sweep and repeated-variable intervention are reported as exploratory analyses.
- `external.tex` compares public verification tasks and four open-source functions. `ranking.tex` reports the limited-budget model experiment.
- `discussion.tex` contains threats to validity, the conclusion, and the tool-use statement.
- `references.bib` manages 26 sources, including papers, a book chapter, course material, and external benchmark code.
- `IEEEtran.cls` is the IEEEtran v1.8b class used by the course layout. `example.pdf`, `pairs.pdf`, `contexts.pdf`, and `thresholds.pdf` are the supplied vector figures. `migration.tex` contains the W1 transition figure source.

The supplementary evidence package is `../../output/FDULang-P0-evidence.zip`. It contains the post-unblinding threshold sweep and local-relation intervention records. The original verification package `../../output/evidence.zip` supports the main experiment and ranking results from the earlier draft. Reproduction steps are documented in each package. The course long paper and this manuscript use the same main experiment data. The primary results use the conditional false-positive rate and Hits@2 with failures scored as zero.

## W1 migration-figure verification

The W1 data inputs are `out/holdout/analysis.csv` and `out/holdout/quartets.csv`. The replay script pairs 576 octagon-domain quadruples by `(seed,a,b)` and writes to `runs/review_v1/W1/migration_001/`. The following command creates a new batch directory. The script refuses to overwrite an existing directory.

    python3 -B extensions/review_v1/W1/migration.py --out runs/review_v1/W1/recheck_YYYYMMDD_HHMMSS

The six transition edges are `0000→0000:192`, `0001→0000:48`, `0001→0001:48`, `0011→0000:24`, `0011→0001:48`, and `0011→0011:216`. Results are recorded in `summary.md` and `edges.csv`. This stage maintains the LaTeX source and verification data. Generate the final PDF and source archive at submission time.
