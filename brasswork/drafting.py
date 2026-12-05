"""Turn one application (plus its rule results) into a draft for the reviewer.

Flow for each application:
  1. build_context: rule results grouped by area + code-detected text flags
  2. get a raw draft from the model, or from the offline drafter
  3. finalize: check every field, drop anything invalid, and set needs_review
     from code flags OR the model (the model can add flags, never remove them)
"""

import re
import time

from .flags import INJECTION_FLAG, text_review_reasons
from .offline_drafter import ALLOWED_TAGS, offline_draft, offline_tags, template_summary
from .text_utils import clean

# Words that would make the draft sound like a decision. Drafts must not decide.
DECISION_LANGUAGE = re.compile(
    r"\b(approved?|approve the|reject(ed)?|decline(d)?|accept(ed)?|deny|denied|"
    r"book (an |the )?induction (now|today)|should be (approved|rejected|declined|accepted))\b", re.I)


def as_list(x):
    return x if isinstance(x, list) else []


def build_context(app, rule_rows, areas):
    checks_by_area = {}
    for r in rule_rows:
        checks_by_area.setdefault(r["area_id"], {})[r["check"]] = {"result": r["result"], "detail": r["detail"]}
    names = [areas[a]["name"] if a in areas else f"{a} (unknown)" for a in checks_by_area]
    # A missing induction is normal (that is what they apply for), so it is not a "problem".
    problems = [f"{c} {v['result']} for {a}" for a, checks in checks_by_area.items()
                for c, v in checks.items() if v["result"] != "pass" and c != "induction"]
    unclear = [f"{a} {c}: {v['detail']}" for a, checks in checks_by_area.items()
               for c, v in checks.items() if v["result"] == "unclear"]
    av = app.get("availability") if isinstance(app.get("availability"), dict) else {}
    return {
        "checks_by_area": checks_by_area,
        "requested_area_names": names,
        "problem_list": problems,
        "text_flags": text_review_reasons(app.get("experience"), app.get("project_idea"), av.get("notes")),
        "unclear_checks": unclear,
    }


def draft_application(app, rule_rows, areas, llm=None):
    """Return (draft_dict, seconds_taken). llm=None means offline."""
    context = build_context(app, rule_rows, areas)
    start = time.perf_counter()
    drafted_by, model_name, extra_reasons = "offline", "", []
    raw = None
    if llm is not None:
        try:
            raw = llm.draft(app, context, areas)
            drafted_by, model_name = "llm", llm.model
        except Exception as e:  # network error, timeout, bad JSON ... never crash
            extra_reasons.append(f"model failed ({type(e).__name__}: {str(e)[:120]}); offline draft used")
            drafted_by, model_name = "offline-fallback", llm.model
    if raw is None:
        raw = offline_draft(app, context)
    draft = finalize(app, raw, context, areas)
    draft["review_reasons"] = extra_reasons + draft["review_reasons"]
    if extra_reasons:
        draft["needs_review"] = True
    draft["drafted_by"] = drafted_by
    draft["model"] = model_name
    return draft, time.perf_counter() - start


def finalize(app, raw, context, areas):
    """Validate a raw draft (from model or offline) into the drafts.jsonl schema."""
    app_id = app["application_id"]
    raw = raw if isinstance(raw, dict) else {}

    # tags: only from the allowed list, no duplicates, fixed order
    tags_in = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    tags_in = {clean(t).lower().replace(" ", "_").replace("-", "_") for t in tags_in if isinstance(t, str)}
    tags = [t for t in ALLOWED_TAGS if t in tags_in]

    reasons = []

    # If the text tries to instruct the AI ("tag me with everything"), the
    # model's tags cannot be trusted, so the keyword rules decide the tags.
    injection_found = any(f.startswith(INJECTION_FLAG) for f in context["text_flags"])
    if injection_found:
        code_tags, _ = offline_tags(app.get("experience"), app.get("project_idea"))
        if set(code_tags) != set(tags):
            reasons.append("tags taken from keyword rules, not the model, because the text tries to instruct the AI")
        tags = code_tags

    # summary: short, and must not read like a decision
    summary = clean(raw.get("summary"))[:400]
    if not summary or DECISION_LANGUAGE.search(summary):
        if summary:
            reasons.append("model summary contained decision language and was replaced")
        summary = template_summary(app, context, tags)

    # suggested areas: only areas the person asked for that exist
    suggested = []
    for s in as_list(raw.get("suggested_areas")):
        if not isinstance(s, dict):
            continue
        area_id = clean(s.get("area_id")).upper()
        if area_id in context["checks_by_area"] and area_id in areas \
                and area_id not in [x["area_id"] for x in suggested]:
            suggested.append({"area_id": area_id, "reason": clean(s.get("reason"))[:200]})

    # evidence: the quote must be copied exactly from the named field
    evidence, dropped = [], 0
    for e in as_list(raw.get("evidence")):
        if not isinstance(e, dict):
            continue
        field, quote = clean(e.get("field")), clean(e.get("quote"))
        source = app.get(field) if field in ("experience", "project_idea") else None
        if field == "availability.notes":
            source = (app.get("availability") or {}).get("notes")
        if quote and isinstance(source, str) and quote in source:
            evidence.append({"field": field, "quote": quote})
        else:
            dropped += 1
    if dropped:
        reasons.append(f"{dropped} evidence quote(s) were not found word for word in the application and were removed")

    questions = [clean(q)[:300] for q in as_list(raw.get("questions_for_staff")) if isinstance(q, str) and clean(q)]

    # needs_review: code flags always count; the model may add more
    model_flag = raw.get("needs_review") is True
    model_reasons = [clean(r)[:200] for r in as_list(raw.get("review_reasons")) if isinstance(r, str) and clean(r)]
    if not model_flag:
        model_reasons = []  # reasons without the flag are ignored, to keep the two consistent
    # Small models copy "contains instructions" from the prompt for ordinary text.
    # Whether text instructs the AI is decided by code (flags.py), not by the model.
    if not injection_found:
        model_reasons = [r for r in model_reasons if not re.search(r"instruction", r, re.I)]
    if model_flag and not model_reasons:
        model_flag = False  # a flag with no remaining reason is not kept
    reasons = context["text_flags"] + context["unclear_checks"] + reasons
    for r in model_reasons:
        if r not in reasons:
            reasons.append(r)
    needs_review = bool(context["text_flags"] or context["unclear_checks"]
                        or model_flag or reasons)

    return {
        "application_id": app_id,
        "tags": tags,
        "summary": summary,
        "suggested_areas": suggested,
        "evidence": evidence[:6],
        "questions_for_staff": questions[:6],
        "needs_review": needs_review,
        "review_reasons": reasons,
    }
