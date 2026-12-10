"""The command language the model writes: bash-like, one command per line.

    view FILE [all]            default view, or the whole file
    range FILE FROM TO         entries in a date window (dates, today, -7d, +2w)
    grep FILE PATTERN          entries matching a regex, case-insensitive; FILE `*`: all files
    add FILE LINE              add a line; `add FILE <<EOF` ... `EOF` for several
    replace FILE OLD NEW       OLD and NEW quoted; or `replace FILE OLD <<EOF` NEW `EOF`
    delete FILE OLD            OLD is the line's exact text
    date EXPR [EXPR]           a date's weekday and distance from today, or the days between two
    reply STATUS TEXT          one part of the answer to the user; replies end the request

Execution stops at the first error. Replies count only on their own, as the whole script (one
line per part) or the only tool call, so the model has seen what its commands did before it answers. Each edit command is atomic. An edit of recurring.txt
brings agenda.txt up to date with it, and the output says what that changed.

Given the files the model has the definitions of (`loaded`), a command on another file loads
it: a read runs, an edit is refused, so nothing is written before the model has seen the format.
"""

import json
import re
import shlex

from pa import dates, recur
from pa.store import Rejected, Store

READS = {"view", "range", "grep"}
EDITS = {"add", "replace", "delete"}
NAMES = READS | EDITS | {"date", "reply"}
STATUSES = ("changed", "answer", "note", "question")
ALONE = "not sent: reply comes on its own, after you have seen the output of your commands"
PARTS = f"usage: reply with parts, each a status ({', '.join(STATUSES)}) and its text"
FLAGS = re.compile(r"^(-[a-zA-Z]+\s+)+")  # bash habit (grep -n PATTERN): flags are dropped, grep is always -i


def parse(script: str) -> list[tuple[str, list[str]]]:
    """Split a script into (command line, heredoc lines) pairs."""
    out, lines = [], iter(script.splitlines())
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        head, sep, tag = line.partition("<<")
        if sep and tag.strip().strip("'\"").isidentifier():
            tag = tag.strip().strip("'\"")
            body = []
            for body_line in lines:
                if body_line.strip() == tag:
                    break
                body.append(body_line)
            out.append((head.strip(), body))
        else:
            out.append((line.strip(), []))
    return out


def unquote(s: str) -> str:
    s = s.strip()
    return s[1:-1] if len(s) > 1 and s[0] == s[-1] and s[0] in "'\"" else s


def reply(status: str, text: str) -> tuple[str, str]:
    """A reply's status and text, checked."""
    if status not in STATUSES:
        raise Rejected(f"usage: reply STATUS TEXT; STATUS is one of {', '.join(STATUSES)}")
    if not text.strip():
        raise Rejected("usage: reply STATUS TEXT; the text is missing")
    return status, text.strip()


def reply_line(line: str, body: list[str]) -> tuple[str, str]:
    """`reply STATUS TEXT`, or `reply STATUS <<EOF` with the text as heredoc lines."""
    status, _, text = line.partition(" ")[2].strip().partition(" ")
    return reply(status, "\n".join(body) or unquote(text))


def replied(script: str) -> list[tuple[str, str]] | None:
    """The answer's parts (status, text) if the script is nothing but reply lines; None if it is
    not. A malformed reply line is Rejected."""
    commands = parse(script)
    if not commands or any(line.partition(" ")[0] != "reply" for line, _ in commands):
        return None
    return [reply_line(line, body) for line, body in commands]


def replied_call(calls: list[dict]) -> list[tuple[str, str]] | None:
    """The same for tool calls: the parts if the only call is reply, else None; Rejected if malformed."""
    if len(calls) != 1 or calls[0]["function"]["name"] != "reply":
        return None
    try:
        arguments = calls[0]["function"].get("arguments") or "{}"
        parts = (arguments if isinstance(arguments, dict) else json.loads(arguments))["parts"]
        return [reply(str(p["status"]), str(p["text"])) for p in parts] or None
    except (ValueError, KeyError, TypeError) as e:
        raise Rejected(PARTS) from e


def execute(store: Store, line: str, body: list[str], loaded: list[str] | None = None) -> str:
    cmd, _, rest = line.partition(" ")
    if cmd == "reply":  # replies alone never get here (replied)
        raise Rejected(ALONE)
    if cmd not in NAMES:
        raise Rejected(f"unknown command {cmd}; commands: {', '.join(sorted(NAMES))}")
    if cmd == "date":
        return dates.describe([unquote(e) for e in rest.split()])
    name, _, arg = rest.strip().partition(" ")
    if cmd == "grep" and name != "*" and name.removesuffix(".txt") not in store.formats:  # bash order: grep PATTERN FILE
        arg, _, name = rest.strip().rpartition(" ")
    if cmd == "grep" and name == "*":  # lines only, so no definitions load
        return store.grep(unquote(FLAGS.sub("", arg.strip())))
    f = store.file(name)
    if loaded is not None and f.fmt.name not in loaded:
        loaded.append(f.fmt.name)
        if cmd in EDITS:
            raise Rejected(f"{f.fmt.file} was not loaded; its definition follows. Check your line against it, then retry.")
    match cmd:
        case "view":
            return f.view("all" if arg.strip() == "all" else None)
        case "range":
            args = arg.split()
            if len(args) != 2:
                raise Rejected("usage: range FILE FROM TO")
            return f.range(*args)
        case "grep":
            return f.grep(unquote(FLAGS.sub("", arg.strip())))
        case "add":
            new = body or [unquote(arg)]
            return report(f"added {len(new)} line(s)", f.add(new))
        case "replace":
            args = shlex.split(arg)
            if body and len(args) == 1 and len(body) == 1:
                args.append(body[0])
            if len(args) != 2:
                raise Rejected("usage: replace FILE OLD NEW (OLD and NEW quoted), or replace FILE OLD <<EOF")
            return report("replaced", f.replace(*args))
        case "delete":
            return f"deleted:\n{f.delete(unquote(arg))}"


