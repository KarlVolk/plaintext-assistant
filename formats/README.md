# Format definitions

Each `<name>.md` here defines one data file. It has two parts:

1. A **preamble** between `---` lines, read by code: grammar, sort order, default view, checks.
   It is stripped before the definition is injected into the model's prompt.
2. The **prose** below it, injected verbatim: grammar for humans, example, editing rules.

`common.md` has no preamble and is always injected. This README is never injected.
A new file type is a new `.md` here; no code changes. The one exception is `recurring.md`: its
rules are written out into agenda.txt by `pa/recur.py`.

## Preamble

Not YAML: each line is `key: rest of line`. `check:`, `warn:` and `panel:` may repeat.

| Key | Meaning |
|---|---|
| `file` | data file name |
| `line` | grammar of one entry (one line) |
| `record` | grammar of a record's header line; following lines up to the next header are its body |
| `sort` | fields `add` sorts by; absent = append order |
| `view` | default view loaded with the file |
| `sum` | `FIELD by FIELD`: totals over the view, computed by code |
| `check` | must hold, or the edit is rejected |
| `warn` | edit goes through, the model is told |
| `panel` | how the file appears on the dashboard, see below |

### Grammar

Tokens are separated by single spaces; `text` takes the rest of the line.

| Type | Matches |
|---|---|
| `date` | `2026-10-07` |
| `span` | `date` or `date..date` |
| `wd` | `Mo Tu We Th Fr Sa Su`, or a range `Tu-Sa` |
| `days` | weekdays, ranges and lists: `Mo`, `Mo-Fr`, `Mo,Th`, `Mo-We,Sa` |
| `time` | `14:30` |
| `timespan` | `time` or `time-time` |
| `amount` | signed, two decimals: `+2850.00`, `-12.50` |
| `prio` | `(A)` to `(C)` |
| `word` | one lowercase token (letters, digits, `-`) |
| `qty` | number glued to a unit: `8.2km`, `45min` |
| `weeks` | a number of weeks: `2w` |
| `name` | one or more words ending in `:` |
| `scope` | `[finance]`, `[agenda,todo]`, `[*]` |
| `text` | rest of the line, non-empty; `key:value`, `+project`, `@context`, `#tag` tokens inside are tags |
| `"x"` | the literal token `x` |

- `[a]` optional, `a*` zero or more, `a+` one or more, `form | form` alternative line forms.
- `label=type` names a field; otherwise the field is named after its type.

### Views and checks

- `view: all` · `view: FIELD in -7d..+30d` (relative to today; either end may be left open: `..+3d`) ·
  `view: FIELD in today` · `view: FIELD in month` (current month) · `view: no FIELD` / `has FIELD` (lines without / with that
  field) · `view: headers` (record header lines only).
- FIELD is a field of the grammar or a `key:value` tag in the text (`due`, `bday`).
- `FIELD yearly in …` matches a date by day and month (`bday:1994-10-10`, `bday:--10-10`).
- A window starting at `now` leaves out what is already over today: by its end time; with only a start
  time, once a later entry that day has started.
- The `range` command filters on an entry's first `date` or `span` field.
- `check: wd = weekday(span)` · `check: done >= created` (dates) · `check: unique FIELD` · `warn: known FIELD` (value not yet used in the file).
- `check: tag KEY:TYPE` (a `KEY:` tag in the text must hold a TYPE) · `check: KEY: needs OTHER:` (a line
  with a `KEY:` tag must have an `OTHER:` tag too).

### Panels

`panel: TITLE: VIEW[, by FIELD ...][, top N], show FIELD ...[, ticked VIEW]` puts a file on the dashboard
(`pa dash`). config.toml's `dashboard` lists the files whose panels appear,
in order.

```
panel: Appointments: span in now..+1d, show timespan text where
panel: Tasks: no done, by prio due, top 5, show prio text due, ticked done in today
```

- VIEW selects (the view language above), `by` orders (entries without the field last), `top`
  keeps the first N: relevance is an order and a cut, not a boolean filter.
- `show` names the columns. Dates read relative to today (today, tomorrow, Fr); `text` loses its
  tags (`+p @c key:value`), so a tag worth seeing is shown as its own column.
- A panel that filters on a date it does not show is grouped under that date (Today, Tomorrow, We 10-14).
- `ticked` makes the panel a checklist: its entries marked `-`, and after the cut the ticked VIEW's
  entries marked `✓`, their text only, dimmed and struck through.
- A panel with nothing to show is left out.
- Attention, in six levels: running (an appointment, blue) and overdue (a shown date that is past,
  orange), then in falling brightness today (the next appointment, with a countdown; a shown date
  that is today), normal, later (another day's group) and done (ticked).
- An appointment with only a start time lasts until the next one that day starts; that end is
  shown faint, an assumption rather than an entry. The day's last such appointment stays open.
