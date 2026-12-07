"""Benchmark: run the agent on every design under a directory and tabulate results."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .agent import Agent
from .config import DesignSpec
from .summary import markdown_table

log = logging.getLogger("eda_agent")


def discover(designs_dir: str | Path, only: list[str] | None = None) -> list[DesignSpec]:
    specs = [DesignSpec.load(p) for p in sorted(Path(designs_dir).glob("*/design.json"))]
    if only:
        specs = [s for s in specs if s.name in only]
    return specs


def run_benchmark(make_agent: Callable[[], Agent], specs: list[DesignSpec], out_dir: str | Path,
                  jobs: int = 1) -> str:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def one(spec: DesignSpec):
        try:
            res = make_agent().run(spec, out_log=out_dir / f"{spec.name}.json")
            log.info("[%s] finished: %s", spec.name, res.status)
            return res.runlog.to_dict()
        except Exception:
            log.exception("[%s] agent crashed", spec.name)
            raise

    # Biggest designs first so the long poles start early.
    specs = sorted(specs, key=lambda s: -sum(p.stat().st_size for p in s.rtl_paths))
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        logs = list(pool.map(one, specs))
    logs.sort(key=lambda lg: lg["design"])
    table = markdown_table(logs)
    (out_dir / "summary.md").write_text(table + "\n")
    return table
