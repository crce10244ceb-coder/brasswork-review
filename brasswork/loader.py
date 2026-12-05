"""Read applications.jsonl and areas.json, and reject lines we cannot use.

Rule from the data dictionary: a usable application has
  - an application_id,
  - an applicant name,
  - at least one way to contact them (email or phone),
  - at least one requested area.
Anything else that is missing or odd is NOT a reason to reject. It is passed
on, and the rule checks mark it "unclear" so a person can look.
"""

import json
from datetime import date

from .text_utils import clean, norm_email, norm_phone

DEFAULT_AS_OF = date(2026, 12, 1)  # export date given in the data dictionary


def load_areas(path):
    """Return (areas_by_id, slot_timezone, as_of_date)."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    areas = {a["area_id"]: a for a in raw.get("areas", [])}
    slot_tz = raw.get("slot_timezone", "Asia/Kolkata")
    try:
        as_of = date.fromisoformat(raw.get("as_of", ""))
    except (TypeError, ValueError):
        as_of = DEFAULT_AS_OF
    return areas, slot_tz, as_of


def validate(record):
    """Return a reason string if the record is unusable, else None."""
    if not isinstance(record, dict):
        return "line is not a JSON object"
    if not clean(record.get("application_id")):
        return "missing application_id"
    applicant = record.get("applicant")
    if not isinstance(applicant, dict):
        return "missing applicant details"
    if not clean(applicant.get("name")):
        return "missing applicant name"
    if not norm_email(applicant.get("email")) and not norm_phone(applicant.get("phone")):
        return "no usable email or phone"
    areas = record.get("requested_areas")
    if isinstance(areas, str):  # "ELEC" typed instead of ["ELEC"]
        areas = record["requested_areas"] = [areas]
    if not isinstance(areas, list) or not [a for a in areas if clean(a)]:
        return "no requested areas"
    return None


def load_applications(path):
    """Read every line. Never stops on a bad line.

    Returns (good, rejected):
      good     = list of (line_number, record)
      rejected = list of dicts with line_number, application_id, reason
    """
    good, rejected = [], []
    seen_ids = {}  # application_id -> line number of first sighting

    # errors="replace" so one badly encoded byte cannot crash the run
    with open(path, encoding="utf-8", errors="replace") as f:
        for line_number, line in enumerate(f, start=1):  # counts from 1
            text = line.strip()
            if not text:
                rejected.append(_reject(line_number, "", "empty line"))
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError as e:
                rejected.append(_reject(line_number, _guess_id(text), f"invalid JSON: {e.msg}"))
                continue

            reason = validate(record)
            app_id = clean(record.get("application_id")) if isinstance(record, dict) else ""
            if reason:
                rejected.append(_reject(line_number, app_id, reason))
                continue

            # application_id is "unique per submission", so a second line with
            # the same id is the same submission sent twice, not a new one.
            if app_id in seen_ids:
                rejected.append(_reject(
                    line_number, app_id,
                    f"duplicate application_id (first seen on line {seen_ids[app_id]})"))
                continue
            seen_ids[app_id] = line_number

            good.append((line_number, normalize(record)))
    return good, rejected


def _dict(x):
    return x if isinstance(x, dict) else {}


def _list_of_dicts(x):
    return [i for i in x if isinstance(i, dict)] if isinstance(x, list) else []


def _str(x):
    return x if isinstance(x, str) else ""


def normalize(record):
    """Give every field the type the rest of the code expects.

    Typed-in data can have a number where text should be, a string where a
    list should be, and so on. We fix the shape here, once, so later code
    never crashes on it. Values are not changed otherwise: a wrong value stays
    wrong and the rule checks report it as unclear.
    """
    r = dict(record)
    r["application_id"] = clean(r.get("application_id"))
    r["applicant"] = _dict(r.get("applicant"))
    r["guardian"] = r["guardian"] if isinstance(r.get("guardian"), dict) else None
    r["emergency_contact"] = _dict(r.get("emergency_contact"))
    r["requested_areas"] = [a for a in r.get("requested_areas") if isinstance(a, str)]
    av = _dict(r.get("availability"))
    r["availability"] = {"timezone": av.get("timezone") if isinstance(av.get("timezone"), str) else None,
                         "windows": _list_of_dicts(av.get("windows")),
                         "notes": _str(av.get("notes"))}
    r["inductions"] = _list_of_dicts(r.get("inductions"))
    for key in ("experience", "project_idea", "submitted_at", "channel"):
        r[key] = _str(r.get(key))
    return r


def _reject(line_number, app_id, reason):
    return {"line_number": line_number, "application_id": app_id, "reason": reason}


def _guess_id(text):
    """Try to pull an application_id out of a broken line, for the report."""
    import re
    m = re.search(r'"application_id"\s*:\s*"([^"]+)"', text)
    return m.group(1) if m else ""
