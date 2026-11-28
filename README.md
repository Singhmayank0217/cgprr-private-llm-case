# Private LLM on one RTX 6000: prototype for Part E

Counsellor Assist (NEET.info) and Hirrx Match on synthetic data, plus the capacity and cost model behind the design note.

## Run it (one command, Python 3.10+, nothing to install)

```
python run_demo.py            # tests, Q&A demo, E2 table, E3 report, capacity summary (~2 s)
python run_demo.py --serve    # same, then the web UI on http://127.0.0.1:8765
```

No pip install, no model download, no network calls. The server binds to 127.0.0.1 only.

## What is real

- **E1 Grounded Q&A** (`assist/`): 33 synthetic documents (13 fee notices for 6 colleges across 2025-26 and 2026-27, a corrigendum, 5 bond rules, seat matrices, noise and unofficial pages). Tables are chunked one row per chunk with the header repeated. Retrieval is my own BM25 plus a dense character n-gram embedder, fused with reciprocal rank fusion and a metadata re-ranker. Session year, official source and superseded status are hard filters. Answers cite chunk IDs, refuse when unsupported, and pass a sentence-level **numeric guard** (`assist/numbers.py`).
- **E2 Evaluation** (`assist/evaluate.py`): 40 questions (17 Roman-script Hindi/Bengali, 8 unanswerable), compared against a pilot-style pipeline.

  | | recall@5 | MRR | citation precision | numeric faithfulness | refusal accuracy | answer accuracy |
  |---|---|---|---|---|---|---|
  | pilot-style | 0.969 | 0.733 | 0.450 | 0.900 | 0.800 | 0.406 |
  | prototype | 1.000 | 1.000 | 1.000 | 1.000 | 0.975 | 0.969 |

  The unfixed failure is Q32 (total cost over 4.5 years). It needs arithmetic, so the guard blocks it by design; see `run_demo.py` output.
- **E3 Hirrx Match** (`hirrx/match.py`): 30 resumes and 5 jobs, with rule-based eligibility, a transparent score, two-line explanations built only from score parts, a fairness report (selection-rate and exposure ratios with a permutation test), a check that a maternity break never changes a score, and DPDP-style erasure across store, vectors and caches.
- **E4** 35 unit tests (`tests/`, 14 for the numeric guard), typed functions, standard library only.
- **Parts B and F** (`capacity/model.py`): KV cache, throughput, latency, Hirrx GPU-hours, three-year cost, rental. Try `python -m capacity.model --vram 96 --result-day 90000`.

## What is stubbed

- **No LLM.** Fee, bond and seat answers are a template plus the copied table row, which is the production fast path anyway. Open questions are extractive. The guard checks every sentence whoever wrote it.
- **The dense embedder** stands in for bge-m3, so the demo runs offline.
- **Resumes** arrive as parsed JSON; there is no OCR.
- **Eligibility rules** are synthetic, shaped like NMC norms rather than copied from them.
- **All data** is invented.

## With two more weeks

1. Swap in bge-m3 and a cross-encoder, and serve Model M with vLLM using placeholder-filled generation.
2. Get a counsellor-written golden set; my 40 questions were written by me against my own lexicon.
3. Add a calculator tool with cited inputs, to fix Q32.
4. Build a real PDF and OCR pipeline with two-person sign-off on fee tables.
5. Fine-tune the re-ranker on recruiter labels under the fairness gate.

## Layout

`assist/` Q&A · `hirrx/` matching · `capacity/` systems and cost model · `web/` UI (plain HTML/CSS/JS, dark, no build step) · `server.py` local API · `data/` synthetic corpus, questions, resumes (`make_hirrx_data.py` regenerates them) · `tests/` · `analysis/` builds `deliverables/calculations.xlsx` and cross-checks all 81 figures against the Python model (`pip install formulas openpyxl`) · `deliverables/` design note (PDF and HTML) and workbook.
