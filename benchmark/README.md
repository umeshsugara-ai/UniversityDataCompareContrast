# University Intake — Discovery+Fetch Tool Benchmark

Which discovery+fetch tool (**Firecrawl / Exa / Tavily / Serper+Jina**) best finds
the *right* university page and lets a shared LLM extract the *right* admissions
dates — and for how much money?

**Fair-comparison rule:** the extraction LLM is held constant; only the
discovery+fetch tool varies. Each pipeline = `find page → fetch content → SHARED
LLM extract` (same model, same schema, same prompt). We isolate tool quality,
not LLM quality.

## Repo layout

```
benchmark/
  intake_benchmark.py     # the harness (edit in place — no v2/_final copies)
  ground_truth.json       # human/web-verified answers + provenance (source_url + date_verified)
  .env.example            # template; copy to .env (gitignored) and fill keys
  .gitignore              # ignores .env and results/
  requirements.txt        # requests, pandas, python-dotenv
  results/                # timestamped CSV outputs
  RESULTS.md              # the verdict + per-run log
  CHANGES.md              # adapter/setup changes log
  README.md               # this file
```

## Run it (needs OPEN internet — local WSL2 / macOS / Linux, or Colab)

> The four discovery APIs must be reachable. A locked-down sandbox that
> allowlists only a few hosts (e.g. Anthropic's web environment) **cannot** run
> the live benchmark — build there, run here.

```bash
cd benchmark
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then paste in your keys
python intake_benchmark.py --limit 3      # 3-university smoke test first
python intake_benchmark.py                # full run (all 26 seed cases)
```

Useful flags:

| Flag | Purpose |
|---|---|
| `--limit N` | run only the first N test cases (smoke test) |
| `--tools firecrawl,exa` | run a subset of pipelines (only the keys you have) |
| `--out-dir PATH` | where to write the timestamped CSVs (default `results/`) |

Outputs land in `results/` as `benchmark_raw_<ts>.csv`,
`benchmark_summary_<ts>.csv`, and `benchmark_agreement_<ts>.csv`. Paste the
summary + agreement CSVs back for analysis → they become `RESULTS.md`.

## What it measures (per university × tool)

`found_page` (landed on the uni's own domain) · `deadline_ok` · `year_ok`
(the schema-valid-but-wrong-year guard) · `start_ok` · `test_ok` · `rolling_ok`
· `_cost` (discovery + LLM tokens) · `_latency` · `_fetch_error` (hard fails:
anti-bot / blocked / no result).

Rolling-admission cases are scored on `deadline_type` correctness, never on a date.

## Accuracy needs ground truth

Without verified answers you only get an **agreement matrix** (which tools agree
with each other) — not accuracy. `ground_truth.json` holds human/web-verified
answers, each with a `source_url` and `date_verified`. Never invent a date; if a
2026 cycle isn't published, record `not_published`.
