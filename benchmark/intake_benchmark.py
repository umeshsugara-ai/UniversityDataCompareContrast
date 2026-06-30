"""
==============================================================================
 UNIVERSITY INTAKE DATA — API / TOOL BENCHMARK HARNESS  (v1)
==============================================================================
 Goal: figure out which discovery+fetch tool (Firecrawl / Exa / Tavily /
 Serper+Jina) best finds the RIGHT university page and lets us extract the
 RIGHT dates, for how much money.

 Design principle (fair comparison):
   extraction LLM is held CONSTANT; only the discovery+fetch tool varies.
   Each pipeline:  find page  ->  fetch content  ->  SHARED LLM extract.
   So we isolate "which tool gets the right page content", not the LLM.

 WHERE TO RUN: a machine with OPEN internet — your local WSL2 / macOS / Linux,
 or Google Colab. The four discovery APIs (Firecrawl, Exa, Tavily, Serper,
 Jina) MUST be reachable; a locked-down sandbox that allowlists only a few
 hosts will NOT work for the live run. Put your keys in a local .env
 (gitignored) or Colab Secrets. Do NOT paste keys into the code.

 LOCAL QUICK START:
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env          # then fill in your keys
   python intake_benchmark.py --limit 3        # 3-university smoke test
   python intake_benchmark.py                  # full run

 WHAT IT MEASURES per tool:
   - page found?            (did we land on the university's own page)
   - deadline correct?      (exact date, scored vs ground truth)
   - YEAR correct?          (intake_year_on_page matches requested intake)
   - start date correct?
   - test requirement found?
   - $ per university        (discovery cost + LLM cost)
   - latency
   - hard failures           (anti-bot / blocked / no result)

 Rolling-admission cases are scored on deadline_type correctness, NOT on a
 date (because "until full" has no date — that's the exception we discussed).
==============================================================================
"""

import os, json, time, re, statistics, argparse
from datetime import datetime
import requests
import pandas as pd

# Local execution: load keys from a .env file if present. This does NOT change
# the key-loading logic below — it only populates os.environ before _get_key
# reads it. Safe no-op on Colab (where Secrets are used) or if dotenv is absent.
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

# Paths are resolved relative to THIS file so the harness runs from any cwd.
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(SCRIPT_DIR, "results")
GROUND_TRUTH_PATH = os.path.join(SCRIPT_DIR, "ground_truth.json")

# -----------------------------------------------------------------------------
# 1) KEYS  — read from Colab Secrets, fall back to env vars. Never hard-code.
# -----------------------------------------------------------------------------
def _get_key(name):
    # Colab Secrets first
    try:
        from google.colab import userdata  # type: ignore
        v = userdata.get(name)
        if v:
            return v
    except Exception:
        pass
    return os.environ.get(name, "")

KEYS = {
    "FIRECRAWL_API_KEY": _get_key("FIRECRAWL_API_KEY"),
    "EXA_API_KEY":       _get_key("EXA_API_KEY"),
    "TAVILY_API_KEY":    _get_key("TAVILY_API_KEY"),
    "SERPER_API_KEY":    _get_key("SERPER_API_KEY"),
    "JINA_API_KEY":      _get_key("JINA_API_KEY"),        # optional (free tier works w/o)
    "ANTHROPIC_API_KEY": _get_key("ANTHROPIC_API_KEY"),   # shared extractor
}

# -----------------------------------------------------------------------------
# 2) CONFIG / KNOBS
# -----------------------------------------------------------------------------
# Which pipelines to run. Comment out any you don't have a key for, or pass
# --tools on the command line to run a subset.
PIPELINES = ["firecrawl", "exa", "tavily", "serper_jina"]

EXTRACT_MODEL = "claude-sonnet-4-6"   # shared extractor. Swap to your choice.
PAGE_CHAR_LIMIT = 9000                 # truncate page text fed to LLM (cost control)
REQUEST_TIMEOUT = 60

