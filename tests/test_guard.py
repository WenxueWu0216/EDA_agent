from pathlib import Path

import pytest

from eda_agent.guard import (EQUIVALENT, NOT_EQUIVALENT, UNDECIDED, Guard, Metrics, equivalence_script,
                             parse_abc_verdict, strip_unconnected_instances)
from eda_agent.flow import FlowResult

from fakes import FakeChecker, ModelFlow

BASE = Metrics(wns=-0.6, tns=-6.0, area=1000.0)


def run(spec, tmp_path, **changes):
    return ModelFlow().run(spec, spec.baseline_settings().with_changes(changes), tmp_path / "r")


def test_accepts_equivalent_improvement(spec, tmp_path):
    checker = FakeChecker()
    g = Guard(checker, area_tolerance=0.10)
    v = g.evaluate(spec, spec.rtl_digest(), BASE, BASE, run(spec, tmp_path, abc_area=False))
    assert v.accepted, v.reasons
    assert v.equivalence == {"rtl_vs_synth": EQUIVALENT, "rtl_vs_pnr": EQUIVALENT}
    assert v.area_delta_pct == pytest.approx(4.0)
    assert checker.calls == 2


def test_rejects_non_equivalent_netlist(spec, tmp_path):
    g = Guard(FakeChecker(NOT_EQUIVALENT))
    v = g.evaluate(spec, spec.rtl_digest(), BASE, BASE, run(spec, tmp_path, abc_area=False))
    assert not v.accepted
    assert any("equivalence rtl_vs_synth: not_equivalent" in r for r in v.reasons)


def test_rejects_area_growth_over_budget(spec, tmp_path):
    checker = FakeChecker()
    g = Guard(checker, area_tolerance=0.03)
    v = g.evaluate(spec, spec.rtl_digest(), BASE, BASE, run(spec, tmp_path, abc_area=False))
    assert not v.accepted
    assert any("area" in r for r in v.reasons)
    assert checker.calls == 0  # formal check skipped once a cheap check fails


def test_zero_tolerance_rejects_any_area_increase(spec, tmp_path):
    g = Guard(FakeChecker(), area_tolerance=0.0)
    v = g.evaluate(spec, spec.rtl_digest(), BASE, BASE, run(spec, tmp_path, setup_slack_margin=0.1))
    assert not v.accepted


def test_rejects_no_improvement(spec, tmp_path):
    g = Guard(FakeChecker())
    best = Metrics(wns=-0.1, tns=-1.0, area=1000.0)
    v = g.evaluate(spec, spec.rtl_digest(), BASE, best, run(spec, tmp_path, abc_area=False))
    assert not v.accepted
    assert any("no timing improvement" in r for r in v.reasons)


def test_rejects_rtl_change(spec, tmp_path):
    digest = spec.rtl_digest()
    (spec.root / "top.v").write_text("module top(input clk, input a, output reg y); "
                                     "always @(posedge clk) y <= ~a; endmodule\n")
    v = Guard(FakeChecker()).evaluate(spec, digest, BASE, BASE, run(spec, tmp_path, abc_area=False))
    assert not v.accepted
    assert "RTL changed" in v.reasons[0]


def test_rejects_failed_flow(spec):
    res = FlowResult(ok=False, run_dir=Path("."), error="make: *** [grt] Error 1")
    v = Guard(FakeChecker()).evaluate(spec, spec.rtl_digest(), BASE, BASE, res)
    assert not v.accepted and "flow failed" in v.reasons[0]


@pytest.mark.parametrize("text,verdict", [
    ("Networks are equivalent.  Time =     6.56 sec", EQUIVALENT),
    ('Output 0 of miter "/run/miter" was asserted in frame 2.  Time =     0.14 sec', NOT_EQUIVALENT),
    ("Property UNDECIDED.  Time =    60.02 sec", UNDECIDED),
])
def test_abc_verdicts(text, verdict):
    assert parse_abc_verdict(text) == verdict


def test_equivalence_script_uses_rtl_and_liberty(spec):
    ys = equivalence_script(spec, "/net/synth.v")
    assert "read_verilog -sv /rtl/top.v" in ys
    assert "synth -flatten -top top -noabc" in ys
    assert "read_liberty -ignore_miss_func" in ys
    assert "miter -equiv" in ys and "write_aiger -zinit" in ys


def test_strip_unconnected_instances():
    net = """module top(a, y);
 sky130_fd_sc_hd__inv_1 u1 (.A(a), .Y(y));
 sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_TAPCELL_ROW_0_0 ();
 sky130_fd_sc_hd__fill_2 FILLER_0_1 ( );
endmodule
"""
    out = strip_unconnected_instances(net)
    assert "TAP_TAPCELL" not in out and "FILLER" not in out
    assert "u1 (.A(a), .Y(y))" in out


def test_error_summary_prefers_tool_error_line():
    from eda_agent.flow import error_summary

    log = "[INFO GRT-0001] start\n[ERROR DPL-0038] Utilization greater than 100%\nmake: *** Error 2\nmake: Leaving directory"
    assert error_summary(log) == "[ERROR DPL-0038] Utilization greater than 100%"
    assert error_summary("a\nlast line\n") == "last line"
    assert error_summary("") == "unknown"
