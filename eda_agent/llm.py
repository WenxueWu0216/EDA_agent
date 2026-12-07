"""LLM policy: asks a small Claude model for the next change, with a response cache.

Only the parsed worst-path summaries, the current knob values and a short
history are sent; full timing reports never leave the machine.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from .config import KNOBS
from .policy import Context, Proposal, RuleBasedPolicy

DEFAULT_MODEL = "claude-haiku-5-5"

SYSTEM_PROMPT = """You are a timing-closure assistant for an OpenROAD-flow-scripts run on the sky130hd PDK.
Each turn you get the worst setup paths of the current best run, the current knob values,
the allowed knob ranges and the history of tried changes. Propose ONE change of 1-3 knobs
that is most likely to raise WNS toward 0 without growing area beyond the remaining budget.
You can never edit RTL or relax the target clock; only the listed knobs exist.
Do not repeat a change from the history. Reply with JSON only, no prose:
{"changes": {"<knob>": <value>, ...}, "rationale": "<one short sentence>"}"""


class LLMCache:
    """JSON file cache keyed by a hash of (model, system prompt, user prompt)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {}
        if self.path.exists():
            self._data = json.loads(self.path.read_text() or "{}")

    @staticmethod
    def make_key(model: str, system: str, prompt: str) -> str:
        return hashlib.sha256("\x1e".join([model, system, prompt]).encode()).hexdigest()

    def get(self, key: str) -> dict | None:
        with self._lock:
            return self._data.get(key)

    def put(self, key: str, value: dict) -> None:
        with self._lock:
            self._data[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=1, sort_keys=True))
            tmp.replace(self.path)


def build_prompt(ctx: Context, max_paths: int = 3, max_history: int = 8) -> str:
    t = ctx.timing
    budget_left = 100.0 * ((ctx.baseline_area * (1 + ctx.area_tolerance)) - (t.area or 0)) / ctx.baseline_area
    knobs = {}
    for name, k in KNOBS.items():
        rng = "bool" if k.kind == "bool" else f"{k.kind} [{k.lo:g}, {k.hi:g}]"
        knobs[name] = {"value": getattr(ctx.settings, name), "range": rng}
    payload = {
        "design": ctx.spec.name,
        "target_period_ns": ctx.spec.clock_period,
        "wns_ns": t.wns,
        "tns_ns": t.tns,
        "hold_wns_ns": t.hold_wns,
        "area_um2": t.area,
        "area_budget_left_pct": round(budget_left, 1),
        "worst_paths": [p.summary() for p in t.worst_paths(max_paths)],
        "knobs": knobs,
        "history": [
            {"changes": h.changes, "accepted": h.accepted, "wns": h.wns,
             "why_rejected": "; ".join(h.reasons)[:160] if not h.accepted else ""}
            for h in ctx.history[-max_history:]
        ],
    }
    return json.dumps(payload, separators=(",", ":"))


def parse_response(text: str) -> tuple[dict[str, Any], str]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON object in response")
    obj = json.loads(m.group(0))
    changes = obj.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise ValueError("response has no 'changes' object")
    return changes, str(obj.get("rationale", ""))[:300]


class LLMPolicy:
    name = "llm"

    def __init__(self, model: str = DEFAULT_MODEL, cache: LLMCache | None = None, client: Any = None,
                 fallback: RuleBasedPolicy | None = None, max_tokens: int = 1024):
        self.model = model
        self.cache = cache
        self.fallback = fallback or RuleBasedPolicy()
        self.max_tokens = max_tokens
        self._client = client
        self.calls = 0
        self.cache_hits = 0

    @property
    def client(self):
        if self._client is None:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise RuntimeError("ANTHROPIC_API_KEY is not set; use --policy rules for offline mode")
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def _ask(self, prompt: str) -> tuple[str, str, dict]:
        key = LLMCache.make_key(self.model, SYSTEM_PROMPT, prompt)
        if self.cache is not None:
            hit = self.cache.get(key)
            if hit is not None:
                self.cache_hits += 1
                return hit["text"], "llm-cache", hit.get("usage", {})
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=SYSTEM_PROMPT,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}],
        )
        self.calls += 1
        if resp.stop_reason == "refusal":
            raise ValueError("model refused the request")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        if self.cache is not None:
            self.cache.put(key, {"text": text, "model": self.model, "usage": usage})
        return text, "llm", usage

    def propose(self, ctx: Context) -> Proposal | None:
        prompt = build_prompt(ctx)
        try:
            text, source, usage = self._ask(prompt)
            changes, rationale = parse_response(text)
            new = ctx.settings.with_changes(changes)  # validates names and ranges
            if new.key() in ctx.tried:
                raise ValueError("model repeated an already-tried configuration")
            return Proposal(changes=changes, rationale=rationale, source=source,
                            meta={"usage": usage, "prompt_chars": len(prompt)})
        except Exception as exc:  # any API/parse/validation problem falls back to the rules
            p = self.fallback.propose(ctx)
            if p is not None:
                p.source = "rules-fallback"
                p.meta["llm_error"] = str(exc)[:200]
            return p
