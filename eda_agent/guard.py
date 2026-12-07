"""Acceptance guard: every agent edit is re-run through the flow and checked here.

An edit is rejected when it
  * touches the RTL (the agent may only change constraints and flow settings),
  * makes the flow fail,
  * breaks logic equivalence between the RTL and the synthesized or P&R netlist,
  * grows standard-cell area beyond the allowed budget, or
  * does not improve timing.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .config import DesignSpec
from .flow import LIB_FILE, DockerRunner, FlowResult

EQUIVALENT = "equivalent"
NOT_EQUIVALENT = "not_equivalent"
UNDECIDED = "undecided"
ERROR = "error"


def equivalence_script(spec: DesignSpec, netlist: str, rtl_dir: str = "/rtl",
                       aig_out: str = "/work/miter.aig") -> str:
    """Yosys script that builds a sequential miter between RTL and a gate netlist.

    The reference side is the RTL through Yosys' generic synthesis without ABC
    or technology mapping, so none of the knobs the agent controls touch it and
    RTL don't-cares ('x) are resolved the same way the flow resolves them. The
    netlist side gets its cell behaviour from the liberty file. Both sides start
    from an all-zero register state and ABC's `dprove` must show the miter
    output is never asserted.
    """
    files = " ".join(f"{rtl_dir}/{f}" for f in spec.verilog_files)
    return f"""
read_verilog -sv {files}
synth -flatten -top {spec.top} -noabc
async2sync; dffunmap; setundef -zero -init
rename -top gold
design -stash gold

read_liberty -ignore_miss_func {LIB_FILE}
read_verilog {netlist}
hierarchy -check -top {spec.top}
flatten -wb; delete t:$scopeinfo; opt_clean
async2sync; dffunmap; setundef -zero -init
rename -top gate
design -stash gate

