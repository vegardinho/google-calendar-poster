import pytest

from google_calendar_poster.calendar_alignment import (
    CalendarWriteError,
    align_calendar_with_eventor,
    plan_calendar_alignment,
)
from google_calendar_poster.config import (
    EVENTOR_EVENT_ID_PROPERTY,
    EVENTOR_EVENT_URL,
    MAX_CONSECUTIVE_WRITE_FAILURES,
)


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

    def error(self, message, exc_info=None):
        self.messages.append(("error", message))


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


def test_alignment_clears_removed_location_once():
    """Clear a location Eventor no longer has, then leave the event alone."""
    existing = {
        "id": "calendar-42",
        **managed_properties("42"),
        "summary": "Same",
        "start": {"date": "2026-11-01"},
        "location": "https://www.google.com/maps/search/?api=1&query=old",
        "status": "confirmed",
    }
    new = [{"id": "42", "summary": "Same", "start": {"date": "2026-11-01"}}]

    plan = plan_calendar_alignment(new, [existing])

    assert [action.kind for action in plan.actions] == ["update"]
    assert plan.actions[0].event == {**new[0], "id": "calendar-42"}

    # An update replaces the whole event, so the location is gone next time.
    del existing["location"]
    assert plan_calendar_alignment(new, [existing]).actions == ()


def test_alignment_ignores_calendar_only_fields():
    """Fields that Google adds do not cause updates."""
    existing = {
        "id": "42",
        **managed_properties("42"),
        "summary": "Same",
        "start": {"date": "2026-11-01"},
        "location": "Same place",
        "status": "confirmed",
        "etag": '"1"',
        "htmlLink": "https://calendar.google.com/event?eid=1",
        "reminders": {"useDefault": True},
    }
    new = [
        {
            "id": "42",
            "summary": "Same",
            "start": {"date": "2026-11-01"},
            "location": "Same place",
        }
    ]

    assert plan_calendar_alignment(new, [existing]).actions == ()


def test_alignment_leaves_location_of_unmanaged_event():
    """A location on an entry the program did not create is never touched."""
    existing = {
        "id": "personal",
        "summary": "Dentist",
        "start": {"date": "2026-11-01"},
        "location": "Oslo",
        "status": "confirmed",
    }

    assert plan_calendar_alignment([], [existing]).actions == ()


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


def active_managed_events(count):
    return [
        {
            "id": f"calendar-{index}",
            **managed_properties(str(index)),
            "summary": f"Event {index}",
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        }
        for index in range(count)
    ]


def unchanged_eventor_events(calendar_events):
    return [
        {
            "id": str(index),
            "summary": event["summary"],
            "start": event["start"],
        }
        for index, event in enumerate(calendar_events)
    ]


# The range starts at 2026-09-15 15:30 in tests, see conftest.py.
@pytest.mark.parametrize(
    ("start", "end", "deleted"),
    [
        ({"date": "2026-09-14"}, {"date": "2026-09-15"}, False),
        # Starts before the range and ends inside it.
        ({"date": "2026-09-12"}, {"date": "2026-09-18"}, False),
        (
            {"dateTime": "2026-09-14T20:00:00+02:00"},
            {"dateTime": "2026-09-16T12:00:00+02:00"},
            False,
        ),
        # The first day counts as a whole.
        ({"date": "2026-09-15"}, {"date": "2026-09-16"}, False),
        (
            {"dateTime": "2026-09-15T18:00:00+02:00"},
            {"dateTime": "2026-09-15T20:00:00+02:00"},
            False,
        ),
        ({"date": "2026-09-16"}, {"date": "2026-09-17"}, True),
        # 22:30 UTC on the 15th is 00:30 on the 16th in Norway.
        (
            {"dateTime": "2026-09-15T22:30:00Z"},
            {"dateTime": "2026-09-16T10:00:00Z"},
            True,
        ),
    ],
)
def test_alignment_only_deletes_events_that_start_after_first_day(
    start, end, deleted
):
    calendar = FakeCalendar()
    existing = {
        "id": "calendar-42",
        **managed_properties("42"),
        "summary": "Absent from Eventor",
        "start": start,
        "end": end,
        "status": "confirmed",
    }

    align_calendar_with_eventor(
        calendar, [], [existing], FakeLogger(), force=True
    )

    assert calendar.calls == ([("delete", "calendar-42")] if deleted else [])


def test_alignment_still_updates_old_event_returned_by_eventor():
    existing = {
        "id": "calendar-42",
        **managed_properties("42"),
        "summary": "Old",
        "start": {"date": "2026-09-12"},
        "status": "confirmed",
    }
    new = [{"id": "42", "summary": "New", "start": {"date": "2026-09-12"}}]

    plan = plan_calendar_alignment(new, [existing])

    assert [action.kind for action in plan.actions] == ["update"]


