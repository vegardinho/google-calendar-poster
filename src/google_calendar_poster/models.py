from typing import NotRequired, TypedDict


class EventQuery(TypedDict):
    name: str
    classificationIds: str
    organisationIds: NotRequired[str]


class CalendarDate(TypedDict):
    date: NotRequired[str]
    dateTime: NotRequired[str]
    timeZone: NotRequired[str]


class CalendarSource(TypedDict):
    title: str
    url: str


class CalendarExtendedProperties(TypedDict):
    private: dict[str, str]


class CalendarEvent(TypedDict):
    id: str
    summary: str
    source: CalendarSource
    extendedProperties: NotRequired[CalendarExtendedProperties]
    description: str
    start: CalendarDate
    end: CalendarDate
    location: NotRequired[str]
    # Internal marker, removed by the Calendar Mirror before anything is written.
    documentsUnavailable: NotRequired[bool]
