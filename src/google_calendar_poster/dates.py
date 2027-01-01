import re
import xml.etree.ElementTree as ET
from typing import Any

import arrow
from arrow import Arrow

from .config import D_FORMAT, DEFAULT_DURATION_HOURS, T_FORMAT, TIMEZONE
from .eventor_client import local_name, text


def parse_event_time(value: str | None) -> Arrow | None:
    """Parse an Eventor date or datetime using the application's timezone."""
    if not value:
        return None
    parsed = arrow.get(value)
    # Eventor clock values without an offset are local Norwegian time; only
    # convert values that already carry an explicit timezone.
    if re.search(r"(?:Z|[+-]\d{2}:\d{2})$", value):
        return parsed.to(TIMEZONE)
    return parsed.replace(tzinfo=TIMEZONE)


def event_times(event: Any) -> tuple[Arrow, Arrow]:
    """Return normalized start and finish times, including missing-end defaults.

    As in Eventor, the finish of an all-day event is midnight on its last day.
    """
    if isinstance(event, dict):
        event_id = str(event.get("EventId") or event.get("Id") or "")
    else:
        event_id = text(event, "EventId") or text(event, "Id")
    start = parse_event_time(event_date(event, "StartDate"))
    if start is None:
        raise ValueError(f"Eventor event {event_id} is missing a start time")
    end = parse_event_time(event_date(event, "FinishDate"))
    # Eventor can omit the finish date, or repeat the start time when no finish
    # time is set. Use a sensible duration for timed events.
    if end is None or end == start:
        end = start if start.hour == 0 else start.shift(hours=DEFAULT_DURATION_HOURS)
    return start, end


def event_date(event: Any, name: str) -> str:
    """Extract a date and optional clock from XML or dictionary event data."""
    if isinstance(event, dict):
        value = event.get(name, "")
        if isinstance(value, dict):
            date = str(value.get("Date", ""))
            clock = str(value.get("Clock", ""))
            return f"{date}T{clock}" if date and clock else date
        return str(value)
    date_node = _first_descendant(event, name)
    if date_node is None:
        return ""
    date = text(date_node, "Date")
    clock = text(date_node, "Clock")
    if date and clock:
        return f"{date}T{clock}"
    return date


def get_time_format(start: Arrow | None, end: Arrow | None) -> list[dict[str, str]]:
    """Build the Google Calendar start/end fields for timed or all-day events."""
    if start is None or end is None:
        raise ValueError("Eventor event is missing a start or end time")
    # Google Calendar uses date fields for all-day events and dateTime fields
    # for events with a clock time.
    if start.hour == end.hour == 0:
        # Eventor gives the last day of the event, while Google expects the day
        # after it.
        google_end = end.shift(days=1)
        return [
            {"date": start.format(D_FORMAT)},
            {"date": google_end.format(D_FORMAT)},
        ]
    return [
        {"dateTime": start.format(T_FORMAT), "timeZone": TIMEZONE},
        {"dateTime": end.format(T_FORMAT), "timeZone": TIMEZONE},
    ]


def _first_descendant(element: Any, name: str) -> ET.Element | None:
    """Find the first XML descendant matching a namespace-independent name."""
    if isinstance(element, dict):
        return None
    return next(
        (node for node in element.iter() if local_name(node.tag) == name),
        None,
    )