def test_alignment_refuses_excessive_deletes_before_any_write():
    calendar = FakeCalendar()
    calendar_events = active_managed_events(50)
    new = [{"id": "added", "summary": "Added", "start": {"date": "2026-11-02"}}]

    with pytest.raises(RuntimeError, match="Refusing to delete 50 of 50"):
        align_calendar_with_eventor(calendar, new, calendar_events, FakeLogger())

    assert calendar.calls == []


def test_alignment_force_applies_excessive_deletes():
    calendar = FakeCalendar()

    align_calendar_with_eventor(
        calendar, [], active_managed_events(50), FakeLogger(), force=True
    )

    assert len(calendar.calls) == 50


def test_alignment_dry_run_warns_about_excessive_deletes_and_lists_them():
    calendar = FakeCalendar()
    logger = FakeLogger()

    align_calendar_with_eventor(
        calendar, [], active_managed_events(50), logger, dry_run=True
    )

    assert calendar.calls == []
    assert [level for level, _ in logger.messages].count("warning") == 1
    assert sum("Would delete" in message for _, message in logger.messages) == 50


@pytest.mark.parametrize(
    ("managed", "deletes", "allowed"),
    [(50, 10, True), (50, 11, False), (5, 5, True), (6, 6, False)],
)
def test_alignment_delete_limit_boundaries(managed, deletes, allowed):
    calendar = FakeCalendar()
    calendar_events = active_managed_events(managed)
    new = unchanged_eventor_events(calendar_events)[: managed - deletes]

    if allowed:
        align_calendar_with_eventor(calendar, new, calendar_events, FakeLogger())
        assert len(calendar.calls) == deletes
    else:
        with pytest.raises(RuntimeError, match="Refusing to delete"):
            align_calendar_with_eventor(
                calendar, new, calendar_events, FakeLogger()
            )
        assert calendar.calls == []


def test_alignment_delete_limit_ignores_unmanaged_and_cancelled_events():
    calendar_events = active_managed_events(6)
    calendar_events.extend(
        {**event, **managed_properties(f"old-{index}"), "status": "cancelled"}
        for index, event in enumerate(active_managed_events(50))
    )
    calendar_events.extend({"id": f"personal-{index}"} for index in range(50))

    with pytest.raises(RuntimeError, match="Refusing to delete 6 of 6"):
        align_calendar_with_eventor(
            FakeCalendar(), [], calendar_events, FakeLogger()
        )


class FailingCalendar(FakeCalendar):
    """Record every attempt and fail for the chosen event IDs."""

    def __init__(self, failing_ids):
        super().__init__()
        self.failing_ids = set(failing_ids)

    def post_event(self, event, action):
        super().post_event(event, action)
        if event["id"] in self.failing_ids:
            raise OSError(f"no answer for {event['id']}")


def eventor_events(count):
    return [
        {
            "id": str(index),
            "summary": f"Event {index}",
            "start": {"date": "2026-11-01"},
        }
        for index in range(count)
    ]


def test_alignment_continues_past_failures_and_reports_them_together():
    calendar = FailingCalendar({"0", "2"})
    logger = FakeLogger()

    with pytest.raises(CalendarWriteError) as raised:
        align_calendar_with_eventor(calendar, eventor_events(4), [], logger)

    assert calendar.calls == [("upload", str(index)) for index in range(4)]
    assert str(raised.value) == (
        "2 of 4 Calendar changes failed:\n"
        '- upload "Event 0" (0): OSError: no answer for 0\n'
        '- upload "Event 2" (2): OSError: no answer for 2'
    )
    assert str(raised.value.__cause__) == "no answer for 0"
    assert [level for level, _ in logger.messages].count("error") == 2


def test_alignment_stops_after_consecutive_failures():
    limit = MAX_CONSECUTIVE_WRITE_FAILURES
    calendar = FailingCalendar(str(index) for index in range(1, 20))

    with pytest.raises(CalendarWriteError) as raised:
        align_calendar_with_eventor(
            calendar, eventor_events(20), [], FakeLogger()
        )

    assert len(calendar.calls) == 1 + limit
    assert str(raised.value).startswith(
        f"{limit} of 20 Calendar changes failed; stopped after {limit} failures "
        f"in a row, {19 - limit} changes not attempted:"
    )


def test_alignment_success_resets_consecutive_failure_count():
    limit = MAX_CONSECUTIVE_WRITE_FAILURES
    count = 2 * limit
    # Everything fails except one change just before the limit is reached.
    calendar = FailingCalendar(
        str(index) for index in range(count - 1) if index != limit - 1
    )

    with pytest.raises(CalendarWriteError, match=f"{count - 2} of {count} "):
        align_calendar_with_eventor(
            calendar, eventor_events(count), [], FakeLogger()
        )

    assert len(calendar.calls) == count