# ---- COST CONSTANTS (APPROX — edit to YOUR plan's real per-call cost) -------
# discovery+fetch cost per university, in USD. Sources: our research, mid-2026.
# NOTE: before reporting any "$" in RESULTS.md, replace these with the REAL
# current per-call prices from each provider's pricing page (see CHANGES.md).
DISCOVERY_COST_USD = {
    "firecrawl":   0.00166,   # ~2 credits (search w/ markdown) on $83/100k plan
    "exa":         0.0070,    # ~$7 / 1000 search-with-contents
    "tavily":      0.0160,    # advanced search ~2 credits @ ~$0.008
    "serper_jina": 0.0012,    # serper ~$0.001 + jina reader ~negligible
}
# Shared LLM cost — set from CURRENT pricing of EXTRACT_MODEL (USD per token).
LLM_INPUT_RATE  = 3.0 / 1_000_000     # EDIT: e.g. $3 / 1M input tokens
LLM_OUTPUT_RATE = 15.0 / 1_000_000    # EDIT: e.g. $15 / 1M output tokens

# -----------------------------------------------------------------------------
# 3) TEST CASES  — your input schema. Expand to 50-100. `domain` = the uni's
#    own site (your real system knows this), used as a discovery hint.
# -----------------------------------------------------------------------------
TEST_CASES = [
    # --- US ---
    {"university":"Massachusetts Institute of Technology","program":"MS in Electrical Engineering and Computer Science","intake":"Fall 2026","nationality":"India","residence":"India","domain":"mit.edu"},
    {"university":"Stanford University","program":"MS in Computer Science","intake":"Fall 2026","nationality":"India","residence":"UAE","domain":"stanford.edu"},
    {"university":"Carnegie Mellon University","program":"Master of Computational Data Science","intake":"Fall 2026","nationality":"Nigeria","residence":"Nigeria","domain":"cmu.edu"},
    {"university":"University of Illinois Urbana-Champaign","program":"MS in Computer Science","intake":"Fall 2026","nationality":"China","residence":"China","domain":"illinois.edu"},
    {"university":"Georgia Institute of Technology","program":"MS in Analytics","intake":"Fall 2026","nationality":"India","residence":"India","domain":"gatech.edu"},
    {"university":"New York University","program":"MS in Data Science","intake":"Fall 2026","nationality":"USA","residence":"USA","domain":"nyu.edu"},
    {"university":"Columbia University","program":"MS in Computer Science","intake":"Fall 2026","nationality":"India","residence":"India","domain":"columbia.edu"},
    {"university":"University of Michigan","program":"MS in Information","intake":"Fall 2026","nationality":"India","residence":"India","domain":"umich.edu"},
    # --- UK (has clearinghouse-ish norms; tests our 'official-source' hypothesis) ---
    {"university":"University of Oxford","program":"MSc in Computer Science","intake":"2026 entry","nationality":"India","residence":"India","domain":"ox.ac.uk"},
    {"university":"University of Cambridge","program":"MPhil in Advanced Computer Science","intake":"2026 entry","nationality":"India","residence":"UK","domain":"cam.ac.uk"},
    {"university":"Imperial College London","program":"MSc Computing","intake":"2026 entry","nationality":"Nigeria","residence":"Nigeria","domain":"imperial.ac.uk"},
    {"university":"University College London","program":"MSc Machine Learning","intake":"2026 entry","nationality":"China","residence":"China","domain":"ucl.ac.uk"},
    {"university":"University of Edinburgh","program":"MSc Artificial Intelligence","intake":"2026 entry","nationality":"India","residence":"India","domain":"ed.ac.uk"},
    {"university":"University of Manchester","program":"MSc Data Science","intake":"2026 entry","nationality":"India","residence":"India","domain":"manchester.ac.uk"},
    # --- Canada ---
    {"university":"University of Toronto","program":"MScAC Applied Computing","intake":"Fall 2026","nationality":"India","residence":"India","domain":"utoronto.ca"},
    {"university":"University of British Columbia","program":"Master of Data Science","intake":"Fall 2026","nationality":"India","residence":"India","domain":"ubc.ca"},
    {"university":"University of Waterloo","program":"Master of Data Science and AI","intake":"Fall 2026","nationality":"Nigeria","residence":"Nigeria","domain":"uwaterloo.ca"},
    {"university":"McGill University","program":"MSc Computer Science","intake":"Fall 2026","nationality":"China","residence":"China","domain":"mcgill.ca"},
    # --- Australia ---
    {"university":"University of Melbourne","program":"Master of Data Science","intake":"2026","nationality":"India","residence":"India","domain":"unimelb.edu.au"},
    {"university":"University of Sydney","program":"Master of Data Science","intake":"2026","nationality":"India","residence":"India","domain":"sydney.edu.au"},
    {"university":"Australian National University","program":"Master of Computing","intake":"2026","nationality":"China","residence":"China","domain":"anu.edu.au"},
    {"university":"University of New South Wales","program":"Master of Information Technology","intake":"2026","nationality":"India","residence":"India","domain":"unsw.edu.au"},
    # --- Germany (clearinghouse: uni-assist / Hochschulstart) ---
    {"university":"Technical University of Munich","program":"MSc Informatics","intake":"Winter 2026/27","nationality":"India","residence":"India","domain":"tum.de"},
    {"university":"RWTH Aachen University","program":"MSc Data Science","intake":"Winter 2026/27","nationality":"India","residence":"Germany","domain":"rwth-aachen.de"},
    # --- Netherlands (clearinghouse: Studielink) ---
    {"university":"Delft University of Technology","program":"MSc Computer Science","intake":"2026","nationality":"India","residence":"India","domain":"tudelft.nl"},
    {"university":"University of Amsterdam","program":"MSc Artificial Intelligence","intake":"2026","nationality":"India","residence":"Netherlands","domain":"uva.nl"},
]

