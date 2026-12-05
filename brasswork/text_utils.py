"""Small helpers for cleaning text typed by the public or by staff."""

import re
import unicodedata

# Characters you cannot see but that break comparisons
# (zero-width space, zero-width joiners, byte-order mark).
INVISIBLE_CHARS = dict.fromkeys(map(ord, "​‌‍⁠﻿"), None)


def clean(value):
    """Return a trimmed string with invisible characters removed.

    Anything that is not a string (None, numbers, lists) becomes "".
    """
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).translate(INVISIBLE_CHARS)
    return value.strip()


def norm_email(value):
    """Lower-case, cleaned email, or "" if it does not look like an email."""
    email = clean(value).lower()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return email
    return ""


def norm_phone(value):
    """Digits only, keeping the last 10 so +91 7000... and 07000... match.

    Returns "" if there are too few digits to be a phone number.
    """
    digits = re.sub(r"\D", "", clean(value))
    if len(digits) < 7:
        return ""
    return digits[-10:]


def norm_name(value):
    """Lower-case name with single spaces, for matching the same person."""
    return re.sub(r"\s+", " ", clean(value)).lower()
