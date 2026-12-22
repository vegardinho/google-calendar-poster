# Google Calendar Poster

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- A network connection to GitHub so `uv sync` can fetch the pinned
  `python-tools` revision. You do not need a local `python-tools` checkout.

## Setup

Complete these steps before running the project:

1. **Install the dependencies.** From the project directory, run:

   ```sh
   uv sync
   ```

   This also fetches the pinned `python-tools` revision into the project
   environment.

2. **Add Google API credentials.** Create `config/` if it does not exist, then
   save the Google OAuth credentials as `config/credentials.json`.

3. **Configure the error-email password.** Store the password in
   `config/.email_pwd` so the application can send error notifications.

4. **Choose a calendar (optional).** To use a calendar other than your primary
   one, set `CALENDAR_ID` in `config/.env`. If the setting is absent, the
   project uses `primary`.

5. **Authorize Google Calendar.** On the first run, follow the authorization
   prompt. The project saves the resulting token as `state/token.pickle`.

Email error history and scheduler state are stored in `state/`; application
logs are stored in `logs/`.

## Run

```sh
uv run google-calendar-poster
```

The package can also be run as a Python module:

```sh
uv run python -m google_calendar_poster
```

To inspect the changes without modifying Google Calendar:

```sh
uv run google-calendar-poster --dry-run
```

Dry-runs do not send error emails or alter error history. If a dry-run fails,
the error is logged and propagated to the command.

Normal sync updates matched events only when their generated payload differs
from the stored Calendar event. Review the dry-run output before running
without `--dry-run`. Updates replace matched events with the current Eventor
payload and can overwrite manual Calendar edits.

## Code layout

- `src/google_calendar_poster/config.py` contains static API, calendar,
  date-range, and logging settings.
- `src/google_calendar_poster/dates.py` contains Eventor date parsing and
  Google Calendar date-field formatting.
- `src/google_calendar_poster/models.py` contains typed shapes for Eventor queries and Google Calendar
  event payloads.
- `src/google_calendar_poster/eventor_client.py` contains Eventor HTTP access, bounded retries, response
  parsing, API-key loading, and optional document retrieval.
- `src/google_calendar_poster/event_payload.py` contains schema-aware Eventor
  field handling, organizer name formatting, Google Maps location links,
  status-aware title prefixes, calendar payload creation, and duration
  filtering.
- `src/google_calendar_poster/calendar_client.py` contains Google Calendar authentication, event listing,
  and event create/update/delete operations with bounded retries for rate limits.
- `src/google_calendar_poster/calendar_sync.py` contains reconciliation
  between fetched Eventor events and previously uploaded Calendar events.
- `src/google_calendar_poster/application.py` contains Eventor fetching,
  organizer-name lookup, Calendar setup, and the complete synchronization
  workflow.
- `src/google_calendar_poster/cli.py` configures logging, parses command-line
  arguments, and invokes the application workflow.
- Use `--dry-run` to fetch and compare events while logging intended calendar
  changes without performing them.
- `src/google_calendar_poster/__main__.py` and the `google-calendar-poster`
  console script both invoke the CLI.
- `tests/` contains characterization tests that protect current behavior during
  the restructuring.

## Testing

The project uses `pytest`. Run the complete test suite from the project
directory with:

```sh
uv run pytest -q
```

The `-q` option keeps the output concise. Omit it for more verbose output.

The tests do not contact Eventor or Google Calendar. They use fake HTTP
sessions, Calendar services, loggers, and email handlers so they are safe to
run repeatedly and do not modify real events.

Current coverage is split across:

- `tests/test_eventor_client.py`: Eventor XML/JSON parsing, transient HTTP
  retries, and retry exhaustion.
- `tests/test_calendar_client.py`: Google Calendar pagination, event insertion,
  and bounded rate-limit retries.
- `tests/test_sync.py`: event updates (including description and location
  changes and missing stored fields), deletions, uploads, cancelled events,
  and dry-run behavior.
- `tests/test_application.py`: application orchestration and success/failure
  email handling.
- `tests/test_event_workflow.py`: schema-aware date parsing, plain-text links
  and organizer details, status-based title prefixes, date-only and
  missing-field behavior, calendar payload transformation, duration-limit
  boundaries, query configuration, and application event operations.

To run one test file:

```sh
uv run pytest -q tests/test_sync.py
```

To run one named test:

```sh
uv run pytest -q tests/test_sync.py -k dry_run
```
