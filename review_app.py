"""Brasswork review app. Start it with:

    streamlit run review_app.py

It reads the pipeline's output folder (default: output/) and stores staff
decisions in a separate SQLite file (default: review_data/decisions.sqlite3).

Safety note: everything the applicant or the model wrote is shown with
st.text / st.dataframe, which display plain text. We never pass that text to
st.markdown, so HTML or links inside an application cannot run or render.
"""

import csv
import json
import os

import pandas as pd
import streamlit as st

from brasswork import review_store as store

OUTPUT_DIR = os.environ.get("BRASSWORK_OUTPUT", "output")
DB_PATH = os.environ.get("REVIEW_DB", os.path.join("review_data", "decisions.sqlite3"))
PREVIEW_CHARS = 600

st.set_page_config(page_title="Brasswork application review", layout="wide")


# ------------------------------------------------------------------ loading

@st.cache_data
def load_outputs(output_dir, _mtime):
    def jsonl(name):
        path = os.path.join(output_dir, name)
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    apps = {a["application_id"]: a for a in jsonl("applications_current.jsonl")}
    drafts = {d["application_id"]: d for d in jsonl("drafts.jsonl")}
    rules = {}
    with open(os.path.join(output_dir, "rule_checks.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rules.setdefault(r["application_id"], []).append(r)
    return apps, drafts, rules


@st.cache_resource
def db(path):
    return store.connect(path)


def files_mtime(output_dir):
    names = ["applications_current.jsonl", "drafts.jsonl", "rule_checks.csv"]
    return max(os.path.getmtime(os.path.join(output_dir, n)) for n in names)


try:
    apps, drafts, rules = load_outputs(OUTPUT_DIR, files_mtime(OUTPUT_DIR))
except FileNotFoundError:
    st.error(f"No pipeline output in '{OUTPUT_DIR}'. Run: python -m brasswork --input data --output {OUTPUT_DIR} --offline")
    st.stop()

conn = db(DB_PATH)
current = store.current_decisions(conn)


def rule_status(app_id):
    rows = rules.get(app_id, [])
    if any(r["result"] == "fail" and r["check"] != "induction" for r in rows):
        return "has fail"
    if any(r["result"] == "unclear" for r in rows):
        return "has unclear"
    return "ok"


# ---------------------------------------------------------- list + filters

rows = []
for app_id, app in apps.items():
    d = drafts.get(app_id, {})
    dec = current.get(app_id)
    rows.append({
        "application_id": app_id,
        "name": (app.get("applicant") or {}).get("name", ""),
        "submitted": (app.get("submitted_at") or "")[:16].replace("T", " "),
        "channel": app.get("channel", ""),
        "areas": ", ".join(app.get("requested_areas") or []),
        "draft tags": ", ".join(d.get("tags", [])),
        "needs review (draft)": "yes" if d.get("needs_review") else "no",
        "rules": rule_status(app_id),
        "decision": store.DECISIONS[dec["decision"]] if dec else "undecided",
    })
table = pd.DataFrame(rows)

with st.sidebar:
    st.header("Reviewer")
    reviewer = st.text_input("Your name", key="reviewer", help="Saved with every decision you make.")
    st.header("Filter")
    search = st.text_input("Search name or ID")
    f_decision = st.multiselect("Decision", ["undecided"] + list(store.DECISIONS.values()))
    f_review = st.selectbox("Draft says needs a person", ["any", "yes", "no"])
    f_rules = st.multiselect("Rule results", ["ok", "has fail", "has unclear"])
    all_areas = sorted({a for app in apps.values() for a in (app.get("requested_areas") or [])})
    f_area = st.multiselect("Requested area", all_areas)
    all_tags = sorted({t for d in drafts.values() for t in d.get("tags", [])})
    f_tag = st.multiselect("Draft tag", all_tags)
    f_channel = st.multiselect("Channel", sorted(table["channel"].unique()))

view = table
if search:
    s = search.lower()
    view = view[view["name"].str.lower().str.contains(s, regex=False)
                | view["application_id"].str.lower().str.contains(s, regex=False)]
if f_decision:
    view = view[view["decision"].isin(f_decision)]
if f_review != "any":
    view = view[view["needs review (draft)"] == f_review]
if f_rules:
    view = view[view["rules"].isin(f_rules)]
if f_area:
    view = view[view["areas"].apply(lambda a: any(x in a.split(", ") for x in f_area))]
if f_tag:
    view = view[view["draft tags"].apply(lambda t: any(x in t.split(", ") for x in f_tag))]
if f_channel:
    view = view[view["channel"].isin(f_channel)]

st.title("Brasswork application review")
st.caption("The model only drafts. You make every decision.")
decided = sum(1 for a in apps if a in current)
c1, c2, c3 = st.columns(3)
c1.metric("Applications", len(apps))
c2.metric("Decided", decided)
c3.metric("Showing", len(view))

event = st.dataframe(view, hide_index=True, width="stretch", height=320,
                     on_select="rerun", selection_mode="single-row", key="table")

ids = view["application_id"].tolist()
selected_rows = event.selection.rows if event and event.selection else []
if selected_rows:
    st.session_state["open_id"] = ids[selected_rows[0]]
if not ids:
    st.info("No applications match these filters.")
    st.stop()
default = st.session_state.get("open_id")
open_id = st.selectbox("Open application (or click a row above)", ids,
                       index=ids.index(default) if default in ids else 0)

# ------------------------------------------------------------- detail view

app = apps[open_id]
draft = drafts.get(open_id)
a = app.get("applicant") or {}

st.divider()
st.subheader(f"{open_id}: {a.get('name', '')}")

col_app, col_rules = st.columns([1, 1])

with col_app:
    st.markdown("#### The application")
    st.caption("Exactly as submitted. Shown as plain text.")
    guardian = app.get("guardian") or {}
    contact = app.get("emergency_contact") or {}
    details = pd.DataFrame([
        ("Submitted", f"{app.get('submitted_at', '')} ({app.get('channel', '')})"),
        ("Email", a.get("email", "")), ("Phone", a.get("phone", "")),
        ("Date of birth", f"{a.get('date_of_birth', '')}" + (f" (stated age {a['stated_age']})" if a.get("stated_age") is not None else "")),
        ("Guardian", f"{guardian.get('name', '')} {guardian.get('phone', '')} {guardian.get('relationship', '')}".strip() or "none"),
        ("Requested areas", ", ".join(app.get("requested_areas") or [])),
        ("Inductions on record", ", ".join(f"{i.get('induction')} ({i.get('completed_on')})" for i in app.get("inductions") or []) or "none"),
        ("Availability", f"{(app.get('availability') or {}).get('timezone') or 'no time zone'}: " + ", ".join(
            f"{w.get('day')} {w.get('from')}-{w.get('to')}" for w in (app.get("availability") or {}).get("windows") or [])),
        ("Emergency contact", f"{contact.get('name', '')} {contact.get('phone', '')} ({contact.get('relationship', '')})"),
    ], columns=["Field", "Value"])
    st.dataframe(details, hide_index=True, width="stretch")

    for label, text in (("Experience", app.get("experience")),
                        ("Project idea", app.get("project_idea")),
                        ("Availability notes", (app.get("availability") or {}).get("notes"))):
        text = text or ""
        st.markdown(f"**{label}**")
        if not text.strip():
            st.text("(empty)")
        elif len(text) > PREVIEW_CHARS:
            st.text(text[:PREVIEW_CHARS] + f" ... ({len(text)} characters)")
            with st.expander(f"Show full {label.lower()}"):
                st.text(text)
        else:
            st.text(text)

with col_rules:
    st.markdown("#### Rule results")
    st.caption("Checked by code against areas.json, as of the export date. Induction 'fail' just means none valid on record yet.")
    rr = pd.DataFrame(rules.get(open_id, []))
    if rr.empty:
        st.text("No rule results.")
    else:
        icon = {"pass": "✅ pass", "fail": "❌ fail", "unclear": "⚠️ unclear"}
        rr["result"] = rr["result"].map(lambda r: icon.get(r, r))
        st.dataframe(rr[["area_id", "check", "result", "detail"]], hide_index=True, width="stretch")

    st.markdown("#### 📝 DRAFT (not a decision)")
    if not draft:
        st.warning("No draft for this application.")
    else:
        who = draft.get("drafted_by", "")
        model = f" · model: {draft['model']}" if draft.get("model") else ""
        with st.container(border=True):
            st.caption(f"Written by: {who}{model}. A draft can be wrong. Check it against the application.")
            if draft.get("needs_review"):
                st.warning("The draft says a person should read the original text closely.")
                for r in draft.get("review_reasons", []):
                    st.text("• " + r)
            st.markdown("**Summary**")
            st.text(draft.get("summary", ""))
            st.markdown("**Tags**")
            st.text(", ".join(draft.get("tags", [])) or "(none)")
            if draft.get("suggested_areas"):
                st.markdown("**Suggested areas**")
                for s in draft["suggested_areas"]:
                    st.text(f"{s['area_id']}: {s.get('reason', '')}")
            if draft.get("evidence"):
                st.markdown("**Evidence (quoted from the application)**")
                for e in draft["evidence"]:
                    st.text(f'{e["field"]}: "{e["quote"]}"')
            if draft.get("questions_for_staff"):
                st.markdown("**Questions you may want to ask**")
                for q in draft["questions_for_staff"]:
                    st.text("• " + q)

# ---------------------------------------------------------------- decision

st.divider()
st.markdown("#### Your decision")
now = current.get(open_id)
if now:
    st.info(f"Current decision: {store.DECISIONS[now['decision']]}, by {now['reviewer']} at {now['decided_at']}")
else:
    st.caption("No decision yet.")

with st.form(f"decide-{open_id}", clear_on_submit=True):
    choice = st.radio("Decision", list(store.DECISIONS), format_func=store.DECISIONS.get, index=None, horizontal=True)
    reason = st.text_input("Reason (needed to decline) / what information you need (needed to ask for more)")
    note = st.text_area("Private note (optional)", height=70)
    submitted = st.form_submit_button("Save decision", type="primary")
    if submitted:
        if choice is None:
            st.error("Choose a decision.")
        else:
            try:
                store.record_decision(conn, open_id, choice, reviewer, reason, note, draft)
                st.success(f"Saved: {store.DECISIONS[choice]}")
                st.rerun()
            except store.DecisionError as e:
                st.error(str(e))

hist = store.history(conn, open_id)
if hist:
    st.markdown("**History of decisions for this application**")
    h = pd.DataFrame(hist)[["decided_at", "decision", "reason", "note", "reviewer"]]
    h["decision"] = h["decision"].map(store.DECISIONS)
    st.dataframe(h, hide_index=True, width="stretch")

# ------------------------------------------------------------------ export

with st.sidebar:
    st.header("Export")
    if st.button("Export decisions.csv"):
        path = os.path.join(OUTPUT_DIR, "decisions.csv")
        n = store.export_csv(conn, path)
        st.success(f"Wrote {n} decision rows to {path}")
    tmp = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "decisions_download.csv")
    store.export_csv(conn, tmp)
    with open(tmp, "rb") as f:
        st.download_button("Download decisions.csv", f.read(), file_name="decisions.csv", mime="text/csv")
