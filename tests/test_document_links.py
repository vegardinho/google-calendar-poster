"""Document links across Eventor fetching and Calendar Alignment."""

import logging

import pytest
import requests

from google_calendar_poster import application
from google_calendar_poster.calendar_alignment import plan_calendar_alignment
from google_calendar_poster.eventor_client import EventorClient


LINK = "Innbydelse: https://example.test/invitation"
DOCUMENTS = (
    "<DocumentList><Document><EventId>42</EventId><Name>Innbydelse</Name>"
    "<Url>https://example.test/invitation</Url></Document></DocumentList>"
)
NO_DOCUMENTS = "<DocumentList />"
UNAVAILABLE = ""


def event_list(organizer):
    return f"""\
<EventList>
  <Event>
    <EventId>42</EventId>
    <Name>Testløp</Name>
    <StartDate><Date>2026-11-01</Date></StartDate>
    <Organiser><Name>{organizer}</Name></Organiser>
  </Event>
</EventList>
"""


@pytest.fixture
def fetch(monkeypatch):
    """Return a function that fetches event 42, with one document body per query."""

    def fetch_events(*document_bodies, organizer="Skien OK"):
        bodies = list(document_bodies)

        class Session:
            def get(self, url, **kwargs):
                response = requests.Response()
                response.status_code = 200
                body = (
                    bodies.pop(0)
                    if url.endswith("/documents")
                    else event_list(organizer)
                )
                response._content = body.encode()
                return response

        monkeypatch.setattr(application, "load_api_key", lambda: "key")
        monkeypatch.setattr(
            application,
            "EVENTOR_EVENT_QUERIES",
            [{"name": str(i)} for i in range(len(bodies))],
        )
        monkeypatch.setattr(
            application,
            "EventorClient",
            lambda key, logger: EventorClient(key, session=Session(), logger=logger),
        )
        return application.get_events(logging.getLogger("test-document-links"))

    return fetch_events


def stored(events):
    """Return the Calendar Events that result from uploading the given events."""
    return [action.event for action in plan_calendar_alignment(events, []).actions]


def test_unavailable_documents_leave_stored_links_alone(fetch):
    calendar = stored(fetch(DOCUMENTS))
    assert LINK in calendar[0]["description"]

    assert plan_calendar_alignment(fetch(UNAVAILABLE), calendar).actions == ()


def test_unavailable_documents_keep_links_while_other_changes_apply(fetch):
    calendar = stored(fetch(DOCUMENTS))

    (action,) = plan_calendar_alignment(
        fetch(UNAVAILABLE, organizer="Porsgrunn OL"), calendar
    ).actions

    assert action.kind == "update"
    assert action.event["description"] == (
        "Arrangør: Porsgrunn OL\n\n"
        "Arrangementslenke: https://eventor.orientering.no/Events/Show/42\n\n"
        f"{LINK}"
    )
    assert "documentsUnavailable" not in action.event


def test_documents_removed_in_eventor_are_removed_from_calendar(fetch):
    calendar = stored(fetch(DOCUMENTS))

    (action,) = plan_calendar_alignment(fetch(NO_DOCUMENTS), calendar).actions

    assert LINK not in action.event["description"]


@pytest.mark.parametrize(
    "bodies", [(UNAVAILABLE, NO_DOCUMENTS), (NO_DOCUMENTS, UNAVAILABLE)]
)
def test_one_successful_query_is_enough_to_know_the_documents(fetch, bodies):
    calendar = stored(fetch(DOCUMENTS))

    (action,) = plan_calendar_alignment(fetch(*bodies), calendar).actions

    assert LINK not in action.event["description"]


def test_description_edited_in_google_is_kept_while_documents_are_unavailable(fetch):
    calendar = stored(fetch(DOCUMENTS))
    calendar[0]["description"] = 'Lenke: <a href="https://example.test/x">x</a>'

    assert plan_calendar_alignment(fetch(UNAVAILABLE), calendar).actions == ()


def test_missing_description_is_filled_in_while_documents_are_unavailable(fetch):
    calendar = stored(fetch(DOCUMENTS))
    del calendar[0]["description"]

    (action,) = plan_calendar_alignment(fetch(UNAVAILABLE), calendar).actions

    assert "Arrangementslenke:" in action.event["description"]


def test_new_event_is_created_without_the_internal_marker(fetch):
    (event,) = stored(fetch(UNAVAILABLE))

    assert "documentsUnavailable" not in event
    assert LINK not in event["description"]
