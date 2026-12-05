"""Draft a reviewer note without any model: keyword rules and templates.

Used with --offline, and as a fallback when the model fails.
It is deliberately simple and predictable.
"""

import re

from .text_utils import clean

ALLOWED_TAGS = ["woodworking", "electronics", "3d_printing", "laser_cutting",
                "textiles", "metalwork", "software", "repair"]

# Word patterns for each tag. \b = word boundary, so "app" does not match "apply".
TAG_PATTERNS = {
    "woodworking": [r"\bwood\w*", r"\bcarpent\w*", r"\bjoinery\b", r"\bshel(f|ves)\b", r"\bbookshel\w*",
                    r"\bfurniture\b", r"\bworkbench\b", r"\bbirdhouses?\b", r"\btimber\b", r"\bplywood\b",
                    r"\bchisel\w*", r"\bhand tools\b", r"\btoy chest\b"],
    "electronics": [r"\belectronic\w*", r"\bsolder\w*", r"\barduino\w*", r"\braspberry pi\b", r"\bcircuits?\b",
                    r"\bpcbs?\b", r"\bmicrocontrollers?\b", r"\besp32\b", r"\bradios?\b", r"\bbattery\b",
                    r"\bamplifiers?\b", r"\bmotors?\b", r"(?-i:\bLEDs?\b)",
                    r"इलेक्ट्रॉनिक्स", r"सर्किट", r"एलईडी"],
    "3d_printing": [r"\b3d[- ]?print\w*", r"\bprint(er|ers|ing)?\b", r"\bfilament\b", r"\bcad\b"],
    "laser_cutting": [r"\blaser\w*", r"\bengrav\w*", r"\bacrylic\b"],
    "textiles": [r"\bsew\w*", r"\bknit\w*", r"\bembroider\w*", r"\bquilt\w*", r"\bfabrics?\b",
                 r"\bpattern cutting\b", r"\btextiles?\b", r"\bcrochet\w*", r"\bweav\w*", r"\btailor\w*",
                 r"\bjackets?\b", r"\bcostumes?\b", r"\btote bags?\b", r"\bclothes\b",
                 r"\bropa\b", r"\btela\b", r"\bpatronaje\b", r"\bcoso\b"],
    "metalwork": [r"\bweld\w*", r"\bmig\b", r"\btig\b", r"\bmetal\w*", r"\bsteel\b", r"\bfabrication\b",
                  r"\bforg(e|ing)\b", r"\bblacksmith\w*", r"\bgrill\b", r"\balumini?um\b",
                  r"\bkni(fe|ves)\b", r"\bfitter\b"],
    "software": [r"\bpython\b", r"\bjavascript\b", r"\bcode\b", r"\bcoding\b", r"\bprogramm\w*",
                 r"\bsoftware\b", r"\bscripts?\b", r"\bdashboard\b", r"\bapps?\b"],
    "repair": [r"\brepair\w*", r"\bfix\w*", r"\bbroken\b", r"\bback to life\b",
               r"\breparar\b", r"\barreglar\b"],
}

# Clause-level negation ("I don't want to do woodwork") and restriction
# ("here I only want to weld").
NEGATION = re.compile(r"\b(don'?t|do not|never|not interested|no interest|rather not|won'?t)\b", re.I)
ONLY = re.compile(r"\bonly (want|interested|here)\b|\bhere i only\b", re.I)

AREA_FOR_TAG = {"woodworking": "WOOD", "electronics": "ELEC", "3d_printing": "PRINT3D",
                "laser_cutting": "LASER", "textiles": "TEXT", "metalwork": "METAL"}


def split_clauses(text):
    """Split text into short clauses. Each clause stays an exact piece of the
    original text, so it can be used as a quote."""
    pieces = re.split(r"[.;!?,\u0964]|\bbut\b|\bso\b", text)
    return [c.strip(" \t\n\"'()[]{}<>-:") for c in pieces if c.strip(" \t\n\"'()[]{}<>-:")]


