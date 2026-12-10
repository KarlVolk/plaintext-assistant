"""The agent loop: route a message to files, then let the model run commands until it answers.

A conversation stays open across messages, so the model can ask and be answered, until routing
finds a message unrelated or the context is full; the files are the long-term memory.

The model answers with reply (a command, or a tool): one part per part of its answer, each with a
status: `changed` (a change confirmed; a screen shows the change, not this), `answer` (what was asked
for), `note` (something important to know) or `question`. The status decides where a screen shows
the part. A `changed` part with no change made is a note: it claims what did not happen.
"""

import datetime as dt
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from pa import prompt
from pa.commands import NAMES, replied, replied_call, run, run_calls, tools
from pa.config import LLM
from pa.llm import message, yes_no
from pa.store import Rejected, Store

FENCE = re.compile(r"```([^\n]*)\n?(.*?)(?:```|\Z)", re.S)
BARE_REPLY = re.compile(r"^`*(reply .*?)`*\s*\Z", re.S | re.M)  # a reply line outside a block, to the end
SHELL = {"sh", "bash", "shell"}
MAX_STEPS = 10
NO_REPLY = "Nothing was sent to the user. Answer with `reply STATUS TEXT` lines, on their own."
ROUTE_THRESHOLD = 0.5  # P(true) above which a file loads, and a message starts a new conversation
CONTEXT_LIMIT = 12000  # tokens; a conversation past this starts fresh (the preset has 32768)


@dataclass
class Conversation:
    """An open conversation: the files loaded into it and every message so far. Each message of
    the user continues it, unless routing finds the message unrelated or the context is full."""

    files: list[str] = field(default_factory=list)
    messages: list[dict] = field(default_factory=list)  # as sent and received
    exchanges: list[tuple[str, str]] = field(default_factory=list)  # (message, "status: text"), shown to routing
    routing: list[list[dict]] = field(default_factory=list)  # every routing call and its reply, for the log
    size: int = 0  # tokens in context after the last call
    started: dt.datetime = field(default_factory=dt.datetime.now)


@dataclass
class Turn:
    """What one message did; the benchmark reads the counters."""

    parts: list[tuple[str, str]] = field(default_factory=list)  # the answer: (status, text) each
    files: list[str] = field(default_factory=list)  # routed for this message
    transcripts: list[str] = field(default_factory=list)
    calls: int = 0
    tokens: int = 0
    errors: int = 0
    edited: bool = False
    conversation: Conversation = field(default_factory=Conversation)

    @property
    def answer(self) -> str:
        """The answer's text, all parts."""
        return " ".join(text for _, text in self.parts)


def scripts(reply: str) -> list[str]:
    """Command blocks in a reply. Lenient on what a small model gets wrong: an unclosed fence,
    or the first command on the fence line itself (```delete agenda ...). A bare fence counts
    only if it starts with a command; models also use it to quote file lines in an answer. Without
    a block, a reply line counts on its own (`reply ok …`, also in backticks)."""
    out = []
    for info, body in FENCE.findall(reply):
        info = info.strip()
        if info in SHELL or (not info and body.split()[:1] and body.split()[0] in NAMES):
            out.append(body)
        elif info and info.split()[0] in NAMES:
            out.append(info + (" " if " " not in info else "\n") + body)
    if not out and (m := BARE_REPLY.search(reply)):
        out.append(m[1])
    return [s for s in out if s.strip()]


def checked(parts: list[tuple[str, str]], edited: bool) -> list[tuple[str, str]]:
    """The parts as shown: `changed` without a change made is a note, since it claims what did not happen."""
    return [("note" if status == "changed" and not edited else status, text) for status, text in parts]


