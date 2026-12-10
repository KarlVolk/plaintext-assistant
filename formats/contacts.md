---
file: contacts.txt
line: name [text]
sort: name
view: all
check: unique name
panel: Birthdays: bday yearly in 0d..+7d, by bday, show name bday
---
# contacts.txt — people: phone, mail, birthdays

One person per line, sorted by name. The name ends with a colon:

    NAME: [tel:...] [mail:...] [bday:DATE] [TEXT]

```
Anna Berg: tel:+491701234567 bday:1994-10-10 sister
Jack Miller: mail:jack@example.com colleague, project Nordwind
Max Mayer: neighbor
```

- `bday:` may omit the year: `bday:--10-10`.
- Update a person's line in place; never add a second line for the same person.
- Upcoming birthdays can be added to agenda.txt as all-day entries when asked.
