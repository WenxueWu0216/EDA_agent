"""Runs OpenROAD-flow-scripts (Yosys + OpenROAD) inside the official Docker image."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .config import DesignSpec, FlowSettings, flow_sdc, orfs_variables, render_config_mk, signoff_sdc
from .parser import TimingSummary, parse_signoff_log

DEFAULT_IMAGE = os.environ.get("EDA_AGENT_ORFS_IMAGE", "openroad/orfs:latest")
PLATFORM_DIR = "/OpenROAD-flow-scripts/flow/platforms/sky130hd"
LIB_FILE = f"{PLATFORM_DIR}/lib/sky130_fd_sc_hd__tt_025C_1v80.lib"

# ORFS make target -> database written by that stage.
STAGE_ODB = {"grt": "5_1_grt.odb", "route": "5_route.odb", "finish": "6_final.odb"}

# Independent sign-off STA: reload the final database, apply the fixed target
# SDC (not the agent-edited one) and report. Also dumps the P&R netlist for the
# equivalence guard.
SIGNOFF_TCL = r"""
read_liberty $::env(SIGNOFF_LIB)
read_db $::env(SIGNOFF_ODB)
read_sdc $::env(SIGNOFF_SDC)
source $::env(SIGNOFF_RC)
set_propagated_clock [all_clocks]
if { [file exists $::env(SIGNOFF_SPEF)] } {
  read_spef $::env(SIGNOFF_SPEF)
  puts "EDA_AGENT_PARASITICS spef"
} elseif { [grt::have_routes] } {
  estimate_parasitics -global_routing
  puts "EDA_AGENT_PARASITICS global_routing"
} else {
  estimate_parasitics -placement
  puts "EDA_AGENT_PARASITICS placement"
}
puts "EDA_AGENT_BEGIN_MAX"
report_checks -path_delay max -group_path_count 5 -endpoint_path_count 1 \
  -fields {slew cap input net fanout} -format full_clock_expanded -digits 3
