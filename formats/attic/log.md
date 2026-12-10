---
file: log.txt
line: date kind=word qty+ [text]
sort: date
view: date in -14d..0d
warn: known kind
---
# log.txt — measurements: sport, body, habits

What was done or measured, with at least one value, one line each, sorted by date:

    DATE KIND VALUE [VALUE ...] [TEXT]

```
2026-10-05 run 8.2km 45min easy
2026-10-06 weight 74.3kg
2026-10-07 run 5km 24min intervals
2026-10-07 sleep 6.5h
```

- KIND is one lowercase word.
- VALUEs are a number glued to its unit (`8.2km`, `45min`, `74.3kg`).
- Log what happened, not plans; plans go in agenda.txt or todo.txt.
- Events, thoughts and impressions without a value are a journal entry in notes.txt, not a log line.
- When logging, check the matching rules in preferences.txt and say if one is broken (e.g. no rest day).
