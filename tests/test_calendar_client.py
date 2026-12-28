import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from googleapiclient.errors import HttpError

from google_calendar_poster.calendar_client import CalendarClient
from google_calendar_poster.config import CALENDAR_ID, END_DATE, START_DATE


class FakeLogger:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(("info", message))

    def warning(self, message, *args):
        """Record a warning after applying logging-style format arguments."""
        self.messages.append(("warning", message % args if args else message))


class FakeEvents:
    def __init__(self, pages=None):
        self.pages = iter(pages or [{"items": []}])
        self.calls = []

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        page = next(self.pages)
        return SimpleNamespace(execute=lambda: page)

    def insert(self, **kwargs):
        self.calls.append(("insert", kwargs))
        return SimpleNamespace(execute=lambda: {})

    def update(self, **kwargs):
        self.calls.append(("update", kwargs))
        return SimpleNamespace(execute=lambda: {})


def make_rate_limit_error(reason="rateLimitExceeded"):
    """Create a Google API error response with the given quota reason."""
    content = json.dumps(
        {
            "error": {
                "code": 403,
                "message": "Rate Limit Exceeded",
                "errors": [{"reason": reason}],
            }
        }
    ).encode()
    return HttpError(
        SimpleNamespace(status=403, reason="Forbidden"),
        content,
        uri="https://calendar.googleapis.com/calendar/v3/events",
    )


def make_conflict_error():
    content = json.dumps(
        {"error": {"code": 409, "message": "Conflict"}}
    ).encode()
    return HttpError(
        SimpleNamespace(status=409, reason="Conflict"),
        content,
        uri="https://calendar.googleapis.com/calendar/v3/events",
    )


def install_insert_execute(
    events: FakeEvents, execute: Callable[[], Any]
) -> None:
    """Install an insert fake that records arguments and controls execution."""

    def insert(**kwargs):
        """Record one insert request and return its controlled executor."""
        events.calls.append(("insert", kwargs))
        return SimpleNamespace(execute=execute)

    events.insert = insert


def test_list_events_follows_calendar_pages():
    events = FakeEvents(
        [
            {"items": [{"id": "1"}], "nextPageToken": "next"},
            {"items": [{"id": "2"}]},
        ]
    )
    client = CalendarClient(FakeLogger(), SimpleNamespace(events=lambda: events))

    assert client.list_events() == [{"id": "1"}, {"id": "2"}]
    assert events.calls[1][1]["pageToken"] == "next"


def test_list_events_includes_complete_boundary_dates():
    events = FakeEvents([{"items": []}])
    client = CalendarClient(FakeLogger(), SimpleNamespace(events=lambda: events))

    client.list_events()

    request = events.calls[0][1]
    assert request["timeMin"] == START_DATE.floor("day").format("YYYY-MM-DDT00:00:00ZZ")
    assert request["timeMax"] == END_DATE.shift(days=1).floor("day").format(
        "YYYY-MM-DDT00:00:00ZZ"
    )


def test_post_event_inserts_using_calendar_service():
    logger = FakeLogger()
    events = FakeEvents()
    client = CalendarClient(logger, SimpleNamespace(events=lambda: events))
    event = {
        "id": "42",
        "summary": "Testløp",
        "start": {"date": "2026-11-01"},
    }

    client.post_event(event)

    assert events.calls == [
        (
            "insert",
            {
                "calendarId": (
                    CALENDAR_ID
                ),
                "body": event,
            },
        )
    ]
    assert logger.messages == [("info", 'Upload: "Testløp", 2026-11-01')]


def test_post_event_surfaces_insert_conflict_without_updating_by_id():
    logger = FakeLogger()
    events = FakeEvents()

    def execute():
        raise make_conflict_error()

    install_insert_execute(events, execute)
    client = CalendarClient(logger, SimpleNamespace(events=lambda: events))
    event = {
        "id": "42",
        "summary": "Testløp",
        "start": {"date": "2026-11-01"},
    }

    with pytest.raises(HttpError, match="Conflict"):
        client.post_event(event)

    assert [call[0] for call in events.calls] == ["insert"]


def test_post_event_retries_rate_limited_write_then_succeeds():
    """Retry a quota-limited write with bounded exponential delays."""
    logger = FakeLogger()
    events = FakeEvents()
    attempts = 0

    def execute():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise make_rate_limit_error()
        return {}

    install_insert_execute(events, execute)
    delays = []
    client = CalendarClient(
        logger,
        SimpleNamespace(events=lambda: events),
        retries=2,
        sleep=delays.append,
    )
    event = {
        "id": "42",
        "summary": "Testløp",
        "start": {"date": "2026-11-01"},
    }

    client.post_event(event)

    assert attempts == 2
    assert delays == [1]
    assert any(
        "rate limit exceeded" in str(message).lower()
        for _, message in logger.messages
    )


def test_post_event_raises_after_rate_limit_retry_limit():
    """Surface exhausted quota retries instead of treating the write as complete."""
    logger = FakeLogger()
    events = FakeEvents()
    attempts = 0

    def execute():
        nonlocal attempts
        attempts += 1
        raise make_rate_limit_error()

    install_insert_execute(events, execute)
    delays = []
    client = CalendarClient(
        logger,
        SimpleNamespace(events=lambda: events),
        retries=2,
        sleep=delays.append,
    )
    event = {
        "id": "42",
        "summary": "Testløp",
        "start": {"date": "2026-11-01"},
    }

    with pytest.raises(HttpError, match="Rate Limit Exceeded"):
        client.post_event(event)

    assert attempts == 3
    assert delays == [1, 2]


def test_post_event_does_not_retry_non_rate_limit_errors():
    """Propagate unrelated permission errors without delaying or retrying."""
    logger = FakeLogger()
    events = FakeEvents()
    attempts = 0

    def execute():
        nonlocal attempts
        attempts += 1
        raise make_rate_limit_error("forbidden")

    install_insert_execute(events, execute)
    delays = []
    client = CalendarClient(
        logger,
        SimpleNamespace(events=lambda: events),
        retries=2,
        sleep=delays.append,
    )
    event = {
        "id": "42",
        "summary": "Testløp",
        "start": {"date": "2026-11-01"},
    }

    with pytest.raises(HttpError):
        client.post_event(event)

    assert attempts == 1
    assert delays == []
