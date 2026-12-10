"""Minimal client for an OpenAI-compatible chat endpoint (llama.cpp server)."""

import json
import math
import re
import urllib.error
import urllib.request

from pa.config import LLM


MAX_TOKENS = 4096  # per call, thinking included: normal calls stay under ~2,300; a runaway (30k once) is cut


class Unreachable(Exception):
    """The server does not answer: not started, stopped or gone."""


def message(llm: LLM, messages: list[dict], **extra) -> tuple[dict, int]:
    """The reply as a message to append (text with reasoning stripped, and the tool calls if
    any), and the tokens the call used."""
    data = post(llm, {
        "model": llm.model,
        "messages": messages,
        "temperature": llm.temperature,
        "max_tokens": MAX_TOKENS,
        "chat_template_kwargs": {"enable_thinking": llm.reasoning != "off"}
        | ({"reasoning_effort": llm.reasoning} if llm.reasoning != "off" else {}),
        **extra,
    })
    reply = data["choices"][0]["message"]
    content = re.sub(r"<think>.*?</think>", "", reply.get("content") or "", flags=re.S).strip()
    calls = reply.get("tool_calls") or []
    return {"role": "assistant", "content": content} | ({"tool_calls": calls} if calls else {}), data.get("usage", {}).get("total_tokens", 0)


def yes_no(llm: LLM, messages: list[dict], keys: list[str]) -> tuple[dict[str, float], int]:
    """P(true) for each key, and the tokens the call used: the model fills {key: bool, ...} in
    order, without thinking, and each value's probability is read from the logprobs at its token,
    true against false. Temperature 0, so each value is decided on the likelier earlier ones."""
    schema = {"type": "object", "properties": {k: {"type": "boolean"} for k in keys}, "required": keys}
    data = post(llm, {
        "model": llm.model, "messages": messages, "temperature": 0, "logprobs": True, "top_logprobs": 10,
        # The budget too: some templates (Nemotron-3.5-Bolt) think despite enable_thinking false.
        "chat_template_kwargs": {"enable_thinking": False}, "thinking_budget_tokens": 0,
        "response_format": {"type": "json_schema", "json_schema": {"name": "decision", "schema": schema}},
    })
    values = [t for t in data["choices"][0]["logprobs"]["content"] if t["token"].strip() in ("true", "false")]
    if len(values) != len(keys):
        raise ValueError(f"expected {len(keys)} booleans: {data['choices'][0]['message'].get('content')}")
    p = {}
    for key, token in zip(keys, values):
        mass = {"true": 0.0, "false": 0.0}
        for alt in token["top_logprobs"]:
            if alt["token"].strip() in mass:
                mass[alt["token"].strip()] += math.exp(alt["logprob"])
        p[key] = mass["true"] / (mass["true"] + mass["false"] or 1)
    return p, data.get("usage", {}).get("total_tokens", 0)


def post(llm: LLM, body: dict) -> dict:
    """One request to the endpoint, its JSON reply."""
    request = urllib.request.Request(llm.url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            return json.load(response)
    except urllib.error.HTTPError:  # it answered, with an error: not this case
        raise
    except (urllib.error.URLError, TimeoutError) as e:
        raise Unreachable(f"LLM unreachable ({llm.url}): is the server running?") from e
