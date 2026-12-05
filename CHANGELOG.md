# Changelog

## [0.1.0] - 2026-12-05
### Added
- Command-line pipeline `python -m brasswork --input <data> --output <out> [--offline]`.
- Line-by-line validation with `rejected.csv`; duplicate `application_id` lines rejected.
- Same-person matching (email/phone/name/date of birth with normalisation) and `superseded.csv`.
- Rule checks in code (area_open, age with guardian, 12-month induction validity, 60-minute availability overlap across time zones) and `rule_checks.csv`.
- Offline keyword drafter and code-based review flags; `drafts.jsonl`.
- pytest tests, including random garbage input.
