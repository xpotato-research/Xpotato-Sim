"""Gamepadだけで進める自己予備。4条件・実機受入・被験者比較の成立とは区別する。"""
import pytest

from tests.runtime.test_pilot_session import arguments, read, write
from tests.runtime.test_trial_runner import Clock, message
from xpotato_sim.cli import main
from xpotato_sim.runtime.experiment.edited_condition import resolve_condition
from xpotato_sim.runtime.experiment.pilot_export import export_results, score_trial
from xpotato_sim.runtime.experiment.pilot_session import (
    GAMEPAD_SCHEMA, SESSION_SCHEMA, attach_trial, create_session, gamepad_plate, load_session,
)
from xpotato_sim.runtime.experiment.spring_reference import reference_event
from xpotato_sim.runtime.experiment.trial_runner import TrialRunner


def prepare(root, *extra):
    return main(["experiment", "prepare", "--gamepad-only", "--plate-side", "right",
        "--duration-s", "2", "--spring-object", "plate", "--target-force-n", "1.25",
        "--window-start-s", "1.5", "--window-end-s", "2", "--order-row", "0",
        "--participant-id", "test", "--session-id", "sample", "--speed-m-s", ".1",
        "--repetitions", "1", "--software-revision", "test", "--protocol-note", "test only",
        "--output", str(root), *extra])


def test_pair_without_s_records_and_scores_but_never_claims_hardware(tmp_path):
    plan, operator = tmp_path / "solo", tmp_path / "human"
    assert prepare(plan, "--software-fixture") == prepare(operator) == 0
    assert {file.name for file in plan.iterdir()} == {"g_on.json", "g_off.json", "session.json"}
    path = plan / "session.json"
    session, _ = load_session(path)
    assert session["schema_version"] == GAMEPAD_SCHEMA
    assert session["usage"] == "software_validation"
    assert [s["condition_id"] for s in session["trials"]] == ["g_off", "g_on"]
    assert load_session(operator / "session.json")[0]["usage"] == "operator_pilot"
    root = tmp_path / "records"
    for slot, name in enumerate(["g_off", "g_on"], 1):
        profile, limits, condition = resolve_condition(read(plan / f"{name}.json"))
        assert limits.max_ticks == 120
        assert condition["task"]["parameters"]["duration_s"] == 2
        clock = Clock()
        runner = TrialRunner(result_root=root, software_revision="test", clock=clock)
        try:
            ticket = runner.prepare(profile, limits, session_mode="experiment")
            runner.start(ticket, input_provenance={"source": "software-validation-fixture",
                "spring_reference": reference_event(condition["spring_reference"])})
            for tick in range(121):
                clock.sleep(profile.dt_s)
                axes = (0, 0, .7 if 0 < tick < 75 else 0, 0)
                runner.ingest(ticket, message(tick, axes), received_at_s=clock())
                runner.advance(ticket)
        finally:
            runner.close()
        trial = root / ticket.trial_id
        with pytest.raises(ValueError, match="production viewer"):
            attach_trial(session_path=operator / "session.json", slot=slot, trial_directory=trial)
        with pytest.raises(ValueError, match="condition"):
            attach_trial(session_path=path, slot=3 - slot, trial_directory=trial)
        attach_trial(session_path=path, slot=slot, trial_directory=trial)
        score = score_trial(session_path=path, trial_directory=trial)
        assert score["force_error"]["sample_count"] == 30
        assert score["condition_id"] == name and score["force_error"]["status"] == "computed"
    result = export_results(result_root=root, output=tmp_path / "report", session_path=path, plots=False)
    assert result["verified_count"] == 2 and result["session_linkage_complete"]
    assert result["participant_count"] == 0 and result["software_fixture_id_count"] == 1
    assert all(trial["metrics"]["peak_spring_displacement_m"] > 0 for trial in result["trials"])
    assert not (operator / "records").exists()


def test_solo_requires_explicit_scope_and_separate_schedule(tmp_path):
    args = dict(arguments(tmp_path / "plan"), selfrionette=None)
    with pytest.raises(ValueError):
        create_session(**args)
    with pytest.raises(ValueError):
        create_session(**dict(args, gamepad_only=True, order_row=2))
    plan = create_session(**dict(args, gamepad_only=True, order_row=1, repetitions=2))
    assert [t["condition_id"] for t in plan["trials"]] == ["g_on", "g_off", "g_off", "g_on"]
    path = args["output"] / "session.json"
    assert load_session(path)[0] == plan
    plan["schema_version"] = SESSION_SCHEMA
    write(path, plan)
    with pytest.raises(ValueError):
        load_session(path)


@pytest.mark.parametrize("duration", [None, 0, .01, .123, float("nan"), 60.1])
def test_plate_duration_must_be_explicit_and_on_grid(duration):
    with pytest.raises(ValueError):
        gamepad_plate("right", duration)
