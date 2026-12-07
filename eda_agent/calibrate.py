"""Benchmark calibration: find the fastest clock the baseline recipe can close.

The benchmark target for a design is `factor * P_base`, where P_base is the
smallest period (to within `resolution`) at which the baseline settings pass
sign-off. With factor < 1 the baseline is guaranteed to start out failing.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from pathlib import Path

from .config import DesignSpec
from .flow import OrfsFlow

log = logging.getLogger("eda_agent")


def _passes(flow: OrfsFlow, spec: DesignSpec, period: float, work: Path, trace: list) -> bool:
    s = dataclasses.replace(spec, clock_period=round(period, 3))
    res = flow.run(s, s.baseline_settings(), work / f"p_{period:.3f}")
    ok = res.ok and res.timing.passes
    trace.append({"period": round(period, 3), "wns": res.timing.wns if res.timing else None, "passes": ok})
    log.info("[%s] calibrate %.3fns -> WNS=%s %s", spec.name, period,
             res.timing.wns if res.timing else None, "pass" if ok else "fail")
    return ok


def find_base_period(flow: OrfsFlow, spec: DesignSpec, work: Path, start: float = 20.0,
                     resolution: float = 0.02) -> tuple[float, list[dict]]:
    """Bisect for the smallest passing period; `resolution` is relative."""
    trace: list[dict] = []
    if not _passes(flow, spec, start, work, trace):
        raise RuntimeError(f"{spec.name}: baseline fails even at {start}ns")
    # Bracket: shrink the passing period geometrically until it fails.
    hi, lo = start, start / 2
    while _passes(flow, spec, lo, work, trace):
        hi, lo = lo, lo / 2
    while (hi - lo) / hi > resolution:
        mid = (hi + lo) / 2
        if _passes(flow, spec, mid, work, trace):
            hi = mid
        else:
            lo = mid
    return round(hi, 3), trace


def calibrate(flow: OrfsFlow, spec: DesignSpec, work: Path, factor: float = 0.85,
              write: bool = False) -> dict:
    base, trace = find_base_period(flow, spec, work)
    target = round(base * factor, 2)
    out = {"design": spec.name, "base_period": base, "factor": factor, "target_period": target,
           "trace": trace}
    if write:
        path = spec.root / "design.json"
        data = json.loads(path.read_text())
        data["clock_period"] = target
        data["calibration"] = {"base_period": base, "factor": factor}
        path.write_text(json.dumps(data, indent=2) + "\n")
    return out
