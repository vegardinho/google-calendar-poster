import logging
from pathlib import Path

import pytest

from google_calendar_poster import application
from google_calendar_poster.calendar_client import CalendarClient
from google_calendar_poster.config import EVENTOR_EVENT_URL


class FakeLogger:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(("info", message))

    def exception(self, message):
        self.messages.append(("exception", message))


class FakeRequest:
    def __init__(self, response):
        self.response = response

    def execute(self):
        return self.response


class FakeEvents:
    def __init__(self, items):
        self.items = items
        self.writes = []

    def list(self, **kwargs):
        return FakeRequest({"items": self.items})

    def update(self, **kwargs):
        self.writes.append(
            ("update", kwargs["eventId"], kwargs["body"]["id"])
        )
        return FakeRequest({})

    def delete(self, **kwargs):
        self.writes.append(("delete", kwargs["eventId"]))
        return FakeRequest({})

    def insert(self, **kwargs):
        self.writes.append(("upload", kwargs["body"]["id"]))
        return FakeRequest({})


class FakeCalendarService:
    def __init__(self, items):
        self.api = FakeEvents(items)

    def events(self):
        return self.api


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("force", [False, True])
def test_run_orchestrates_eventor_calendar_alignment(monkeypatch, dry_run, force):
    """Run the application stages in order with the configured logger."""
    calls = []
    logger = FakeLogger()

    def setup(log):
        assert log is logger
        calls.append("setup")
        return "calendar"

    def get_events(log):
        assert log is logger
        calls.append("get_events")
        return ["new"]

    def get_calendar_events(log, calendar):
        assert log is logger
        calls.append(("get_calendar_events", calendar))
        return ["old"]

    def align_calendar_with_eventor(
        log, calendar, new_events, calendar_events, dry_run, force
    ):
        """Record the final Calendar Alignment step and its run options."""
        assert log is logger
        calls.append(
            (
                "align_calendar_with_eventor",
                calendar,
                new_events,
                calendar_events,
                dry_run,
                force,
            )
        )

    monkeypatch.setattr(application, "setup", setup)
    monkeypatch.setattr(application, "get_events", get_events)
    monkeypatch.setattr(application, "get_calendar_events", get_calendar_events)
    monkeypatch.setattr(
        application,
        "align_calendar_with_eventor",
        align_calendar_with_eventor,
    )

    application.run(logger, dry_run, force)

    assert calls == [
        "setup",
        "get_events",
        ("get_calendar_events", "calendar"),
        (
            "align_calendar_with_eventor",
            "calendar",
            ["new"],
            ["old"],
            dry_run,
            force,
        ),
    ]
    assert logger.messages == [("info", "LOG START")]


def test_run_aligns_eventor_events_without_removing_unrelated_calendar_events(
    monkeypatch,
):
    def calendar_event(
        event_id,
        summary,
        *,
        managed,
        eventor_id=None,
        private_marker=False,
    ):
        event = {
            "id": event_id,
            "summary": summary,
            "start": {"date": "2026-11-01"},
            "status": "confirmed",
        }
        if managed:
            event["source"] = {
                "title": "Eventor-arrangement",
                "url": EVENTOR_EVENT_URL.format(eventor_id or event_id),
            }
        if managed or private_marker:
            event["extendedProperties"] = {
                "private": {"eventorEventId": eventor_id or event_id}
            }
        return event

    service = FakeCalendarService(
        [
            calendar_event(
                "calendar-changed",
                "Old title",
                managed=True,
                eventor_id="changed",
            ),
            calendar_event(
                "calendar-stale",
                "Stale",
                managed=True,
                eventor_id="stale",
            ),
            calendar_event(
                "calendar-private",
                "Old private marker title",
                managed=False,
                eventor_id="private-event",
                private_marker=True,
            ),
            calendar_event("personal", "Personal event", managed=False),
        ]
    )
    eventor_events = [
        calendar_event(
            "changed",
            "New title",
            managed=True,
            private_marker=True,
        ),
        calendar_event(
            "private-event",
            "New private marker title",
            managed=True,
            private_marker=True,
        ),
        calendar_event(
            "added",
            "New Eventor event",
            managed=True,
            private_marker=True,
        ),
    ]
    logger = logging.getLogger("test-calendar-alignment")
    monkeypatch.setattr(
        application,
        "setup",
        lambda log: CalendarClient(log, service),
    )
    monkeypatch.setattr(application, "get_events", lambda log: eventor_events)

    application.run(logger)

    assert service.api.writes == [
        ("update", "calendar-changed", "calendar-changed"),
        ("update", "calendar-private", "calendar-private"),
        ("delete", "calendar-stale"),
        ("upload", "added"),
    ]