# -----------------------------------------------------------------------------
# 4) GROUND TRUTH  — THE PART THAT MAKES "%" REAL.
#    Loaded from ground_truth.json (human/web-verified answers + provenance).
#    Each record needs: university, program, intake, deadline, deadline_type,
#    start, test, source_url, date_verified. Keyed at runtime by the tuple
#    (university, program, intake). If the file is missing/empty, scoring is
#    skipped and you only get the agreement matrix.
#    deadline / start = "YYYY-MM-DD" or "rolling" or "not_published".
# -----------------------------------------------------------------------------
def load_ground_truth(path=GROUND_TRUTH_PATH):
    """Read ground_truth.json -> {(university, program, intake): record}.
    Returns {} (and the benchmark still runs, agreement-matrix only) if the
    file is absent or unparseable. Warns on any entry missing provenance."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            records = json.load(f)
    except FileNotFoundError:
        print(f"[ground_truth] {path} not found — scoring disabled (agreement matrix only).")
        return {}
    except Exception as e:
        print(f"[ground_truth] could not parse {path}: {e} — scoring disabled.")
        return {}
    # Allow either a bare list of records or {"entries": [...]} wrapper.
    if isinstance(records, dict):
        records = records.get("entries", [])
    gt = {}
    for r in records or []:
        try:
            key = (r["university"], r["program"], r["intake"])
        except (KeyError, TypeError):
            continue
        if not r.get("source_url") or not r.get("date_verified"):
            print(f"[ground_truth] WARNING missing provenance (source_url/date_verified): {key}")
        gt[key] = r
    if gt:
        print(f"[ground_truth] loaded {len(gt)} verified entr{'y' if len(gt)==1 else 'ies'} from {os.path.basename(path)}.")
    return gt

GROUND_TRUTH = load_ground_truth()

# -----------------------------------------------------------------------------
# 5) SHARED EXTRACTION (held constant across all pipelines)
# -----------------------------------------------------------------------------
EXTRACT_INSTRUCTIONS = """You are extracting admissions facts from a university web page.
Return ONLY a JSON object, no prose, with EXACTLY these keys:
{
  "application_deadline": "YYYY-MM-DD, or 'rolling', or 'not_published'",
  "deadline_type": "fixed | rolling | not_published",
  "program_start_date": "YYYY-MM-DD, or 'not_published'",
  "english_test_requirement": "short text (tests + min scores + any waiver rule), or 'not_published'",
  "intake_year_on_page": "the exact term/year the page actually describes, e.g. 'Fall 2026' or 'unknown'",
  "confidence": 0.0
}
Rules:
- Only use what is on THIS page. Do not guess from prior knowledge.
- If the page shows a DIFFERENT intake than requested, still report what the page shows in intake_year_on_page and set confidence low.
- 'rolling' = applications reviewed as received / open until filled / no fixed deadline.
- confidence in [0,1]: how sure you are this is the requested program AND the requested intake.
"""

def llm_extract(page_text, case, anthropic_key):
    """Shared extractor. Returns (parsed_dict, cost_usd, in_tok, out_tok, error)."""
    if not page_text or not page_text.strip():
        return {}, 0.0, 0, 0, "empty_page"
    user_msg = (
        f"Requested: program='{case['program']}', intake='{case['intake']}', "
        f"university='{case['university']}'.\n\n"
        f"PAGE CONTENT (truncated):\n{page_text[:PAGE_CHAR_LIMIT]}"
    )
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": anthropic_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": EXTRACT_MODEL,
                "max_tokens": 600,
                "system": EXTRACT_INSTRUCTIONS,
                "messages": [{"role": "user", "content": user_msg}],
            },
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        in_tok = usage.get("input_tokens", 0)
        out_tok = usage.get("output_tokens", 0)
        cost = in_tok * LLM_INPUT_RATE + out_tok * LLM_OUTPUT_RATE
        parsed = _parse_json(text)
        return parsed, cost, in_tok, out_tok, ("" if parsed else "parse_fail")
    except Exception as e:
        return {}, 0.0, 0, 0, f"llm_error:{type(e).__name__}"

def _parse_json(text):
    if not text:
        return {}
    text = re.sub(r"^```(json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return {}
    return {}

# -----------------------------------------------------------------------------
# 6) DISCOVERY + FETCH ADAPTERS  (each returns: text, url, cost, latency, error)
# -----------------------------------------------------------------------------
def _query(case):
    return f"{case['program']} {case['intake']} application deadline {case['university']}"

def fetch_firecrawl(case):
    t0 = time.time()
    try:
        r = requests.post(
            "https://api.firecrawl.dev/v1/search",
            headers={"Authorization": f"Bearer {KEYS['FIRECRAWL_API_KEY']}",
                     "Content-Type": "application/json"},
            json={"query": _query(case), "limit": 3,
                  "scrapeOptions": {"formats": ["markdown"]}},
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        items = r.json().get("data", []) or []
        if not items:
            return "", "", DISCOVERY_COST_USD["firecrawl"], time.time()-t0, "no_result"
        top = items[0]
        return top.get("markdown", "") or top.get("description", ""), top.get("url", ""), \
               DISCOVERY_COST_USD["firecrawl"], time.time()-t0, ""
    except Exception as e:
        return "", "", DISCOVERY_COST_USD["firecrawl"], time.time()-t0, f"err:{type(e).__name__}"

def fetch_exa(case):
    t0 = time.time()
    try:
        r = requests.post(
            "https://api.exa.ai/search",
            headers={"x-api-key": KEYS["EXA_API_KEY"], "Content-Type": "application/json"},
            json={"query": _query(case), "numResults": 3, "type": "auto",
                  "includeDomains": [case["domain"]] if case.get("domain") else None,
                  "contents": {"text": {"maxCharacters": PAGE_CHAR_LIMIT}}},
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        results = r.json().get("results", []) or []
        if not results:
            return "", "", DISCOVERY_COST_USD["exa"], time.time()-t0, "no_result"
        top = results[0]
        return top.get("text", ""), top.get("url", ""), \
               DISCOVERY_COST_USD["exa"], time.time()-t0, ""
    except Exception as e:
        return "", "", DISCOVERY_COST_USD["exa"], time.time()-t0, f"err:{type(e).__name__}"

def fetch_tavily(case):
    t0 = time.time()
    try:
        r = requests.post(
            "https://api.tavily.com/search",
            headers={"Content-Type": "application/json"},
            json={"api_key": KEYS["TAVILY_API_KEY"], "query": _query(case),
                  "search_depth": "advanced", "include_raw_content": True, "max_results": 3,
                  "include_domains": [case["domain"]] if case.get("domain") else []},
            timeout=REQUEST_TIMEOUT,
        )
        r.raise_for_status()
        results = r.json().get("results", []) or []
        if not results:
            return "", "", DISCOVERY_COST_USD["tavily"], time.time()-t0, "no_result"
        top = results[0]
        return (top.get("raw_content") or top.get("content") or ""), top.get("url", ""), \
               DISCOVERY_COST_USD["tavily"], time.time()-t0, ""
    except Exception as e:
        return "", "", DISCOVERY_COST_USD["tavily"], time.time()-t0, f"err:{type(e).__name__}"

def fetch_serper_jina(case):
    t0 = time.time()
    try:
        q = f"site:{case['domain']} {case['program']} {case['intake']} application deadline" \
            if case.get("domain") else _query(case)
        rs = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": KEYS["SERPER_API_KEY"], "Content-Type": "application/json"},
            json={"q": q, "num": 5},
            timeout=REQUEST_TIMEOUT,
        )
        rs.raise_for_status()
        organic = rs.json().get("organic", []) or []
        if not organic:
            return "", "", DISCOVERY_COST_USD["serper_jina"], time.time()-t0, "no_result"
        url = organic[0]["link"]
        hdr = {"Accept": "text/plain"}
        if KEYS["JINA_API_KEY"]:
            hdr["Authorization"] = f"Bearer {KEYS['JINA_API_KEY']}"
        rj = requests.get(f"https://r.jina.ai/{url}", headers=hdr, timeout=REQUEST_TIMEOUT)
        rj.raise_for_status()
        return rj.text, url, DISCOVERY_COST_USD["serper_jina"], time.time()-t0, ""
    except Exception as e:
        return "", "", DISCOVERY_COST_USD["serper_jina"], time.time()-t0, f"err:{type(e).__name__}"

FETCHERS = {
    "firecrawl": fetch_firecrawl,
    "exa": fetch_exa,
    "tavily": fetch_tavily,
    "serper_jina": fetch_serper_jina,
}

# -----------------------------------------------------------------------------
# 7) RUNNER
# -----------------------------------------------------------------------------
def run_pipeline(tool, case):
    text, url, dcost, dlat, derr = FETCHERS[tool](case)
    if derr:
        return {"tool": tool, "source_url": url, "_fetch_error": derr,
                "_cost": dcost, "_latency": dlat, **_blank_fields()}
    le0 = time.time()
    parsed, lcost, itok, otok, lerr = llm_extract(text, case, KEYS["ANTHROPIC_API_KEY"])
    rec = {
        "tool": tool,
        "source_url": url,
        "application_deadline": parsed.get("application_deadline", ""),
        "deadline_type": parsed.get("deadline_type", ""),
        "program_start_date": parsed.get("program_start_date", ""),
        "english_test_requirement": parsed.get("english_test_requirement", ""),
        "intake_year_on_page": parsed.get("intake_year_on_page", ""),
        "confidence": parsed.get("confidence", ""),
        "_fetch_error": lerr,
        "_cost": round(dcost + lcost, 6),
        "_latency": round(dlat + (time.time()-le0), 2),
        "_in_tok": itok, "_out_tok": otok,
    }
    return rec

def _blank_fields():
    return {"application_deadline": "", "deadline_type": "", "program_start_date": "",
            "english_test_requirement": "", "intake_year_on_page": "", "confidence": "",
            "_in_tok": 0, "_out_tok": 0}

def run_all():
    rows = []
    for i, case in enumerate(TEST_CASES, 1):
        print(f"[{i}/{len(TEST_CASES)}] {case['university']} — {case['program']}")
        for tool in PIPELINES:
            rec = run_pipeline(tool, case)
            rec.update({"university": case["university"], "program": case["program"],
                        "intake": case["intake"], "nationality": case["nationality"],
                        "residence": case["residence"]})
            rows.append(rec)
            tag = rec["_fetch_error"] or "ok"
            print(f"    {tool:13s} {tag:14s} dl={rec.get('application_deadline','')!s:12.12} "
                  f"yr={rec.get('intake_year_on_page','')!s:10.10} ${rec['_cost']:.4f} {rec['_latency']}s")
        time.sleep(0.3)  # be polite
    return pd.DataFrame(rows)

# -----------------------------------------------------------------------------
# 8) SCORING (vs ground truth) + AGREEMENT MATRIX
# -----------------------------------------------------------------------------
def _norm_date(s):
    if not s:
        return ""
    s = str(s).strip().lower()
    if s in ("rolling", "not_published", "unknown"):
        return s
    m = re.search(r"(\d{4})\D(\d{1,2})\D(\d{1,2})", s)
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else s

def _year_of(s):
    m = re.search(r"(20\d{2})", str(s))
    return m.group(1) if m else ""

def score_row(row, gt):
    out = {"found_page": "", "deadline_ok": "", "year_ok": "", "start_ok": "", "test_ok": "", "rolling_ok": ""}
    # page found = landed on the uni's own domain
    dom = next((c["domain"] for c in TEST_CASES
                if c["university"] == row["university"] and c["program"] == row["program"]), "")
    out["found_page"] = int(bool(dom) and dom in str(row.get("source_url", "")))
    if not gt:
        return out
    gt_dl = _norm_date(gt.get("deadline", ""))
    got_dl = _norm_date(row.get("application_deadline", ""))
    if gt.get("deadline_type") == "rolling" or gt_dl == "rolling":
        out["rolling_ok"] = int(str(row.get("deadline_type", "")).lower() == "rolling")
    else:
        out["deadline_ok"] = int(bool(gt_dl) and gt_dl == got_dl)
    # year correctness (the confidently-wrong-2025 guard)
    want_year = _year_of(row["intake"]) or _year_of(gt.get("deadline", ""))
    out["year_ok"] = int(bool(want_year) and want_year == _year_of(row.get("intake_year_on_page", "")))
    if gt.get("start"):
        out["start_ok"] = int(_norm_date(gt["start"]) == _norm_date(row.get("program_start_date", "")))
    if gt.get("test"):
        toks = [t for t in re.split(r"[^a-z0-9]+", gt["test"].lower()) if len(t) > 2][:3]
        hay = str(row.get("english_test_requirement", "")).lower()
        out["test_ok"] = int(any(t in hay for t in toks)) if toks else ""
    return out

def score_df(df):
    scored = []
    for _, row in df.iterrows():
        gt = GROUND_TRUTH.get((row["university"], row["program"], row["intake"]), {})
        scored.append(score_row(row, gt))
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(scored)], axis=1)

def summarize(df):
    print("\n" + "=" * 70 + "\nPER-TOOL SUMMARY\n" + "=" * 70)
    metric_cols = ["found_page", "deadline_ok", "year_ok", "start_ok", "test_ok", "rolling_ok"]
    out = []
    for tool in PIPELINES:
        sub = df[df["tool"] == tool]
        n = len(sub)
        fails = int((sub["_fetch_error"].astype(str).str.len() > 0).sum())
        row = {"tool": tool, "n": n, "hard_fail": fails,
               "avg_cost_$": round(sub["_cost"].mean(), 5) if n else 0,
               "avg_latency_s": round(sub["_latency"].mean(), 2) if n else 0}
        for m in metric_cols:
            vals = pd.to_numeric(sub[m], errors="coerce").dropna()
            row[m + "_%"] = round(100 * vals.mean(), 1) if len(vals) else None
        out.append(row)
    summary = pd.DataFrame(out)
    print(summary.to_string(index=False))
    return summary

def agreement_matrix(df):
    """For cases WITHOUT ground truth: how often do tools agree on the deadline?
    High agreement -> likely true. Disagreement -> flag for human spot-check."""
    print("\n" + "=" * 70 + "\nAGREEMENT (deadline) — proxy when no ground truth\n" + "=" * 70)
    rows = []
    for (uni, prog, intk), g in df.groupby(["university", "program", "intake"]):
        vals = {r["tool"]: _norm_date(r["application_deadline"]) for _, r in g.iterrows()
                if r["application_deadline"]}
        uniq = set(v for v in vals.values() if v and v not in ("not_published", "unknown"))
        rows.append({"university": uni, "program": prog,
                     "n_tools_answered": len(vals), "n_distinct_answers": len(uniq),
                     "consensus": (list(uniq)[0] if len(uniq) == 1 else "DISAGREE" if len(uniq) > 1 else "—"),
                     **{f"dl_{t}": vals.get(t, "") for t in PIPELINES}})
    am = pd.DataFrame(rows)
    print(am.to_string(index=False))
    return am

# -----------------------------------------------------------------------------
# 9) MAIN
# -----------------------------------------------------------------------------
def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="University intake — discovery+fetch tool benchmark harness.")
    p.add_argument("--limit", type=int, default=0,
                   help="Run only the first N test cases (0 = all). Use 3 for the smoke test.")
    p.add_argument("--tools", type=str, default="",
                   help="Comma-separated subset of pipelines, e.g. 'firecrawl,exa'. Default: all.")
    p.add_argument("--out-dir", type=str, default=RESULTS_DIR,
                   help="Directory for timestamped CSV outputs.")
    return p.parse_args(argv)

def main():
    args = parse_args()
    global PIPELINES, TEST_CASES
    if args.tools:
        requested = [t.strip() for t in args.tools.split(",") if t.strip()]
        unknown = [t for t in requested if t not in FETCHERS]
        if unknown:
            print("Ignoring unknown --tools:", ", ".join(unknown))
        PIPELINES = [t for t in requested if t in FETCHERS] or PIPELINES
    if args.limit and args.limit > 0:
        TEST_CASES = TEST_CASES[:args.limit]

    out_dir = args.out_dir
    os.makedirs(out_dir, exist_ok=True)

    missing = [k for k in ("ANTHROPIC_API_KEY",) if not KEYS[k]]
    needed = {"firecrawl": "FIRECRAWL_API_KEY", "exa": "EXA_API_KEY",
              "tavily": "TAVILY_API_KEY", "serper_jina": "SERPER_API_KEY"}
    for p in PIPELINES:
        if not KEYS[needed[p]]:
            missing.append(needed[p])
    if missing:
        print("MISSING KEYS (add to .env or Colab Secrets):", ", ".join(sorted(set(missing))))
        print("Tip: pass --tools to run only the pipelines you have keys for.\n")

    print(f"Running {len(PIPELINES)} pipeline(s) {PIPELINES} over {len(TEST_CASES)} case(s).\n")
    df = run_all()
    df = score_df(df)
    summary = summarize(df)
    am = agreement_matrix(df)

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    raw_path = os.path.join(out_dir, f"benchmark_raw_{stamp}.csv")
    summary_path = os.path.join(out_dir, f"benchmark_summary_{stamp}.csv")
    am_path = os.path.join(out_dir, f"benchmark_agreement_{stamp}.csv")
    df.to_csv(raw_path, index=False)
    summary.to_csv(summary_path, index=False)
    am.to_csv(am_path, index=False)
    print(f"\nSaved:\n  {raw_path}\n  {summary_path}\n  {am_path}")
    print("\nPASTE benchmark_summary_*.csv and benchmark_agreement_*.csv back to me to analyze.")
    return df, summary, am

if __name__ == "__main__":
    main()
