"""Command line interface: `eda-agent {flow,equiv,run,benchmark,calibrate,summary}`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .agent import Agent
from .benchmark import discover, run_benchmark
from .calibrate import calibrate
from .config import DesignSpec
from .flow import DEFAULT_IMAGE, DockerRunner, OrfsFlow
from .guard import Guard, YosysAbcEquivalence
from .llm import DEFAULT_MODEL, LLMCache, LLMPolicy
from .policy import RuleBasedPolicy
from .summary import summarize_dir


def _parse_sets(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items:
        k, _, v = it.partition("=")
        out[k.strip()] = v.strip()
    return out


def _make_policy(args):
    if args.policy == "rules":
        return RuleBasedPolicy()
    return LLMPolicy(model=args.model, cache=LLMCache(args.cache))


def _make_agent(args) -> Agent:
    runner = DockerRunner(image=args.image)
    return Agent(
        flow=OrfsFlow(runner, stop_after=args.stop_after),
        guard=Guard(YosysAbcEquivalence(runner), area_tolerance=args.area_tolerance,
                    check_pnr_netlist=not args.synth_only_equiv),
        policy=_make_policy(args),
        max_rounds=args.max_rounds,
        work_dir=args.work_dir,
        stop_after=args.stop_after,
    )


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--image", default=DEFAULT_IMAGE, help="ORFS Docker image")
    p.add_argument("--stop-after", default="grt", choices=["grt", "route", "finish"],
                   help="last ORFS stage before sign-off STA (default: global route)")
    p.add_argument("--work-dir", default="runs", help="where flow run directories go")


def _add_agent_opts(p: argparse.ArgumentParser) -> None:
    _add_common(p)
    p.add_argument("--policy", choices=["rules", "llm"], default="rules")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--cache", default=".eda_agent_cache/llm_cache.json")
    p.add_argument("--max-rounds", type=int, default=8)
    p.add_argument("--area-tolerance", type=float, default=0.10,
                   help="max allowed area growth vs. baseline, as a fraction (default 0.10)")
    p.add_argument("--synth-only-equiv", action="store_true",
                   help="only check RTL vs synthesized netlist (skip RTL vs P&R netlist)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="eda-agent", description=__doc__)
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("flow", help="run the flow once and print sign-off timing")
    p.add_argument("design")
    p.add_argument("--set", action="append", default=[], metavar="KNOB=VALUE")
    _add_common(p)

    p = sub.add_parser("equiv", help="check RTL vs a gate-level netlist")
    p.add_argument("design")
    p.add_argument("netlist")
    p.add_argument("--image", default=DEFAULT_IMAGE)

    p = sub.add_parser("run", help="run the agent on one design")
    p.add_argument("design")
    p.add_argument("--log", help="JSON log path (default results/<policy>/<design>.json)")
    _add_agent_opts(p)

    p = sub.add_parser("benchmark", help="run the agent on every design")
    p.add_argument("--designs-dir", default="designs")
    p.add_argument("--only", nargs="*")
    p.add_argument("--out", help="output directory (default results/<policy>)")
    p.add_argument("--jobs", type=int, default=2)
    _add_agent_opts(p)

    p = sub.add_parser("calibrate", help="set a design's target clock from its baseline")
    p.add_argument("designs", nargs="+")
    p.add_argument("--factor", type=float, default=0.85,
                   help="target = factor * fastest period the baseline closes (default 0.85)")
    p.add_argument("--write", action="store_true", help="store the target in design.json")
    p.add_argument("--jobs", type=int, default=2)
    _add_common(p)

    p = sub.add_parser("summary", help="print the summary table for a results directory")
    p.add_argument("results_dir")
    p.add_argument("--format", choices=["md", "csv"], default="md")

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    if args.cmd == "summary":
        print(summarize_dir(args.results_dir, args.format))
        return 0

    if args.cmd == "equiv":
        spec = DesignSpec.load(args.design)
        status, detail = YosysAbcEquivalence(DockerRunner(args.image)).check(spec, Path(args.netlist))
        print(f"{status}: {detail}")
        return 0 if status == "equivalent" else 1

    if args.cmd == "flow":
        spec = DesignSpec.load(args.design)
        settings = spec.baseline_settings().with_changes(_parse_sets(args.set))
        flow = OrfsFlow(DockerRunner(args.image), stop_after=args.stop_after)
        res = flow.run(spec, settings, Path(args.work_dir) / spec.name / "manual")
        if not res.ok:
            print(res.error, file=sys.stderr)
            return 1
        t = res.timing
        print(json.dumps({"wns": t.wns, "tns": t.tns, "hold_wns": t.hold_wns, "area": t.area,
                          "runtime_s": res.runtime_s,
                          "worst_paths": [p.summary() for p in t.worst_paths(3)]}, indent=2))
        return 0

    if args.cmd == "calibrate":
        from concurrent.futures import ThreadPoolExecutor

        flow = OrfsFlow(DockerRunner(args.image), stop_after=args.stop_after)
        specs = [DesignSpec.load(d) for d in args.designs]
        work = Path(args.work_dir) / "calibrate"
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(lambda s: calibrate(flow, s, work / s.name, args.factor, args.write), specs))
        for r in results:
            print(f"{r['design']:10s} base={r['base_period']:.3f}ns target={r['target_period']:.2f}ns")
        return 0

    if args.cmd == "run":
        spec = DesignSpec.load(args.design)
        out = args.log or f"results/{args.policy}/{spec.name}.json"
        res = _make_agent(args).run(spec, out_log=out)
        print(json.dumps(res.runlog.final, indent=2))
        print(f"log written to {out}")
        return 0

    if args.cmd == "benchmark":
        specs = discover(args.designs_dir, args.only)
        out = args.out or f"results/{args.policy}"
        print(run_benchmark(lambda: _make_agent(args), specs, out, jobs=args.jobs))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