puts "EDA_AGENT_END_MAX"
puts "EDA_AGENT_SUMMARY"
report_worst_slack -max -digits 3
report_worst_slack -min -digits 3
report_tns -digits 3
report_design_area
write_verilog $::env(SIGNOFF_NETLIST)
"""


@dataclass
class FlowResult:
    ok: bool
    run_dir: Path
    timing: TimingSummary | None = None
    synth_netlist: Path | None = None
    pnr_netlist: Path | None = None
    runtime_s: float = 0.0
    error: str = ""
    extra: dict = field(default_factory=dict)


class Flow(Protocol):
    def run(self, spec: DesignSpec, settings: FlowSettings, run_dir: Path) -> FlowResult: ...


class DockerRunner:
    """Thin wrapper around `docker run` with the ORFS environment sourced."""

    def __init__(self, image: str = DEFAULT_IMAGE, docker: str = "docker"):
        self.image = image
        self.docker = docker

    def run(self, script: str, mounts: list[tuple[Path, str, bool]], timeout: float,
            env: dict[str, str] | None = None, log_path: Path | None = None) -> subprocess.CompletedProcess:
        cmd = [self.docker, "run", "--rm"]
        if hasattr(os, "getuid") and os.getuid() != 0:
            cmd += ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"]
        for host, container, read_only in mounts:
            cmd += ["-v", f"{Path(host).resolve()}:{container}{':ro' if read_only else ''}"]
        for k, v in (env or {}).items():
            cmd += ["-e", f"{k}={v}"]
        cmd += [self.image, "bash", "-c", f"source /OpenROAD-flow-scripts/env.sh >/dev/null && {script}"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if log_path is not None:
            log_path.write_text(proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else ""))
        return proc


class OrfsFlow:
    """Synthesis + floorplan + placement + CTS + routing via ORFS, then sign-off STA."""

    def __init__(self, runner: DockerRunner | None = None, stop_after: str = "grt",
                 timeout: float = 3600, keep_databases: bool = False):
        if stop_after not in STAGE_ODB:
            raise ValueError(f"stop_after must be one of {sorted(STAGE_ODB)}")
        self.runner = runner or DockerRunner()
        self.stop_after = stop_after
        self.timeout = timeout
        self.keep_databases = keep_databases

    def prepare(self, spec: DesignSpec, settings: FlowSettings, run_dir: Path) -> None:
        run_dir.mkdir(parents=True, exist_ok=True)
        variables = orfs_variables(spec, settings, rtl_dir="/rtl", sdc_path="/run/flow.sdc")
        (run_dir / "config.mk").write_text(render_config_mk(variables))
        (run_dir / "flow.sdc").write_text(flow_sdc(spec, settings))
        (run_dir / "signoff.sdc").write_text(signoff_sdc(spec))
        (run_dir / "signoff.tcl").write_text(SIGNOFF_TCL)

    def run(self, spec: DesignSpec, settings: FlowSettings, run_dir: Path) -> FlowResult:
        run_dir = Path(run_dir)
        if run_dir.exists():
            shutil.rmtree(run_dir)
        self.prepare(spec, settings, run_dir)
        base = f"/run/orfs/results/sky130hd/{spec.name}/base"
        env = {
            "SIGNOFF_LIB": LIB_FILE,
            "SIGNOFF_ODB": f"{base}/{STAGE_ODB[self.stop_after]}",
            "SIGNOFF_SPEF": f"{base}/6_final.spef" if self.stop_after == "finish" else "/nonexistent",
            "SIGNOFF_SDC": "/run/signoff.sdc",
            "SIGNOFF_RC": f"{PLATFORM_DIR}/setRC.tcl",
            "SIGNOFF_NETLIST": "/run/pnr.v",
        }
        script = (
            f"make -C /OpenROAD-flow-scripts/flow DESIGN_CONFIG=/run/config.mk "
            f"WORK_HOME=/run/orfs {self.stop_after} > /run/flow.log 2>&1 && "
            f"openroad -no_init -exit /run/signoff.tcl > /run/signoff.log 2>&1"
        )
        t0 = time.time()
        try:
            proc = self.runner.run(script, mounts=[(spec.root, "/rtl", True), (run_dir, "/run", False)],
                                   timeout=self.timeout, env=env, log_path=run_dir / "docker.log")
        except subprocess.TimeoutExpired:
            return FlowResult(False, run_dir, runtime_s=time.time() - t0, error="flow timed out")
        runtime = time.time() - t0

        result = FlowResult(ok=proc.returncode == 0, run_dir=run_dir, runtime_s=round(runtime, 1))
        if proc.returncode != 0:
            result.error = _tail(run_dir / "flow.log", 200) or _tail(run_dir / "signoff.log") or proc.stderr[-2000:]
            return result

        result.timing = parse_signoff_log((run_dir / "signoff.log").read_text())
        synth = run_dir / f"orfs/results/sky130hd/{spec.name}/base/1_2_yosys.v"
        if synth.exists():
            shutil.copy(synth, run_dir / "synth.v")
            result.synth_netlist = run_dir / "synth.v"
        if (run_dir / "pnr.v").exists():
            result.pnr_netlist = run_dir / "pnr.v"
        if result.timing.wns is None or result.timing.area is None:
            result.ok = False
            result.error = "could not parse sign-off timing report"
        if not self.keep_databases:
            _prune(run_dir / "orfs")
        return result


def error_summary(error: str) -> str:
    """One line for logs: the first tool [ERROR ...] message if there is one, else the last line."""
    lines = [ln.strip() for ln in (error or "").splitlines() if ln.strip()]
    for ln in lines:
        if "[ERROR" in ln:
            return ln
    return lines[-1] if lines else "unknown"


def _tail(path: Path, n: int = 40) -> str:
    if not path.exists():
        return ""
    return "\n".join(path.read_text(errors="replace").splitlines()[-n:])


def _prune(orfs_dir: Path) -> None:
    """Drop the large intermediate databases; keep logs, reports and netlists."""
    for pattern in ("results/**/*.odb", "objects/**/*.blib", "results/**/*.rtlil", "results/**/*.guide"):
        for p in orfs_dir.glob(pattern):
            p.unlink(missing_ok=True)
