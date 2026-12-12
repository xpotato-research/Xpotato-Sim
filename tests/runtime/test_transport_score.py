"""仮の合成値で両側接触・移動・保持を検査する。参加者向け閾値ではない。"""
import json

import pytest

from tests.runtime.test_pilot_session import read, write
from tests.runtime.test_trial_runner import Clock, start, message
from xpotato_sim.cli import main
from xpotato_sim.runtime.experiment.edited_condition import preset_condition, resolve_condition
from xpotato_sim.runtime.experiment.pilot_export import export_results, score_trial
from xpotato_sim.runtime.experiment.pilot_session import attach_trial
from xpotato_sim.runtime.experiment.transport_observations import observe
from xpotato_sim.runtime.experiment.transport_score import classify
from xpotato_sim.runtime.experiment.trial_analysis import load_validated_trial
from xpotato_sim.runtime.experiment.trial_runner import TrialRunner

SPEC = {"schema_version":"transport-criteria/v1","object_id":"cube","support_id":"pedestal",
 "acquire_radius_m":0.015,"hold_support":"required","left_direction_world":[0,1,0],
 "min_side_distance_m":0.035,"max_gap_s":0.0,"goal_position_m":[0.31,0,0.46],
 "goal_orientation_wxyz":[1,0,0,0],"position_tolerance_m":0.015,"orientation_tolerance_rad":0.12,
 "hold_s":0.5,"deadline_s":6.0,"drop_below_z_m":0.38}
INITIAL = [.245, 0., .461]


def plan(root, spec):
    g = preset_condition("tasks/dynamic-cube-push", input_provider="gamepad/v1")
    g["environment"]["parameters"]["scene"]["objects"][0]["pose"]["position_m"] = INITIAL.copy()
    g["limits"]["max_ticks"] = 360
    g["task"]["parameters"]["duration_s"] = 6.
    write(root / "cube.json", g)
    write(root / "criteria.json", spec)
    return main(["experiment", "prepare", "--gamepad-only", "--gamepad-condition",
        str(root / "cube.json"), "--transport-criteria", str(root / "criteria.json"),
        "--order-row", "0", "--speed-m-s", ".2", "--repetitions", "1", "--output",
        str(root / "plan"), "--participant-id", "software", "--session-id", "smoke",
        "--software-fixture", "--software-revision", "test", "--protocol-note", "software-only"])


@pytest.mark.parametrize("override", [
    {"object_id": "bad"}, {"support_id": "cube"}, {"hold_support": "lift"}, {"max_gap_s": -1},
    {"goal_orientation_wxyz": [0, 0, 0, 0]}, {"goal_position_m": INITIAL}, {"deadline_s": 6.1},
    {"drop_below_z_m": .5}, {"left_direction_world": [1, 1, 0]}, {"position_tolerance_m": True},
    {"hold_s": 0}, {"min_side_distance_m": 0}, {"extra": 0}])
def test_criteria_are_required_and_bounded_when_selected(tmp_path, override):
    assert plan(tmp_path, {**SPEC, **override}) == 1
    assert not (tmp_path / "plan").exists()


def test_real_mujoco_unreset_two_sticks_transport_and_verified_outcome(tmp_path, capsys):
    assert plan(tmp_path, SPEC) == 0
    session = tmp_path / "plan/session.json"
    profile, limits, _ = resolve_condition(read(tmp_path / "plan/g_off.json"))
    clock = Clock()
    root = tmp_path / "results"
    r = TrialRunner(result_root=root, software_revision="test", clock=clock)
    try:
        ticket = r.prepare(profile, limits)
        start(r, ticket, clock)
        for i in range(1, 361):
            clock.sleep(profile.dt_s)
            a, b = (1, 0) if i < 159 else ((0, -.28) if i < 261 else (0, 0))
            r.ingest(ticket, message(i, (a, b, -a, b)), received_at_s=clock())
            r.advance(ticket)
    finally:
        r.close()
    path = root / ticket.trial_id
    trial = load_validated_trial(path)
    raw = observe(trial, object_id="cube", support_id="pedestal")
    assert raw["outcome"] is None
    both = [s for s in raw["samples"] if s["both"]]
    assert len(both) > 100 and both[-1]["position_world_m"][0] - both[0]["position_world_m"][0] > .04
    for side in ("left", "right"):
        point = both[0][side]["contacts"][0]
        assert point["force_on_tool_world_n"] is not None and point["position_world_m"] is not None
    with pytest.raises(ValueError, match="attach"):
        score_trial(session_path=session, trial_directory=path)
    attach_trial(session_path=session, trial_directory=path, slot=1)
    capsys.readouterr()
    assert main(["experiment", "score", "--session", str(session), "--trial-directory", str(path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["transport"]["outcome"] is True and result["usage"] == "software_validation"
    report = export_results(result_root=root, session_path=session, output=tmp_path / "report", plots=False)
    assert report["trials"][0]["transport"] == result["transport"]
    assert report["participant_count"] == 0
    changed = read(session)
    changed["transport_criteria"]["hold_s"] = .4
    write(session, changed)
    with pytest.raises(ValueError, match="identity"):
        score_trial(session_path=session, trial_directory=path)


def row(tick, *, x=.31, z=.46, second=-.05, orientation=(-1, 0, 0, 0)):
    return {"tick": tick, "position_world_m": [x, 0., z], "orientation_wxyz": orientation,
            "left": {"contacts": [{"position_world_m": [x, .05, z]}]},
            "right": {"contacts": [] if not second else [{"position_world_m": [x, second, z]}]},
            "named_support_contact": True, "without_other_contacts_after_support": False}


def test_distinguish_drop_contact_loss_wrong_side_early_exit_and_deadline():
    def score(rows, reason="task_success", **overrides):
        return classify(rows, {**SPEC, "deadline_s": 1., **overrides},
                        initial=INITIAL, dt=.1, stop_reason=reason)
    rows = [row(1, x=.245)] + [row(i) for i in range(2, 11)]
    assert score(rows)["decision_tick"] == 7
    assert score(rows, "technical_invalid")["outcome"] is None
    assert score(rows, "operator_abort")["outcome"] is None
    assert score(rows[:4])["outcome"] is None
    assert score(rows, hold_support="clear")["reason"] == "deadline"
    assert score([row(1, x=.245, second=.05), *rows[1:]])["reason"] == "deadline"
    assert score([row(1, x=.245, second=None), *rows[1:]])["reason"] == "deadline"
    rows[4] = row(5, second=None)
    assert score(rows)["reason"] == "lost_contact"
    assert score(rows, max_gap_s=.1)["reason"] == "deadline"
    rows[4] = row(5, orientation=(0, 0, 0, 1))
    assert score(rows)["reason"] == "deadline"
    rows[4] = row(5, z=.36)
    assert score(rows)["reason"] == "drop"
