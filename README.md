# Google Calendar Poster

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- A network connection to GitHub so `uv sync` can fetch the pinned
  `python-tools` revision. You do not need a local `python-tools` checkout.

## Setup

1. **Install the dependencies.** From the project directory, run:

   ```sh
   uv sync
   ```

   This also installs the shared `python-tools` modules from the pinned Git
   revision.

2. **Add Google API credentials.** Create `config/` if it does not exist, and
   save the Google OAuth credentials as `config/credentials.json`.

3. **Create `config/.env`** with these settings:

   ```sh
   EVENTOR_API_KEY=...
   EMAIL_ADDRESS=...
   EMAIL_PASSWORD=...
   CALENDAR_ID=...
   ```

   - `EVENTOR_API_KEY` is the key used to fetch events from Eventor. It can
     also be set as an environment variable.
   - `EMAIL_ADDRESS` is the Gmail address that error notifications are sent
     from and to.
   - `EMAIL_PASSWORD` is the password (a Gmail app password) used to send error
     notifications. Only dry-runs work without both email settings.
   - `CALENDAR_ID` is optional and selects the target calendar. Leave the line
     out to use `primary`.

4. **Authorize Google Calendar.** Run a dry-run in a terminal and complete the
   login in the browser. This changes nothing in the calendar.

   ```sh
   uv run google-calendar-poster --dry-run
   ```

   The login is saved as `state/token.pickle`.

If Google later rejects the saved login, repeat step 4. Without a terminal, such as under cron, the run fails and is reported by
email instead.

Email error history and scheduler state are stored in `state/`; application logs
are stored in `logs/`.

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

Calendar Alignment updates matched Managed Calendar Events only when their
generated payload differs from the stored Calendar event. Review the dry-run
output before running without `--dry-run`. Updates replace matched events with
the current Eventor payload and can overwrite manual Calendar edits. Unrelated
Calendar Events are left untouched.

If Eventor's document list cannot be fetched, the run continues and the document
links already in the Calendar are kept until a later run can fetch the list.

Calendar Events that started two months ago or earlier are never deleted, even
with `--force`, because Eventor may no longer return them. The limit is
`MONTHS_BACK` in `config.py`.

A run stops without changing anything if Eventor returns something other than
an event list, or if it would delete more than 20% of the active Managed
Calendar Events (five deletions are always allowed). The limits are set in
`config.py`. If a dry-run shows that the deletions are correct, apply them with:

```sh
uv run google-calendar-poster --force
```

If a single change to Google Calendar fails, the run carries on with the rest
and reports all failures together at the end. It stops early after five failures
in a row, since that usually means Google or the login is broken. The next run
tries the missing changes again.

Errors caught during a normal run are logged and reported by the program's own
email, and the command exits with status 0. This is deliberate: cron should
only send its own email for errors the program did not catch.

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
- `src/google_calendar_poster/calendar_alignment.py` aligns managed Calendar
  Events with current Eventor Events.
- `src/google_calendar_poster/application.py` contains Eventor fetching,
  organizer-name lookup, Calendar setup, and the complete Calendar Alignment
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

GitHub Actions runs the same suite on every pull request
(`.github/workflows/tests.yml`).

Current coverage is split across:

- `tests/test_eventor_client.py`: Eventor XML/JSON parsing, transient HTTP
  retries, retry exhaustion, and unavailable documents.
- `tests/test_document_links.py`: document links kept when Eventor's documents
  are unavailable, and removed when Eventor has removed them.
- `tests/test_calendar_client.py`: Google Calendar pagination, event insertion,
  and bounded rate-limit retries.
- `tests/test_calendar_alignment.py`: event updates (including description and
  location changes, removed locations, and missing stored fields), stale-event
  removals, new event creation, cancelled events, failed changes, and dry-run
  behavior.
- `tests/test_application.py`: application orchestration and success/failure
  email handling.
- `tests/test_event_workflow.py`: schema-aware date parsing, plain-text links
  and organizer details, status-based title prefixes, date-only and
  missing-field behavior, calendar payload transformation, duration-limit
  boundaries, query configuration, and application event operations.

To run one test file:

```sh
uv run pytest -q tests/test_calendar_alignment.py
```

To run one named test:

```sh
uv run pytest -q tests/test_calendar_alignment.py -k dry_run
```
