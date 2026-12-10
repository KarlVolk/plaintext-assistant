import datetime as dt
import json
from dataclasses import replace

import pytest

from pa import agent, dates
from pa.config import LLM
from pa.formats import load_all
from pa.store import Store

LLM_ = LLM(url="", model="fake")


def say(*parts):
    """A text-mode answer: reply lines, (status, text) each, in a block of their own."""
    return "```sh\n" + "".join(f"reply {status} {text}\n" for status, text in parts) + "```"


def reply_call(*parts):
    """A tool-mode answer: the reply tool with its parts."""
    return ("reply", {"parts": [{"status": status, "text": text} for status, text in parts]})


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(dates, "PINNED", dt.datetime(2026, 10, 9, 10, 0))
    s = Store(tmp_path / "data", load_all())
    s.init()
    return s


def fake_model(monkeypatch, routes, replies):
    """Scripted model: routing calls take the next decision (P(true) 0.9 for the files listed and
    for `continues` if not new, 0.1 for the rest), other calls the next reply."""
    seen = []

    def yes_no(llm, messages, keys):
        seen.append(messages)
        decision = routes.pop(0)
        return {k: 0.9 if (not decision["new"] if k == "continues" else k in decision["files"]) else 0.1 for k in keys}, 100

    def message(llm, messages, **_):
        seen.append(messages)
        reply = replies.pop(0)
        return ({"role": "assistant", "content": reply} if isinstance(reply, str) else {"role": "assistant", "content": ""} | reply), 100

    monkeypatch.setattr(agent, "yes_no", yes_no)
    monkeypatch.setattr(agent, "message", message)
    return seen


def test_conversation_continues_adds_files_and_starts_fresh(store, monkeypatch):
    seen = fake_model(monkeypatch,
        routes=[{"new": True, "files": ["todo"]}, {"new": False, "files": ["agenda"]}, {"new": True, "files": ["finance"]}],
        replies=[say(("question", "Which milk?")), "```sh\nadd todo 2026-10-09 Buy whole milk +shopping\n```", say(("changed", "Done.")), say(("changed", "Noted."))])
    first = agent.respond(store, LLM_, "Milk on the list")
    assert first.answer == "Which milk?" and first.conversation.files == ["todo"]

    second = agent.respond(store, LLM_, "Whole milk", first.conversation)
    conv = second.conversation
    assert conv is first.conversation and conv.files == ["todo", "agenda"] and second.edited
    follow_up = conv.messages[3]["content"]  # system, request, question, follow-up, ...
    assert follow_up.startswith("# agenda.txt") and follow_up.endswith("Today is Friday, 2026-10-09, and it is now 10:00 (morning).\nRequest: Whole milk\n(Reply in English.)")
    assert "Conversation so far:\nUser: Milk on the list\nAssistant: question: Which milk?" in seen[2][1]["content"]

    third = agent.respond(store, LLM_, "Ran 5 km", conv)
    assert third.conversation is not conv and third.conversation.files == ["finance"]


def test_continues_is_asked_only_within_a_conversation(store, monkeypatch):
    asked = []

    def yes_no(llm, messages, keys):
        asked.append(keys)
        return {k: float(k == "continues") for k in keys}, 100

    monkeypatch.setattr(agent, "yes_no", yes_no)
    monkeypatch.setattr(agent, "message", lambda llm, messages, **_: ({"role": "assistant", "content": say(("answer", "Hello."))}, 100))
    conv = agent.respond(store, LLM_, "Hello").conversation
    assert agent.respond(store, LLM_, "And?", conv).conversation is conv
    assert "continues" not in asked[0] and asked[1] == ["continues", *store.formats]


def test_files_load_above_the_threshold(store, monkeypatch):
    p = {"agenda": 0.51, "todo": 0.49, "notes": 0.9}
    monkeypatch.setattr(agent, "yes_no", lambda llm, messages, keys: ({k: p.get(k, 0.0) for k in keys}, 100))
    monkeypatch.setattr(agent, "message", lambda llm, messages, **_: ({"role": "assistant", "content": say(("answer", "Hello."))}, 100))
    assert agent.respond(store, LLM_, "Hello").files == ["agenda", "notes"]


