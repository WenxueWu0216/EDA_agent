import json

import pytest

from eda_agent.calibrate import calibrate
from eda_agent.flow import FlowResult
from eda_agent.parser import TimingSummary


class ThresholdFlow:
    """Baseline closes timing at any period >= 3.3ns."""

    def __init__(self):
        self.periods = []

    def run(self, spec, settings, run_dir):
        self.periods.append(spec.clock_period)
        wns = round(spec.clock_period - 3.3, 3)
        return FlowResult(ok=True, run_dir=run_dir, timing=TimingSummary(wns=wns, tns=min(0, wns), area=1.0))


def test_calibrate_brackets_and_writes_target(spec, tmp_path):
    flow = ThresholdFlow()
    out = calibrate(flow, spec, tmp_path, factor=0.85, write=True)
    assert 3.3 <= out["base_period"] <= 3.3 * 1.02 + 1e-9
    assert out["target_period"] == pytest.approx(round(out["base_period"] * 0.85, 2))
    data = json.loads((spec.root / "design.json").read_text())
    assert data["clock_period"] == out["target_period"]
    assert data["calibration"]["factor"] == 0.85
    assert all(t["passes"] == (t["period"] >= 3.3) for t in out["trace"])
    assert len(flow.periods) < 15
