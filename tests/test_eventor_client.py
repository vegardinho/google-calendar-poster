import logging
from types import SimpleNamespace

import pytest
import requests

from google_calendar_poster.eventor_client import EventorClient, iter_elements


def test_iter_elements_supports_json_event_lists():
    response = SimpleNamespace(
        content=b"not xml",
        json=lambda: {"EventList": [{"EventId": 7, "Name": "Test"}]},
    )

    events = list(iter_elements(response))

    assert events == [("7", {"EventId": 7, "Name": "Test"})]


def test_iter_elements_rejects_invalid_xml_and_json():
    response = SimpleNamespace(
        content=b"not xml",
        json=lambda: (_ for _ in ()).throw(ValueError("invalid json")),
    )

    with pytest.raises(RuntimeError, match="invalid XML and JSON"):
        list(iter_elements(response))


@pytest.mark.parametrize("payload", [{"error": "x"}, {"EventList": None}, "down"])
def test_iter_elements_rejects_json_without_event_list(payload):
    response = SimpleNamespace(content=b"not xml", json=lambda: payload)

    with pytest.raises(RuntimeError, match="without an event list"):
        iter_elements(response)


def test_iter_elements_rejects_xml_that_is_not_an_event_list():
    """A maintenance page must not be mistaken for an empty event list."""
    response = SimpleNamespace(
        content=b"<html><body><p>Maintenance</p></body></html>"
    )

    with pytest.raises(RuntimeError, match="<html> instead of an EventList"):
        iter_elements(response)


def test_iter_elements_accepts_empty_event_list():
    response = SimpleNamespace(content=b'<EventList xmlns="urn:eventor" />')

    assert list(iter_elements(response)) == []


def test_get_retries_transient_http_errors():
    failed = requests.Response()
    failed.status_code = 503
    failed._content = b"busy"
    success = requests.Response()
    success.status_code = 200
    success._content = b"<EventList />"
    responses = [failed, success]

    class Session:
        def get(self, *args, **kwargs):
            return responses.pop(0)

    delays = []
    client = EventorClient(
        "key",
        session=Session(),
        logger=logging.getLogger("test-eventor-client"),
        sleep=delays.append,
    )

    response = client.get("/events", {})

    assert response.status_code == 200
    assert delays == [1]


def test_get_raises_after_retry_limit():
    class Session:
        def get(self, *args, **kwargs):
            raise requests.Timeout("timed out")

    client = EventorClient("key", session=Session(), retries=2, sleep=lambda _: None)

    with pytest.raises(requests.Timeout):
        client.get("/events", {})


def test_get_organization_names_uses_bulk_endpoint_and_filters_ids():
    """Resolve requested organization IDs without exposing unrelated names."""
    calls = []

    class Session:
        def get(self, url, **kwargs):
            """Record the request and return a minimal organization response."""
            calls.append((url, kwargs))
            response = requests.Response()
            response.status_code = 200
            response._content = b"""\
<OrganisationList>
  <Organisation><OrganisationId>26</OrganisationId><Name>Asker Skiklubb</Name></Organisation>
  <Organisation><OrganisationId>201</OrganisationId><Name>Lierbygda OL</Name></Organisation>
  <Organisation><OrganisationId>999</OrganisationId><Name>Unused Club</Name></Organisation>
</OrganisationList>
"""
            return response

    client = EventorClient("key", session=Session())

    names = client.get_organization_names({"26", "201"})

    assert names == {"26": "Asker Skiklubb", "201": "Lierbygda OL"}
    assert len(calls) == 1
    assert calls[0][0].endswith("/organisations")


def test_get_organization_names_skips_request_for_empty_ids():
    """Avoid fetching the bulk organization index when no IDs are referenced."""
    class Session:
        def get(self, *args, **kwargs):
            """Fail if the empty-ID case unexpectedly requests the API."""
            raise AssertionError(f"Unexpected request: {args!r} {kwargs!r}")

    client = EventorClient("key", session=Session())

    assert client.get_organization_names(set()) == {}