def find_tags(text):
    """Return (tags, evidence) found in one field.

    evidence = list of (tag, exact clause text) so quotes can be shown.
    """
    tags, evidence = [], []
    negative, only_tags = set(), []
    for clause in split_clauses(text):
        found = [t for t, pats in TAG_PATTERNS.items()
                 if any(re.search(p, clause, re.I) for p in pats)]
        if not found:
            continue
        if NEGATION.search(clause):
            negative.update(found)
            continue
        if ONLY.search(clause):
            only_tags.extend(found)
        for t in found:
            if t not in tags:
                tags.append(t)
                evidence.append((t, clause))
    if only_tags:  # "I only want to weld" overrides other things they mention
        tags = [t for t in tags if t in only_tags]
        evidence = [e for e in evidence if e[0] in only_tags]
    tags = [t for t in tags if t not in negative]
    evidence = [e for e in evidence if e[0] not in negative]
    return tags, evidence


MARKUP_BITS = re.compile(r"<[^>]*>|\]\([^)]*\)|javascript:\S*", re.I)


def offline_tags(experience, project_idea):
    # Markup like <img onerror=...> or [x](javascript:...) is removed before
    # tagging so it cannot create tags (e.g. "javascript" -> software).
    exp_tags, exp_ev = find_tags(MARKUP_BITS.sub(" ", clean(experience)))
    proj_tags, proj_ev = find_tags(MARKUP_BITS.sub(" ", clean(project_idea)))
    # If the experience says "only X", ignore unrelated tags from the project too.
    if ONLY.search(clean(experience)) and exp_tags:
        proj_tags = [t for t in proj_tags if t in exp_tags]
    tags = [t for t in ALLOWED_TAGS if t in exp_tags or t in proj_tags]
    evidence = []
    for field, ev in (("experience", exp_ev), ("project_idea", proj_ev)):
        for tag, clause in ev:
            source = clean(experience if field == "experience" else project_idea)
            if tag in tags and clause in source and not any(e["quote"] == clause for e in evidence):
                evidence.append({"field": field, "quote": clause})
    return tags, evidence


def offline_draft(app, context):
    """Build a draft from keywords and the rule results.

    context is built by drafting.build_context and holds rule results and
    code-detected review reasons.
    """
    tags, evidence = offline_tags(app.get("experience"), app.get("project_idea"))
    summary = template_summary(app, context, tags)
    return {
        "tags": tags,
        "summary": summary,
        "suggested_areas": template_suggested_areas(context),
        "evidence": evidence[:4],
        "questions_for_staff": template_questions(context),
        "needs_review": False,      # set later from code flags
        "review_reasons": ([] if tags or not (clean(app.get("experience")) or clean(app.get("project_idea")))
                           else ["no skill tags found in the text"]),
    }


def template_summary(app, context, tags):
    areas = context["requested_area_names"]
    area_txt = ", ".join(areas) if areas else "no known areas"
    tag_txt = ", ".join(t.replace("_", " ") for t in tags) if tags else "no clear skills"
    problems = context["problem_list"]
    prob_txt = ("no rule problems apart from inductions" if not problems
                else "rule problems: " + "; ".join(problems))
    return f"Applies for {area_txt}. Text points to {tag_txt}. {prob_txt[0].upper() + prob_txt[1:]}."


def template_suggested_areas(context):
    out = []
    for area_id, checks in context["checks_by_area"].items():
        if checks.get("area_open", {}).get("result") != "pass":
            continue
        bad = [f"{c} {v['result']}" for c, v in checks.items() if v["result"] != "pass"]
        reason = "requested; all checks pass" if not bad else "requested; " + ", ".join(bad)
        out.append({"area_id": area_id, "reason": reason})
    return out


QUESTION_FOR = {
    ("age", "fail"): "Check the age rule for {area}: {detail}.",
    ("age", "unclear"): "Confirm the applicant's age for {area}: {detail}.",
    ("induction", "fail"): "Book or confirm the {area} induction: {detail}.",
    ("induction", "unclear"): "Check the induction record for {area}: {detail}.",
    ("availability", "fail"): "Ask whether they can come during {area} open hours: {detail}.",
    ("availability", "unclear"): "Ask for availability details for {area}: {detail}.",
    ("area_open", "fail"): "{area}: {detail}.",
}


def template_questions(context):
    questions = []
    for area_id, checks in context["checks_by_area"].items():
        for check, v in checks.items():
            if check == "induction" and v["result"] == "fail":
                continue  # normal: they are applying to get inducted
            q = QUESTION_FOR.get((check, v["result"]))
            if q:
                questions.append(q.format(area=area_id, detail=v["detail"]))
    return questions
