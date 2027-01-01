import logging
from types import SimpleNamespace

import pytest

from google_calendar_poster import (
    application,
    config,
    dates,
    event_payload,
    eventor_client,
)


def response(xml):
    return SimpleNamespace(content=xml.encode())


def event_xml(event_id="42", name="Testløp", finish_date="2026-11-02"):
    return f"""\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>{event_id}</EventId>
    <Name>{name}</Name>
    <StartDate><Date>2026-11-01</Date><Clock>10:30:00</Clock></StartDate>
    <FinishDate><Date>{finish_date}</Date><Clock>14:00:00</Clock></FinishDate>
  </Event>
</EventList>
"""


def test_iter_elements_reads_top_level_namespaced_events_only():
    events = list(eventor_client.iter_elements(response(event_xml())))

    assert len(events) == 1
    event_id, event = events[0]
    assert event_id == "42"
    assert eventor_client.text(event, "Name") == "Testløp"


def test_event_times_treats_schema_clock_as_local_time():
    """Keep Eventor clock values without offsets in Norway's timezone."""
    event = next(iter(eventor_client.iter_elements(response(event_xml()))))[1]

    start, end = dates.event_times(event)

    assert start.format("YYYY-MM-DDTHH:mm:ssZZ") == "2026-11-01T10:30:00+01:00"
    assert end.format("YYYY-MM-DDTHH:mm:ssZZ") == "2026-11-02T14:00:00+01:00"


@pytest.mark.parametrize("clock", ("", "<Clock>00:00:00</Clock>"))
@pytest.mark.parametrize(
    ("start_date", "finish_date", "google_end"),
    (
        ("2027-09-02", "2027-09-02", "2027-09-03"),
        ("2027-07-01", "2027-07-04", "2027-07-05"),
        # Norwegian clocks change on 2027-03-28.
        ("2027-03-27", "2027-03-28", "2027-03-29"),
    ),
)
def test_all_day_event_includes_its_last_day(
    clock, start_date, finish_date, google_end
):
    """Eventor gives the last day; Google expects the day after it."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    f"""\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>43</EventId>
    <Name>All-day event</Name>
    <StartDate><Date>{start_date}</Date>{clock}</StartDate>
    <FinishDate><Date>{finish_date}</Date>{clock}</FinishDate>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["start"] == {"date": start_date}
    assert packet["end"] == {"date": google_end}


@pytest.mark.parametrize(
    ("finish", "expected_end"),
    (
        ("", "2027-01-13T20:30:00+01:00"),
        (
            "<FinishDate><Date>2027-01-13</Date><Clock>18:30:00</Clock></FinishDate>",
            "2027-01-13T20:30:00+01:00",
        ),
        (
            "<FinishDate><Date>2027-01-13</Date><Clock>19:50:00</Clock></FinishDate>",
            "2027-01-13T19:50:00+01:00",
        ),
    ),
)
def test_timed_event_without_real_finish_lasts_two_hours(finish, expected_end):
    """Default a missing or repeated finish time, but keep a real one."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    f"""\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>44</EventId>
    <Name>Timed event</Name>
    <StartDate><Date>2027-01-13</Date><Clock>18:30:00</Clock></StartDate>
    {finish}
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["start"]["dateTime"] == "2027-01-13T18:30:00+01:00"
    assert packet["end"]["dateTime"] == expected_end


def test_missing_finish_date_defaults_to_one_day_all_day_event():
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>44</EventId>
    <Name>Single-day event</Name>
    <StartDate><Date>2026-11-01</Date></StartDate>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["start"] == {"date": "2026-11-01"}
    assert packet["end"] == {"date": "2026-11-02"}


def test_missing_location_and_optional_fields_are_omitted():
    """Omit optional Norwegian description fields when Eventor lacks them."""
    event = next(iter(eventor_client.iter_elements(response(event_xml()))))[1]

    packet = event_payload.make_packet(event, [])

    assert "location" not in packet
    assert "Arrangør:" not in packet["description"]
    assert "Påmeldingsfrist:" not in packet["description"]


