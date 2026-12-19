"""Ground requested delivery dates in the customer's wording and the snapshot clock."""

import calendar
import re
from datetime import date, timedelta

WEEKDAYS = {day.lower(): i for i, day in enumerate(calendar.day_name)}
MONTHS = {
    name.lower(): i
    for names in (calendar.month_name, calendar.month_abbr)
    for i, name in enumerate(names)
    if name
}
DELIVERY = re.compile(
    r"\b(?:deliver(?:y|ed)?|arriv(?:e|al)|by|need (?:them|it|these)|order for|today|tomorrow)\b", re.I
)
WEEK = re.compile(r"\b(" + "|".join(WEEKDAYS) + r")\b", re.I)
MONTH_DAY = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", re.I)
SLASH_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


def _dates_in(scope, as_of):
    values = set()
    for clause in re.split(r"[.;!?\n]+", scope):
        if not DELIVERY.search(clause):
            continue
        # A delivery address anywhere in a long sentence does not turn an event
        # date earlier in that sentence into a requested arrival date.
        if re.search(r"\b(?:gala|event)\b", clause, re.I) and not re.search(
            r"\b(?:arriv\w* by|deliver\w* (?:by|on)|need (?:them|it) by)\b", clause, re.I
        ):
            continue
        if m := ISO.search(clause):
            values.add(date.fromisoformat(m[0]))
        elif m := MONTH_DAY.search(clause):
            values.add(date(int(m[3]) if m[3] else as_of.year, MONTHS[m[1].lower()], int(m[2])))
        elif m := SLASH_DATE.search(clause):
            values.add(date(int(m[3]) if m[3] else as_of.year, int(m[1]), int(m[2])))
        elif m := WEEK.search(clause):
            weekday = WEEKDAYS[m[1].lower()]
            offset = (weekday - as_of.weekday()) % 7
            values.add(as_of + timedelta(days=offset if offset or "next" not in clause.lower() else 7))
        elif re.search(r"\btoday\b", clause, re.I):
            values.add(as_of)
        elif re.search(r"\btomorrow\b", clause, re.I):
            values.add(as_of + timedelta(days=1))
    return values


def delivery_date(request, full_text, as_of):
    try:
        observed = _dates_in(request.evidence, as_of) or _dates_in(full_text, as_of)
    except ValueError:
        return None, "An invalid delivery date needs clarification."
    if len(observed) > 1:
        return None, "Conflicting delivery dates need clarification."
    if observed:
        result = next(iter(observed))
        return result, "Requested date is in the past; confirm a new date." if result < as_of else ""
    if request.requested_date and not re.search(r"\b(?:gala|event)\b", full_text, re.I):
        return None, "Confirm the proposed delivery date against the customer's wording."
    return None, ""
