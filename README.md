# EDA Agent

An agent that drives an open-source RTL-to-layout flow and closes timing by itself.
It runs **Yosys** synthesis and **OpenROAD** place-and-route (through
[OpenROAD-flow-scripts](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts)
on the free **SkyWater sky130hd** PDK), reads the OpenSTA timing reports, works out
why the worst paths fail, and edits clock constraints and flow settings round by
round until timing passes or a round limit is hit.

Every edit is re-run through the full flow and passes a guard before it is kept:
the netlist must be formally equivalent to the RTL, area may not grow beyond a
budget, and timing must actually improve. The agent can only touch constraints and
flow settings, never the RTL.

## What it does

1. **Flow runner**: generates an ORFS `config.mk` and an SDC from a design spec plus
   the current knob settings. It then runs synthesis, floorplan, placement, CTS and
   global routing in the official `openroad/orfs` Docker image, followed by an
   independent sign-off STA run.
2. **Report parser**: parses OpenSTA `report_checks` / `report_worst_slack` /
   `report_tns` / `report_design_area` into structured paths (start/end, path type,
   logic depth, fanout, slew, cell vs. wire delay, dominant cell types).
3. **Agent loop**: diagnoses the worst failing paths and proposes the next change.
   That can be a constraint change (over-constrain the optimization clock, extra
   setup uncertainty, max fanout) or a flow setting (ABC area/speed script,
   utilization, placement density, repair_timing margin, post-placement repair,
   gate cloning, pin swap, last-gasp repair, timing-driven placement).
4. **Guard**: re-runs the flow after every change and rejects the edit if
   * the RTL hash changed,
   * the flow failed,
   * the RTL and the **synthesized** netlist, or the RTL and the **post-P&R**
     netlist, are not proven equivalent (Yosys miter + ABC `dprove`),
   * standard-cell area exceeds the baseline by more than the budget (10% by default), or
   * WNS/TNS did not improve.
5. **Logging**: every round (change, rationale, WNS, TNS, hold WNS, area, area delta,
   equivalence verdicts, accept/reject reasons, runtime, worst-path summary) goes to a
   JSON file, and `eda-agent summary` turns a directory of logs into a table.

Two policies propose changes:

* `rules` is deterministic heuristics. It needs no API key and is used in tests/CI
  and as the fallback.
* `llm` asks **Claude Haiku** (`claude-haiku-5-5`, low effort) for the next change.
  The prompt holds only the parsed worst-path summaries, current knob values and
  ranges, and a short history, about 2-3 KB of JSON and never a raw report.
  Responses are cached on disk keyed by a hash of (model, prompt), so reruns make
  no paid calls. Invalid or out-of-range answers fall back to the rule policy.

## Architecture

```mermaid
flowchart LR
    spec[design.json + RTL] --> agent
    subgraph agent[Agent loop]
        direction TB
        policy[Policy<br/>rules or Claude Haiku<br/>+ response cache] -->|knob changes| settings[FlowSettings<br/>bounded knobs]
    end
    settings --> flow
    subgraph flow[Flow runner - openroad/orfs Docker]
        direction TB
        cfg[config.mk + flow SDC] --> yosys[Yosys synth] --> pnr[OpenROAD floorplan / place / CTS / global route]
        pnr --> sta[Sign-off STA<br/>fixed target SDC]
    end
    sta -->|report_checks, WNS/TNS, area| parser[Report parser]
    pnr -->|synth + P&R netlists| guard
    parser --> guard[Guard<br/>RTL hash, equivalence, area budget, improvement]
    guard -->|accept / reject + reasons| agent
    guard --> log[(JSON run log)] --> summary[Summary table]
```

```
eda_agent/
  config.py     design spec, bounded knobs, SDC + ORFS variable generation
  flow.py       Docker runner, ORFS flow, sign-off STA script
  parser.py     OpenSTA report parser
  guard.py      equivalence checker (Yosys + ABC) and acceptance rules
  policy.py     rule-based policy and diagnosis
  llm.py        Claude Haiku policy, prompt builder, response cache
  agent.py      the agent loop
  runlog.py     JSON run logs
  summary.py    summary table generator (markdown / csv)
  calibrate.py  benchmark target calibration
  benchmark.py  runs every design, writes logs + summary
  cli.py        `eda-agent` command
designs/        10 benchmark designs (RTL + design.json)
sim/            self-checking Icarus testbenches for the hand-written designs
tests/          pytest unit tests (flow and formal tools mocked)
results/        benchmark logs and summary from the run reported below
```

### Two SDCs: what the optimizer sees vs. what "passing" means

The agent is allowed to *tighten* the constraints the optimizer works against.
It can over-constrain the clock, add setup uncertainty or cap fanout. It can never
relax the target. Every run is judged by a separate sign-off STA step that reloads
the routed database with a **fixed** SDC (target period, IO delays = 20% of the
target), so "timing passes" always means the original spec is met. Timing passes when
setup WNS ≥ 0 and hold WNS ≥ 0 at sign-off.

### Equivalence check

For each candidate the guard builds a sequential miter in Yosys. The reference side
is the RTL through Yosys' generic synthesis with no ABC and no technology mapping,
so none of the agent's knobs affect it. The implementation side is the gate-level
netlist, with cell functions taken from the sky130 liberty file. ABC `dprove`
(BMC + induction + PDR) must prove the miter output can never be asserted. That is
done twice, once for the synthesized netlist and once for the post-P&R netlist,
which includes resizing, buffering and cloning. Anything other than a proof is a
rejection, including *undecided*. The checker was validated on
mutated netlists (one NAND2 swapped for a NOR2): ABC returns a counterexample for
the ALU and *undecided* for picorv32, so both are rejected.

