import json
from types import SimpleNamespace

import pytest

from eda_agent.llm import LLMCache, LLMPolicy, build_prompt, parse_response

from test_agent import _ctx, agent


class FakeClient:
    def __init__(self, text):
        self.text = text
        self.calls = 0
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        assert kw["model"] == "claude-haiku-5-5"
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=self.text)],
                               usage=SimpleNamespace(input_tokens=500, output_tokens=40))


def test_llm_policy_uses_cache_on_rerun(spec, tmp_path):
    cache_path = tmp_path / "cache.json"
    client = FakeClient('{"changes": {"abc_area": false}, "rationale": "deep logic"}')
    p1 = LLMPolicy(cache=LLMCache(cache_path), client=client)
    agent(tmp_path, policy=p1, max_rounds=1).run(spec)
    assert client.calls == 1
    client2 = FakeClient("should not be used")
    p2 = LLMPolicy(cache=LLMCache(cache_path), client=client2)
    res = agent(tmp_path, policy=p2, max_rounds=1).run(spec)
    assert client2.calls == 0 and p2.cache_hits == 1
    assert res.runlog.rounds[1].source == "llm-cache"


def test_llm_policy_falls_back_on_bad_output(spec):
    p = LLMPolicy(client=FakeClient('{"changes": {"verilog_files": "x.v"}}'))
    prop = p.propose(_ctx(spec))
    assert prop.source == "rules-fallback"
    assert "llm_error" in prop.meta


def test_prompt_is_small_and_has_no_raw_report(spec):
    prompt = build_prompt(_ctx(spec))
    assert len(prompt) < 4000
    assert "Startpoint" not in prompt
    assert json.loads(prompt)["worst_paths"][0]["logic_depth"] == 12


def test_parse_response_tolerates_fences():
    changes, why = parse_response('```json\n{"changes": {"max_fanout": 12}, "rationale": "fanout"}\n```')
    assert changes == {"max_fanout": 12} and why == "fanout"
    with pytest.raises(ValueError):
        parse_response("no json here")
