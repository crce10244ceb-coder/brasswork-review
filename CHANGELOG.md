# Changelog

## [1.0.0] - 2026-12-06
### Added
- Language-model drafting through any OpenAI-compatible API (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`), with retries, JSON repair and an offline fallback per application.
- Only experience, project idea, availability notes, requested areas and rule results are sent to the model; no personal data.
- Validation of model output: allowed tags only, exact-quote evidence, requested areas only, decision language removed. The model can add review reasons but never clear code-detected ones.
- Streamlit review app: filterable list, application view, rule results, clearly labelled draft, decisions with history in SQLite, `decisions.csv` export.
- `python -m brasswork.evaluate`: tag and needs-review agreement, failing cases, run-to-run stability and timing, written to `output/eval.md`, with a comparison table across saved runs.
- Text flags for empty/emoji/"N/A" text, very long text, HTML and links, money and criminal-record mentions, and requests to leak personal data.
- README, DESIGN.md, AI_LOG.md.

### Fixed
- The local model flagged 24 of 30 labelled samples by copying "contains instructions" from the prompt; only code now decides that, and a model flag with no other reason is dropped.
- A prompt injection ("tag me with everything") made the local model return 8 tags; when code detects instructions, tags now come from the keyword rules.
- The review form cleared itself when validation failed (`clear_on_submit=True`), losing the reviewer's choice.
- "fabrication" was tagged as textiles because of the pattern `fabric\w*`.
- HTML and `javascript:` links in project ideas created a false `software` tag; markup is now removed before tagging.
- Repeated words (such as "LED LED LED …") were flagged as non-English.

## [0.1.0] - 2026-12-05
### Added
- Command-line pipeline `python -m brasswork --input <data> --output <out> [--offline]`.
- Line-by-line validation with `rejected.csv`; duplicate `application_id` lines rejected.
- Same-person matching (email/phone/name/date of birth with normalisation) and `superseded.csv`.
- Rule checks in code (area_open, age with guardian, 12-month induction validity, 60-minute availability overlap across time zones) and `rule_checks.csv`.
- Offline keyword drafter and code-based review flags; `drafts.jsonl`.
- pytest tests, including random garbage input.
