import logging
from collections.abc import Sequence
from typing import Any

from .config import EVENTOR_EVENT_URL
from .models import CalendarEvent


def _is_eventor_calendar_event(event: dict[str, object]) -> bool:
    source = event.get("source")
    if not isinstance(source, dict):
        return False
    source_url = source.get("url")
    if not isinstance(source_url, str):
        return False

    prefix = EVENTOR_EVENT_URL.removesuffix("{}")
    if not source_url.startswith(prefix):
        return False
    event_id = source_url.removeprefix(prefix)
    return bool(event_id) and not any(character in event_id for character in "/?#")


def align_calendar_with_eventor(
    calendar: Any,
    new_events: Sequence[CalendarEvent],
    calendar_events: Sequence[dict[str, object]],
    logger: logging.Logger,
    dry_run: bool = False,
) -> None:
    """Align managed Calendar Events with the current Eventor Events."""
    managed_events = []
    unmanaged_event_ids = set()
    for event in calendar_events:
        event_id = event.get("id")
        if _is_eventor_calendar_event(event):
            managed_events.append(event)
        elif isinstance(event_id, str):
            unmanaged_event_ids.add(event_id)

    managed_event_ids = {
        event["id"] for event in managed_events if isinstance(event.get("id"), str)
    }
    conflicting_ids = (
        {event["id"] for event in new_events}
        & unmanaged_event_ids
        - managed_event_ids
    )
    if conflicting_ids:
        event_id = min(conflicting_ids)
        raise ValueError(
            "Refusing to overwrite unmanaged Calendar Event with "
            f"Eventor event ID {event_id}"
        )

    calendar_events = managed_events
    logger.info("Aligning Calendar with Eventor")
    ignore_events = []
    for new_event in new_events:
        for existing_event in calendar_events:
            if new_event["id"] == existing_event["id"]:
                # Matching IDs identify the same calendar event; compare the
                # payload fields to detect changes from Eventor.
                logger.debug(
                    'Event "{}" ({}) found in an existing managed Calendar Event'.format(
                        new_event["summary"], new_event["start"]
                    )
                )
                for field in new_event:
                    if (
                        field not in existing_event
                        or new_event[field] != existing_event[field]
                        or existing_event.get("status") == "cancelled"
                    ):
                        logger.debug(
                            'Event "{}" has changed!'.format(new_event["summary"])
                        )
                        _post_event(calendar, new_event, "update", logger, dry_run)
                        break
                ignore_events.extend((existing_event, new_event))
                break

    # Managed Calendar Events absent from Eventor are stale, except events
    # already marked cancelled by Calendar.
    for old_event in calendar_events:
        if old_event not in ignore_events and old_event["status"] != "cancelled":
            _post_event(calendar, old_event, "delete", logger, dry_run)
    # Eventor Events not already represented in Calendar are new.
    for new_event in new_events:
        if new_event not in ignore_events:
            _post_event(calendar, new_event, "upload", logger, dry_run)


def _post_event(
    calendar: Any,
    event: CalendarEvent | dict[str, object],
    action: str,
    logger: logging.Logger,
    dry_run: bool,
) -> None:
    """Apply one calendar action, or describe it without mutation in dry-run mode."""
    if dry_run:
        # Dry-run must describe every mutation without calling the Calendar API.
        logger.info(
            f'[dry-run] Would {action} event "{event["summary"]}" '
            f'({event["id"]})'
        )
        return
    calendar.post_event(event, action)
