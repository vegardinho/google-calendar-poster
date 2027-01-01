import os
from pathlib import Path

import arrow


PROJECT_DIR = str(Path(__file__).resolve().parents[2])
CONFIG_DIR = os.path.join(PROJECT_DIR, "config")
LOG_DIR = os.path.join(PROJECT_DIR, "logs")
STATE_DIR = os.path.join(PROJECT_DIR, "state")


def env_file_path() -> str:
    """Return the path to this application's local configuration file."""
    return os.path.join(CONFIG_DIR, ".env")


def _env_value(name: str, default: str) -> str:
    """Read a named value from `.env`, returning `default` when absent."""
    # Keep configuration file loading local to this project and avoid requiring
    # a dotenv dependency for one simple setting.
    try:
        with open(env_file_path(), encoding="utf-8") as env_file:
            for line in env_file:
                variable, separator, configured_value = line.partition("=")
                if separator and variable.strip() == name:
                    configured_value = configured_value.strip().strip("\"'")
                    if configured_value:
                        return configured_value
    except FileNotFoundError:
        pass

    return default


EMAIL_ERR_FILE = os.path.join(STATE_DIR, "email_err.out")
GOOGLE_CREDENTIALS_FILE = os.path.join(CONFIG_DIR, "credentials.json")
GOOGLE_TOKEN_FILE = os.path.join(STATE_DIR, "token.pickle")
SUCCESS_FILE = os.path.join(STATE_DIR, "success.out")
EVENTOR_API_URL = "https://eventor.orientering.no/api"
EVENTOR_EVENT_URL = "https://eventor.orientering.no/Events/Show/{}"
EVENTOR_EVENT_ID_PROPERTY = "eventorEventId"
EVENTOR_API_KEY_VARIABLE = "EVENTOR_API_KEY"

EVENTOR_EVENT_QUERIES = (
    {
        "name": "Championship, national, and international events",
        "classificationIds": "1,2,6",
    },
    {
        "name": "Regional events in Buskerud and Vestfold og Telemark",
        "classificationIds": "3",
        "organisationIds": "5,19",
    },
    {
        "name": "Local events in Vestfold og Telemark",
        "classificationIds": "4",
        "organisationIds": "19",
    },
    {
        "name": "Skien OK club events",
        "classificationIds": "5",
        "organisationIds": "312",
    },
)

MONTHS_FWD = 12
MONTHS_BACK = 2
MAX_EVENT_DURATION_DAYS = 7
# Length of a timed event when Eventor gives no real finish time.
DEFAULT_DURATION_HOURS = 2
# Refuse a run that would delete more than this share of the active Managed
# Calendar Events. A few deletions are always allowed so that a small calendar
# does not trip the limit during normal use.
MAX_DELETE_FRACTION = 0.2
ALWAYS_ALLOWED_DELETES = 5
# Stop writing after this many failures in a row, since that usually means that
# Google or the login is broken rather than one Calendar Event.
MAX_CONSECUTIVE_WRITE_FAILURES = 5
TODAY = arrow.now()
START_DATE = TODAY.shift(months=-MONTHS_BACK)
END_DATE = TODAY.shift(months=+MONTHS_FWD)

# The .env value is useful for a shared calendar; "primary" keeps local setup
# working when no project-specific calendar has been configured.
CALENDAR_ID = _env_value("CALENDAR_ID", "primary")

# Gmail address that error emails are sent from and to.
EMAIL_ADDRESS = _env_value("EMAIL_ADDRESS", "")

# Gmail app password for EMAIL_ADDRESS.
EMAIL_PASSWORD = _env_value("EMAIL_PASSWORD", "")

TIMEZONE = "Europe/Oslo"
T_FORMAT = "YYYY-MM-DDTHH:mm:ssZZ"
D_FORMAT = "YYYY-MM-DD"

CRITICAL_LOG_FILE = os.path.join(LOG_DIR, "critical.log")
ERR_LOG_FILE = os.path.join(LOG_DIR, "err.log")
INFO_LOG_FILE = os.path.join(LOG_DIR, "info.log")
DEBUG_LOG_FILE = os.path.join(LOG_DIR, "all.log")
