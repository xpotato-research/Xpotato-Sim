"""右手用の単腕ばね課題をソフトウェアだけで正式記録・再読する。"""
from copy import deepcopy
import json

import pytest

from tests.runtime.test_device_force_integration import device_message
from tests.runtime.test_pilot_session import arguments, read
from tests.runtime.test_trial_runner import Clock
from tests.runtime.test_workbench_control import controller, KEY
from xpotato_sim.cli import main
from xpotato_sim.runtime.experiment.edited_condition import preset_condition, resolve_condition
from xpotato_sim.runtime.experiment.pilot_export import export_results, score_trial
from xpotato_sim.runtime.experiment.pilot_session import attach_trial, create_session
from xpotato_sim.runtime.experiment.spring_reference import reference_event
from xpotato_sim.runtime.experiment.trial_analysis import load_validated_trial
from xpotato_sim.runtime.experiment.trial_runner import TrialRunner


TASK = "tasks/research-spring-plate"


def test_right_templates_preserve_role_across_workbench_input_change(tmp_path):
    out = tmp_path / "templates"
    assert main(["experiment", "templates", "--side", "right", "--output", str(out)]) == 0
    g, s = (read(out / name) for name in ("gamepad.json", "selfrionette.json"))
    c = controller()
    for document, expected in ((s, g), (g, s)):
        result, _ = c.command("owner", {"op": "bind", "capability": KEY, "ticket": None,
            "revision": c.revision, "condition": document,
            "input_provider": expected["configuration"]["input"]["provider"]})
        assert result["condition"] == expected
    assert g["configuration"]["mapping"]["parameters"]["gamepad_trigger_control"]["output_side"] == "right"
    assert s["configuration"]["coordination"]["side_to_endpoint"] == {"right": "arm"}
    assert "left" not in s["configuration"]["input"]["parameters"]["bindings"]
    with pytest.raises(ValueError, match="fixture"):
        create_session(**dict(arguments(tmp_path / "not-real"), gamepad=g, selfrionette=s, software_fixture=False))


def test_inconsistent_single_role_and_dual_override_are_rejected():
    with pytest.raises(ValueError):
        preset_condition("tasks/dynamic-cube-push", single_side="right")
    s = preset_condition(TASK, input_provider="selfrionette-device/v1", single_side="right")
    for key in ("bindings", "channel_axis_weights"):
        wrong = deepcopy(s)
        data = wrong["configuration"]["input" if key == "bindings" else "mapping"]["parameters"][key]
        data["left"] = data.pop("right")
        with pytest.raises(ValueError):
            resolve_condition(wrong)


@pytest.mark.parametrize("interrupt", [False, True])
def test_right_device_trial_sparse_input_through_record_link_and_score(tmp_path, interrupt, capsys):
    args = arguments(tmp_path / "plan")
    g, s = (preset_condition(TASK, input_provider=p, single_side="right")
            for p in ("gamepad/v1", "selfrionette-device/v1"))
    g["limits"]["max_ticks"] = s["limits"]["max_ticks"] = 180
    # ソフトウェア専用の明示方向、実機の指・軸・校正の推定ではない。
    weights = s["configuration"]["mapping"]["parameters"]["channel_axis_weights"]["right"]
    weights[:] = [[0., -1., 0.]] + [[0., 0., 0.] for _ in range(6)]
    plan = create_session(**dict(args, gamepad=g, selfrionette=s, speed_m_s=.1, order_row=1,
        spring_object="plate", target_force_n=1.25, window_start_s=2., window_end_s=2.5))
    assert plan["trials"][0]["condition_id"] == "s_off"
    profile, limits, doc = resolve_condition(read(tmp_path / "plan/s_off.json"))
    clock = Clock()
    root = tmp_path / "results"
    runner = TrialRunner(result_root=root, software_revision=plan["software_revision"], clock=clock)
    messages = []
    try:
        ticket = runner.prepare(profile, limits, session_mode="experiment")
        runner.start(ticket, input_provenance={"source": "software-validation-fixture",
            "spring_reference": reference_event(doc["spring_reference"])})
        for tick in range(181):
            clock.sleep(profile.dt_s)
            if tick % 3 == 0:
                raw = device_message("right", tick)
                raw["event"]["sequence"] = 81 + tick // 3
                messages.append(raw)
                runner.ingest(ticket, json.dumps(raw), received_at_s=clock())
            runner.advance(ticket)
            assert runner.tick_count == tick, runner.error
            if interrupt and tick == 160:
                runner.fail(ticket, "software-only bridge disconnect")
                break
    finally:
        runner.close()
    trial = root / ticket.trial_id
    verified = load_validated_trial(trial)
    assert [r["message"] for r in verified.iter_rows(kind="input")] == messages
    assert verified.analysis()["condition"]["side_to_endpoint"] == {"right": "arm"}
    session = tmp_path / "plan/session.json"
    with pytest.raises(ValueError, match="attach"):
        score_trial(session_path=session, trial_directory=trial)
    attach_trial(session_path=session, slot=1, trial_directory=trial)
    capsys.readouterr()
    assert main(["experiment", "score", "--session", str(session), "--trial-directory", str(trial)]) == int(interrupt)
    single = json.loads(capsys.readouterr().out)
    assert single["usage"] == "software_validation" and single["slot"] == 1
    report = export_results(result_root=root, output=tmp_path / "report", session_path=session, plots=False)
    assert report["verified_count"] == 1 and report["participant_count"] == 0
    assert report["unattempted_slots"] == [2, 3, 4]
    trial_result = report["trials"][0]
    assert trial_result["metrics"]["peak_spring_displacement_m"] > 0
    error = trial_result["force_error"]
    assert error == single["force_error"]
    if interrupt:
        assert trial_result["runner_stop_reason"] == "technical_invalid"
        assert error["status"] == "unavailable" and error["mae_n"] is None
    else:
        assert error["status"] == "computed" and error["sample_count"] == 30
        rows = [row for row in verified.iter_rows(kind="tick") if 120 <= row["tick"] < 150]
        assert error["mae_n"] == pytest.approx(sum(abs(-row["dynamics"]["springs"][0]["restoring_force_n"] - 1.25)
                                                   for row in rows) / 30)
