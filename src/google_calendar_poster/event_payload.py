import logging
import xml.etree.ElementTree as ET
from datetime import timedelta
from collections.abc import Iterator
from typing import Any

from . import dates
from .config import EVENTOR_EVENT_URL, MAX_EVENT_DURATION_DAYS
from .eventor_client import local_name, text
from .models import CalendarEvent


def make_packet(event: Any, documents: list[tuple[str, str]]) -> CalendarEvent:
    """Convert Eventor data into a Google Calendar payload with plain-text details."""
    # Build the Google Calendar payload from Eventor fields while leaving
    # optional values out when Eventor did not provide them.
    event_id = first_text(event, "EventId", "Id")
    name = first_text(event, "Name") or f"Event {event_id}"
    start, end = dates.event_times(event)
    event_url = EVENTOR_EVENT_URL.format(event_id)
    description_parts = []
    deadline_date = dates.entry_deadline(event)
    deadline = dates.format_deadline(deadline_date) if deadline_date else ""

    for label, value in (
        ("Arrangør", nested_name(event, "Organiser")),
        ("Påmeldingsfrist", deadline),
    ):
        if value:
            description_parts.append(f"{label}: {value}")
    description_parts.append(f"Arrangementslenke: {event_url}")
    description_parts.extend(f"{name}: {url}" for name, url in documents)

    packet: CalendarEvent = {
        "summary": name,
        "source": {"title": "Eventor-arrangement", "url": event_url},
        "id": str(event_id),
        "description": "\n\n".join(description_parts),
        "start": dates.get_time_format(start, end)[0],
        "end": dates.get_time_format(start, end)[1],
    }
    location = location_details(event)
    if location:
        packet["location"] = location
    return packet


def should_include_event(
    event: Any,
    *,
    logger: logging.Logger,
    max_duration_days: int = MAX_EVENT_DURATION_DAYS,
) -> bool:
    """Return whether an event fits the configured maximum duration."""
    event_id = first_text(event, "EventId", "Id")
    name = first_text(event, "Name") or f"Event {event_id}"
    start, end = dates.event_times(event)
    duration = end - start
    # Very long Eventor entries are usually camps or multi-day registrations,
    # not individual calendar events.
    if duration > timedelta(days=max_duration_days):
        logger.warning(
            'Skipping event "%s" (%s): duration %.1f days exceeds '
            "maximum of %d days",
            name,
            event_id,
            duration.total_seconds() / 86400,
            max_duration_days,
        )
        return False
    return True


def first_text(element: Any, *names: str) -> str:
    """Return the first non-empty value for the requested event fields."""
    for name in names:
        value = text(element, name)
        if value:
            return value
    return ""


def nested_name(event: Any, name: str) -> str:
    """Extract a nested Eventor object's display name."""
    if isinstance(event, dict):
        value = event.get(name, {})
        return str(value.get("Name", "")) if isinstance(value, dict) else ""
    node = next(iter(descendants(event, name)), None)
    return text(node, "Name") if node is not None else ""


def contact_details(event: Any) -> str:
    """Collect available address and telephone attributes from event contacts."""
    contact = next(iter(descendants(event, "ContactData")), None)
    if contact is None:
        return ""
    values = []
    for node in descendants(contact, "Address", "Tele"):
        values.extend(
            value
            for value in (
                node.attrib.get("street"),
                node.attrib.get("city"),
                node.attrib.get("zipCode"),
                node.attrib.get("phoneNumber"),
                node.attrib.get("mobilePhoneNumber"),
                node.attrib.get("mailAddress"),
            )
            if value
        )
    return ", ".join(values)


def location_details(event: Any) -> str:
    """Link WGS-84 coordinates to Google Maps and retain other units as text."""
    position = next(iter(descendants(event, "EventCenterPosition")), None)
    if position is None:
        return ""
    x = position.attrib.get("x")
    y = position.attrib.get("y")
    if not x or not y:
        return ""
    unit = position.attrib.get("unit")
    if unit == "WGS-84":
        latitude = float(y)
        longitude = float(x)
        return (
            "https://www.google.com/maps/search/?api=1&query="
            f"{latitude:.5f}%2C{longitude:.5f}"
        )

    values = [f"{x}, {y}"]
    if unit:
        values.append(unit)
    return ", ".join(dict.fromkeys(values))


def descendants(element: Any, *names: str) -> Iterator[ET.Element]:
    """Yield XML descendants whose namespace-independent names match."""
    wanted = set(names)
    if isinstance(element, dict):
        return ()
    return (node for node in element.iter() if local_name(node.tag) in wanted)