def test_wgs84_location_is_a_rounded_google_maps_url():
    """Convert Eventor longitude/latitude to a meter-precision Maps URL."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>48</EventId>
    <Name>Map location</Name>
    <StartDate><Date>2026-12-13</Date></StartDate>
    <EventCenterPosition
      x="10.3468324596541"
      y="62.5782399894082"
      unit="WGS-84"/>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["location"] == (
        "https://www.google.com/maps/search/?api=1&query=62.57824%2C10.34683"
    )


@pytest.mark.parametrize(
    ("position_attributes", "expected_location"),
    (
        (
            'x="10.3468324596541" y="62.5782399894082" unit="UTM"',
            "10.3468324596541, 62.5782399894082, UTM",
        ),
        (
            'x="10.3468324596541" y="62.5782399894082"',
            "10.3468324596541, 62.5782399894082",
        ),
    ),
)
def test_non_wgs84_location_keeps_coordinate_text(
    position_attributes, expected_location
):
    """Avoid interpreting unknown coordinate units as latitude/longitude."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    f"""\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>49</EventId>
    <Name>Other coordinate unit</Name>
    <StartDate><Date>2026-12-13</Date></StartDate>
    <EventCenterPosition {position_attributes}/>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["location"] == expected_location


def test_missing_start_date_fails_clearly():
    """Report the event ID when date conversion lacks a start time."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event><EventId>45</EventId><Name>Invalid event</Name></Event>
</EventList>
"""
                )
            )
        )
    )[1]

    with pytest.raises(ValueError, match="45.*missing a start time"):
        dates.event_times(event)


def test_make_packet_contains_eventor_source_and_calendar_times():
    event = next(iter(eventor_client.iter_elements(response(event_xml()))))[1]

    packet = event_payload.make_packet(
        event, [("Entry form", "https://example.test/entry")]
    )

    assert packet["id"] == "42"
    assert packet["summary"] == "Testløp"
    assert packet["source"]["url"].endswith("/42")
    assert packet["extendedProperties"]["private"]["eventorEventId"] == "42"
    assert packet["start"]["dateTime"].startswith("2026-11-01T10:30:00+01:00")
    assert packet["end"]["dateTime"].startswith("2026-11-02T14:00:00+01:00")
    assert "https://example.test/entry" in packet["description"]


@pytest.mark.parametrize(
    ("status_id", "expected_summary"),
    (
        ("10", "[AVLYST] Testløp"),
        ("13", "[FLYTTET] Testløp"),
        ("5", "Testløp"),
        ("", "Testløp"),
    ),
)
def test_make_packet_prefixes_titles_for_cancelled_and_moved_events(
    status_id, expected_summary
):
    """Prefix cancelled/moved titles and leave other statuses unchanged."""
    status_element = (
        f"<EventStatusId>{status_id}</EventStatusId>" if status_id else ""
    )
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    f"""\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>52</EventId>
    <Name>Testløp</Name>
    {status_element}
    <StartDate><Date>2026-11-01</Date></StartDate>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["summary"] == expected_summary


def test_make_packet_omits_deadline_and_keeps_organizer_and_links():
    """Omit entry deadlines while retaining organizer names and plain links."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>46</EventId>
    <Name>Testløp</Name>
    <StartDate><Date>2026-12-13</Date></StartDate>
    <FinishDate><Date>2026-12-14</Date></FinishDate>
    <Organiser><Name>Skien OK</Name></Organiser>
    <EventStatus><Name>Confirmed</Name></EventStatus>
    <ContactData><Address street="Testveien"/></ContactData>
    <EntryBreak>
      <ValidFromDate><Date>2026-12-14</Date></ValidFromDate>
      <ValidToDate><Date>2026-12-15</Date><Clock>20:00:00</Clock></ValidToDate>
    </EntryBreak>
    <EntryBreak>
      <ValidFromDate><Date>2026-11-01</Date></ValidFromDate>
      <ValidToDate><Date>2026-12-13</Date><Clock>20:00:00</Clock></ValidToDate>
    </EntryBreak>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(
        event, [("Påmelding", "https://example.test/entry")]
    )

    assert packet["description"] == (
        "Arrangør: Skien OK\n\n"
        "Arrangementslenke: https://eventor.orientering.no/Events/Show/46\n\n"
        "Påmelding: https://example.test/entry"
    )
    assert "<a" not in packet["description"]
    assert "Confirmed" not in packet["description"]
    assert "Testveien" not in packet["description"]


