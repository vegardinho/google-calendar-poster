# Google Calendar Poster

The vocabulary used to describe how Eventor events are represented in Google Calendar.

## Language

**Calendar Mirror**:
The operation of making managed **Calendar Events** reflect the current state of their **Eventor Events**, with Eventor as the authority.
_Avoid_: Calendar Alignment, align, synchronization, sync, publish

**Eventor Event**:
An event record sourced from the Norwegian Eventor API and identified by its Eventor event ID.

**Calendar Event**:
A Google Calendar entry within the configured calendar.

**Managed Calendar Event**:
A **Calendar Event** that Google Calendar Poster creates or adopts to represent an **Eventor Event**.

**Stale Calendar Event**:
A **Managed Calendar Event** whose **Eventor Event** is absent or no longer eligible to appear in the Calendar. A **Calendar Event** that started on or before the first day fetched from Eventor is never stale.

**Cancelled Eventor Event**:
A **Eventor Event** that remains visible in Eventor with cancelled status and is represented in Google Calendar with an `[AVLYST]` title prefix.

**Moved Eventor Event**:
A **Eventor Event** that remains visible in Eventor with moved status and is represented in Google Calendar with an `[FLYTTET]` title prefix.
