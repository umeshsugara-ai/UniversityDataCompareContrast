# RESULTS — University Intake Tool Benchmark

> **Status: NO LIVE RUN YET.** The four discovery APIs (Firecrawl/Exa/Tavily/
> Serper+Jina) are not reachable from the build sandbox, so the live comparison
> must run on an open-internet machine (local WSL2 or Colab). This file is the
> template the run fills in. The harness writes the raw/summary/agreement CSVs to
> `results/`; paste the summary + agreement back here to complete the verdict.

## Verdict (fill after the run)

_One paragraph: which tool to use, at what accuracy, at what $/university, and
where it fails._

## Per-tool summary

Filled from `results/benchmark_summary_<ts>.csv`.

| tool | n | found_page % | year_ok % | deadline_ok % | start_ok % | test_ok % | rolling_ok % | hard_fail | avg_cost_$/uni | avg_latency_s |
|---|---|---|---|---|---|---|---|---|---|---|
| firecrawl | — | — | — | — | — | — | — | — | — | — |
| exa | — | — | — | — | — | — | — | — | — | — |
| tavily | — | — | — | — | — | — | — | — | — | — |
| serper_jina | — | — | — | — | — | — | — | — | — | — |

> Cost columns are only valid once `DISCOVERY_COST_USD` and the `LLM_*_RATE`
> constants are set to real current prices (see CHANGES.md → TODO).

## Per-country / per-tier note

_Does the clearinghouse hypothesis hold for UK/DE/NL? How does each tool do on
US vs UK vs CA vs AU vs DE vs NL? Where does `found_page` fall off?_

## Disagreement cases (human spot-check)

From the agreement matrix — rows where tools returned different deadlines
(`consensus == DISAGREE`) or where a tool's `year_ok` failed. Cross-verify each
against the live university page (P5) and correct ground truth if needed.

| university | program | tool deadlines | note |
|---|---|---|---|
| — | — | — | — |

---

## Run log (append one block per run)

### (template)
- **timestamp:** —
- **machine:** local WSL2 / Colab
- **pipelines:** firecrawl, exa, tavily, serper_jina
- **cases:** N universities
- **extractor:** claude-sonnet-4-6
- **ground-truth entries scored against:** K
- **raw CSV:** `results/benchmark_raw_<ts>.csv`
- **headline:** _one line: winner + accuracy + $/uni_
