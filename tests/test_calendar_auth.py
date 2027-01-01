import logging
from types import SimpleNamespace

import pytest
from google.auth.exceptions import RefreshError

from google_calendar_poster import calendar_client
from google_calendar_poster.calendar_client import CalendarClient


def connect(monkeypatch, tmp_path, *, refresh_error=None, interactive=True):
    """Connect with a saved, expired token and report the browser logins."""
    token_file = tmp_path / "token.pickle"
    token_file.write_bytes(b"saved")
    logins = []

    def refresh(request):
        if refresh_error:
            raise refresh_error

    saved = SimpleNamespace(
        valid=False, expired=True, refresh_token="token", refresh=refresh
    )

    class Flow:
        def run_local_server(self, port):
            logins.append(port)
            return "new credentials"

    monkeypatch.setattr(calendar_client, "GOOGLE_TOKEN_FILE", str(token_file))
    monkeypatch.setattr(
        calendar_client,
        "pickle",
        SimpleNamespace(load=lambda file: saved, dump=lambda creds, file: None),
    )
    monkeypatch.setattr(
        calendar_client,
        "InstalledAppFlow",
        SimpleNamespace(from_client_secrets_file=lambda *args: Flow()),
    )
    monkeypatch.setattr(
        calendar_client,
        "sys",
        SimpleNamespace(stdin=SimpleNamespace(isatty=lambda: interactive)),
    )
    monkeypatch.setattr(calendar_client, "build", lambda *args, **kwargs: None)

    CalendarClient.connect(logging.getLogger("test-calendar-auth"))
    return logins


def test_successful_refresh_does_not_log_in(monkeypatch, tmp_path):
    assert connect(monkeypatch, tmp_path, interactive=False) == []


def test_invalid_grant_logs_in_again_in_a_terminal(monkeypatch, tmp_path):
    error = RefreshError("invalid_grant: Bad Request")

    assert connect(monkeypatch, tmp_path, refresh_error=error) == [0]


def test_invalid_grant_fails_without_a_terminal(monkeypatch, tmp_path):
    error = RefreshError("invalid_grant: Bad Request")

    with pytest.raises(RuntimeError, match="Google login required"):
        connect(monkeypatch, tmp_path, refresh_error=error, interactive=False)


def test_other_refresh_errors_are_not_treated_as_expired_login(
    monkeypatch, tmp_path
):
    error = RefreshError("internal_failure")

    with pytest.raises(RefreshError, match="internal_failure"):
        connect(monkeypatch, tmp_path, refresh_error=error)