def route(store: Store, llm: LLM, text: str, conv: Conversation | None, turn: Turn) -> tuple[bool, list[str], list[dict]]:
    """Decide whether the message starts a new conversation, and pick the files it needs: the
    model answers true or false for `continues` and for each file, without thinking, and code
    loads each file whose P(true) is above ROUTE_THRESHOLD (~0.7 s against ~6 s with thinking).
    Asked as `continues` rather than `new`: P(new) put most unrelated messages below 0.5, while
    P(continues) separated them at 0.5 in a benchmark. The model sees each file's
    description and the first lines of its default view, and the conversation so far."""
    names = list(store.formats)
    in_conv = conv is not None  # without a conversation the message is new; the model is not asked
    messages = [
        {"role": "system", "content": prompt.ROUTE.format(continues=prompt.ROUTE_CONTINUES if in_conv else "", menu=prompt.menu(store, peek=12))},
        {"role": "user", "content": prompt.routed(conv.exchanges if conv else [], text)},
    ]
    p, tokens = yes_no(llm, messages, (["continues"] if in_conv else []) + names)
    turn.calls, turn.tokens = turn.calls + 1, turn.tokens + tokens
    files = [n for n in names if p[n] > ROUTE_THRESHOLD]
    reply = json.dumps({k: round(v, 3) for k, v in p.items()})  # P(true), for the log
    return not in_conv or 1 - p["continues"] > ROUTE_THRESHOLD, files, [*messages, {"role": "assistant", "content": reply}]


def respond(store: Store, llm: LLM, text: str, conv: Conversation | None = None,
            show: Callable[[str], None] = lambda line: None) -> Turn:
    """Answer one message, continuing `conv` if given. `show` gets progress as it happens: whether
    the conversation continues and its files, then each command run and each error."""
    turn = Turn()
    new, turn.files, routing = route(store, llm, text, conv, turn)
    if conv is None or new or conv.size > CONTEXT_LIMIT:
        mode = "new" + (", context full" if conv and not new else "")
        conv = Conversation(files=turn.files, messages=[
            {"role": "system", "content": prompt.system(store, turn.files, llm.language, llm.tools)},
            {"role": "user", "content": prompt.request(store, turn.files, text, llm.language)},
        ])
    else:
        added = [f for f in turn.files if f not in conv.files]
        conv.messages.append({"role": "user", "content": prompt.follow_up(store, added, conv.files, text, llm.language)})
        conv.files += added
        mode = "cont"
    turn.conversation = conv
    conv.routing.append(routing)
    show(f"[{mode}] files: {', '.join(conv.files) or '-'}")
    turn.parts = [("note", f"(stopped after {MAX_STEPS} steps)")]
    extra = {"tools": tools(list(store.formats)), "tool_choice": "required"} if llm.tools else {}  # ends with reply
    for _ in range(MAX_STEPS):
        reply, tokens = message(llm, conv.messages, **extra)
        turn.calls, turn.tokens, conv.size = turn.calls + 1, turn.tokens + tokens, tokens
        conv.messages.append(reply)
        calls = reply.get("tool_calls", [])
        blocks = [] if llm.tools else scripts(reply["content"])
        if not calls and not blocks:
            conv.messages.append({"role": "user", "content": NO_REPLY})
            continue
        loaded = list(conv.files)
        try:
            parts, failed = replied_call(calls) if calls else replied("\n".join(blocks)), None
        except Rejected as e:
            parts, failed = None, f"error: {e}"
        if parts:
            turn.parts = checked(parts, turn.edited)
            if calls:
                conv.messages.append({"role": "tool", "tool_call_id": calls[0].get("id", ""), "content": "sent"})
            conv.exchanges.append((text, "\n".join(f"{s}: {t}" for s, t in parts)))
            return turn
        if failed:
            outputs, transcript, edited = [failed] * len(calls), f"$ reply\n{failed}", False
        elif calls:
            outputs, transcript, edited = run_calls(store, calls, conv.files)
        else:
            transcript, edited = run(store, "\n".join(blocks), conv.files)
        for line in transcript.splitlines():
            if line.startswith(("$ ", "error: ")):
                show(line)
        turn.edited |= edited
        turn.errors += transcript.count("\nerror: ")
        turn.transcripts.append(transcript)
        added = conv.files[len(loaded):]
        if added:
            show(f"[load] {', '.join(added)}")
        brought = [*prompt.definitions(store, added, loaded), prompt.forecast(added)]
        if calls:  # each call its result; what newly loaded files bring goes with the last one
            for i, (c, out) in enumerate(zip(calls, outputs)):
                parts = [out, *brought] if i == len(calls) - 1 else [out]
                conv.messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": "\n\n".join(filter(None, parts))})
        else:
            conv.messages.append({"role": "user", "content": "\n\n".join(filter(None, [f"Output:\n```\n{transcript}\n```", *brought]))})
    conv.exchanges.append((text, turn.answer))
    return turn