def test_make_packet_never_includes_entry_break_dates():
    """Do not place any entry-period dates in a calendar description."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>47</EventId>
    <Name>Date-only deadline</Name>
    <StartDate><Date>2026-12-13</Date></StartDate>
    <EntryBreak><ValidToDate><Date>2026-12-13</Date></ValidToDate></EntryBreak>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert "Påmeldingsfrist:" not in packet["description"]
    assert "2026-12-13" not in packet["description"]


def test_organizer_ids_are_resolved_and_joined_in_norwegian_order():
    """Resolve multiple list-response organizer IDs as a Norwegian name list."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>24470</EventId>
    <Name>Multi-organizer event</Name>
    <StartDate><Date>2026-11-01</Date></StartDate>
    <Organiser>
      <OrganisationId>26</OrganisationId>
      <OrganisationId>201</OrganisationId>
      <OrganisationId>328</OrganisationId>
    </Organiser>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(
        event,
        [],
        {"26": "Asker Skiklubb", "201": "Lierbygda OL", "328": "Stokke IL"},
    )

    assert packet["description"].startswith(
        "Arrangør: Asker Skiklubb, Lierbygda OL og Stokke IL\n\n"
    )
    assert "Påmeldingsfrist:" not in packet["description"]


def test_organizer_names_are_extracted_from_full_event_response():
    """Extract direct nested organization names without country names."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(
                    """\
<EventList xmlns="urn:eventor">
  <Event>
    <EventId>51</EventId>
    <Name>Detailed event</Name>
    <StartDate><Date>2026-11-01</Date></StartDate>
    <Organiser>
      <Organisation>
        <OrganisationId>201</OrganisationId>
        <Name>Lierbygda OL</Name>
        <Country><Name>Norge</Name></Country>
      </Organisation>
      <Organisation>
        <OrganisationId>26</OrganisationId>
        <Name>Asker Skiklubb</Name>
        <Country><Name>Norge</Name></Country>
      </Organisation>
    </Organiser>
  </Event>
</EventList>
"""
                )
            )
        )
    )[1]

    packet = event_payload.make_packet(event, [])

    assert packet["description"].startswith(
        "Arrangør: Lierbygda OL og Asker Skiklubb\n\n"
    )


@pytest.mark.parametrize(
    ("finish_date", "is_too_long"),
    (("2026-11-08", False), ("2026-11-09", True)),
)
def test_duration_limit_boundary(finish_date, is_too_long):
    """Use normalized event dates when checking duration limits."""
    event = next(
        iter(
            eventor_client.iter_elements(
                response(event_xml(finish_date=finish_date))
            )
        )
    )[1]
    start, end = dates.event_times(event)

    assert ((end - start).days > config.MAX_EVENT_DURATION_DAYS) is is_too_long


def test_query_configuration_covers_requested_event_sources():
    assert config.EVENTOR_EVENT_QUERIES == (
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


def test_calendar_alignment_updates_matching_and_creates_new_event():
    """Update matching Eventor Events and delete stale managed Calendar Events."""
    calls = []

    class Events:
        def insert(self, **kwargs):
            calls.append(("upload", kwargs))
            return self

        def update(self, **kwargs):
            calls.append(("update", kwargs))
            return self

        def delete(self, **kwargs):
            calls.append(("delete", kwargs))
            return self

        def execute(self):
            return {}

    service = SimpleNamespace(events=lambda: Events())
    existing = {
        "id": "42",
        "source": {"url": config.EVENTOR_EVENT_URL.format("42")},
        "extendedProperties": {
            "private": {config.EVENTOR_EVENT_ID_PROPERTY: "42"}
        },
        "summary": "Old name",
        "start": {"date": "2026-11-01"},
        "status": "confirmed",
    }
    new = {
        "id": "42",
        "source": {"url": config.EVENTOR_EVENT_URL.format("42")},
        "summary": "New name",
        "start": {"date": "2026-11-01"},
        "end": {"date": "2026-11-02"},
        "description": "",
    }
    calendar_events = {
        "id": "99",
        "source": {"url": config.EVENTOR_EVENT_URL.format("99")},
        "extendedProperties": {
            "private": {config.EVENTOR_EVENT_ID_PROPERTY: "99"}
        },
        "summary": "Removed",
        "start": {"date": "2026-11-03"},
        "status": "confirmed",
    }

    application.align_calendar_with_eventor(
        logging.getLogger("test-event-workflow"),
        service,
        [new],
        [existing, calendar_events],
    )

    assert [call[0] for call in calls] == ["update", "delete"]


def test_post_event_propagates_calendar_failures_without_email_side_effect():
    """Propagate Calendar failures when posting through the application."""
    class FailingEvents:
        def insert(self, **kwargs):
            raise RuntimeError("calendar unavailable")

    service = SimpleNamespace(events=lambda: FailingEvents())
    event = {
        "id": "42",
        "summary": "Testløp",
        "start": {"date": "2026-11-01"},
    }

    with pytest.raises(RuntimeError, match="calendar unavailable"):
        application.post_event(
            logging.getLogger("test-event-workflow"), service, event
        )
