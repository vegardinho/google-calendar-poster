import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from .config import (
    ALWAYS_ALLOWED_DELETES,
    EVENTOR_EVENT_ID_PROPERTY,
    MAX_CONSECUTIVE_WRITE_FAILURES,
    MAX_DELETE_FRACTION,
    START_DATE,
    TIMEZONE,
)
from .dates import parse_event_time
from .models import CalendarEvent


ActionKind = Literal["update", "delete", "upload"]

# Payload fields that are left out when Eventor has no value for them.
OPTIONAL_EVENT_FIELDS = ("location",)


@dataclass(frozen=True)
class CalendarAction:
    kind: ActionKind
    event: dict[str, object]


class CalendarWriteError(RuntimeError):
    """Raised after a run in which one or more Calendar changes failed."""


@dataclass(frozen=True)
class CalendarAlignmentPlan:
    actions: tuple[CalendarAction, ...]


def _eventor_id_for_calendar_event(event: dict[str, object]) -> str | None:
    extended_properties = event.get("extendedProperties")
    if isinstance(extended_properties, dict):
        private = extended_properties.get("private")
        if isinstance(private, dict):
            eventor_id = private.get(EVENTOR_EVENT_ID_PROPERTY)
            if isinstance(eventor_id, str) and eventor_id:
                return eventor_id
    return None


def _started_by_range_start(event: dict[str, Any]) -> bool:
    """Return whether an event started on or before the first day fetched.

    Google returns events that end after the range starts, while Eventor may
    leave out those that started before it. Absence from Eventor therefore does
    not show that such an event was removed. The whole first day counts, since
    START_DATE includes the time of day.
    """
    start = event["start"]
    start_time = parse_event_time(start.get("dateTime") or start.get("date"))
    if start_time is None:
        raise ValueError(f"Calendar Event {event.get('id')} has no start time")
    return start_time.date() <= START_DATE.to(TIMEZONE).date()


def _keep_document_links(
    new_event: CalendarEvent, existing_event: dict[str, object] | None
) -> CalendarEvent:
    """Keep stored document links when Eventor's documents were unavailable.

    The links follow the event link in the description. If the event link is
    not found as written, such as after an edit in Google Calendar, the whole
    stored description is kept until the documents can be fetched again.
    """
    event = new_event.copy()
    if not event.pop("documentsUnavailable", False) or existing_event is None:
        return event
    stored = existing_event.get("description")
    if isinstance(stored, str) and stored:
        event_link = event["description"].rsplit("\n\n", 1)[-1]
        _, found, document_links = stored.partition(event_link)
        event["description"] = (
            event["description"] + document_links if found else stored
        )
    return event


def plan_calendar_alignment(
    new_events: Sequence[CalendarEvent],
    calendar_events: Sequence[dict[str, object]],
) -> CalendarAlignmentPlan:
    """Plan the ordered Calendar changes required by current Eventor Events."""
    managed_events: dict[str, tuple[str, dict[str, object]]] = {}
    unmanaged_event_ids: set[str] = set()
    for event in calendar_events:
        eventor_id = _eventor_id_for_calendar_event(event)
        calendar_id = event.get("id")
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

    new_events = [
        _keep_document_links(event, managed_events.get(event["id"], ("", None))[1])
        for event in new_events
    ]

    actions: list[CalendarAction] = []
    aligned_eventor_ids: set[str] = set()
    for new_event in new_events:
        eventor_id = new_event["id"]
        managed_event = managed_events.get(eventor_id)
        if managed_event is not None:
            aligned_eventor_ids.add(eventor_id)
            calendar_id, existing_event = managed_event
            if (
                existing_event.get("status") == "cancelled"
                or any(
                    field not in existing_event
                    or value != existing_event[field]
                    for field, value in new_event.items()
                    if field != "id"
                )
                # Eventor may have removed an optional field. The update
                # replaces the whole Calendar Event, so leaving it out clears it.
                or any(
                    existing_event.get(field) and field not in new_event
                    for field in OPTIONAL_EVENT_FIELDS
                )
            ):
                actions.append(
                    CalendarAction("update", {**new_event, "id": calendar_id})
                )

    # Managed Calendar Events absent from Eventor are stale, except events
    # already marked cancelled by Calendar and events too old to judge.
    for eventor_id, (_, old_event) in managed_events.items():
        if (
            eventor_id not in aligned_eventor_ids
            and old_event.get("status") != "cancelled"
            and not _started_by_range_start(old_event)
        ):
            actions.append(CalendarAction("delete", dict(old_event)))
    for new_event in new_events:
        if new_event["id"] not in managed_events:
            actions.append(CalendarAction("upload", dict(new_event)))
    return CalendarAlignmentPlan(tuple(actions))


