"""The command-line pipeline.

    python -m brasswork --input data --output output [--offline]

Steps: read + validate -> remove earlier submissions -> rule checks -> drafts.
Every output file is written even if some steps produce no rows.
"""

import argparse
import csv
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from .dedupe import split_current
from .drafting import draft_application
from .env import load_dotenv
from .loader import load_applications, load_areas
from .rules import check_application


def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def make_llm(offline):
    """Return an LLM client, or None for offline drafting."""
    if offline:
        return None
    try:
        from .llm_client import LLMClient
        return LLMClient.from_env()
    except Exception as e:  # not configured, or bad settings: never crash, draft offline
        print(f"WARNING: {e}. Drafting offline instead (drafted_by='offline').", file=sys.stderr)
        return None


def run(input_dir, output_dir, offline=False, limit=None, workers=None, as_of=None, log=print):
    os.makedirs(output_dir, exist_ok=True)
    areas, slot_tz, file_as_of = load_areas(os.path.join(input_dir, "areas.json"))
    as_of = as_of or file_as_of

    # 1. read and validate
    good, rejected = load_applications(os.path.join(input_dir, "applications.jsonl"))
    write_csv(os.path.join(output_dir, "rejected.csv"), ["line_number", "application_id", "reason"], rejected)

    # 2. people who applied more than once
    current, superseded = split_current(good)
    write_csv(os.path.join(output_dir, "superseded.csv"), ["application_id", "replaced_by"], superseded)

    # 3. rule checks (code only)
    rules_by_app, all_rows = {}, []
    for _, app in current:
        rows = check_application(app, areas, slot_tz, as_of)
        rules_by_app[app["application_id"]] = rows
        all_rows.extend(rows)
    write_csv(os.path.join(output_dir, "rule_checks.csv"),
              ["application_id", "area_id", "check", "result", "detail"], all_rows)

    # The review app reads this, so it does not need the data folder.
    write_jsonl(os.path.join(output_dir, "applications_current.jsonl"), [app for _, app in current])

    log(f"{len(good) + len(rejected)} lines read, {len(rejected)} rejected, "
        f"{len(superseded)} superseded, {len(current)} current applications (as of {as_of})")

    # 4. drafts
    to_draft = [app for _, app in current][:limit] if limit else [app for _, app in current]
    llm = make_llm(offline)
    workers = workers or (llm.concurrency if llm else 1)
    log(f"Drafting {len(to_draft)} applications " +
        (f"with model {llm.model} ({workers} at a time)" if llm else "offline"))

    def one(app):
        return draft_application(app, rules_by_app[app["application_id"]], areas, llm)

    drafts, times = [], []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i, (draft, seconds) in enumerate(pool.map(one, to_draft), start=1):
            drafts.append(draft)
            times.append(seconds)
            if llm and (i % 10 == 0 or i == len(to_draft)):
                log(f"  {i}/{len(to_draft)} drafted")
    write_jsonl(os.path.join(output_dir, "drafts.jsonl"), drafts)

    fallbacks = sum(1 for d in drafts if d["drafted_by"] == "offline-fallback")
    if times:
        log(f"Drafts written: {len(drafts)} (average {sum(times) / len(times):.2f}s each"
            + (f", {fallbacks} fell back to offline" if fallbacks else "") + ")")
    return {"rejected": rejected, "superseded": superseded, "rule_checks": all_rows, "drafts": drafts}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Brasswork application pipeline: the model drafts, a person decides.")
    parser.add_argument("--input", required=True, help="folder with applications.jsonl and areas.json")
    parser.add_argument("--output", required=True, help="folder to write results to")
    parser.add_argument("--offline", action="store_true", help="no network calls; draft with keyword rules")
    parser.add_argument("--limit", type=int, help="only draft the first N current applications (for testing)")
    parser.add_argument("--workers", type=int, help="drafts in parallel (default LLM_CONCURRENCY or 1)")
    parser.add_argument("--as-of", type=date.fromisoformat, help="judge dates on this day (default: as_of in areas.json)")
    args = parser.parse_args(argv)

    load_dotenv()
    try:
        run(args.input, args.output, offline=args.offline, limit=args.limit,
            workers=args.workers, as_of=args.as_of)
    except FileNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    return 0