def report(done: str, warnings: list[str]) -> str:
    return "\n".join([done, *(f"warning: {w}" for w in warnings)])


def step(store: Store, line: str, body: list[str], loaded: list[str] | None) -> tuple[str, bool]:
    """Run one command: its output, and whether it edited. An edit of recurring.txt brings the
    agenda up to date with it."""
    result = execute(store, line, body, loaded)
    cmd, _, rest = line.partition(" ")
    if cmd not in EDITS:
        return result, False
    if rest.split(" ", 1)[0].removesuffix(".txt") == "recurring" and (filled := recur.sync(store)):
        result += "\nagenda.txt, from recurring.txt:\n" + "\n".join(filled)
    return result, True


def run(store: Store, script: str, loaded: list[str] | None = None) -> tuple[str, bool]:
    """Run a script. Returns the transcript and whether anything was edited. Files the script
    loads are appended to `loaded`."""
    out, edited = [], False
    for line, body in parse(script):
        try:
            result, changed = step(store, line, body, loaded)
        except (Rejected, ValueError) as e:
            out.append(f"$ {line}\nerror: {e}\n(stopped; later commands not run)")
            break
        edited |= changed
        out.append(f"$ {line}\n{result}")
    return "\n\n".join(out), edited


# The same commands as tools (config.toml [llm] tools): one JSON-schema function per command.

def tools(names: list[str]) -> list[dict]:
    """The tool definitions for files `names`."""
    file = {"type": "string", "enum": names}

    def fn(name, description, properties, required):
        return {"type": "function", "function": {"name": name, "description": description, "parameters": {
            "type": "object", "properties": properties, "required": required}}}
    return [
        fn("view", "The file's default view; all: the whole file.", {"file": file, "all": {"type": "boolean"}}, ["file"]),
        fn("range", "Entries between two dates (YYYY-MM-DD, today, -7d, +2w).",
           {"file": file, "from": {"type": "string"}, "to": {"type": "string"}}, ["file", "from", "to"]),
        fn("grep", "Entries matching a regex, case-insensitive; file * searches all files.",
           {"file": {"type": "string", "enum": [*names, "*"]}, "pattern": {"type": "string"}}, ["file", "pattern"]),
        fn("add", "Add lines to a file.", {"file": file, "lines": {"type": "array", "items": {"type": "string"}}}, ["file", "lines"]),
        fn("replace", "Replace one line.", {"file": file, "old": {"type": "string"}, "new": {"type": "string"}}, ["file", "old", "new"]),
        fn("delete", "Delete one line (a note's header line deletes the note).", {"file": file, "old": {"type": "string"}}, ["file", "old"]),
        fn("date", "A date's weekday and distance from today; with until: the days between the two dates.",
           {"date": {"type": "string"}, "until": {"type": "string"}}, ["date"]),
        fn("reply", "Your answer to the user, one part per part of it; ends the request. Only as the only call.",
           {"parts": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {
               "status": {"type": "string", "enum": list(STATUSES)}, "text": {"type": "string"}}, "required": ["status", "text"]}}},
           ["parts"]),
    ]


def command(name: str, args: dict) -> tuple[str, list[str]]:
    """A tool call as a command line and its heredoc lines; a reply among other calls is refused."""
    match name:
        case "view":
            return f"view {args['file']}" + (" all" if args.get("all") else ""), []
        case "range":
            return f"range {args['file']} {args['from']} {args['to']}", []
        case "grep":
            return f"grep {args['file']} {args['pattern']}", []
        case "add":
            lines = args["lines"] if isinstance(args["lines"], list) else [args["lines"]]
            return f"add {args['file']}", [str(l) for l in lines]
        case "replace":
            return f"replace {args['file']} {shlex.quote(args['old'])}", [args["new"]]
        case "delete":
            return f"delete {args['file']} {args['old']}", []
        case "date":
            return f"date {args['date']}" + (f" {args['until']}" if args.get("until") else ""), []
        case "reply":
            raise Rejected(ALONE)
    raise Rejected(f"unknown tool {name}; tools: {', '.join(sorted(NAMES))}")


def run_calls(store: Store, calls: list[dict], loaded: list[str] | None = None) -> tuple[list[str], str, bool]:
    """Run tool calls (OpenAI format) in order, as run does a script: each call's output, the
    transcript (as run writes it), and whether anything was edited. After an error the rest
    are not run."""
    outputs, transcript, edited = [], [], False
    for c in calls:
        if outputs and outputs[-1].startswith("error: "):
            outputs.append("not run: an earlier call failed")
            continue
        name, arguments = c["function"]["name"], c["function"].get("arguments") or "{}"
        line = f"{name} {arguments}"  # until it parses
        try:
            args = arguments if isinstance(arguments, dict) else json.loads(arguments)
            line, body = command(name, args)
            result, changed = step(store, line, body, loaded)
        except (Rejected, ValueError, KeyError, TypeError, AttributeError) as e:
            result, changed = f"error: {e}", False
        edited |= changed
        outputs.append(result)
        transcript.append(f"$ {line}\n{result}")
    return outputs, "\n\n".join(transcript), edited
