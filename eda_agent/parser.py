"""Parsers for OpenSTA text reports (report_checks, report_worst_slack, report_tns, area)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

_ROW = re.compile(
    r"^\s*(?P<nums>-?\d[\d.\s-]*?)\s+(?P<edge>[\^v])\s+(?P<pin>\S+)\s+\((?P<cell>[^)]*)\)\s*$"
)
_FLOAT = r"(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"


@dataclass
class Stage:
    pin: str
    cell: str
    edge: str
    delay: float
    time: float
    slew: float | None = None
    cap: float | None = None
    fanout: int | None = None

    @property
    def is_output(self) -> bool:
        return self.fanout is not None


@dataclass
class TimingPath:
    startpoint: str
    endpoint: str
    start_kind: str = ""
    end_kind: str = ""
    group: str = ""
    path_type: str = "max"
    slack: float = 0.0
    arrival: float = 0.0
    required: float = 0.0
    stages: list[Stage] = field(default_factory=list)  # data path only

    @property
    def kind(self) -> str:
        """reg2reg, in2reg, reg2out, in2out, or async for recovery/removal checks."""
        if "recovery" in self.end_kind or "removal" in self.end_kind:
            return "async"
        src = "in" if "input port" in self.start_kind else "reg"
        dst = "out" if "output port" in self.end_kind else "reg"
        return f"{src}2{dst}"

    @property
    def cells(self) -> list[Stage]:
        return [s for s in self.stages if s.is_output]

    @property
    def logic_depth(self) -> int:
        return len(self.cells)

    @property
    def data_delay(self) -> float:
        if not self.stages:
            return 0.0
        first = self.stages[0]
        return round(self.arrival - (first.time - first.delay), 4)

    @property
    def cell_delay(self) -> float:
        return round(sum(s.delay for s in self.cells), 4)

    @property
    def wire_delay(self) -> float:
        return round(sum(s.delay for s in self.stages if not s.is_output), 4)

    @property
    def max_fanout(self) -> int:
        return max((s.fanout or 0 for s in self.cells), default=0)

    @property
    def max_slew(self) -> float:
        return max((s.slew or 0.0 for s in self.stages), default=0.0)

    def worst_stage(self) -> Stage | None:
        return max(self.cells, key=lambda s: s.delay, default=None)

    def summary(self) -> dict:
        """Compact, LLM-friendly description of the path."""
        worst = self.worst_stage()
        cell_types: dict[str, int] = {}
        for s in self.cells:
            base = re.sub(r"^sky130_fd_sc_hd__", "", s.cell)
            base = re.sub(r"_\d+$", "", base)
            cell_types[base] = cell_types.get(base, 0) + 1
        top = sorted(cell_types.items(), key=lambda kv: -kv[1])[:5]
        return {
            "kind": self.kind,
            "start": self.startpoint,
            "end": self.endpoint,
            "slack": self.slack,
            "data_delay": self.data_delay,
            "cell_delay": self.cell_delay,
            "wire_delay": self.wire_delay,
            "logic_depth": self.logic_depth,
            "max_fanout": self.max_fanout,
            "max_slew": round(self.max_slew, 3),
            "worst_cell": f"{worst.cell} {worst.delay:.3f}ns fanout={worst.fanout}" if worst else None,
            "common_cells": dict(top),
        }

    def to_dict(self) -> dict:
        d = asdict(self)
        d["kind"] = self.kind
        return d


def _parse_row(line: str) -> Stage | None:
    m = _ROW.match(line)
    if not m:
        return None
    nums = [float(x) for x in m.group("nums").split()]
    if len(nums) < 2:
        return None
    stage = Stage(pin=m.group("pin"), cell=m.group("cell"), edge=m.group("edge"),
                  delay=nums[-2], time=nums[-1])
    if len(nums) >= 3:
        stage.slew = nums[-3]
    if len(nums) >= 4:
        stage.cap = nums[-4]
    if len(nums) >= 5:
        stage.fanout = int(nums[-5])
    return stage


def _split_blocks(text: str) -> list[str]:
    parts = re.split(r"(?m)^(?=Startpoint: )", text)
    return [p for p in parts if p.startswith("Startpoint: ")]


def parse_path(block: str) -> TimingPath:
    lines = block.splitlines()
    head = {}
    for ln in lines[:8]:
        m = re.match(r"^(Startpoint|Endpoint|Path Group|Path Type):\s*(.*)$", ln)
        if m:
            head[m.group(1)] = m.group(2).strip()

    def split_name(v: str) -> tuple[str, str]:
        m = re.match(r"^(\S+)\s*(?:\((.*)\))?", v)
        return (m.group(1), m.group(2) or "") if m else (v, "")

    sp, sp_kind = split_name(head.get("Startpoint", ""))
    ep, ep_kind = split_name(head.get("Endpoint", ""))
    path = TimingPath(startpoint=sp, endpoint=ep, start_kind=sp_kind, end_kind=ep_kind,
                      group=head.get("Path Group", ""), path_type=head.get("Path Type", "max"))

    rows: list[Stage] = []
    arrival_seen = False
    for ln in lines:
        if not arrival_seen:
            if re.search(r"data arrival time\s*$", ln):
                arrival_seen = True
                m = re.match(r"^\s*" + _FLOAT, ln)
                if m:
                    path.arrival = float(m.group(1))
                continue
            row = _parse_row(ln)
            if row:
                rows.append(row)
        else:
            m = re.match(r"^\s*" + _FLOAT + r"\s+data required time\s*$", ln)
            if m:
                path.required = float(m.group(1))
            m = re.match(r"^\s*" + _FLOAT + r"\s+slack\b", ln)
            if m:
                path.slack = float(m.group(1))

    # Drop the launch clock network: the data path starts at the startpoint
    # cell's clock pin (registers) or at the input port row.
    start_idx = 0
    for i, r in enumerate(rows):
        if r.pin == sp or r.pin.startswith(sp + "/"):
            start_idx = i
            break
    data = rows[start_idx:]
    # For a register startpoint the first row is its clock pin; the cell's
    # clock-to-Q row follows and is kept.
    if data and data[0].pin.startswith(sp + "/") and not data[0].is_output:
        data = data[1:]
    path.stages = data
    return path


def parse_report_checks(text: str) -> list[TimingPath]:
    return [parse_path(b) for b in _split_blocks(text)]


@dataclass
class TimingSummary:
    wns: float | None = None  # setup worst slack (ns); negative means failing
    tns: float | None = None
    hold_wns: float | None = None
    area: float | None = None  # standard-cell area, um^2
    utilization: float | None = None
    parasitics: str = ""
    paths: list[TimingPath] = field(default_factory=list)

    @property
    def setup_ok(self) -> bool:
        return self.wns is not None and self.wns >= 0

    @property
    def hold_ok(self) -> bool:
        return self.hold_wns is None or self.hold_wns >= 0

    @property
    def passes(self) -> bool:
        return self.setup_ok and self.hold_ok

    def worst_paths(self, n: int = 3, include_async: bool = False) -> list[TimingPath]:
        ps = [p for p in self.paths if include_async or p.kind != "async"]
        return sorted(ps, key=lambda p: p.slack)[:n]


def _section(text: str, begin: str, end: str | None) -> str:
    i = text.find(begin)
    if i < 0:
        return ""
    i += len(begin)
    j = text.find(end, i) if end else -1
    return text[i:] if j < 0 else text[i:j]


def parse_signoff_log(text: str) -> TimingSummary:
    """Parse the log written by the sign-off STA script (see flow.SIGNOFF_TCL)."""
    s = TimingSummary()
    m = re.search(r"EDA_AGENT_PARASITICS (\S+)", text)
    if m:
        s.parasitics = m.group(1)
    s.paths = parse_report_checks(_section(text, "EDA_AGENT_BEGIN_MAX", "EDA_AGENT_END_MAX"))
    summary = _section(text, "EDA_AGENT_SUMMARY", None)
    for pattern, attr in [
        (r"worst slack max " + _FLOAT, "wns"),
        (r"worst slack min " + _FLOAT, "hold_wns"),
        (r"tns max " + _FLOAT, "tns"),
    ]:
        m = re.search(pattern, summary)
        if m:
            setattr(s, attr, float(m.group(1)))
    m = re.search(r"Design area " + _FLOAT + r" u(?:m\^2|\^2)\s+" + _FLOAT + "% utilization", summary)
    if m:
        s.area = float(m.group(1))
        s.utilization = float(m.group(2))
    return s
