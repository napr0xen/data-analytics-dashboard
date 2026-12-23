import json
from types import SimpleNamespace

import httpx
import pytest

from datalens import agent, planner
from datalens.grounding import unverified_numbers
from datalens.llm import Anthropic, Ollama, ProviderError


@pytest.mark.parametrize("question,tool", [
    ("Why did revenue fall in November 2025?", "explain_change"),
    ("Forecast revenue for the next 3 months", "forecast"),
    ("Any unusual days for units?", "anomalies"),
    ("Which variables are related?", "relationships"),
    ("Show the revenue trend over time", "aggregate"),
    ("What are the top products by revenue?", "aggregate"),
    ("Tell me about this data", "overview"),
])
def test_planner_routes(sales, question, tool):
    assert planner.plan(sales, question)[0] == tool


def test_offline_answer_finds_the_cause(sales):
    reply = agent.ask(sales, "Why did revenue fall in November 2025?", provider=None)
    assert "East" in reply["answer"] and reply["provider"] == "offline" and reply["analyses"]
    assert len(sales.messages()) == 2


def test_grounding():
    evidence = [{"rows": [["East", 1234567.891, 0.4231]], "findings": ["fell 12.5%"]}]
    good = "East made $1,234,568 (about 1.23M), 42.3% of total, after a 12.5% fall in 2025-11. Top 3."
    assert unverified_numbers(good, evidence) == []
    assert unverified_numbers("East made 999,999 and grew 77%.", evidence) == ["999,999", "77%"]


def _anthropic(replies):
    seen = []

    def create(**kwargs):
        seen.append(kwargs)
        return replies.pop(0)

    return Anthropic(client=SimpleNamespace(messages=SimpleNamespace(create=create))), seen


def _block(**kw):
    return SimpleNamespace(**kw)


def test_model_loop_runs_tools_and_flags_invented_numbers(sales):
    call = _block(type="tool_use", id="t1", name="aggregate",
                  input={"dataset": "sales", "value": "revenue", "by": "region"})
    bad = _block(type="tool_use", id="t2", name="sql", input={"sql": "drop table sales"})
    provider, seen = _anthropic([
        SimpleNamespace(stop_reason="tool_use", content=[call, bad]),
        SimpleNamespace(stop_reason="end_turn", content=[_block(type="text", text="Revenue was 31337.")]),
    ])
    reply = agent.ask(sales, "Revenue by region?", provider=provider)
    results = next(m["content"] for m in seen[1]["messages"] if isinstance(m["content"], list)
                   and isinstance(m["content"][0], dict))
    assert [r["is_error"] for r in results] == [False, True]
    assert reply["unverified"] == ["31337"] and len(reply["analyses"]) == 1
    assert '"region": string, category' in seen[0]["system"]


def test_provider_failure_falls_back(sales):
    def handler(request):
        return httpx.Response(500)

    provider = Ollama(client=httpx.Client(transport=httpx.MockTransport(handler)))
    reply = agent.ask(sales, "Total revenue?", provider=provider)
    assert reply["provider"] == "offline" and "Ollama" in reply["notice"]


def test_ollama_protocol():
    def handler(request):
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "t"
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "t", "arguments": {"a": 1}}}]}})

    provider = Ollama(client=httpx.Client(transport=httpx.MockTransport(handler)))
    provider.start([], "q")
    assert provider.step("s", [{"name": "t", "description": "d", "schema": {}}])[1] == [
        {"id": "0", "name": "t", "input": {"a": 1}}]


def test_refusal_is_an_error():
    provider, _ = _anthropic([SimpleNamespace(stop_reason="refusal", content=[])])
    provider.start([], "q")
    with pytest.raises(ProviderError):
        provider.step("s", [])
