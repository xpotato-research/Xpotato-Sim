"""基準は観測trialではない。校正前の明示確認と正式採点との結合を検査する。"""
from copy import deepcopy
import pytest

from tests.runtime.test_pilot_session import arguments, read
from tests.runtime.test_workbench_control import controller, request
from xpotato_sim.runtime.experiment.pilot_session import create_session, load_session, validate_planned_trial
from xpotato_sim.runtime.experiment.edited_condition import resolve_condition
from xpotato_sim.runtime.experiment.pilot_export import export_results


def prepared(tmp_path, **overrides):
    args = arguments(tmp_path / "pilot")
    args.update(spring_object="cube", target_force_n=1.25, window_start_s=0.01, window_end_s=0.06)
    args.update(overrides)
    return create_session(**args)


def test_reference_bound_to_every_condition_but_not_a_trial(tmp_path):
    session = prepared(tmp_path)
    ref = session["spring_reference"]
    assert ref["target_n"] == 1.25
    assert load_session(tmp_path / "pilot/session.json")[0] == session
    assert len(session["trials"]) == 4
    for key in session["conditions"]:
        doc = read(tmp_path / f"pilot/{key}.json")
        assert resolve_condition(doc)[2]["spring_reference"] == ref
        assert doc["display_comparison"]["mode"] == ("no_force_cue" if key.endswith("off") else "force_cue")
    assert not (tmp_path / "pilot/records").exists()
    with pytest.raises(ValueError, match="基準"):
        export_results(result_root=tmp_path,output=tmp_path/"report",session_path=tmp_path/"pilot/session.json",
            spring_object="cube",target_force_n=1.26,window_start_s=.01,window_end_s=.06)


@pytest.mark.parametrize("args", [{"spring_object":"wrong"}, {"target_force_n":0},
    {"target_force_n":6}, {"target_force_n":True}, {"window_end_s":None},
    {"window_end_s":2}, {"window_end_s":.011}])
def test_bad_reference_rejected_before_session_creation(tmp_path, args):
    with pytest.raises(ValueError):
        prepared(tmp_path, **args)
    assert not (tmp_path / "pilot").exists()


def test_reference_confirmed_before_device_preparation_and_again_on_retry(tmp_path):
    session = prepared(tmp_path)
    doc = read(tmp_path / "pilot/s_off.json")
    c = controller()
    c.catalog = [{"id":doc["preset_id"], "available":True}]
    req = request(c,"prepare",profile_id=doc["preset_id"],condition=doc)
    for bad in ({}, {"spring_reference_confirmed":False}, {"spring_reference_confirmed":1}):
        with pytest.raises(ValueError,match="基準"):
            c.command("owner",dict(req,**bad))
        assert c.busy is None and c.revision == 0
    cmd = c.command("owner",dict(req,spring_reference_confirmed=True))[1]
    assert cmd["condition"]["spring_reference"] == session["spring_reference"]
    assert not cmd.get("device")
    c = controller()
    c.state.update(phase="terminal",applied_condition=doc)
    with pytest.raises(ValueError,match="基準"):
        c.command("owner",request(c,"retry"))


def test_no_confirmation_or_wrong_reference_cannot_be_attached(tmp_path):
    session = prepared(tmp_path)
    actual = deepcopy(session["conditions"]["g_off"]["semantic_condition"])
    actual["display_comparison"] = {"presentation":actual["display_comparison"]}
    analysis = {"condition":actual,"input_provenance":{},"software_revision":session["software_revision"]}
    for ack in (None, {"phase":"confirmed_before_prepare","specification":dict(session["spring_reference"],target_n=2)}):
        analysis["input_provenance"]["spring_reference"] = ack
        with pytest.raises(ValueError,match="基準"):
            validate_planned_trial(session,slot=1,analysis=analysis)
    analysis["input_provenance"]["spring_reference"] = {"phase":"confirmed_before_prepare","specification":session["spring_reference"]}
    assert validate_planned_trial(session,slot=1,analysis=analysis)["slot"] == 1


def test_only_formal_ticks_contribute_to_reference_score(tmp_path):
    from tests.runtime.test_trial_runner import Clock, message
    from xpotato_sim.runtime.experiment.pilot_session import attach_trial
    from xpotato_sim.runtime.experiment.spring_reference import reference_event
    from xpotato_sim.runtime.experiment.trial_runner import TrialRunner

    session = prepared(tmp_path)
    profile, limits, doc = resolve_condition(read(tmp_path / "pilot/g_off.json"))
    root = tmp_path/"results"
    clock = Clock()
    runner = TrialRunner(result_root=root, software_revision=session["software_revision"], clock=clock)
    try:
        ticket = runner.prepare(profile, limits)
        runner.start(ticket, input_provenance={"source":"software-validation-fixture",
            "spring_reference":reference_event(doc["spring_reference"])})
        runner.ingest(ticket, message(), received_at_s=clock())
        runner.advance(ticket)
        assert runner.status == "running" and runner.tick_count == 0
        runner.ingest(ticket, message(1), received_at_s=clock())
        while runner.status == "running":
            runner.advance(ticket)
        assert runner.tick_count == 4
    finally:
        runner.close()
    session_path = tmp_path/"pilot/session.json"
    attach_trial(session_path=session_path,slot=1,trial_directory=root/ticket.trial_id)
    report = export_results(result_root=root,output=tmp_path/"analysis",session_path=session_path,plots=False)
    error = report["trials"][0]["force_error"]
    assert error["sample_count"] == 3 and error["mae_n"] == pytest.approx(1.25)
    assert report["participant_count"] == 0
