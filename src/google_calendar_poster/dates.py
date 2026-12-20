import re
import xml.etree.ElementTree as ET
from typing import Any

import arrow
from arrow import Arrow

from .config import D_FORMAT, T_FORMAT, TIMEZONE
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
    """Return normalized start and finish times, including missing-end defaults."""
    if isinstance(event, dict):
        event_id = str(event.get("EventId") or event.get("Id") or "")
    else:
        event_id = text(event, "EventId") or text(event, "Id")
    start = parse_event_time(event_date(event, "StartDate"))
    if start is None:
        raise ValueError(f"Eventor event {event_id} is missing a start time")
    end = parse_event_time(event_date(event, "FinishDate"))
    # Eventor can omit the finish date. Use a sensible duration based on
    # whether the event has a date-only or timed start.
    if end is None:
        end = start.shift(days=1) if start.hour == 0 else start.shift(hours=4)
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
        return [{"date": start.format(D_FORMAT)}, {"date": end.format(D_FORMAT)}]
    return [
        {"dateTime": start.format(T_FORMAT), "timeZone": TIMEZONE},
        {"dateTime": end.format(T_FORMAT), "timeZone": TIMEZONE},
    ]


def entry_deadline(event: Any) -> str:
    """Return the earliest end date/time among entry validity periods."""
    if isinstance(event, dict):
        return ""

    earliest: tuple[Arrow, str] | None = None
    for period in event.iter():
        if local_name(period.tag) != "EntryBreak":
            continue
        value = event_date(period, "ValidToDate")
        parsed = parse_event_time(value)
        if parsed is not None and (earliest is None or parsed < earliest[0]):
            earliest = parsed, value
    return earliest[1] if earliest is not None else ""


def format_deadline(value: str) -> str:
    """Format an Eventor deadline using Norwegian day and month names."""
    parsed = parse_event_time(value)
    if parsed is None:
        return ""

    months = (
        "januar",
        "februar",
        "mars",
        "april",
        "mai",
        "juni",
        "juli",
        "august",
        "september",
        "oktober",
        "november",
        "desember",
    )
    formatted = f"{parsed.day}. {months[parsed.month - 1]}"
    if "T" in value:
        formatted += f" kl. {parsed.format('HH:mm')}"
    return f"{formatted}, {parsed.year}"


def _first_descendant(element: Any, name: str) -> ET.Element | None:
    """Find the first XML descendant matching a namespace-independent name."""
    if isinstance(element, dict):
        return None
    return next(
        (node for node in element.iter() if local_name(node.tag) == name),
        None,
    )
