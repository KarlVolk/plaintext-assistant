---
file: recurring.txt
line: days [timespan] text
view: all
check: tag every:weeks
check: tag from:date
check: tag until:date
check: every: needs from:
---
# recurring.txt — repeating appointments and routines

One rule per line. Code writes each rule's single lines into agenda.txt, through the end of next week:

    DAYS [START[-END]] TEXT [every:Nw from:DATE] [until:DATE]

```
Mo-Fr 12:00-12:45 Lunch
Mo,Th 07:00-07:45 Run
Tu 08:30 Physiotherapy until:2026-12-15
We 19:30 Choir every:2w from:2026-10-14
```

- DAYS: one weekday, a range `Mo-Fr` or a list `Mo,Th`. Every day is `Mo-Su`.
- `every:2w` = every second week, counted from `from:` (the first date; required with `every:`).
  `from:` and `until:` limit the rule.
- Never write a rule's lines into agenda.txt yourself; code does it when a rule is added or changed.
- To change all future occurrences, replace the rule. To cancel or move one occurrence, edit its line in agenda.txt.
- A line that would overlap a timed appointment is skipped; tell the user which.
