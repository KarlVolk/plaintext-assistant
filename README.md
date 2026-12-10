# plaintext-assistant

A personal assistant run by a small local LLM. It keeps your calendar, tasks, notes, finances
and contacts in plain text files, one entry per line, and changes them only through a few
validated commands. Every change is a git commit in your data directory.

<img src="docs/screenshot.png" width="380" alt="The chat: the dashboard, an answer, the next message being typed">

## Requirements

- [uv](https://docs.astral.sh/uv/), Python 3.12+, git
- An OpenAI-compatible chat endpoint. Works well: Qwen4-35B-A3B (4-bit) with tool calls and
  reasoning.
- Optional, for speaking to the chat: an OpenAI-compatible transcription endpoint and PipeWire.

## How it works

1. **Request**: a message, e.g. "Move the dentist to Friday".
2. **Routing**: one call without reasoning answers true or false per file and whether the message
   continues the conversation. Files with P(true) > 0.5 are loaded: their format definition and
   default view.
3. **ReAct loop**: the model calls tools and reads their results, at most 10 steps, until it
   replies.
4. **Commit**: the changed files are committed to the data repo.

The tools the model sees:

- `view`: a file's default view, or all of it
- `range`: entries between two dates
- `grep`: entries matching a regex, in one file or all
- `add`: add lines; code sorts and validates them
- `replace`: replace a line, addressed by its exact text
- `delete`: delete a line
- `date`: a date's weekday and distance from today, or the days between two dates
- `reply`: the answer, in parts: `changed`, `answer`, `note` or `question`

Each file type is defined in `formats/<name>.md`: grammar, sort order, default view, checks and
dashboard panel for the code, a few lines of rules for the model. A new file type is a new
definition (`formats/README.md`).

## Quickstart

```bash
git clone https://github.com/KarlVolk/plaintext-assistant && cd plaintext-assistant
uv run python -m pa init --demo     # config.toml from config.example.toml, a data dir with example data
# edit config.toml: the data dir (default ~/plaintext), the LLM endpoint and model
uv run python -m pa                 # the chat: the dashboard with an input line
```

```bash
uv run python -m pa dash                     # the dashboard alone
uv run python -m pa "Bought milk"            # one message
uv run python -m pa cmd "view agenda"        # the commands by hand
uv run pytest                                # tests
```

## License

MIT
