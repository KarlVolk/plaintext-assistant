import math

import pytest

from pa import llm
from pa.config import LLM


def reply(*values):
    """A constrained reply's logprobs: one entry per boolean, P(true) given, among other tokens."""
    content = [{"token": '{"', "top_logprobs": []}]
    for chosen, p_true in values:
        content.append({"token": chosen, "top_logprobs": [
            {"token": "true", "logprob": math.log(p_true)}, {"token": " false", "logprob": math.log(1 - p_true)}]})
    return {"choices": [{"message": {"content": "{}"}, "logprobs": {"content": content}}], "usage": {"total_tokens": 42}}


def test_yes_no_reads_p_true_per_key(monkeypatch):
    monkeypatch.setattr(llm, "post", lambda _, body: reply(("true", 0.8), (" false", 0.25)))
    p, tokens = llm.yes_no(LLM(url="", model="fake"), [], ["agenda", "todo"])
    assert p == pytest.approx({"agenda": 0.8, "todo": 0.25}) and tokens == 42


def test_yes_no_wants_one_boolean_per_key(monkeypatch):
    monkeypatch.setattr(llm, "post", lambda _, body: reply(("true", 0.8)))
    with pytest.raises(ValueError):
        llm.yes_no(LLM(url="", model="fake"), [], ["agenda", "todo"])
