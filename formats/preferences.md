---
file: preferences.txt
line: scope text
view: all
---
# preferences.txt — standing rules and wishes

One rule per line, prefixed with the file(s) it concerns (`*` = all):

    [FILE,...] RULE

```
[agenda] Run every other day if possible, but always at least one rest day in between.
[agenda] No appointments before 09:00 on weekends.
[finance] Budget food: 400 EUR per month.
[agenda,todo] Keep Friday afternoon free.
```

- Rules guide how you edit and what you point out. They never block an explicit request: do it, then mention the conflict.
- Add or change a rule only when the user states a lasting wish ("always", "from now on", "never").
- Rules with `[FILE]` are given to you whenever FILE is edited; `[*]` rules always.
