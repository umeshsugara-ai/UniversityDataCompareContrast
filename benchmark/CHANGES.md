# CHANGES — adapter & setup log

Per the brief: edit in place, and log any adapter/setup change here. The
experiment design (shared extractor, the four pipelines, the metrics) is
**unchanged**.

## 2026-06-30 — Localized the harness for `.env` execution (P1)

Setup changes only — no change to the experiment design:

- **`.env` loading.** Added `from dotenv import load_dotenv; load_dotenv()` near
  the top. This only populates `os.environ` before the existing `_get_key()`
  reads it; the key-loading logic itself is untouched (still Colab Secrets →
  env-var fallback).
- **Ground truth moved to a file.** The inline `GROUND_TRUTH` dict became
  `ground_truth.json`, loaded by `load_ground_truth()` and keyed at runtime by
  the `(university, program, intake)` tuple (explicitly permitted by brief §7.2).
  Each record carries `source_url` + `date_verified`; the loader warns on any
  entry missing provenance. Missing/empty file → scoring is skipped (agreement
  matrix still runs).
- **Outputs to `results/`.** CSVs now write to a `results/` directory resolved
  relative to the script (not the cwd), so the run works from any directory.
- **CLI flags.** Added `--limit N` (smoke test without editing `TEST_CASES`),
  `--tools a,b` (run a subset of pipelines), and `--out-dir`. Default behaviour
  with no flags is unchanged (all pipelines, all cases).
- **Docstring.** Updated "WHERE TO RUN" to state the open-internet requirement
  (the four discovery APIs must be reachable).

### Still TODO (later phases)
- **Cost constants (P4).** `DISCOVERY_COST_USD` and `LLM_INPUT_RATE` /
  `LLM_OUTPUT_RATE` are still the approximate values from the original harness.
  Replace with real current per-call prices from each provider's pricing page
  (and the actual extractor model used) **before** any `$` is reported in
  `RESULTS.md`.

## 2026-06-30 — Built ground truth (P2)

`ground_truth.json` now holds **24 web-verified entries** (of 26 test cases), each
with `source_url` + `date_verified`, researched via WebSearch against official
university / clearinghouse pages (aggregators used only as hints, never as the
cited source). 21 fixed-date + 3 rolling (Imperial, Manchester, UNSW).

Judgment calls worth recording:
- **Michigan MSI** recorded as **2026-01-15** (the international-applicant
  deadline) rather than the 1 May domestic/U-M-enrolled final — our test case is
  an India applicant. Operative deadline follows nationality/residence.
- **Melbourne (MDS)** and **Sydney (MDS)** are **excluded** from the scored set:
  independent researchers disagreed (rolling-vs-not_published for Melbourne; an
  official "29 May 2026" vs unconfirmed for Sydney). Per §7.3 ("leave out what you
  can't confirm"), they get an agreement-matrix entry only and are flagged for P5
  human spot-check rather than asserted as truth.
- `start` is left `not_published` wherever no exact official date was found
  (e.g. several US programs) instead of guessing the term-start day.
- Confidence is tracked per entry (`high`/`medium`); medium entries (UBC, UvA,
  Imperial, Manchester, UNSW) carry the caveat in `notes` and are P5 candidates.

This set was produced for Umesh's sign-off (he owns final approval of the
answers); nothing here is asserted as final accuracy until signed off + the
P5 cross-verify pass.

## API shape notes
_(None yet. If a provider's request/response shape has changed at run time, fix
the adapter in place and record the before/after here — do not swap providers or
drop a pipeline.)_
