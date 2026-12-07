from eda_agent.agent import Agent
from eda_agent.guard import Guard
from eda_agent.policy import RuleBasedPolicy
from eda_agent.runlog import load_logs
from eda_agent.summary import csv_table, markdown_table

from fakes import FakeChecker, ModelFlow


def test_summary_table(spec, tmp_path):
    out = tmp_path / "logs"
    Agent(ModelFlow(), Guard(FakeChecker()), RuleBasedPolicy(), work_dir=tmp_path / "r").run(
        spec, out_log=out / "toy.json")
    logs = load_logs(out)
    md = markdown_table(logs)
    assert "| toy | 5 |" in md
    assert "**Fixed: 1 of 1**" in md
    csv = csv_table(logs)
    assert csv.splitlines()[0].startswith("design,target_ns")
    assert "toy,5.0" in csv
