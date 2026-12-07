"""Policies decide the next flow/constraint change from the parsed worst paths."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from .config import DesignSpec, FlowSettings
from .parser import TimingSummary


@dataclass
class HistoryItem:
    round: int
    changes: dict[str, Any]
    accepted: bool
    wns: float | None
    reasons: list[str] = field(default_factory=list)


@dataclass
class Context:
    spec: DesignSpec
    settings: FlowSettings  # current best (last accepted) settings
    timing: TimingSummary  # sign-off timing of the current best
    baseline_area: float
    area_tolerance: float
    history: list[HistoryItem] = field(default_factory=list)
    tried: set[str] = field(default_factory=set)  # FlowSettings.key() of every evaluated config


@dataclass
class Proposal:
    changes: dict[str, Any]
    rationale: str
    source: str = "rules"
    meta: dict[str, Any] = field(default_factory=dict)


class Policy(Protocol):
    name: str

    def propose(self, ctx: Context) -> Proposal | None: ...


def diagnose(ctx: Context) -> dict[str, Any]:
    t = ctx.timing
    worst = t.worst_paths(1)
    gap = max(0.0, -(t.wns or 0.0))
    d: dict[str, Any] = {"gap": gap, "ratio": gap / ctx.spec.clock_period}
    if not worst:
        d.update(kind="unknown", depth=0, fanout=0, wire_frac=0.0, slew=0.0, wire_dominated=False)
        return d
    p = worst[0]
    wire_frac = p.wire_delay / p.data_delay if p.data_delay > 0 else 0.0
    d.update(
        kind=p.kind, depth=p.logic_depth, fanout=p.max_fanout, slew=p.max_slew, wire_frac=wire_frac,
        wire_dominated=wire_frac > 0.25 or p.max_fanout >= 16 or p.max_slew > 1.5,
    )
    return d


def _family(changes: dict[str, Any]) -> tuple[str, ...]:
    return tuple(sorted(changes))


class RuleBasedPolicy:
    """Deterministic heuristics; needs no API key, used for tests/CI and as LLM fallback."""

    name = "rules"

    def __init__(self, max_family_rejections: int = 2):
        self.max_family_rejections = max_family_rejections

    def candidates(self, ctx: Context) -> list[tuple[dict[str, Any], str]]:
        s, d = ctx.settings, diagnose(ctx)
        gap, depth = d["gap"], d["depth"]
        out: dict[str, tuple[dict[str, Any], str]] = {}

        if s.abc_area:
            out["speed_synth"] = ({"abc_area": False},
                                  f"worst {d['kind']} path has {depth} logic levels; map with the ABC speed script")
        margin = round(min(1.0, s.setup_slack_margin + max(0.05, 0.5 * gap)), 2)
        if margin > s.setup_slack_margin:
            out["margin"] = ({"setup_slack_margin": margin},
                             f"WNS {-gap:+.3f}ns; ask repair_timing to over-fix by {margin}ns")
        scale = round(max(0.70, s.clock_period_scale - max(0.03, min(0.10, d["ratio"]))), 2)
        if scale < s.clock_period_scale:
            out["overconstrain"] = ({"clock_period_scale": scale},
                                    f"over-constrain the flow clock to {scale:.2f}x the target period")
        if not s.place_repair_timing:
            out["place_repair"] = ({"place_repair_timing": True},
                                   "repair setup timing already after global placement")
        if s.max_fanout == 0 or s.max_fanout > 8:
            fo = 16 if s.max_fanout == 0 else max(8, s.max_fanout - 4)
            out["fanout"] = ({"max_fanout": fo},
                             f"max fanout on the worst path is {d['fanout']}; cap fanout at {fo} to force buffering")
        if s.core_utilization > 25:
            util = s.core_utilization - 10
            dens = round(max(util / 100 + 0.05, s.place_density - 0.05), 2)
            out["spread"] = ({"core_utilization": util, "place_density": dens},
                             f"wire delay is {100 * d['wire_frac']:.0f}% of the path; lower utilization "
                             f"to {util}% and density to {dens}")
        unc = round(min(0.5, s.clock_uncertainty + max(0.05, 0.5 * gap)), 2)
        if unc > s.clock_uncertainty:
            out["uncertainty"] = ({"clock_uncertainty": unc},
                                  f"add {unc}ns setup uncertainty in the flow SDC as optimization margin")
        for knob, why in [("gate_cloning", "re-enable gate cloning"), ("pin_swap", "re-enable pin swapping"),
                          ("last_gasp", "re-enable last-gasp repair"),
                          ("timing_driven_placement", "enable timing-driven placement")]:
            if not getattr(s, knob):
                out[knob] = ({knob: True}, why)
        if s.tns_end_percent < 100:
            out["tns"] = ({"tns_end_percent": 100}, "repair all violating endpoints, not just the worst")

        if d["wire_dominated"]:
            order = ["speed_synth", "fanout", "spread", "place_repair", "margin", "overconstrain", "uncertainty"]
        else:
            order = ["speed_synth", "margin", "overconstrain", "place_repair", "fanout", "uncertainty", "spread"]
        order += ["gate_cloning", "pin_swap", "last_gasp", "timing_driven_placement", "tns"]
        return [out[k] for k in order if k in out]

    def propose(self, ctx: Context) -> Proposal | None:
        rejections: dict[tuple[str, ...], int] = {}
        rejected_exact = []
        for h in ctx.history:
            if not h.accepted:
                rejections[_family(h.changes)] = rejections.get(_family(h.changes), 0) + 1
                rejected_exact.append(h.changes)
        for changes, why in self.candidates(ctx):
            if rejections.get(_family(changes), 0) >= self.max_family_rejections:
                continue
            if changes in rejected_exact:  # same edit already failed on an earlier base
                continue
            try:
                new = ctx.settings.with_changes(changes)
            except ValueError:
                continue
            if new.key() in ctx.tried:
                continue
            return Proposal(changes=changes, rationale=why, source=self.name)
        return None