def _excessive_deletes_message(
    plan: CalendarAlignmentPlan,
    calendar_events: Sequence[dict[str, object]],
) -> str | None:
    """Describe why the plan deletes too much, or return None when it is fine."""
    deletes = sum(action.kind == "delete" for action in plan.actions)
    active_managed = sum(
        _eventor_id_for_calendar_event(event) is not None
        and event.get("status") != "cancelled"
        for event in calendar_events
    )
    if deletes <= max(ALWAYS_ALLOWED_DELETES, active_managed * MAX_DELETE_FRACTION):
        return None
    return (
        f"Refusing to delete {deletes} of {active_managed} Managed Calendar "
        "Events; Eventor may have returned incomplete data. Review with "
        "--dry-run, then use --force if the deletions are correct"
    )


def _apply_plan(
    calendar: Any, plan: CalendarAlignmentPlan, logger: logging.Logger
) -> None:
    """Apply every change, then report all failures together.

    One failed change does not hold back the rest. Several failures in a row
    end the run early. The next run plans the missing changes again.
    """
    failures: list[str] = []
    first_error: Exception | None = None
    consecutive_failures = 0
    not_attempted = 0
    for position, action in enumerate(plan.actions, start=1):
        try:
            calendar.post_event(action.event, action.kind)
        except Exception as error:
            failure = (
                f'{action.kind} "{action.event.get("summary")}" '
                f'({action.event.get("id")}): {type(error).__name__}: {error}'
            )
            logger.error(f"Calendar change failed: {failure}", exc_info=error)
            failures.append(failure)
            first_error = first_error or error
            consecutive_failures += 1
            if consecutive_failures >= MAX_CONSECUTIVE_WRITE_FAILURES:
                not_attempted = len(plan.actions) - position
                break
        else:
            consecutive_failures = 0
    if not failures:
        return

    message = f"{len(failures)} of {len(plan.actions)} Calendar changes failed"
    if not_attempted:
        message += (
            f"; stopped after {consecutive_failures} failures in a row, "
            f"{not_attempted} changes not attempted"
        )
    raise CalendarWriteError(
        "\n- ".join([f"{message}:", *failures])
    ) from first_error


def align_calendar_with_eventor(
    calendar: Any,
    new_events: Sequence[CalendarEvent],
    calendar_events: Sequence[dict[str, object]],
    logger: logging.Logger,
    dry_run: bool = False,
    force: bool = False,
) -> None:
    """Plan and apply Calendar Alignment, or describe it in dry-run mode.

    Nothing is written when the plan exceeds the delete limit, unless `force`
    is set. A dry-run still lists the changes and warns about the limit.
    Failed changes are collected and raised together as a CalendarWriteError.
    """
    plan = plan_calendar_alignment(new_events, calendar_events)
    if not force:
        message = _excessive_deletes_message(plan, calendar_events)
        if message and not dry_run:
            raise RuntimeError(message)
        if message:
            logger.warning(f"[dry-run] A normal run would stop: {message}")
    logger.info("Aligning Calendar with Eventor")
    if not dry_run:
        _apply_plan(calendar, plan, logger)
        return
    for action in plan.actions:
        logger.info(
            f'[dry-run] Would {action.kind} event '
            f'"{action.event["summary"]}" ({action.event["id"]})'
        )
