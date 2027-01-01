import sys

import pytest

from google_calendar_poster import cli


def run_cli(monkeypatch, address, password, *arguments):
    """Run the command line with error reporting replaced by a recorder."""
    calls = []
    monkeypatch.setattr(cli, "EMAIL_ADDRESS", address)
    monkeypatch.setattr(cli, "EMAIL_PASSWORD", password)
    monkeypatch.setattr(
        cli, "run_with_error_reporting", lambda *args, **kwargs: calls.append(args)
    )
    monkeypatch.setattr(sys, "argv", ["google-calendar-poster", *arguments])
    cli.cli()
    return calls


def test_cli_reports_errors_with_configured_email_settings(monkeypatch):
    calls = run_cli(monkeypatch, "me@example.test", "secret")

    assert calls[0][2].keywords == {"password": "secret"}
    assert calls[0][3] == "me@example.test"


@pytest.mark.parametrize(
    "address, password", [("", "secret"), ("me@example.test", "")]
)
def test_cli_refuses_normal_run_without_email_settings(
    monkeypatch, capsys, address, password
):
    with pytest.raises(SystemExit):
        run_cli(monkeypatch, address, password)

    assert "config/.env" in capsys.readouterr().err


def test_cli_allows_dry_run_without_email_settings(monkeypatch):
    assert len(run_cli(monkeypatch, "", "", "--dry-run")) == 1
