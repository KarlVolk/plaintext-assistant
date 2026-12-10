---
file: agenda.txt
line: span wd [timespan] text
sort: span timespan
view: span in -7d..+30d
check: wd = weekday(span)
panel: Appointments: span in now..+1d, show timespan text where
---
# agenda.txt — the calendar: appointments, events and activities, upcoming and past

One appointment per line, sorted by date and time:

    DATE WD [START[-END]] TEXT

```
2026-10-07 We 14:30-16:00 Meeting with Jack
2026-10-08 Th 09:00 Dentist where:MainSt.12
2026-10-10 Sa Anna's birthday
2026-10-20..2026-10-24 Tu-Sa Vacation Denmark
```

- No time = all-day. Only a start time = open end.
- Multi-day: `DATE..DATE WD-WD TEXT`, sorted by the first date.
- Repeating appointments and routines (meetings, therapy, lunch, sport) are rules in recurring.txt;
  code writes their single lines here. Edit such a line here only to cancel or move that one occurrence.
- Past lines stay; do not delete them.
- What was done is added afterwards like an appointment (`08:00 Swimming`). If it is already
  there at that time, add nothing and say so (note).
- When adding, report overlaps with existing entries on the same day.
