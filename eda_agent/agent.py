"""The agent loop: run, read timing, propose a change, re-run, guard, repeat."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from .config import DesignSpec, FlowSettings
from .flow import Flow, FlowResult
from .guard import EQUIVALENT, Guard, Metrics
from .policy import Context, HistoryItem, Policy
from .runlog import RoundRecord, RunLog

log = logging.getLogger("eda_agent")


@dataclass
class AgentResult:
    status: str  # fixed, already_passing, not_fixed, baseline_failed
    best_settings: FlowSettings
    runlog: RunLog


class Agent:
    def __init__(self, flow: Flow, guard: Guard, policy: Policy, max_rounds: int = 8,
                 work_dir: str | Path = "runs", stop_after: str = "grt"):
        self.flow = flow
        self.guard = guard
        self.policy = policy
        self.max_rounds = max_rounds
        self.work_dir = Path(work_dir)
        self.stop_after = stop_after

    def _record(self, rnd: int, changes, rationale, source, settings: FlowSettings, res: FlowResult,
                meta=None) -> RoundRecord:
        rec = RoundRecord(round=rnd, changes=changes, rationale=rationale, source=source,
                          settings=settings.to_dict(), flow_ok=res.ok, runtime_s=res.runtime_s,
                          llm=meta or {})
        if res.timing is not None:
            t = res.timing
            rec.wns, rec.tns, rec.hold_wns, rec.area = t.wns, t.tns, t.hold_wns, t.area
            worst = t.worst_paths(1)
            rec.top_path = worst[0].summary() if worst else None
        if not res.ok:
            rec.reasons.append(f"flow failed: {res.error.strip().splitlines()[-1] if res.error else 'unknown'}")
        return rec

    def run(self, spec: DesignSpec, out_log: str | Path | None = None) -> AgentResult:
        digest = spec.rtl_digest()
        runlog = RunLog(design=spec.name, target_period=spec.clock_period, policy=self.policy.name,
                        max_rounds=self.max_rounds, area_tolerance=self.guard.area_tolerance,
                        stop_after=self.stop_after, rtl_digest=digest)
        design_dir = self.work_dir / spec.name

        best = spec.baseline_settings()
        res = self.flow.run(spec, best, design_dir / "round_00")
        rec = self._record(0, {}, "baseline", "baseline", best, res)
        status = None
        if not res.ok:
            rec.reasons.append("baseline flow failed")
            status = "baseline_failed"
        else:
            rec.equivalence = self.guard.check_equivalence(spec, res)
            rec.accepted = all(v == EQUIVALENT for v in rec.equivalence.values())
            if not rec.accepted:
                rec.reasons.append(f"baseline netlist not proven equivalent: {rec.equivalence}")
                status = "baseline_failed"
            rec.area_delta_pct = 0.0
        runlog.add(rec)
        log.info("[%s] baseline WNS=%s TNS=%s area=%s", spec.name, rec.wns, rec.tns, rec.area)

        if status is None:
            baseline_metrics = best_metrics = Metrics.from_result(res)
            best_timing = res.timing
            history: list[HistoryItem] = []
            tried = {best.key()}
            if best_timing.passes:
                status = "already_passing"
            for rnd in range(1, self.max_rounds + 1):
                if status is not None:
                    break
                ctx = Context(spec=spec, settings=best, timing=best_timing,
                              baseline_area=baseline_metrics.area,
                              area_tolerance=self.guard.area_tolerance, history=history, tried=tried)
                prop = self.policy.propose(ctx)
                if prop is None:
                    log.info("[%s] policy has no further proposals", spec.name)
                    break
                cand = best.with_changes(prop.changes)
                tried.add(cand.key())
                res = self.flow.run(spec, cand, design_dir / f"round_{rnd:02d}")
                rec = self._record(rnd, prop.changes, prop.rationale, prop.source, cand, res, prop.meta)
                if res.ok:
                    verdict = self.guard.evaluate(spec, digest, baseline_metrics, best_metrics, res)
                    rec.accepted = verdict.accepted
                    rec.reasons = verdict.reasons
                    rec.equivalence = verdict.equivalence
                    rec.area_delta_pct = verdict.area_delta_pct
                runlog.add(rec)
                history.append(HistoryItem(rnd, prop.changes, rec.accepted, rec.wns, rec.reasons))
                log.info("[%s] round %d %s -> WNS=%s area%%=%s %s %s", spec.name, rnd, prop.changes, rec.wns,
                         rec.area_delta_pct, "ACCEPT" if rec.accepted else "REJECT", "; ".join(rec.reasons))
                if rec.accepted:
                    best, best_metrics, best_timing = cand, Metrics.from_result(res), res.timing
                    if best_timing.passes:
                        status = "fixed"
            status = status or "not_fixed"
            runlog.final = {
                "status": status,
                "wns": best_metrics.wns,
                "tns": best_metrics.tns,
                "hold_wns": best_metrics.hold_wns,
                "area": best_metrics.area,
                "area_delta_pct": round(100 * (best_metrics.area - baseline_metrics.area)
                                        / baseline_metrics.area, 2),
                "baseline_wns": baseline_metrics.wns,
                "baseline_tns": baseline_metrics.tns,
                "baseline_area": baseline_metrics.area,
                "rounds_used": len(runlog.rounds) - 1,
                "accepted": sum(1 for r in runlog.rounds[1:] if r.accepted),
                "rejected": sum(1 for r in runlog.rounds[1:] if not r.accepted),
                "best_settings": best.to_dict(),
                "changes_from_baseline": {k: v[1] for k, v in spec.baseline_settings().diff(best).items()},
            }
        else:
            runlog.final = {"status": status}

        if out_log is not None:
            runlog.save(out_log)
        return AgentResult(status=status, best_settings=best, runlog=runlog)
