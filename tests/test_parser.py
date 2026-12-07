import pytest

from eda_agent.parser import parse_report_checks, parse_signoff_log


def test_summary_numbers(alu_log):
    s = parse_signoff_log(alu_log)
    assert s.wns == pytest.approx(-1.196)
    assert s.tns == pytest.approx(-9.584)
    assert s.hold_wns == pytest.approx(0.49)
    assert s.area == pytest.approx(20372)
    assert s.utilization == pytest.approx(50)
    assert s.parasitics == "global_routing"
    assert not s.passes


def test_paths_and_kinds(alu_log):
    s = parse_signoff_log(alu_log)
    assert len(s.paths) == 10
    kinds = {p.kind for p in s.paths}
    assert kinds == {"async", "reg2reg"}
    # async recovery paths are excluded from the worst-path list by default
    assert all(p.kind == "reg2reg" for p in s.worst_paths(5))
    assert s.worst_paths(1)[0].slack == pytest.approx(-1.196)


def test_worst_path_details(alu_log):
    p = parse_signoff_log(alu_log).worst_paths(1)[0]
    assert p.startpoint == "b_q[1]$_DFF_PN0_"
    assert p.endpoint == "zero$_DFF_PN0_"
    assert p.arrival == pytest.approx(5.540)
    assert p.required == pytest.approx(4.343)
    # data path starts at the launching flop's Q pin, the clock tree is dropped
    assert p.stages[0].pin == "b_q[1]$_DFF_PN0_/Q"
    assert p.stages[-1].pin == "zero$_DFF_PN0_/D"
    assert p.logic_depth == 24
    assert p.max_fanout == 6
    assert p.data_delay == pytest.approx(5.540 - 0.392, abs=1e-3)
    summary = p.summary()
    assert summary["kind"] == "reg2reg"
    assert summary["common_cells"]["fa"] == 6
    assert "fa_2" in summary["worst_cell"]


IN2OUT = """
Startpoint: a (input port clocked by clk)
Endpoint: y (output port clocked by clk)
Path Group: clk
Path Type: max

Fanout     Cap    Slew   Delay    Time   Description
-----------------------------------------------------------------------------
                          0.00    0.00   clock clk (rise edge)
                          0.00    0.00   clock network delay (propagated)
                          1.00    1.00 ^ input external delay
     1    0.00    0.00    0.00    1.00 ^ a (in)
                                         a (net)
                  0.00    0.00    1.00 ^ u1/A (sky130_fd_sc_hd__buf_1)
    20    0.10    1.80    0.90    1.90 ^ u1/X (sky130_fd_sc_hd__buf_1)
                                         n1 (net)
                  1.80    0.20    2.10 ^ y (out)
                                  2.10   data arrival time

                          2.00    2.00   clock clk (rise edge)
                          0.00    2.00   clock network delay (propagated)
                          0.00    2.00   clock reconvergence pessimism
                         -1.00    1.00   output external delay
                                  1.00   data required time
-----------------------------------------------------------------------------
                                  1.00   data required time
                                 -2.10   data arrival time
-----------------------------------------------------------------------------
                                 -1.10   slack (VIOLATED)
"""


def test_port_to_port_path():
    (p,) = parse_report_checks(IN2OUT)
    assert p.kind == "in2out"
    assert p.slack == pytest.approx(-1.10)
    assert p.max_fanout == 20
    assert p.max_slew == pytest.approx(1.80)
    assert p.wire_delay == pytest.approx(0.20)
    assert p.logic_depth == 2  # the input port row and the buffer


def test_empty_and_garbage_input():
    assert parse_report_checks("") == []
    s = parse_signoff_log("nothing useful here")
    assert s.wns is None and s.area is None and not s.passes
