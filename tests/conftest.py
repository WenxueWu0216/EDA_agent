import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from eda_agent.config import DesignSpec  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def spec(tmp_path) -> DesignSpec:
    (tmp_path / "top.v").write_text("module top(input clk, input a, output reg y); "
                                    "always @(posedge clk) y <= a; endmodule\n")
    (tmp_path / "design.json").write_text(json.dumps({
        "name": "toy", "top": "top", "verilog_files": ["top.v"], "clock_port": "clk",
        "clock_period": 5.0, "baseline": {},
    }))
    return DesignSpec.load(tmp_path)


@pytest.fixture
def alu_log() -> str:
    return (FIXTURES / "signoff_alu32.log").read_text()
