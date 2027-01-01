import os
import pickle
import re
import logging
import sys
import time
from collections.abc import Callable
from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google_auth_oauthlib.flow import InstalledAppFlow

from .config import (
    CALENDAR_ID,
    END_DATE,
    GOOGLE_CREDENTIALS_FILE,
    GOOGLE_TOKEN_FILE,
    START_DATE,
    T_FORMAT,
)
from .models import CalendarEvent


DEFAULT_WRITE_RETRIES = 6
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})


class CalendarClient:
    def __init__(
        self,
        logger: logging.Logger,
        service: Any = None,
        *,
        retries: int = DEFAULT_WRITE_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Create a Calendar client with injectable retry timing."""
        if retries < 0:
            raise ValueError("retries must be non-negative")
        self._logger = logger
        self._service = service
        self._retries = retries
        self._sleep = sleep

    @classmethod
    def connect(cls, logger: logging.Logger) -> "CalendarClient":
        """Authenticate with Google and return a connected Calendar client."""
        logger.info("Setting up connection")
        scopes = ["https://www.googleapis.com/auth/calendar"]
        creds = None

        # Reuse the token when possible; interactive authorization is only
        # needed for the first run or after an unusable token.
        if os.path.exists(GOOGLE_TOKEN_FILE) and os.path.getsize(GOOGLE_TOKEN_FILE) > 0:
            with open(GOOGLE_TOKEN_FILE, "rb") as token:
                creds = pickle.load(token)
        if not creds or not creds.valid:
            needs_login = True
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    needs_login = False
                except RefreshError as error:
                    # invalid_grant means the saved login has expired or been
                    # revoked. Other failures are not fixed by logging in again.
                    if "invalid_grant" not in str(error):
                        raise
                    logger.warning("Google rejected the saved login: %s", error)
            if needs_login:
                # The browser login waits for a person, so an unattended run
                # must fail instead of hanging.
                if not sys.stdin.isatty():
                    raise RuntimeError(
                        "Google login required. Run "
                        "'uv run google-calendar-poster --dry-run' in a terminal "
                        "to log in again"
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    GOOGLE_CREDENTIALS_FILE, scopes
                )
                creds = flow.run_local_server(port=0)
            os.makedirs(os.path.dirname(GOOGLE_TOKEN_FILE), exist_ok=True)
            with open(GOOGLE_TOKEN_FILE, "wb") as token:
                pickle.dump(creds, token)

        service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return cls(logger, service)

    @property
    def service(self) -> Any:
        """Return the Google API service, failing if authentication is incomplete."""
        if self._service is None:
            raise RuntimeError("Calendar client is not connected")
        return self._service

    def list_events(self) -> list[dict[str, object]]:
        """Fetch all configured-calendar events across every result page."""
        # Include the complete boundary dates. START_DATE and END_DATE contain
        # the current time, which would otherwise exclude earlier events on
        # the first day of the configured range.
        tmin = START_DATE.floor("day").format(T_FORMAT)
        tmax = END_DATE.shift(days=1).floor("day").format(T_FORMAT)
        events = []
        page_token = None
        while True:
            # Google Calendar paginates results, so continue until no token is returned.
            response = self.service.events().list(
                calendarId=CALENDAR_ID,
                pageToken=page_token,
                timeMin=tmin,
                timeMax=tmax,
                showDeleted=True,
            ).execute()
            events.extend(response["items"])
            page_token = response.get("nextPageToken")
            if not page_token:
                return events

    def post_event(
        self, event: CalendarEvent, action: str = "upload"
    ) -> None:
        """Upload, update, or delete one event, retrying quota-limited writes."""
        start_date = re.search(r"\d{4}.\d{2}.\d{2}", str(event["start"])).group()
        self._logger.info(f'{action.capitalize()}: "{event["summary"]}", {start_date}')

        if action == "upload":
            self._execute_write(
                lambda: self.service.events().insert(
                    calendarId=CALENDAR_ID, body=event
                )
            )
        elif action == "update":
            self._execute_write(
                lambda: self.service.events().update(
                    calendarId=CALENDAR_ID, eventId=event["id"], body=event
                )
            )
        elif action == "delete":
            self._execute_write(
                lambda: self.service.events().delete(
                    calendarId=CALENDAR_ID, eventId=event["id"]
                )
            )
        else:
            raise ValueError(
                f"Wrong parameter value [upload|update|delete]: {action}"
            )

    def _execute_write(self, request_factory: Callable[[], Any]) -> Any:
        """Retry a Calendar write only when Google identifies a rate limit."""
        attempt = 0
        while True:
            try:
                return request_factory().execute()
            except HttpError as error:
                if not self._is_rate_limit_error(error) or attempt >= self._retries:
                    raise
                delay = 2**attempt
                self._logger.warning(
                    "Google Calendar rate limit exceeded; retrying in %d seconds "
                    "(retry %d/%d)",
                    delay,
                    attempt + 1,
                    self._retries,
                )
                self._sleep(delay)
                attempt += 1

    @staticmethod
    def _is_rate_limit_error(error: HttpError) -> bool:
        """Return whether Google identifies the response as a write rate limit."""
        if error.resp.status == 429:
            return True
        if error.resp.status != 403:
            return False

        details = error.error_details
        if isinstance(details, dict):
            details = [details]
        if not isinstance(details, list):
            return False
        return any(
            isinstance(detail, dict)
            and detail.get("reason") in RATE_LIMIT_REASONS
            for detail in details
        )
