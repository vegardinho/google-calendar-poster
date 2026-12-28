import pytest

from google_calendar_poster.calendar_alignment import (
    align_calendar_with_eventor,
    plan_calendar_alignment,
)
from google_calendar_poster.config import EVENTOR_EVENT_ID_PROPERTY, EVENTOR_EVENT_URL


def eventor_source(event_id: str) -> dict[str, dict[str, str]]:
    return {"source": {"url": EVENTOR_EVENT_URL.format(event_id)}}


def managed_properties(event_id: str) -> dict[str, object]:
    return {
        **eventor_source(event_id),
        "extendedProperties": {
            "private": {EVENTOR_EVENT_ID_PROPERTY: event_id}
        },
    }


class FakeLogger:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(("info", message))

    def debug(self, message):
        self.messages.append(("debug", message))

    def warning(self, message):
        self.messages.append(("warning", message))


class FakeCalendar:
    def __init__(self):
        self.calls = []

    def post_event(self, event, action):
        self.calls.append((action, event["id"]))


def test_alignment_updates_changed_events_deletes_stale_and_creates_new():
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "changed",
            **managed_properties("changed"),
            "summary": "Old",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        },
        {
            "id": "removed",
            **managed_properties("removed"),
            "summary": "Removed",
            "start": {"date": "2026-11-02"},
            "status": "confirmed",
        },
    ]
    new = [
        {"id": "changed", "summary": "New", "start": {"date": "2026-11-01"}},
        {"id": "added", "summary": "Added", "start": {"date": "2026-11-03"}},
    ]

    align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == [
        ("update", "changed"),
        ("delete", "removed"),
        ("upload", "added"),
    ]


def test_calendar_alignment_plan_lists_updates_deletes_then_uploads():
    calendar_events = [
        {
            "id": "calendar-changed",
            **managed_properties("changed"),
            "summary": "Old",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        },
        {
            "id": "calendar-stale",
            **managed_properties("stale"),
            "summary": "Stale",
            "start": {"date": "2026-11-02"},
            "status": "confirmed",
        },
    ]
    eventor_events = [
        {"id": "changed", "summary": "New", "start": {"date": "2026-11-01"}},
        {"id": "added", "summary": "Added", "start": {"date": "2026-11-03"}},
    ]

    plan = plan_calendar_alignment(eventor_events, calendar_events)

    assert [
        (action.kind, action.event["id"])
        for action in plan.actions
    ] == [
        ("update", "calendar-changed"),
        ("delete", "calendar-stale"),
        ("upload", "added"),
    ]


def test_alignment_updates_cancelled_matching_event():
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "42",
            **managed_properties("42"),
            "summary": "Same",
            "start": {"date": "2026-11-01"},
            "status": "cancelled",
        }
    ]
    new = [{"id": "42", "summary": "Same", "start": {"date": "2026-11-01"}}]

    align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == [("update", "42")]


def test_alignment_refuses_cancelled_event_without_managed_marker():
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "42",
            "status": "cancelled",
        }
    ]
    new = [{"id": "42", "summary": "Same", "start": {"date": "2026-11-01"}}]

    with pytest.raises(ValueError, match="unmanaged Calendar Event"):
        align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == []


def test_alignment_does_not_manage_event_from_eventor_source_url_alone():
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "legacy-calendar-id",
            **eventor_source("42"),
            "summary": "Manual event",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        }
    ]
    new = [{"id": "42", "summary": "Eventor event", "start": {"date": "2026-11-01"}}]

    align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == [("upload", "42")]


def test_alignment_refuses_url_only_event_with_matching_calendar_id():
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "42",
            **eventor_source("42"),
            "summary": "Manual event",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        }
    ]
    new = [{"id": "42", "summary": "Eventor event", "start": {"date": "2026-11-01"}}]

    with pytest.raises(ValueError, match="unmanaged Calendar Event"):
        align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == []


@pytest.mark.parametrize(
    ("field", "old_value", "new_value"),
    [
        (
            "description",
            "Påmeldingsfrist: 2026-12-11T20:00:00Z",
            "Påmeldingsfrist: 11. desember kl. 20:00, 2026",
        ),
        (
            "location",
            "https://www.google.com/maps/search/?api=1&query=old",
            "https://www.google.com/maps/search/?api=1&query=new",
        ),
    ],
)
def test_alignment_updates_when_only_generated_content_changes(
    field, old_value, new_value
):
    """Update an existing event when its generated description or location changes."""
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "42",
            **managed_properties("42"),
            "summary": "Same event",
            "start": {"date": "2026-11-01"},
            field: old_value,
            "status": "confirmed",
        }
    ]
    new = [
        {
            "id": "42",
            "summary": "Same event",
            "start": {"date": "2026-11-01"},
            field: new_value,
        }
    ]

    align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == [("update", "42")]


@pytest.mark.parametrize(
    ("field", "value"),
    [("description", "New details"), ("location", "New map link")],
)
def test_alignment_updates_when_existing_payload_field_is_missing(field, value):
    """Update an existing event when its stored payload lacks a generated field."""
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "matched",
            **managed_properties("matched"),
            "summary": "Same",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        }
    ]
    new = [
        {
            "id": "matched",
            "summary": "Same",
            "start": {"date": "2026-11-01"},
            field: value,
        }
    ]

    align_calendar_with_eventor(calendar, new, calendar_events, logger)

    assert calendar.calls == [("update", "matched")]


def test_alignment_dry_run_logs_changes_without_modifying_calendar():
    calendar = FakeCalendar()
    logger = FakeLogger()
    calendar_events = [
        {
            "id": "removed",
            **managed_properties("removed"),
            "summary": "Removed",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        }
    ]
    new = [{"id": "added", "summary": "Added", "start": {"date": "2026-11-02"}}]

    align_calendar_with_eventor(calendar, new, calendar_events, logger, dry_run=True)

    assert calendar.calls == []
    assert logger.messages[-2:] == [
        ("info", '[dry-run] Would delete event "Removed" (removed)'),
        ("info", '[dry-run] Would upload event "Added" (added)'),
    ]