def test_full_context_starts_fresh(store, monkeypatch):
    fake_model(monkeypatch, routes=[{"new": True, "files": []}, {"new": False, "files": []}], replies=[say(("answer", "Hello.")), say(("answer", "Yes."))])
    conv = agent.respond(store, LLM_, "Hello").conversation
    conv.size = agent.CONTEXT_LIMIT + 1
    assert agent.respond(store, LLM_, "And?", conv).conversation is not conv


def test_unrouted_file_loads_on_first_command(store, monkeypatch):
    fake_model(monkeypatch, routes=[{"new": True, "files": ["agenda"]}], replies=[
        "```sh\nadd recurring Mo 07:00 Run\n```",  # an edit before the definition: refused
        "```sh\nadd recurring Mo 07:00 Run\nview contacts\n```",  # retried; contacts loads by reading
        say(("changed", "Done."))])
    turn = agent.respond(store, LLM_, "Run every Monday")
    system, _, _, refused, _, retried, _ = (m["content"] for m in turn.conversation.messages)
    assert "- recurring: repeating appointments and routines" in system and "The definitions of agenda follow." in system
    assert "# recurring.txt" not in system
    assert "error: recurring.txt was not loaded" in refused and "# recurring.txt" in refused
    assert "added 1 line(s)" in retried and "# contacts.txt" in retried and "# recurring.txt" not in retried
    assert turn.conversation.files == ["agenda", "recurring", "contacts"]
    assert store.file("recurring").lines() == ["Mo 07:00 Run"]


def test_changed_without_a_change_is_a_note():
    parts = [("changed", "Noted."), ("answer", "Three entries."), ("question", "Which?")]
    assert agent.checked(parts, True) == parts
    assert agent.checked(parts, False) == [("note", "Noted."), *parts[1:]]


@pytest.mark.parametrize("reply, expected", [
    ("reply changed Milk noted.", ["reply changed Milk noted."]),  # outside a block
    ("`reply note Done, but twice.`", ["reply note Done, but twice."]),
    ("Finished.\nreply changed Noted.\nreply answer Three.", ["reply changed Noted.\nreply answer Three."]),
    ("I would answer with reply.", []),  # not at a line's start: prose
])
def test_bare_reply_line(reply, expected):
    assert agent.scripts(reply) == expected


def test_reply_needs_a_block_of_its_own_and_a_known_status(store, monkeypatch):
    fake_model(monkeypatch, routes=[{"new": True, "files": ["todo"]}], replies=[
        "Milk noted.",  # plain text: nothing sent, the model is told
        "```sh\nadd todo 2026-10-09 Buy milk +shopping\nreply changed Noted.\n```",  # with a command: not sent
        say(("changed", "Noted."), ("done", "Noted.")),  # unknown status
        "```sh\nreply changed Noted.\nreply note <<EOF\nThe list\nis long.\nEOF\n```"])
    turn = agent.respond(store, LLM_, "Milk on the list")
    nudge, together, unknown = (m["content"] for m in turn.conversation.messages[3::2])
    assert nudge == agent.NO_REPLY
    assert "added 1 line(s)" in together and "error: not sent: reply comes on its own" in together
    assert "error: usage: reply STATUS TEXT; STATUS is one of changed, answer, note, question" in unknown
    assert turn.parts == [("changed", "Noted."), ("note", "The list\nis long.")] and turn.edited


