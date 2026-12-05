"""Staff decisions, stored in SQLite, separate from the model's drafts.

The table is append-only: changing a decision adds a new row, nothing is
updated or deleted. So the full history of every decision is kept, and the
current decision for an application is simply its newest row.

Each row also keeps a copy of the draft the reviewer was looking at, so we
can later see what the model said when the person decided.
"""

import csv
import json
import os
import sqlite3
from datetime import datetime, timezone

DECISIONS = {
    "book_induction": "Book an induction",
    "request_info": "Ask for more information",
    "decline": "Decline",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  TEXT NOT NULL,
    decision        TEXT NOT NULL CHECK (decision IN ('book_induction', 'request_info', 'decline')),
    reason          TEXT NOT NULL DEFAULT '',
    note            TEXT NOT NULL DEFAULT '',
    reviewer        TEXT NOT NULL,
    decided_at      TEXT NOT NULL,
    draft_snapshot  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_decisions_app ON decisions(application_id);
"""

EXPORT_FIELDS = ["application_id", "decision", "decision_label", "reason", "note", "reviewer",
                 "decided_at", "version", "is_current"]


class DecisionError(ValueError):
    pass


def connect(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def record_decision(conn, application_id, decision, reviewer, reason="", note="", draft=None):
    """Add a decision. Raises DecisionError if it is not complete."""
    reviewer, reason, note = (reviewer or "").strip(), (reason or "").strip(), (note or "").strip()
    if decision not in DECISIONS:
        raise DecisionError(f"unknown decision {decision!r}")
    if not reviewer:
        raise DecisionError("enter your name so the decision has an owner")
    if decision == "decline" and not reason:
        raise DecisionError("a decline needs a reason")
    if decision == "request_info" and not reason:
        raise DecisionError("say what information you need")
    snapshot = json.dumps(draft, ensure_ascii=False) if draft else ""
    with conn:
        conn.execute(
            "INSERT INTO decisions (application_id, decision, reason, note, reviewer, decided_at, draft_snapshot) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (application_id, decision, reason, note, reviewer,
             datetime.now(timezone.utc).isoformat(timespec="seconds"), snapshot))


def history(conn, application_id):
    rows = conn.execute("SELECT * FROM decisions WHERE application_id = ? ORDER BY id",
                        (application_id,)).fetchall()
    return [dict(r) for r in rows]


def current_decisions(conn):
    """{application_id: newest decision row}"""
    rows = conn.execute(
        "SELECT d.* FROM decisions d JOIN (SELECT application_id, MAX(id) AS max_id FROM decisions "
        "GROUP BY application_id) m ON d.id = m.max_id").fetchall()
    return {r["application_id"]: dict(r) for r in rows}


def export_rows(conn):
    """Every decision ever made (the full history), oldest first, with a version number."""
    rows = conn.execute("SELECT * FROM decisions ORDER BY application_id, id").fetchall()
    current = {a: r["id"] for a, r in current_decisions(conn).items()}
    out, version = [], {}
    for r in rows:
        version[r["application_id"]] = version.get(r["application_id"], 0) + 1
        out.append({
            "application_id": r["application_id"], "decision": r["decision"],
            "decision_label": DECISIONS[r["decision"]], "reason": r["reason"], "note": r["note"],
            "reviewer": r["reviewer"], "decided_at": r["decided_at"],
            "version": version[r["application_id"]], "is_current": r["id"] == current[r["application_id"]],
        })
    return out


def safe_cell(value):
    """Stop spreadsheet apps from running text that starts with = + - @ as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_csv(conn, path):
    rows = [{k: safe_cell(v) for k, v in r.items()} for r in export_rows(conn)]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=EXPORT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)
