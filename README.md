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

## Results

Run on 2026-12-07 with the rule-based policy (`eda-agent benchmark --policy rules
--jobs 3 --max-rounds 8`), the default 10% area budget, and sign-off after global
routing. The raw per-round logs are in [`results/rules/`](results/rules/), and the table
below is the output of `eda-agent summary results/rules`. WNS/TNS are in ns, at the
fixed sign-off target.

| Design | Target (ns) | Baseline WNS | Baseline TNS | Final WNS | Final TNS | Area Δ | Rounds (acc/rej) | Result | Accepted changes vs. baseline |
|---|---|---|---|---|---|---|---|---|---|
| alu32 | 5.05 | -0.653 | -8.610 | -0.511 | -6.294 | +1.7% | 8 (5/3) | not_fixed | max_fanout=16, setup_slack_margin=0.92, place_repair_timing=True |
| crc32 | 2.76 | -0.469 | -12.603 | -0.410 | -10.933 | +2.1% | 8 (3/5) | not_fixed | max_fanout=8 |
| fifo | 2.66 | -0.526 | -107.734 | -0.394 | -62.830 | -2.3% | 8 (2/6) | not_fixed | max_fanout=16, setup_slack_margin=0.26 |
| fir8 | 7.04 | -0.975 | -14.144 | -0.850 | -13.700 | +2.0% | 8 (2/6) | not_fixed | max_fanout=16, setup_slack_margin=0.49 |
| gcd32 | 2.03 | -0.153 | -6.857 | -0.153 | -6.857 | +0.0% | 7 (0/7) | not_fixed | - |
| mac16 | 4.78 | -0.638 | -14.337 | -0.583 | -13.102 | +2.1% | 8 (3/5) | not_fixed | clock_period_scale=0.8, setup_slack_margin=0.32 |
| mult16 | 4.71 | -0.567 | -8.429 | -0.520 | -8.133 | +1.7% | 8 (3/5) | not_fixed | max_fanout=12, setup_slack_margin=0.28 |
| picorv32 | 2.69 | -0.216 | -2.628 | -0.052 | -0.194 | +3.1% | 8 (4/4) | not_fixed | max_fanout=12, setup_slack_margin=0.11, place_repair_timing=True |
| sorter8 | 7.57 | -0.920 | -47.367 | -0.539 | -29.626 | +2.9% | 8 (2/6) | not_fixed | clock_period_scale=0.9, core_utilization=40, place_density=0.55 |
| uart | 1.48 | -0.197 | -8.727 | -0.143 | -5.758 | -2.0% | 8 (3/5) | not_fixed | clock_period_scale=0.9, setup_slack_margin=0.2 |

**Fixed: 0 of 10** designs that failed timing with baseline settings (10 designs run).

**The agent closed timing on none of the ten designs.** That is the measured number.
Here is what the logs show:

* It improved WNS on 9 of 10 designs. As a share of the starting gap it closed:
  picorv32 76%, sorter8 41%, uart 27%, fifo 25%, alu32 22%, fir8 13%, crc32 13%,
  mac16 9%, mult16 8%, gcd32 0% (mean 23%, median 17%). For picorv32 the gap went from
  −216 ps to −52 ps. TNS dropped on all nine designs that improved, and area stayed
  within −2.3% to +3.1% of baseline.
* The agent evaluated 79 candidate edits in total. It accepted 27 and rejected 52:
  51 because timing did not improve (2 of those also broke the 10% area budget) and
  1 because the flow failed. That one was crc32 with post-placement repair, which
  pushed utilization over 100% so legalization failed during global routing.
* All 74 equivalence checks (RTL vs. synthesized netlist and RTL vs. P&R netlist,
  for each baseline and each candidate that passed the cheaper checks) were proven
  equivalent. No accepted edit changed logic.
* The ABC *speed* script was the rule policy's first proposal on every design and
  made WNS worse every time (0 of 10 accepted). The edits that helped were
  repair_timing setup margin (accepted on 7 designs), fanout caps (6), and
  over-constraining the optimization clock (3).
* For gcd32 every one of the seven edits made timing worse than the baseline, and the
  policy ran out of untried ideas after round 7.

**Why the number is zero.** Each target is 15% faster than the fastest clock the
baseline recipe can meet (see calibration above), and that factor was fixed before
any agent run. The default ORFS recipe already runs `repair_design`/`repair_timing`.
The knobs left to the agent (repair margins, fanout, utilization, placement settings,
synthesis script) recovered about a quarter of that gap on average. Closing the
whole gap would need architectural changes such as pipelining or retiming, or
different synthesis structures, and those are outside what the agent may touch.

The LLM policy was not part of this run (no API key was available), so these results
say nothing about it either way.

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