def test_turn_status_and_routing_sees_it(store, monkeypatch):
    seen = fake_model(monkeypatch, routes=[{"new": True, "files": ["todo"]}, {"new": False, "files": []}, {"new": False, "files": []}],
        replies=[say(("question", "Which milk?")), "```sh\nadd todo 2026-10-09 Buy whole milk +shopping\n```",
                 say(("changed", "Whole milk noted."), ("answer", "Nothing else is on it.")), say(("answer", "You're welcome."))])
    first = agent.respond(store, LLM_, "Milk on the list")
    assert first.parts == [("question", "Which milk?")]
    second = agent.respond(store, LLM_, "Whole milk", first.conversation)
    assert second.parts == [("changed", "Whole milk noted."), ("answer", "Nothing else is on it.")]
    assert "Assistant: question: Which milk?" in seen[2][1]["content"]
    agent.respond(store, LLM_, "Thanks", second.conversation)
    assert any("Assistant: changed: Whole milk noted.\nanswer: Nothing else is on it.\n\nNew message: Thanks" in m[1]["content"] for m in seen)


def calls(*pairs):
    """A reply with tool calls, as the server sends them: arguments as a JSON string."""
    return {"tool_calls": [{"id": f"c{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
                           for i, (n, a) in enumerate(pairs)]}


def test_tools_run_and_answer_with_a_status(store, monkeypatch):
    seen = fake_model(monkeypatch, routes=[{"new": True, "files": ["todo"]}], replies=[
        calls(("grep", {"file": "todo", "pattern": "milk"})),
        calls(("add", {"file": "todo", "lines": ["2026-10-09 Buy whole milk +shopping"]}), ("date", {"date": "+6w"})),
        calls(reply_call(("changed", "Whole milk noted.")))])
    turn = agent.respond(store, replace(LLM_, tools=True), "Whole milk on the list")
    assert turn.parts == [("changed", "Whole milk noted.")] and turn.edited
    assert "You read and change them only with the tools." in seen[1][0]["content"] and "```sh" not in seen[1][0]["content"]
    _, _, first, grep, second, added, date, last, sent = turn.conversation.messages
    assert last["tool_calls"][0]["function"]["name"] == "reply" and (sent["role"], sent["content"]) == ("tool", "sent")
    assert first["tool_calls"] and (grep["role"], grep["tool_call_id"]) == ("tool", "c0")
    assert added["content"].startswith("added 1 line(s)") and added["tool_call_id"] == "c0" and date["tool_call_id"] == "c1"
    assert "$ add todo" in turn.transcripts[1] and store.file("todo").lines() == ["2026-10-09 Buy whole milk +shopping"]


def test_tools_unrouted_file_and_errors(store, monkeypatch):
    fake_model(monkeypatch, routes=[{"new": True, "files": ["agenda"]}], replies=[
        calls(("add", {"file": "recurring", "lines": ["Mo 07:00 Run"]}), ("view", {"file": "agenda"})),
        calls(("add", {"file": "recurring", "lines": ["Mo 07:00 Run"]})),
        calls(reply_call(("changed", "Added a run on Mondays.")))])
    turn = agent.respond(store, replace(LLM_, tools=True), "Run every Monday")
    refused, skipped = turn.conversation.messages[3:5]
    assert refused["content"].startswith("error: recurring.txt was not loaded") and "# recurring.txt" not in refused["content"]
    assert skipped["content"].startswith("not run: an earlier call failed") and "# recurring.txt" in skipped["content"]
    assert turn.errors == 1 and store.file("recurring").lines() == ["Mo 07:00 Run"]


def test_tools_reply_only_alone(store, monkeypatch):
    fake_model(monkeypatch, routes=[{"new": True, "files": ["todo"]}], replies=[
        calls(("add", {"file": "todo", "lines": ["2026-10-09 Buy milk +shopping"]}), reply_call(("changed", "Noted."))),
        calls(("reply", {"status": "changed", "text": "Noted."})),  # not as parts
        calls(reply_call(("changed", "Noted."), ("answer", "Nothing else.")))])
    turn = agent.respond(store, replace(LLM_, tools=True), "Milk on the list")
    _, _, _, added, together, _, unknown, _, sent = turn.conversation.messages
    assert added["content"].startswith("added 1 line(s)") and together["content"] == "error: not sent: reply comes on its own, after you have seen the output of your commands"
    assert unknown["content"] == "error: usage: reply with parts, each a status (changed, answer, note, question) and its text"
    assert sent["content"] == "sent" and turn.parts == [("changed", "Noted."), ("answer", "Nothing else.")]