def test_run_refuses_to_overwrite_unmanaged_calendar_event_with_matching_id(
    monkeypatch,
):
    service = FakeCalendarService(
        [
            {
                "id": "collision",
                "summary": "Personal event",
                "start": {"date": "2026-11-01"},
                "status": "confirmed",
                "source": {
                    "title": "Eventor-arrangement",
                    "url": EVENTOR_EVENT_URL.format("collision"),
                },
            }
        ]
    )
    eventor_event = {
        "id": "collision",
        "summary": "Eventor event",
        "start": {"date": "2026-11-01"},
        "source": {
            "title": "Eventor-arrangement",
            "url": EVENTOR_EVENT_URL.format("collision"),
        },
    }
    logger = logging.getLogger("test-calendar-alignment-collision")
    monkeypatch.setattr(
        application,
        "setup",
        lambda log: CalendarClient(log, service),
    )
    monkeypatch.setattr(application, "get_events", lambda log: [eventor_event])

    with pytest.raises(ValueError, match="unmanaged Calendar Event"):
        application.run(logger)

    assert service.api.writes == []


def test_run_with_error_reporting_reports_failure_and_does_not_hide_it():
    """Notify the configured handler when an application run fails."""
    logger = FakeLogger()
    emails = []

    def run_application():
        raise RuntimeError("failed")

    application.run_with_error_reporting(
        logger,
        run_application,
        lambda *args: emails.append(args),
        "recipient@example.test",
        "errors.out",
        "info.log",
        "cli.py",
    )

    assert logger.messages == [("exception", "Run failed")]
    assert len(emails) == 1
    assert isinstance(emails[0][0], RuntimeError)
    assert emails[0][1:] == (
        "recipient@example.test",
        str(Path.cwd() / "cli.py"),
        "errors.out",
        logger,
        "info.log",
    )


def test_run_with_error_reporting_resets_error_history_on_success():
    """Clear the error history after a successful application run."""
    logger = FakeLogger()
    emails = []

    application.run_with_error_reporting(
        logger,
        lambda: None,
        lambda *args: emails.append(args),
        "recipient@example.test",
        "errors.out",
        "info.log",
        "cli.py",
    )

    assert emails[0][0] is None


def test_run_with_error_reporting_leaves_history_unchanged_for_dry_run():
    """Do not send email or reset error history after a successful dry-run."""
    logger = FakeLogger()
    emails = []

    application.run_with_error_reporting(
        logger,
        lambda: None,
        lambda *args: emails.append(args),
        "recipient@example.test",
        "errors.out",
        "info.log",
        "cli.py",
        dry_run=True,
    )

    assert emails == []


def test_run_with_error_reporting_surfaces_dry_run_failure_without_email():
    """Log and propagate dry-run failures without changing error history."""
    logger = FakeLogger()
    emails = []

    def run_application():
        raise RuntimeError("dry-run failed")

    with pytest.raises(RuntimeError, match="dry-run failed"):
        application.run_with_error_reporting(
            logger,
            run_application,
            lambda *args: emails.append(args),
            "recipient@example.test",
            "errors.out",
            "info.log",
            "cli.py",
            dry_run=True,
        )

    assert logger.messages == [("exception", "Run failed")]
    assert emails == []


def test_failed_calendar_change_sends_one_email_after_the_other_changes():
    """Report a failed write by email without an uncaught error or lost writes."""
    service = FakeCalendarService([])
    insert = service.api.insert

    def failing_insert(**kwargs):
        if kwargs["body"]["id"] == "1":
            raise OSError("connection lost")
        return insert(**kwargs)

    service.api.insert = failing_insert
    logger = logging.getLogger("test-failed-calendar-change")
    events = [
        {"id": str(index), "summary": "Event", "start": {"date": "2026-11-01"}}
        for index in range(3)
    ]
    emails = []

    application.run_with_error_reporting(
        logger,
        lambda: application.align_calendar_with_eventor(
            logger, service, events, []
        ),
        lambda *args: emails.append(args),
        "recipient@example.test",
        "errors.out",
        "info.log",
        "cli.py",
    )

    assert service.api.writes == [("upload", "0"), ("upload", "2")]
    assert len(emails) == 1
    assert "1 of 3 Calendar changes failed" in str(emails[0][0])
    assert "connection lost" in str(emails[0][0])
