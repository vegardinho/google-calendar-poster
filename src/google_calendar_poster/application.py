import atexit
import logging
import os
from collections.abc import Callable, Sequence
from typing import Any

from .calendar_client import CalendarClient
from .calendar_alignment import (
    align_calendar_with_eventor as _align_calendar_with_eventor,
)
from .config import END_DATE, EVENTOR_EVENT_QUERIES, START_DATE
from .event_payload import make_packet, organizer_ids, should_include_event
from .eventor_client import EventorClient, load_api_key
from .models import CalendarEvent


def run(
    log: logging.Logger,
    dry_run: bool = False,
    force: bool = False,
) -> None:
    """Fetch Eventor events and align their Calendar Events."""
    log.info("LOG START")
    atexit.register(_log_end, log)
    calendar = setup(log)
    new_events = get_events(log)
    calendar_events = get_calendar_events(log, calendar)
    align_calendar_with_eventor(
        log, calendar, new_events, calendar_events, dry_run, force
    )


def _log_end(log: logging.Logger) -> None:
    """Write the end-of-run marker when the process exits."""
    log.info("LOG END\n")


def post_event(
    log: logging.Logger,
    service: Any,
    event: CalendarEvent,
    action: str = "upload",
) -> None:
    """Post one event through either a client or a raw Google service."""
    _calendar_client(log, service).post_event(event, action)


def align_calendar_with_eventor(
    log: logging.Logger,
    service: Any,
    new_events: Sequence[CalendarEvent],
    calendar_events: Sequence[dict[str, object]],
    dry_run: bool = False,
    force: bool = False,
) -> None:
    """Align fetched Eventor events with existing managed Calendar Events."""
    _align_calendar_with_eventor(
        _calendar_client(log, service),
        new_events,
        calendar_events,
        log,
        dry_run,
        force,
    )


def setup(log: logging.Logger) -> CalendarClient:
    """Create the authenticated Google Calendar client."""
    return CalendarClient.connect(log)


def get_events(log: logging.Logger) -> list[CalendarEvent]:
    """Fetch, filter, deduplicate, and transform Eventor events."""
    api_key = load_api_key()
    client = EventorClient(api_key, logger=log)
    date_params = {
        "fromDate": START_DATE.format("YYYY-MM-DD HH:mm:ss"),
        "toDate": END_DATE.format("YYYY-MM-DD HH:mm:ss"),
        "includeEntryBreaks": "true",
        "includeAttributes": "true",
    }

    events_by_id = {}
    documents_by_event_id = {}
    # Events from at least one query whose documents were fetched.
    documents_known_for = set()
    for query in EVENTOR_EVENT_QUERIES:
        # Several queries intentionally overlap; retain the first occurrence
        # so each Eventor event is aligned only once.
        params = {**date_params, **query}
        params.pop("name", None)
        log.info("Loading Eventor query: %s", query["name"])
        events_response = client.get("/events", params)
        documents = client.get_documents(params)
        documents_by_event_id.update(documents or {})
        for event_id, event in client.iter_events(events_response):
            if not should_include_event(event, logger=log):
                continue
            events_by_id.setdefault(event_id, event)
            if documents is not None:
                documents_known_for.add(event_id)

    # Convert only after all queries are merged, so document lookups and
    # deduplication are completed before calendar payloads are built.
    organization_ids = {
        organization_id
        for event in events_by_id.values()
        for organization_id in organizer_ids(event)
    }
    organizations_by_id = client.get_organization_names(organization_ids)
    events = [
        make_packet(
            event,
            documents_by_event_id.get(
                event_id, [] if event_id in documents_known_for else None
            ),
            organizations_by_id,
        )
        for event_id, event in events_by_id.items()
    ]
    events.sort(key=lambda event: event["id"])
    log.info("Loaded %d events from Eventor API", len(events))
    return events


def get_calendar_events(
    log: logging.Logger, service: Any
) -> list[dict[str, object]]:
    """Retrieve current Calendar Events through the supported service shape."""
    if isinstance(service, CalendarClient):
        return service.list_events()
    return _calendar_client(log, service).list_events()


def _calendar_client(log: logging.Logger, service: Any) -> CalendarClient:
    """Normalize a client or raw service into a CalendarClient instance."""
    if isinstance(service, CalendarClient):
        return service
    return CalendarClient(log, service)


def run_with_error_reporting(
    log: logging.Logger,
    run_application: Callable[[], None],
    email_errors: Callable[..., object],
    error_email: str,
    error_file: str,
    info_log_file: str,
    script_path: str,
    *,
    dry_run: bool = False,
) -> None:
    """Run the application without emailing or changing history in dry-run mode."""
    try:
        run_application()
    except Exception as err:
        log.exception("Run failed")
        if dry_run:
            raise
        # Report normal-run failures through the shared throttled email mechanism.
        email_errors(
            err,
            error_email,
            os.path.abspath(script_path),
            error_file,
            log,
            info_log_file,
        )
    else:
        if not dry_run:
            # A successful run clears any pending error history.
            email_errors(
                None,
                error_email,
                os.path.abspath(script_path),
                error_file,
                log,
                info_log_file,
            )
