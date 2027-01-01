import logging
import xml.etree.ElementTree as ET
from datetime import timedelta
from collections.abc import Iterator, Mapping
from typing import Any

from . import dates
from .config import (
    EVENTOR_EVENT_ID_PROPERTY,
    EVENTOR_EVENT_URL,
    MAX_EVENT_DURATION_DAYS,
)
from .eventor_client import local_name, text
from .models import CalendarEvent


# The Norwegian Eventor API represents cancelled and moved events with IDs.
EVENT_STATUS_PREFIXES = {"10": "[AVLYST]", "13": "[FLYTTET]"}


def make_packet(
    event: Any,
    documents: list[tuple[str, str]] | None,
    organizations_by_id: Mapping[str, str] | None = None,
) -> CalendarEvent:
    """Create a Calendar payload with plain-text details and status-aware titles.

    Pass None for `documents` when they could not be fetched. The payload is
    then marked so that the Calendar Mirror keeps the links already stored.
    """
    # Build the Google Calendar payload from Eventor fields while leaving
    # optional values out when Eventor did not provide them.
    event_id = first_text(event, "EventId", "Id")
    name = first_text(event, "Name") or f"Event {event_id}"
    status_prefix = EVENT_STATUS_PREFIXES.get(first_text(event, "EventStatusId"))
    summary = f"{status_prefix} {name}" if status_prefix else name
    start, end = dates.event_times(event)
    event_url = EVENTOR_EVENT_URL.format(event_id)
    description_parts = []
    organizer = organizer_names(event, organizations_by_id or {})
    if organizer:
        description_parts.append(f"Arrangør: {organizer}")
    description_parts.append(f"Arrangementslenke: {event_url}")
    description_parts.extend(f"{name}: {url}" for name, url in documents or [])

    packet: CalendarEvent = {
        "summary": summary,
        "source": {"title": "Eventor-arrangement", "url": event_url},
        "extendedProperties": {
            "private": {EVENTOR_EVENT_ID_PROPERTY: str(event_id)}
        },
        "id": str(event_id),
        "description": "\n\n".join(description_parts),
        "start": dates.get_time_format(start, end)[0],
        "end": dates.get_time_format(start, end)[1],
    }
    location = location_details(event)
    if location:
        packet["location"] = location
    if documents is None:
        packet["documentsUnavailable"] = True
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


def organizer_ids(event: Any) -> list[str]:
    """Collect unique organizer IDs from an Eventor event."""
    if isinstance(event, dict):
        organizer = event.get("Organiser", {})
        organizers = organizer if isinstance(organizer, list) else [organizer]
        ids = []
        for item in organizers:
            if isinstance(item, dict):
                value = item.get("OrganisationId", "")
                if value:
                    ids.append(str(value))
                nested = item.get("Organisation", [])
                for organization in nested if isinstance(nested, list) else [nested]:
                    if isinstance(organization, dict) and organization.get(
                        "OrganisationId"
                    ):
                        ids.append(str(organization["OrganisationId"]))
        return list(dict.fromkeys(ids))

    ids = []
    for organizer in descendants(event, "Organiser"):
        for child in organizer:
            if local_name(child.tag) == "OrganisationId" and child.text:
                ids.append(child.text.strip())
            elif local_name(child.tag) == "Organisation":
                value = text(child, "OrganisationId")
                if value:
                    ids.append(value)
    return list(dict.fromkeys(ids))


def organizer_names(
    event: Any, organizations_by_id: Mapping[str, str]
) -> str:
    """Resolve organizer names and join multiple names with Norwegian “og”."""
    names = []
    if isinstance(event, dict):
        organizer = event.get("Organiser", {})
        organizers = organizer if isinstance(organizer, list) else [organizer]
        for item in organizers:
            if not isinstance(item, dict):
                continue
            name = item.get("Name")
            if name:
                names.append(str(name))
            nested = item.get("Organisation", [])
            for organization in nested if isinstance(nested, list) else [nested]:
                if isinstance(organization, dict) and organization.get("Name"):
                    names.append(str(organization["Name"]))
    else:
        for organizer in descendants(event, "Organiser"):
            for child in organizer:
                child_name = local_name(child.tag)
                if child_name == "Name" and child.text:
                    names.append(child.text.strip())
                elif child_name == "Organisation":
                    direct_name = next(
                        (
                            nested.text.strip()
                            for nested in child
                            if local_name(nested.tag) == "Name"
                            and nested.text
                            and nested.text.strip()
                        ),
                        "",
                    )
                    if direct_name:
                        names.append(direct_name)

    names.extend(
        organizations_by_id[organization_id]
        for organization_id in organizer_ids(event)
        if organization_id in organizations_by_id
    )
    unique_names = list(dict.fromkeys(names))
    if len(unique_names) < 3:
        return " og ".join(unique_names)
    return f"{', '.join(unique_names[:-1])} og {unique_names[-1]}"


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
