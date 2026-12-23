import logging
from collections.abc import Sequence
from typing import Any

from .config import EVENTOR_EVENT_ID_PROPERTY, EVENTOR_EVENT_URL
from .models import CalendarEvent


def _eventor_id_for_calendar_event(event: dict[str, object]) -> str | None:
    extended_properties = event.get("extendedProperties")
    if isinstance(extended_properties, dict):
        private = extended_properties.get("private")
        if isinstance(private, dict):
            eventor_id = private.get(EVENTOR_EVENT_ID_PROPERTY)
            if isinstance(eventor_id, str) and eventor_id:
                return eventor_id

    source = event.get("source")
    if not isinstance(source, dict):
        return None
    source_url = source.get("url")
    if not isinstance(source_url, str):
        return None

    prefix = EVENTOR_EVENT_URL.removesuffix("{}")
    if not source_url.startswith(prefix):
        return None
    event_id = source_url.removeprefix(prefix)
    if not event_id or any(character in event_id for character in "/?#"):
        return None
    return event_id


def align_calendar_with_eventor(
    calendar: Any,
    new_events: Sequence[CalendarEvent],
    calendar_events: Sequence[dict[str, object]],
    logger: logging.Logger,
    dry_run: bool = False,
) -> None:
    """Align managed Calendar Events with the current Eventor Events."""
    eventor_ids = {event["id"] for event in new_events}
    managed_events: dict[str, tuple[str, dict[str, object]]] = {}
    unmanaged_event_ids: set[str] = set()
    for event in calendar_events:
        eventor_id = _eventor_id_for_calendar_event(event)
        calendar_id = event.get("id")
        if eventor_id is None and event.get("status") == "cancelled":
            if isinstance(calendar_id, str) and calendar_id in eventor_ids:
                eventor_id = calendar_id
            else:
                continue
        if eventor_id:
            if not isinstance(calendar_id, str):
                raise ValueError(
                    f"Managed Calendar Event for Eventor event {eventor_id} "
                    "has no Calendar ID"
                )
            if eventor_id in managed_events:
                raise ValueError(
                    "Multiple Managed Calendar Events found for Eventor event "
                    f"{eventor_id}"
                )
            managed_events[eventor_id] = (calendar_id, event)
        elif isinstance(calendar_id, str):
            unmanaged_event_ids.add(calendar_id)

    conflicting_ids = (
        ({event["id"] for event in new_events} & unmanaged_event_ids)
        - set(managed_events)
    )
    if conflicting_ids:
        event_id = min(conflicting_ids)
        raise ValueError(
            "Refusing to overwrite unmanaged Calendar Event with "
            f"Eventor event ID {event_id}"
        )

    logger.info("Aligning Calendar with Eventor")
    aligned_eventor_ids: set[str] = set()
    for new_event in new_events:
        eventor_id = new_event["id"]
        managed_event = managed_events.get(eventor_id)
        if managed_event is not None:
            aligned_eventor_ids.add(eventor_id)
            calendar_id, existing_event = managed_event
            calendar_payload = {**new_event, "id": calendar_id}
            logger.debug(
                'Event "{}" ({}) found in a managed Calendar Event'.format(
                    new_event["summary"], new_event["start"]
                )
            )
            for field in new_event:
                if field == "id":
                    continue
                if (
                    field not in existing_event
                    or new_event[field] != existing_event[field]
                    or existing_event.get("status") == "cancelled"
                ):
                    logger.debug(
                        'Event "{}" has changed!'.format(new_event["summary"])
                    )
                    _post_event(calendar, calendar_payload, "update", logger, dry_run)
                    break

    # Managed Calendar Events absent from Eventor are stale, except events
    # already marked cancelled by Calendar.
    for eventor_id, (_, old_event) in managed_events.items():
        if (
            eventor_id not in aligned_eventor_ids
            and old_event.get("status") != "cancelled"
        ):
            _post_event(calendar, old_event, "delete", logger, dry_run)
    for new_event in new_events:
        if new_event["id"] not in managed_events:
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
