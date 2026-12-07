"""Fake flow / equivalence checker so agent tests run in milliseconds."""

from pathlib import Path

from eda_agent.config import DesignSpec, FlowSettings
from eda_agent.flow import FlowResult
from eda_agent.guard import EQUIVALENT
from eda_agent.parser import Stage, TimingPath, TimingSummary


def make_path(slack: float, depth: int = 12, fanout: int = 4) -> TimingPath:
    stages = [Stage(pin=f"u{i}/Y", cell="sky130_fd_sc_hd__nand2_1", edge="^", delay=0.3,
                    time=0.3 * (i + 1), slew=0.1, cap=0.01, fanout=fanout) for i in range(depth)]
    return TimingPath(startpoint="r1", endpoint="r2", start_kind="rising edge-triggered flip-flop",
                      end_kind="rising edge-triggered flip-flop", group="clk", slack=slack,
                      arrival=0.3 * depth, required=0.3 * depth + slack, stages=stages)


class ModelFlow:
    """Analytic stand-in for ORFS: each knob moves WNS and area by a fixed amount."""

    def __init__(self, base_wns=-0.6, base_area=1000.0, effects=None, fail_on=None):
        self.base_wns = base_wns
        self.base_area = base_area
        self.effects = effects or {
            "abc_area": (0.30, 0.04),        # disabling area mode: +0.30ns WNS, +4% area
            "setup_slack_margin": (0.20, 0.02),
            "clock_period_scale": (0.15, 0.02),
            "place_repair_timing": (0.05, 0.01),
        }
        self.fail_on = fail_on or set()
        self.runs = []

    def run(self, spec: DesignSpec, settings: FlowSettings, run_dir: Path) -> FlowResult:
        self.runs.append(settings)
        diff = FlowSettings().diff(settings)
        if any(k in self.fail_on for k in diff):
            return FlowResult(ok=False, run_dir=Path(run_dir), error="simulated flow crash")
        wns, area = self.base_wns, self.base_area
        for knob in diff:
            dw, da = self.effects.get(knob, (-0.01, 0.0))
            wns += dw
            area *= 1 + da
        wns = round(wns, 3)
        t = TimingSummary(wns=wns, tns=round(min(0.0, wns) * 10, 3), hold_wns=0.1, area=round(area, 1),
                          paths=[make_path(wns)])
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "synth.v").write_text("// netlist\n")
        (run_dir / "pnr.v").write_text("// netlist\n")
        return FlowResult(ok=True, run_dir=run_dir, timing=t, synth_netlist=run_dir / "synth.v",
                          pnr_netlist=run_dir / "pnr.v", runtime_s=0.01)


class FakeChecker:
    def __init__(self, verdict=EQUIVALENT):
        self.verdict = verdict
        self.calls = 0

    def check(self, spec, netlist):
        self.calls += 1
        return self.verdict, "fake"
