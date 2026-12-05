"""Check one application against the rules in areas.json.

These checks are plain code. The language model is never asked about them.

For every requested area we write four checks:
    area_open, age, induction, availability
An area that is closed or unknown only gets its area_open row.
Each result is "pass", "fail" or "unclear", with a detail a person can read.
"""

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .text_utils import clean

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEK_MINUTES = 7 * 24 * 60
MIN_OVERLAP_MINUTES = 60
INDUCTION_VALID_MONTHS = 12


# ---------------------------------------------------------------- helpers

def row(app_id, area_id, check, result, detail):
    return {"application_id": app_id, "area_id": area_id,
            "check": check, "result": result, "detail": detail}


def age_on(dob, on_date):
    """Whole years between dob and on_date."""
    years = on_date.year - dob.year
    if (on_date.month, on_date.day) < (dob.month, dob.day):
        years -= 1
    return years


def add_months(d, months):
    """Same day N months later (29 Feb -> 28 Feb when needed)."""
    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue


def parse_hhmm(text):
    """'18:30' -> minutes after midnight. Accepts 24:00. None if invalid."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", clean(text))
    if not m:
        return None
    h, mins = int(m.group(1)), int(m.group(2))
    if mins > 59 or h > 24 or (h == 24 and mins):
        return None
    return h * 60 + mins


def parse_day(text):
    """'Sat', 'saturday', 'SAT' -> index 0..6, else None."""
    t = clean(text)[:3].title()
    return DAYS.index(t) if t in DAYS else None


def to_week_intervals(day_idx, start_min, end_min, tz, monday):
    """Turn a weekly slot in a time zone into intervals in UTC minutes of the week.

    We place the slot on a real date (the week that contains the as-of date),
    so daylight-saving time is handled correctly, then convert to UTC.
    If to <= from, the slot runs past midnight into the next day.
    The result may wrap around the end of the week, so it can be two pieces.
    """
    if end_min <= start_min:
        end_min += 24 * 60
    local_day = monday + timedelta(days=day_idx)
    start = datetime(local_day.year, local_day.month, local_day.day, tzinfo=tz) + timedelta(minutes=start_min)
    end = datetime(local_day.year, local_day.month, local_day.day, tzinfo=tz) + timedelta(minutes=end_min)
    week_start_utc = datetime(monday.year, monday.month, monday.day, tzinfo=ZoneInfo("UTC"))
    a = int((start - week_start_utc).total_seconds() // 60) % WEEK_MINUTES
    length = int((end - start).total_seconds() // 60)
    b = a + length
    if b <= WEEK_MINUTES:
        return [(a, b)]
    return [(a, WEEK_MINUTES), (0, b - WEEK_MINUTES)]


def overlap_minutes(intervals_a, intervals_b):
    total = 0
    for a1, a2 in intervals_a:
        for b1, b2 in intervals_b:
            total += max(0, min(a2, b2) - max(a1, b1))
    return total


def fmt_slot(day, start, end):
    return f"{day} {start}-{end}"


# ----------------------------------------------------------------- checks

def check_age(app, area, as_of):
    """Returns (result, detail). Uses date_of_birth; stated_age only as a cross-check."""
    a = app.get("applicant") or {}
    min_age = area.get("min_age", 0)
    guardian_below = area.get("guardian_below", 0)
    guardian = app.get("guardian")
    has_guardian = isinstance(guardian, dict) and bool(clean(guardian.get("name")))

    try:
        dob = date.fromisoformat(clean(a.get("date_of_birth")))
        dob_age = age_on(dob, as_of)
    except ValueError:
        dob_age = None
    stated = a.get("stated_age")
    stated = stated if isinstance(stated, int) and not isinstance(stated, bool) else None

    def judge(age):
        if age < min_age:
            return "fail", f"age {age} is below the minimum age {min_age}"
        if age < guardian_below and not has_guardian:
            return "fail", f"age {age}: under {guardian_below} needs a named guardian, none given"
        if age < guardian_below:
            return "pass", f"age {age}, meets minimum {min_age}; guardian named ({clean(guardian.get('name'))})"
        return "pass", f"age {age}, meets minimum {min_age}"

    if dob_age is None and stated is None:
        return "unclear", "no valid date_of_birth or stated_age"
    if dob_age is None:
        result, detail = judge(stated)
        return "unclear", f"date_of_birth missing or invalid; stated age {stated} would give: {detail}"
    if dob_age < 0 or dob_age > 120:
        return "unclear", f"date_of_birth {a.get('date_of_birth')} gives an impossible age ({dob_age})"

    result, detail = judge(dob_age)
    if stated is not None and stated != dob_age:
        other_result, _ = judge(stated)
        if other_result != result:
            return "unclear", (f"date_of_birth gives age {dob_age} but stated_age is {stated}; "
                               f"the two give different results ({detail})")
        detail += f" (note: stated_age {stated} does not match date_of_birth)"
    return result, detail


def check_induction(app, area, as_of):
    needed = area.get("induction")
    if not needed:
        return "pass", "this area needs no induction"
    best = None  # latest completion of the right induction
    problems = []
    for ind in app.get("inductions") or []:
        if not isinstance(ind, dict) or clean(ind.get("induction")) != needed:
            continue
        try:
            done = date.fromisoformat(clean(ind.get("completed_on")))
        except ValueError:
            problems.append(f"{needed} has an unreadable date {ind.get('completed_on')!r}")
            continue
        if done > as_of:
            problems.append(f"{needed} dated {done} is after the export date {as_of}")
            continue
        if best is None or done > best:
            best = done
    if best is not None:
        valid_until = add_months(best, INDUCTION_VALID_MONTHS)
        if as_of < valid_until:
            return "pass", f"{needed} completed {best}, valid until {valid_until}"
        if not problems:
            return "fail", f"{needed} completed {best}, expired on {valid_until}"
    if problems:
        return "unclear", "; ".join(problems)
    return "fail", f"no {needed} on record"


def check_availability(app, area, slot_tz_name, as_of):
    av = app.get("availability")
    if not isinstance(av, dict):
        return "unclear", "no availability given"
    notes = clean(av.get("notes"))
    note_txt = f" (notes: {notes!r})" if notes else ""
    windows = av.get("windows")
    if not isinstance(windows, list) or not windows:
        return "unclear", "no availability windows" + note_txt
    tz_name = clean(av.get("timezone"))
    if not tz_name:
        return "unclear", "availability time zone missing, so times cannot be compared" + note_txt
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return "unclear", f"unknown time zone {tz_name!r}" + note_txt
    slot_tz = ZoneInfo(slot_tz_name)
    monday = as_of - timedelta(days=as_of.weekday())

    slots = []
    for s in area.get("open_slots") or []:
        d, start, end = parse_day(s[0]), parse_hhmm(s[1]), parse_hhmm(s[2])
        if None not in (d, start, end):
            slots.append((fmt_slot(*s), to_week_intervals(d, start, end, slot_tz, monday)))

    best, best_desc, bad = 0, "", []
    for w in windows:
        if not isinstance(w, dict):
            bad.append(repr(w))
            continue
        d, start, end = parse_day(w.get("day")), parse_hhmm(w.get("from")), parse_hhmm(w.get("to"))
        if None in (d, start, end):
            bad.append(fmt_slot(w.get("day"), w.get("from"), w.get("to")))
            continue
        w_int = to_week_intervals(d, start, end, tz, monday)
        for slot_desc, s_int in slots:
            ov = overlap_minutes(w_int, s_int)
            if ov > best:
                best = ov
                best_desc = f"{fmt_slot(w['day'], w['from'], w['to'])} {tz_name} overlaps {slot_desc} {slot_tz_name}"

    if best >= MIN_OVERLAP_MINUTES:
        return "pass", f"{best_desc} by {best} min"
    if bad:
        return "unclear", f"could not read window(s) {', '.join(bad)}; best overlap {best} min" + note_txt
    if best:
        return "fail", f"best overlap is only {best} min ({best_desc}); needs {MIN_OVERLAP_MINUTES}" + note_txt
    return "fail", "no window overlaps any open slot" + note_txt


def check_application(app, areas, slot_tz, as_of):
    """Return a list of rule_checks rows for one application."""
    app_id = app["application_id"]
    rows = []
    seen = set()
    for raw_area in app.get("requested_areas") or []:
        area_id = clean(raw_area).upper()
        if not area_id or area_id in seen:
            continue
        seen.add(area_id)
        area = areas.get(area_id)
        if area is None:
            rows.append(row(app_id, area_id, "area_open", "fail", f"unknown area {area_id!r}"))
            continue
        if area.get("status") != "open":
            detail = f"{area['name']} is {area.get('status', 'not open')}"
            if area.get("closed_until"):
                detail += f" until {area['closed_until']}"
            if area.get("note"):
                detail += f". {area['note']}"
            rows.append(row(app_id, area_id, "area_open", "fail", detail))
            continue
        rows.append(row(app_id, area_id, "area_open", "pass", f"{area['name']} is open"))
        rows.append(row(app_id, area_id, "age", *check_age(app, area, as_of)))
        rows.append(row(app_id, area_id, "induction", *check_induction(app, area, as_of)))
        rows.append(row(app_id, area_id, "availability", *check_availability(app, area, slot_tz, as_of)))
    return rows
