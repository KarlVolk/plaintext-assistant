---
file: todo.txt
line: "x" done=date created=date text | [prio] created=date text
view: no done
check: done >= created
panel: Tasks: no done, by prio due, top 5, show prio text due, ticked done in today
---
# todo.txt — tasks and lists (shopping, packing, ...)

The todo.txt convention, one task per line:

    [x DONE_DATE] [(PRIO)] [CREATED_DATE] TEXT [+project] [@context] [due:DATE]

```
(A) 2026-10-05 Send tax return +taxes due:2026-10-31
2026-10-06 Fix bike light @home
2026-10-08 Buy milk +shopping
x 2026-10-08 2026-10-01 Call Jack back @phone
```

- Priority `(A)` highest to `(C)`; omit for normal tasks.
- Completing: prefix `x ` and today's date, drop the priority. Do not delete done tasks.
- A list is the open tasks sharing a `+project` tag.
- New tasks go at the end of the file with today as CREATED_DATE.
