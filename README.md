# Brasswork application review

A tool that helps Brasswork Makerspace staff review applications.

1. A **pipeline** reads the applications, rejects lines it cannot use, removes earlier submissions from people who applied again, checks each application against the rules in `areas.json`, and asks a language model to **draft** a short note for the reviewer.
2. A **review app** shows staff each application, its rule results and the draft, and lets **the staff member** decide: book an induction, ask for more information, or decline with a reason.

**The model drafts. A person decides.** Nothing in this repository decides anything about an applicant.

## Setup

Needs Python 3.10 or newer.

```bash
git clone <this repo> && cd <this repo>
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

The pipeline itself uses only the Python standard library (plus `tzdata` for time zones on Windows). The review app needs Streamlit and pandas.

## Run the pipeline

Offline (no network, no key, keyword-based drafts):

```bash
python -m brasswork --input data --output output --offline
```

With a model. Set the three variables in your shell or copy `.env.example` to `.env` and fill it in:

```bash
# Local model with Ollama
export LLM_BASE_URL=http://localhost:11434/v1
export LLM_MODEL=qwen2.5:3b-instruct
export LLM_API_KEY=ollama
python -m brasswork --input data --output output
```

(Windows PowerShell: `$env:LLM_BASE_URL="http://localhost:11434/v1"` and so on.)

Any OpenAI-compatible chat completions endpoint works (Ollama, LM Studio, llama.cpp, Groq, OpenRouter, OpenAI, Gemini). Optional settings: `LLM_CONCURRENCY` (drafts in parallel, default 1) and `LLM_TIMEOUT` (seconds, default 120). Other options: `--limit N` drafts only the first N applications; `--as-of YYYY-MM-DD` overrides the date that ages and inductions are judged on (default: `as_of` in `areas.json`, which is 2026-12-01).

If the model is not configured, or a call fails, that application is drafted offline instead, marked `drafted_by: "offline-fallback"` and flagged for review. The program never stops because of one bad line or one failed call.

### Output files (in `--output`)

| File | Contents |
|---|---|
| `rejected.csv` | Lines that could not be used, with the reason |
| `superseded.csv` | Earlier submissions replaced by a later one from the same person |
| `rule_checks.csv` | `area_open`, `age`, `induction`, `availability` per requested area: pass / fail / unclear |
| `drafts.jsonl` | One draft per current application |
| `applications_current.jsonl` | The current applications (read by the review app) |
| `eval.md`, `eval_results/` | Written by the evaluation script |
| `decisions.csv` | Written by the review app's Export button |

## Run the review app

```bash
streamlit run review_app.py
```

It opens in your browser at http://localhost:8501. It reads `output/` (change with the `BRASSWORK_OUTPUT` environment variable) and keeps decisions in `review_data/decisions.sqlite3` (change with `REVIEW_DB`). Decisions are never written into the draft files. Every change is a new row, so the history is kept. Use **Export decisions.csv** in the sidebar to write `output/decisions.csv`.

Screen recording of the app in use: `<ADD LINK OR FILE NAME>`

## Measure the drafting step

```bash
python -m brasswork.evaluate --input data --output output --runs 3            # with the model in your env
python -m brasswork.evaluate --input data --output output --runs 3 --offline  # keyword drafter
```

This writes `output/eval.md`: tag and needs-review agreement with the staff labels, the cases that go wrong, how much results change between runs, and how long a draft takes. Each run is also saved in `output/eval_results/<label>.json`, and `eval.md` ends with a table comparing all saved runs.

## Tests

```bash
python -m pytest -q
```

## Models used

**Local model (bonus):**
- Model: `qwen2.5:3b-instruct`: 3.1B parameters, quantisation Q4_K_M (from `ollama show`)
- Runtime: Ollama 0.34.4, through its OpenAI-compatible endpoint `http://localhost:11434/v1`
- Hardware: MacBook with Apple M3 (Metal GPU, 5.3 GiB usable for the model), 8 GB memory
- Time per draft: 3.7 s mean, 3.5 s median on the 30 labelled samples; 5.1 s mean over the full run of 205 applications

**Comparison on `labelled_sample.jsonl`** (from the table at the end of `output/eval.md`, 3 runs each):

| Drafter | Tag F1 | Exact tags | needs_review accuracy | needs_review recall | Same tags across runs | s / draft |
|---|---|---|---|---|---|---|
| Offline keyword rules | 98.8% | 96.7% | 100.0% | 100.0% | 100.0% | 0.00 |
| Local `qwen2.5:3b-instruct` | 78.5% | 63.3% | 90.0% | 100.0% | 100.0% | 3.72 |

Read the offline row with care: its keyword lists were tuned while looking at this same sample, so it is optimistic and will do worse on new text. The local model never saw the sample. It catches every case the staff member flagged (recall 100%) with 3 false alarms out of 30. Its main weakness is missed tags, especially 3d_printing ("I own a small printer"). Before two code guards were added, the same model flagged 24 of 30 samples and obeyed a "tag me with everything" injection (see AI_LOG.md and CHANGELOG.md).

The files in `output/` come from a run with `qwen2.5:3b-instruct` on Ollama: 204 drafts from the model and 1 offline fallback (APP-48812, whose 50,000-character "LED LED LED…" text made the model repeat itself until Ollama aborted the request).

## Repository layout

```
brasswork/
  loader.py          read + validate lines, normalise field types
  dedupe.py          find people who applied more than once
  rules.py           area_open / age / induction / availability checks (code only)
  flags.py           code-detected reasons a person must read the original text
  offline_drafter.py keyword tags and template drafts (no model)
  llm_client.py      OpenAI-compatible client, prompt, what we send
  drafting.py        builds each draft and validates whatever the model returns
  pipeline.py        the command line
  evaluate.py        writes output/eval.md
  review_store.py    decisions in SQLite, with history, and CSV export
review_app.py        Streamlit review app
tests/               pytest tests
data/                the files we were sent, unchanged
```

See `DESIGN.md` for how it works and why, and `AI_LOG.md` for how AI tools were used.
