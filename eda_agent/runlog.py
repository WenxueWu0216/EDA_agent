"""JSON run logs: one file per design run, one record per round."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class RoundRecord:
    round: int
    changes: dict[str, Any]
    rationale: str
    source: str
    settings: dict[str, Any]
    flow_ok: bool
    wns: float | None = None
    tns: float | None = None
    hold_wns: float | None = None
    area: float | None = None
    area_delta_pct: float | None = None
    equivalence: dict[str, str] = field(default_factory=dict)
    accepted: bool = False
    reasons: list[str] = field(default_factory=list)
    runtime_s: float = 0.0
    top_path: dict[str, Any] | None = None
    llm: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunLog:
    design: str
    target_period: float
    policy: str
    max_rounds: int
    area_tolerance: float
    stop_after: str
    rtl_digest: str
    started: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))
    rounds: list[RoundRecord] = field(default_factory=list)
    final: dict[str, Any] = field(default_factory=dict)

    def add(self, rec: RoundRecord) -> None:
        self.rounds.append(rec)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2))
        return path


def load_logs(directory: str | Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))]
