# Layout benchmark

Two controlled LaTeX fixtures with hand-written probes, a naive baseline and the
Skill, on the same PDFs. The point is to separate *characters* from *reading
order*: a plain text dump usually has the right characters in the wrong order.

## Cases

| Case | Source | What it exercises |
| --- | --- | --- |
| `two-column` | `cases/src/columns-2.tex`, `twocolumn` article | floats at the top of a column, booktabs table with a merged header, numbered equation, footnote, running head and footer, reference list, long table on a later page |
| `three-column` | `cases/src/columns-3.tex`, three minipages | three columns on one page, tokens that a row-wise reader interleaves |

The PDFs are committed so the benchmark runs without a TeX installation. To
rebuild them:

```sh
cd cases/src
pdflatex -interaction=nonstopmode columns-2.tex
pdflatex -interaction=nonstopmode columns-3.tex
```

## Probes

`cases.json` holds, per case:

- `sentences` — whole sentences that must survive intact in the body text;
- `order` — pairs that must appear in this order in the body text;
- `absent` — running-head/footer strings that must not appear in the body;
- `table_cells`, `sections`, `equations` — structural expectations.

The probes were written by reading the compiled PDF, not by copying parser
output. A probe that the Skill fails is a bug in the Skill, not a probe to relax.

## Run

```sh
python3 run_benchmark.py                  # from this directory
python3 benchmark/run_benchmark.py        # from the repository root
```

`LDP_SKILL=/path/to/skill` overrides where the Skill is looked up. The runner
writes `results/latest.json`.

## Result (2026-12-01)

| Case | Whole sentences | Order pairs | Margin leaks | Table cells | Sections | Time |
| --- | --- | --- | --- | --- | --- | --- |
| two-column, naive | 1/4 | 0/3 | 2 | 0/7 | 0/6 | 0.15 s |
| two-column, Skill | 4/4 | 3/3 | 0 | 7/7 | 6/6 | 1.2 s |
| three-column, naive | 0/4 | 1/3 | 2 | — | 0/3 | 0.04 s |
| three-column, Skill | 4/4 | 3/3 | 0 | — | 3/3 | 0.9 s |

Baseline is `pdfplumber`'s page-level `extract_text()` — the text a basic agent
gets without layout logic. It is **not** the organiser's baseline and not a
full-text accuracy rate: 12 sentences and 6 order pairs cannot measure a whole
paper. The structural columns are `0/N` for the baseline because a text dump has
no tables, sections or equations as such.
