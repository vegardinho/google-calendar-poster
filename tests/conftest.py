import arrow
import pytest

from google_calendar_poster import calendar_alignment


@pytest.fixture(autouse=True)
def fixed_range_start(monkeypatch):
    """Keep the fixed dates in the tests inside the range as time passes."""
    monkeypatch.setattr(
        calendar_alignment, "START_DATE", arrow.get("2026-09-15T15:30:00+02:00")
    )
