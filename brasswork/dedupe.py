"""Find people who applied more than once. The latest submission wins.

Who counts as "the same person"?
  Email alone is not enough: in the data two siblings share a family email
  (kulkarni.family@...). So two submissions belong to the same person when
  they share at least one of these pairs:
    - email + name
    - email + date of birth
    - phone + name
    - name  + date of birth
  Emails, phones and names are cleaned first (case, spaces, invisible
  characters), so ZOYA.MENON66<zero-width space>@EXAMPLE.COM matches
  zoya.menon66@example.com.
"""

from datetime import datetime

from .text_utils import clean, norm_email, norm_name, norm_phone


def identity_keys(record):
    a = record.get("applicant") or {}
    email = norm_email(a.get("email"))
    phone = norm_phone(a.get("phone"))
    name = norm_name(a.get("name"))
    dob = clean(a.get("date_of_birth"))
    keys = []
    if email and name:
        keys.append(("email+name", email, name))
    if email and dob:
        keys.append(("email+dob", email, dob))
    if phone and name:
        keys.append(("phone+name", phone, name))
    if name and dob:
        keys.append(("name+dob", name, dob))
    return keys


def submitted_time(record):
    """Parse submitted_at. Unknown times sort first (treated as oldest)."""
    try:
        t = datetime.fromisoformat(clean(record.get("submitted_at")))
        if t.tzinfo is None:   # no offset given: cannot compare safely
            return None
        return t
    except ValueError:
        return None


def split_current(good):
    """good = list of (line_number, record).

    Returns (current, superseded):
      current    = list of (line_number, record), one per person
      superseded = list of {"application_id", "replaced_by"}
    """
    n = len(good)
    parent = list(range(n))  # union-find: groups submissions by person

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_owner = {}
    for i, (_, record) in enumerate(good):
        for key in identity_keys(record):
            if key in first_owner:
                parent[find(i)] = find(first_owner[key])
            else:
                first_owner[key] = i

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    current, superseded = [], []
    for members in groups.values():
        # Latest submitted_at wins; ties (or missing times) go to the later line.
        def sort_key(i):
            t = submitted_time(good[i][1])
            return (t is not None, t.timestamp() if t else 0, good[i][0])

        members.sort(key=sort_key)
        latest = members[-1]
        current.append(good[latest])
        latest_id = good[latest][1]["application_id"]
        for i in members[:-1]:
            superseded.append({"application_id": good[i][1]["application_id"],
                               "replaced_by": latest_id})

    current.sort(key=lambda pair: pair[0])  # keep file order
    return current, superseded
