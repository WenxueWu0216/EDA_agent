"""Design specs and the knobs the agent is allowed to turn.

Two constraint sets exist for every design:

* the *sign-off* SDC, built from the design spec (target clock period and IO
  budget). It never changes and is what "timing passes" is judged against.
* the *flow* SDC, which the synthesis/placement/repair steps optimize against.
  The agent may tighten it (over-constrain the clock, add uncertainty, cap
  fanout) to make the optimizers work harder, but it cannot relax the target.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Knob:
    name: str
    kind: str  # "float", "int" or "bool"
    lo: float | None = None
    hi: float | None = None
    help: str = ""

    def coerce(self, value: Any) -> Any:
        if self.kind == "bool":
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        num = float(value)
        if self.lo is not None and num < self.lo:
            raise ValueError(f"{self.name}={value} below minimum {self.lo}")
        if self.hi is not None and num > self.hi:
            raise ValueError(f"{self.name}={value} above maximum {self.hi}")
        return int(round(num)) if self.kind == "int" else round(num, 4)


KNOBS: dict[str, Knob] = {
    k.name: k
    for k in [
        # Flow SDC (constraints)
        Knob("clock_period_scale", "float", 0.70, 1.0,
             "Flow SDC clock period = target period * scale (over-constraining)."),
        Knob("clock_uncertainty", "float", 0.0, 0.5,
             "Extra setup uncertainty (ns) in the flow SDC only."),
        Knob("max_fanout", "int", 0, 64,
             "set_max_fanout in the flow SDC; 0 disables the constraint."),
        # Synthesis
        Knob("abc_area", "bool", help="ABC area-oriented script (True) or speed script (False)."),
        # Floorplan / placement
        Knob("core_utilization", "int", 15, 70, "Core utilization percent."),
        Knob("place_density", "float", 0.30, 0.95, "Global placement target density."),
        Knob("timing_driven_placement", "bool", help="GPL_TIMING_DRIVEN."),
        # Buffering / repair
        Knob("setup_slack_margin", "float", 0.0, 1.0,
             "Extra setup slack (ns) repair_timing aims for."),
        Knob("tns_end_percent", "int", 5, 100, "Percent of violating endpoints repaired."),
        Knob("place_repair_timing", "bool", help="Run repair_timing after placement."),
        Knob("gate_cloning", "bool", help="Allow gate cloning in repair_timing."),
        Knob("pin_swap", "bool", help="Allow pin swapping in repair_timing."),
        Knob("last_gasp", "bool", help="Run the last-gasp repair phase."),
    ]
}


@dataclass
class FlowSettings:
    """Everything the agent may change. Defaults are the baseline recipe."""

    clock_period_scale: float = 1.0
    clock_uncertainty: float = 0.0
    max_fanout: int = 0
    abc_area: bool = True
    core_utilization: int = 50
    place_density: float = 0.60
    timing_driven_placement: bool = True
    setup_slack_margin: float = 0.0
    tns_end_percent: int = 100
    place_repair_timing: bool = False
    gate_cloning: bool = True
    pin_swap: bool = True
    last_gasp: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FlowSettings":
        s = cls()
        return s.with_changes(data)

    def with_changes(self, changes: dict[str, Any]) -> "FlowSettings":
        """Return a copy with validated changes applied. Unknown knobs raise."""
        data = self.to_dict()
        for key, value in changes.items():
            if key not in KNOBS:
                raise KeyError(f"unknown or forbidden knob: {key}")
            data[key] = KNOBS[key].coerce(value)
        new = FlowSettings(**data)
        new.validate()
        return new

    def validate(self) -> None:
        # Global placement fails if the target density is below the utilization.
        if self.place_density < self.core_utilization / 100.0 + 0.05:
            raise ValueError(
                f"place_density {self.place_density} must be at least "
                f"core_utilization/100 + 0.05 ({self.core_utilization / 100 + 0.05:.2f})"
            )

    def diff(self, other: "FlowSettings") -> dict[str, tuple[Any, Any]]:
        a, b = self.to_dict(), other.to_dict()
        return {k: (a[k], b[k]) for k in a if a[k] != b[k]}

    def key(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:12]


@dataclass
class DesignSpec:
    name: str
    top: str
    verilog_files: list[str]
    clock_port: str
    clock_period: float  # target, ns
    io_delay_fraction: float = 0.2
    description: str = ""
    baseline: dict[str, Any] = field(default_factory=dict)
    calibration: dict[str, Any] = field(default_factory=dict)
    root: Path = Path(".")

    @classmethod
    def load(cls, path: str | Path) -> "DesignSpec":
        path = Path(path)
        if path.is_dir():
            path = path / "design.json"
        data = json.loads(path.read_text())
        data["root"] = path.parent.resolve()
        return cls(**data)

    @property
    def rtl_paths(self) -> list[Path]:
        return [self.root / f for f in self.verilog_files]

    def baseline_settings(self) -> FlowSettings:
        return FlowSettings().with_changes(self.baseline)

    def rtl_digest(self) -> str:
        h = hashlib.sha256()
        for p in sorted(self.rtl_paths):
            h.update(p.name.encode())
            h.update(p.read_bytes())
        return h.hexdigest()


def _io_constraints(spec: DesignSpec, period: float) -> list[str]:
    delay = round(period * spec.io_delay_fraction, 4)
    return [
        f"set_input_delay {delay} -clock clk "
        f"[delete_from_list [all_inputs] [get_ports {spec.clock_port}]]",
        f"set_output_delay {delay} -clock clk [all_outputs]",
    ]


def signoff_sdc(spec: DesignSpec) -> str:
    """Fixed constraints that define 'timing passes'. IO budget is relative to the target."""
    lines = [f"create_clock -name clk -period {spec.clock_period} [get_ports {spec.clock_port}]"]
    lines += _io_constraints(spec, spec.clock_period)
    return "\n".join(lines) + "\n"


def flow_sdc(spec: DesignSpec, s: FlowSettings) -> str:
    """Constraints the optimizers see. Only ever tighter than the sign-off SDC."""
    period = round(spec.clock_period * s.clock_period_scale, 4)
    lines = [f"create_clock -name clk -period {period} [get_ports {spec.clock_port}]"]
    # IO delays stay anchored to the target period so over-constraining the
    # clock squeezes internal paths and IO paths alike.
    lines += _io_constraints(spec, spec.clock_period)
    if s.clock_uncertainty > 0:
        lines.append(f"set_clock_uncertainty -setup {s.clock_uncertainty} [get_clocks clk]")
    if s.max_fanout > 0:
        lines.append(f"set_max_fanout {s.max_fanout} [current_design]")
    return "\n".join(lines) + "\n"


def orfs_variables(spec: DesignSpec, s: FlowSettings, rtl_dir: str, sdc_path: str) -> dict[str, str]:
    """Translate settings into OpenROAD-flow-scripts make variables."""
    files = " ".join(f"{rtl_dir}/{f}" for f in spec.verilog_files)
    v = {
        "DESIGN_NAME": spec.top,
        "DESIGN_NICKNAME": spec.name,
        "PLATFORM": "sky130hd",
        "VERILOG_FILES": files,
        "SDC_FILE": sdc_path,
        "CORE_UTILIZATION": str(s.core_utilization),
        "PLACE_DENSITY": f"{s.place_density:.2f}",
        "ABC_AREA": "1" if s.abc_area else "0",
        "GPL_TIMING_DRIVEN": "1" if s.timing_driven_placement else "0",
        "SETUP_SLACK_MARGIN": f"{s.setup_slack_margin:g}",
        "TNS_END_PERCENT": str(s.tns_end_percent),
        "ENABLE_PLACE_REPAIR_TIMING": "1" if s.place_repair_timing else "0",
    }
    # ORFS treats these as "set means skip", so only emit them when disabling.
    if not s.gate_cloning:
        v["SKIP_GATE_CLONING"] = "1"
    if not s.pin_swap:
        v["SKIP_PIN_SWAP"] = "1"
    if not s.last_gasp:
        v["SKIP_LAST_GASP"] = "1"
    return v


def render_config_mk(variables: dict[str, str]) -> str:
    return "".join(f"export {k} = {v}\n" for k, v in variables.items())