## Setup

Requirements: Docker, Python ≥ 3.10.

```bash
# 1. Get the official OpenROAD-flow-scripts image (Yosys, OpenROAD, sky130 PDK, ~7 GB)
docker pull openroad/orfs:latest
# If Docker Hub rate-limits you, the same image is on Google's mirror:
#   docker pull mirror.gcr.io/openroad/orfs:latest
#   docker tag mirror.gcr.io/openroad/orfs:latest openroad/orfs:latest

# 2. Install the package
pip install -e ".[dev]"          # add ,llm for the Claude policy: pip install -e ".[dev,llm]"

# 3. (optional) LLM policy: the key is read from the environment, never from a file
export ANTHROPIC_API_KEY=...
```

A different image tag can be selected with `--image` or `EDA_AGENT_ORFS_IMAGE`.
The results below were produced with ORFS image `openroad/orfs:latest` pulled on
2026-12-07 (OpenROAD `26Q4-2853-g93e80ffb10`, Yosys `0.68+post`).

## Usage

```bash
# One flow run with the baseline settings (or overrides) and sign-off timing as JSON
eda-agent flow designs/alu32 --set abc_area=false --set setup_slack_margin=0.2

# Equivalence check of any netlist against the RTL
eda-agent equiv designs/alu32 runs/alu32/manual/synth.v

# Run the agent on one design (offline rule-based policy)
eda-agent run designs/alu32 --policy rules --max-rounds 8

# Same with Claude Haiku (needs ANTHROPIC_API_KEY; responses cached in .eda_agent_cache/)
eda-agent run designs/alu32 --policy llm

# Full benchmark and summary table
eda-agent benchmark --policy rules --jobs 3 --out results/rules
eda-agent summary results/rules            # markdown
eda-agent summary results/rules --format csv

# Re-derive the benchmark targets (see below)
eda-agent calibrate designs/* --factor 0.85 --write
```

Useful options: `--area-tolerance` (default `0.10`; `0` forbids any area growth),
`--max-rounds` (default 8), `--stop-after {grt,route,finish}` (default `grt`, see
limitations), `--synth-only-equiv`.

Tests (no Docker, no API key, under a second):

```bash
pytest -q
sim/run.sh          # RTL self-checks, needs Icarus Verilog
```

## Benchmark

Ten designs, each with registered inputs and outputs:

| Design | Description |
|---|---|
| picorv32 | PicoRV32 RV32I core (YosysHQ, ISC license), native memory interface, no MUL/DIV/IRQ |
| alu32 | 32-bit ALU: add/sub/logic/shifts/compares and a 16x16 multiply |
| fifo | 16x32 synchronous FIFO with a running checksum on the read port |
| mult16 | 16x16 signed/unsigned multiplier |
| uart | UART TX/RX, 16x oversampling, parity, majority-vote receiver |
| fir8 | 8-tap FIR, 12-bit samples, programmable coefficients |
| crc32 | CRC-32 over a full 32-bit word per cycle |
| gcd32 | Iterative 32-bit GCD |
| sorter8 | Bitonic sorting network for eight 8-bit keys |
| mac16 | 16x16 multiply-accumulate with 40-bit accumulator and saturation |

**Baseline recipe** (the "default settings"): ORFS defaults on sky130hd with the
ABC *area* script, 50% core utilization, placement density 0.60, no
post-placement repair, no extra margins, and flow SDC = sign-off SDC.

**How the targets were chosen.** `eda-agent calibrate` bisects for the smallest
clock period at which the baseline recipe passes sign-off (to 2%), `P_base`, and sets
the benchmark target to `0.85 × P_base`. So every design fails with default settings
and needs about 15% more speed. The factor was fixed before any agent run.
`P_base` and the factor are stored in each `design.json`.

RESULTS_PLACEHOLDER

## Limitations

* **Sign-off parasitics come from global routing, not detailed routing.** By
  default the flow stops after global routing (`--stop-after grt`), and sign-off
  STA uses `estimate_parasitics -global_routing`. This keeps one round to a few
  minutes. Detailed routing plus SPEF extraction (`--stop-after route` or `finish`)
  is supported but was not used for the benchmark. Only the typical corner
  (tt, 25 °C, 1.80 V) is analysed.
* **The area guard allows some growth.** By default a change is rejected only if
  standard-cell area grows by more than 10% over the baseline. Timing repair
  almost always adds buffers, so a strict "no area growth" rule would reject
  nearly every fix. Running with `--area-tolerance 0` enforces the strict rule.
* **What the equivalence check assumes.** The netlist is compared with
  registers mapped one to one from zero initial state, with no retiming. That
  holds because none of the knobs enable retiming. A result of *undecided* is
  treated as a rejection, so a slow proof can cost a good edit, but it can never
  let a bad edit through.
* **The benchmark targets come from the baseline itself.** Each target is
  0.85 × the fastest clock the baseline closes. That gives every design a gap of
  the same relative size, but it is a synthetic choice, not a real product spec.
  Some gaps cannot be closed at all with the knobs available, because the agent
  cannot change the micro-architecture and the knob space is small.
* **There was no held-out set.** The rule policy was written and debugged on these
  same ten designs. The thresholds were not tuned to the final count, but nothing
  checks how well the rules carry over to other designs.
* **The LLM policy was not benchmarked.** It is implemented and unit-tested with a
  mocked client, but the environment that produced these results had no
  `ANTHROPIC_API_KEY`. All numbers above come from the rule-based policy.
* Results depend on the ORFS image version. A different OpenROAD build can move
  the calibrated targets and the outcomes.
