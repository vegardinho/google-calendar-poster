from pathlib import Path

import pytest

from google_calendar_poster import application


class FakeLogger:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(("info", message))

    def exception(self, message):
        self.messages.append(("exception", message))


@pytest.mark.parametrize("dry_run", [False, True])
def test_run_orchestrates_calendar_fetch_and_sync(monkeypatch, dry_run):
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

    def get_uploaded_events(log, calendar):
        assert log is logger
        calls.append(("get_uploaded_events", calendar))
        return ["old"]

    def parse_events(log, calendar, new_events, uploaded_events, dry_run):
        """Record the final synchronization step and its run options."""
        assert log is logger
        calls.append(
            (
                "parse_events",
                calendar,
                new_events,
                uploaded_events,
                dry_run,
            )
        )

    monkeypatch.setattr(application, "setup", setup)
    monkeypatch.setattr(application, "get_events", get_events)
    monkeypatch.setattr(application, "get_uploaded_events", get_uploaded_events)
    monkeypatch.setattr(application, "parse_events", parse_events)

    application.run(logger, dry_run)

    assert calls == [
        "setup",
        "get_events",
        ("get_uploaded_events", "calendar"),
        ("parse_events", "calendar", ["new"], ["old"], dry_run),
    ]
    assert logger.messages == [("info", "LOG START")]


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
