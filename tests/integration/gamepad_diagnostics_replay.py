"""明示実行する20枠の模擬再生。実機・ブラウザー・人による成績を表さない。"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import csv
import json

from tests.runtime.test_gamepad_diagnostics import supplement
from tests.runtime.test_gamepad_study import plan, probe, report, study
from tests.runtime.test_trial_runner import Clock, message
from xpotato_sim.runtime.experiment.edited_condition import resolve_condition
from xpotato_sim.runtime.experiment.trial_analysis import load_validated_trial
from xpotato_sim.runtime.experiment.trial_runner import TrialRunner


def _axes(task, slot, tick):
    if task == "transport" and slot != 3:
        a, b = (1, 0) if 0 < tick < 317 else ((0, -.28) if 317 <= tick < 521 else (0, 0))
        return [a, b, -a, b]
    if task == "spring" and slot != 4:
        return [0, 0, .7 if 0 < tick < 407 else 0, 0]
    return [0]*4


def _simulate(p, revision, session, key):
    task, phase, slot = key
    cue = plan.read(session)["trials"][slot-1]["condition_id"]
    doc = plan.read(session.parent/(cue+".json"))
    guide = plan.guide_for(f"{task}:{phase}:{slot}:software", doc)
    profile, limits, _ = resolve_condition(doc)
    clock = Clock()
    runner = TrialRunner(result_root=p/"trials", software_revision=revision, clock=clock)
    controls = json.loads(message())
    try:
        ticket = runner.prepare(profile, limits)
        runner.start(ticket, input_provenance={"source": "software-validation-fixture", "pilot": guide})
        for n in range(1201):
            axes = _axes(task, slot, n)
            clock.sleep(profile.dt_s)
            controls.update(sequence=n, timestamp_s=n/60)
            controls["gamepad"].update(raw_axes=axes, axes=axes, zero_state=not any(axes))
            runner.ingest(ticket, json.dumps(controls), received_at_s=clock())
            runner.advance(ticket)
    finally:
        runner.close()
    td = p/"trials"/ticket.trial_id
    data = load_validated_trial(td).analysis()
    # 画面計測と時刻はスタブ。表示品質・実時間比・休憩時間の実証には使わない。
    observation = dict(probe(), meter=cue == "g_on", peakRight=1,
                       exampleMs=300 if task == "spring" and phase == "practice" else 0)
    plan.write(td/"operator.json", {
        "schema_version": "pilot-observation/v1",
        "ticket": {k: data[k] for k in ("trial_id", "epoch", "condition_sha256")},
        "terminal_sha256": data["terminal_sha256"], "guide": guide, "observation": observation})


def _snapshot(root):
    return {p: sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()}


def _csv(path):
    with path.open(encoding="utf-8-sig", newline="") as fp:
        return list(csv.DictReader(fp))


def test_fixed_pilot_software_replay(tmp_path):
    root, out = tmp_path/"pilot", tmp_path/"extra"
    revision = "software-only-supplement-test"
    plans = plan.make_or_verify(root, revision, True)
    for number, key in enumerate(plan.schedule(), 1):
        p = study.folder(root, number, 1)
        p.mkdir(parents=True)
        opened = datetime(2026, 12, 13, tzinfo=timezone.utc)+timedelta(seconds=number*200)
        plan.write(p/"opened.json", {"at": opened.isoformat(), "selection": list(key), "contract": plan.DIGEST})
        session = plans[key[:2]]
        _simulate(p, revision, session, key)
        plan.write(p/"decision.json", {"outcome": "reported_ok", "selection": list(key), "attempt": 1,
                                      "contract": plan.DIGEST, "at": (opened+timedelta(seconds=42)).isoformat()})
        fact = study.finish(p, session, key, [], "")
        assert fact["status"] == ("practice" if key[1] == "practice" else "valid")
    original = plan.read(report.export(root, revision, True)/"report.json")
    before = _snapshot(root)
    supplement.export(root, out, software=True)
    assert before == _snapshot(root)
    data = plan.read(out/"summary.json")
    assert data["primary"] == original["analysis"] and data["participant_count"] == 0
    assert sum(s.get("entirely_noncontact", 0) for s in data["supplement"]) >= 1
    assert sum(s.get("deadline_before_acquisition", 0) for s in data["supplement"]) >= 1
    assert sum(s["successes"] or 0 for s in data["supplement"]) >= 1
    for name, expected in plan.read(out/"sha256.json").items():
        assert sha256((out/name).read_bytes()).hexdigest() == expected
    attempts = _csv(out/"order.csv")
    assert len(attempts) == len(_csv(out/"slots.csv")) == 20
    assert len([r for r in attempts if r["series"]]) == 16
    for i, r in enumerate(attempts):
        assert r["usage"] == "software_validation" and int(r["scheduled"]) == i+1
        if i:
            assert r["previous_condition"] == attempts[i-1]["condition"]
        if r["series"]:
            trace = _csv(out/r["series"])
            assert all(t["usage"] == r["usage"] and t["scheduled"] == r["scheduled"] for t in trace)
            if r["task"] == "spring":
                assert len(trace) == 1200 and sum(t["window"] == "True" for t in trace) == 300
            else:
                assert len(trace) == int(r["decision_tick"] or 1200)
                if r["reason"] == "goal_held":
                    assert r["hold_samples"] == "61" and float(r["success_s"]) > 0
                else:
                    assert not r["hold_position_mean_mm"] and not r["success_s"]
