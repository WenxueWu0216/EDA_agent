import json

from eda_agent.agent import Agent
from eda_agent.guard import NOT_EQUIVALENT, Guard
from eda_agent.policy import Context, RuleBasedPolicy, diagnose

from fakes import FakeChecker, ModelFlow, make_path


def agent(tmp_path, flow=None, checker=None, policy=None, **kw):
    return Agent(flow=flow or ModelFlow(), guard=Guard(checker or FakeChecker(), area_tolerance=kw.pop("tol", 0.10)),
                 policy=policy or RuleBasedPolicy(), work_dir=tmp_path / "runs", **kw)


def test_agent_fixes_timing_and_logs(spec, tmp_path):
    out = tmp_path / "log.json"
    res = agent(tmp_path).run(spec, out_log=out)
    assert res.status == "fixed"
    data = json.loads(out.read_text())
    rounds = data["rounds"]
    assert rounds[0]["changes"] == {} and rounds[0]["source"] == "baseline"
    assert rounds[1]["changes"] == {"abc_area": False}
    for r in rounds:
        for key in ("changes", "wns", "tns", "area", "accepted", "reasons"):
            assert key in r
    assert data["final"]["wns"] >= 0
    assert data["final"]["status"] == "fixed"
    assert data["final"]["area_delta_pct"] <= 10.0


def test_agent_never_accepts_non_equivalent_edits(spec, tmp_path):
    checker = FakeChecker()
    a = agent(tmp_path, checker=checker, max_rounds=4)

    calls = {"n": 0}

    def check(spec_, netlist):
        calls["n"] += 1
        # baseline is equivalent, every later netlist is not
        return ("equivalent" if calls["n"] <= 2 else NOT_EQUIVALENT), "fake"

    checker.check = check
    res = a.run(spec)
    assert res.status == "not_fixed"
    assert all(not r.accepted for r in res.runlog.rounds[1:])
    assert res.best_settings == spec.baseline_settings()


def test_area_budget_blocks_fix(spec, tmp_path):
    res = agent(tmp_path, tol=0.0, max_rounds=5).run(spec)
    assert res.status == "not_fixed"
    assert any("area" in " ".join(r.reasons) for r in res.runlog.rounds[1:])


def test_round_limit_and_no_repeats(spec, tmp_path):
    flow = ModelFlow(base_wns=-5.0)
    res = agent(tmp_path, flow=flow, max_rounds=3).run(spec)
    assert res.status == "not_fixed"
    assert len(res.runlog.rounds) == 4
    keys = [s.key() for s in flow.runs]
    assert len(keys) == len(set(keys))


def test_already_passing(spec, tmp_path):
    flow = ModelFlow(base_wns=0.2)
    res = agent(tmp_path, flow=flow).run(spec)
    assert res.status == "already_passing"
    assert len(flow.runs) == 1


def test_flow_failure_is_rejected_and_agent_continues(spec, tmp_path):
    flow = ModelFlow(fail_on={"abc_area"})
    res = agent(tmp_path, flow=flow).run(spec)
    r1 = res.runlog.rounds[1]
    assert not r1.accepted and "flow failed" in r1.reasons[0]
    assert len(res.runlog.rounds) > 2


def test_baseline_not_equivalent_stops(spec, tmp_path):
    res = agent(tmp_path, checker=FakeChecker(NOT_EQUIVALENT)).run(spec)
    assert res.status == "baseline_failed"
    assert len(res.runlog.rounds) == 1


def _ctx(spec, wns=-0.5, fanout=4):
    from eda_agent.parser import TimingSummary
    t = TimingSummary(wns=wns, tns=wns * 3, hold_wns=0.1, area=1000.0, paths=[make_path(wns, fanout=fanout)])
    return Context(spec=spec, settings=spec.baseline_settings(), timing=t, baseline_area=1000.0,
                   area_tolerance=0.1)


def test_rules_prefer_fanout_fix_for_high_fanout_paths(spec):
    ctx = _ctx(spec, fanout=40)
    assert diagnose(ctx)["wire_dominated"]
    ctx.settings = ctx.settings.with_changes({"abc_area": False})
    p = RuleBasedPolicy().propose(ctx)
    assert "max_fanout" in p.changes


def test_rules_skip_tried_configs(spec):
    ctx = _ctx(spec)
    first = RuleBasedPolicy().propose(ctx)
    ctx.tried.add(ctx.settings.with_changes(first.changes).key())
    second = RuleBasedPolicy().propose(ctx)
    assert second.changes != first.changes


def test_rules_do_not_retry_a_rejected_edit(spec):
    from eda_agent.policy import HistoryItem
    ctx = _ctx(spec)
    ctx.history.append(HistoryItem(1, {"abc_area": False}, False, -0.9, ["no timing improvement"]))
    ctx.settings = ctx.settings.with_changes({"setup_slack_margin": 0.1})
    p = RuleBasedPolicy().propose(ctx)
    assert p.changes != {"abc_area": False}
