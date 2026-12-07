import pytest

from eda_agent.config import FlowSettings, flow_sdc, orfs_variables, signoff_sdc


def test_knob_validation():
    s = FlowSettings()
    assert s.with_changes({"core_utilization": "40"}).core_utilization == 40
    assert s.with_changes({"abc_area": "false"}).abc_area is False
    with pytest.raises(ValueError):
        s.with_changes({"clock_period_scale": 0.5})  # below the 0.70 floor
    with pytest.raises(KeyError):
        s.with_changes({"verilog_files": "evil.v"})  # RTL is not a knob
    with pytest.raises(ValueError):
        s.with_changes({"core_utilization": 60, "place_density": 0.5})


def test_settings_key_and_diff():
    a = FlowSettings()
    b = a.with_changes({"setup_slack_margin": 0.2})
    assert a.key() != b.key()
    assert a.diff(b) == {"setup_slack_margin": (0.0, 0.2)}
    assert FlowSettings.from_dict(b.to_dict()) == b


def test_signoff_sdc_never_changes_with_settings(spec):
    tight = spec.baseline_settings().with_changes({"clock_period_scale": 0.8, "clock_uncertainty": 0.2})
    assert "-period 5.0 " in signoff_sdc(spec)
    sdc = flow_sdc(spec, tight)
    assert "-period 4.0 " in sdc
    assert "set_clock_uncertainty -setup 0.2" in sdc
    # IO budgets stay tied to the target period in both files
    assert "set_input_delay 1.0 " in sdc and "set_input_delay 1.0 " in signoff_sdc(spec)


def test_orfs_variables(spec):
    s = spec.baseline_settings().with_changes({"abc_area": False, "gate_cloning": False, "max_fanout": 12})
    v = orfs_variables(spec, s, rtl_dir="/rtl", sdc_path="/run/flow.sdc")
    assert v["DESIGN_NAME"] == "top"
    assert v["VERILOG_FILES"] == "/rtl/top.v"
    assert v["ABC_AREA"] == "0"
    assert v["SKIP_GATE_CLONING"] == "1"
    assert "SKIP_PIN_SWAP" not in v
    assert "set_max_fanout 12" in flow_sdc(spec, s)
