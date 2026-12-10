---
file: notes.txt
record: "##" date text
view: headers
---
# notes.txt — free-form notes: thoughts and descriptions, more than a bare "did X at 8:00"

The one multi-line format. Each note starts with a header line, its body runs until the next header:

    ## DATE TITLE [#tag ...]
    body text

```
## 2026-10-07 Meeting with Jack #work
Jack takes over the proposal until Friday.
Open question: budget for Q1.

## 2026-10-08 Book tip #reading
"The Magic Mountain", recommended by Anna.
```

- New notes are appended at the end, dated today.
- What happened, with no more to say about it, is a past agenda line, not a note.
- Edit a note only in its body; keep the header unless asked to retitle.
- Separate notes with one blank line.
- Follow-up actions found in a note belong in todo.txt, appointments in agenda.txt; offer to add them.