design -copy-from gold -as gold gold
design -copy-from gate -as gate gate
miter -equiv -flatten -ignore_gold_x gold gate miter
hierarchy -top miter
delete t:$scopeinfo
techmap; aigmap; opt_clean
setundef -zero
write_aiger -zinit {aig_out}
"""


_UNCONNECTED = re.compile(r"^\s*\w+\s+\S+\s*\(\s*\);\s*$", re.M)


def strip_unconnected_instances(netlist: str) -> str:
    """Drop instances with no pins connected (tap/fill cells have no liberty model)."""
    return _UNCONNECTED.sub("", netlist)


def parse_abc_verdict(text: str) -> str:
    if re.search(r"Networks are equivalent", text):
        return EQUIVALENT
    if re.search(r"was asserted in frame|Networks are NOT EQUIVALENT|are not equivalent", text, re.I):
        return NOT_EQUIVALENT
    if re.search(r"UNDECIDED|undecided|resource limit", text, re.I):
        return UNDECIDED
    return ERROR


class EquivalenceChecker(Protocol):
    def check(self, spec: DesignSpec, netlist: Path) -> tuple[str, str]: ...


class YosysAbcEquivalence:
    """RTL vs gate-level netlist equivalence with Yosys + ABC `dprove`, run in Docker."""

    def __init__(self, runner: DockerRunner | None = None, timeout: float = 900):
        self.runner = runner or DockerRunner()
        self.timeout = timeout

    def check(self, spec: DesignSpec, netlist: Path) -> tuple[str, str]:
        netlist = Path(netlist).resolve()
        work = netlist.parent / f"equiv_{netlist.stem}"
        work.mkdir(exist_ok=True)
        (work / "netlist.v").write_text(strip_unconnected_instances(netlist.read_text()))
        (work / "miter.ys").write_text(equivalence_script(spec, "/work/netlist.v"))
        script = (
            "yosys -q -l /work/yosys.log /work/miter.ys > /dev/null 2>&1 || "
            "{ echo YOSYS_FAILED; tail -5 /work/yosys.log; exit 0; }; "
            "yosys-abc -c 'read_aiger /work/miter.aig; dprove' 2>&1 | tail -3"
        )
        try:
            proc = self.runner.run(
                script,
                mounts=[(spec.root, "/rtl", True), (work, "/work", False)],
                timeout=self.timeout, log_path=work / "abc.log")
        except subprocess.TimeoutExpired:
            return UNDECIDED, f"timed out after {self.timeout:.0f}s"
        out = proc.stdout + proc.stderr
        for tmp in ("miter.aig", "netlist.v"):
            (work / tmp).unlink(missing_ok=True)
        if "YOSYS_FAILED" in out:
            return ERROR, out.strip()[-500:]
        return parse_abc_verdict(out), out.strip().splitlines()[-1] if out.strip() else ""


@dataclass
class Metrics:
    wns: float
    tns: float
    area: float
    hold_wns: float | None = None

    @classmethod
    def from_result(cls, r: FlowResult) -> "Metrics":
        t = r.timing
        return cls(wns=t.wns, tns=t.tns or 0.0, area=t.area, hold_wns=t.hold_wns)


@dataclass
class Verdict:
    accepted: bool
    reasons: list[str] = field(default_factory=list)
    equivalence: dict[str, str] = field(default_factory=dict)
    area_delta_pct: float | None = None


class Guard:
    def __init__(self, checker: EquivalenceChecker, area_tolerance: float = 0.10,
                 min_improvement: float = 0.001, check_pnr_netlist: bool = True):
        self.checker = checker
        self.area_tolerance = area_tolerance
        self.min_improvement = min_improvement
        self.check_pnr_netlist = check_pnr_netlist

    def check_equivalence(self, spec: DesignSpec, result: FlowResult) -> dict[str, str]:
        eq: dict[str, str] = {}
        targets = [("rtl_vs_synth", result.synth_netlist)]
        if self.check_pnr_netlist:
            targets.append(("rtl_vs_pnr", result.pnr_netlist))
        for name, path in targets:
            if path is None or not Path(path).exists():
                eq[name] = ERROR
                continue
            eq[name], _ = self.checker.check(spec, Path(path))
        return eq

    def evaluate(self, spec: DesignSpec, rtl_digest: str, baseline: Metrics, best: Metrics,
                 result: FlowResult) -> Verdict:
        v = Verdict(accepted=False)
        if spec.rtl_digest() != rtl_digest:
            v.reasons.append("RTL changed; only constraints and flow settings may be edited")
            return v
        if not result.ok or result.timing is None:
            v.reasons.append(f"flow failed: {result.error.strip().splitlines()[-1] if result.error else 'unknown'}")
            return v

        cand = Metrics.from_result(result)
        v.area_delta_pct = round(100.0 * (cand.area - baseline.area) / baseline.area, 2)
        limit = baseline.area * (1.0 + self.area_tolerance)
        if cand.area > limit:
            v.reasons.append(
                f"area {cand.area:.0f}um^2 is {v.area_delta_pct:+.1f}% vs baseline, "
                f"over the {100 * self.area_tolerance:.0f}% budget")
        improved = cand.wns > best.wns + self.min_improvement or (
            abs(cand.wns - best.wns) <= self.min_improvement and cand.tns > best.tns + self.min_improvement)
        if not improved:
            v.reasons.append(f"no timing improvement (WNS {cand.wns:+.3f} vs best {best.wns:+.3f}, "
                             f"TNS {cand.tns:+.3f} vs {best.tns:+.3f})")
        if cand.hold_wns is not None and cand.hold_wns < 0 and (best.hold_wns is None or best.hold_wns >= 0):
            v.reasons.append(f"introduces hold violation ({cand.hold_wns:+.3f}ns)")
        if v.reasons:
            # Cheap checks already failed; skip the expensive formal run.
            return v

        v.equivalence = self.check_equivalence(spec, result)
        for name, status in v.equivalence.items():
            if status != EQUIVALENT:
                v.reasons.append(f"equivalence {name}: {status}")
        v.accepted = not v.reasons
        return v
