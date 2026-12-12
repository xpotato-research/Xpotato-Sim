"""固定した自己予備と、将来の比較の順序・採否・単位を検査する。"""
from collections import Counter
from pathlib import Path
import json
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"scripts"/"viewer"))
try:
    import gamepad_plan as plan
    import gamepad_study as study
    import gamepad_results as results
    import gamepad_report as report
finally:
    sys.path.pop(0)


def test_half_blocks_are_balanced_and_reverse_position():
    keys = list(plan.schedule())
    assert len(keys) == 20 and len(set(keys)) == 20
    assert keys[12] == ("spring","record",5)
    for first, last in [(0,12),(12,20)]:
        part = [k for k in keys[first:last] if k[1]=="record"]
        assert Counter(k[0] for k in part) == {"spring":4,"transport":4}
    goals = plan.STUDY["spring"]
    assert set(goals["practice_targets_n"]).isdisjoint(goals["record_targets_n"])
    combos = list(zip(plan.STUDY["pilot"]["record_order"], goals["record_targets_n"]))
    assert combos[:4] == list(reversed(combos[4:]))
    assert set(combos[:4]) == {(c,n) for c in ("g_on","g_off") for n in (2,3)}
    assert (goals["first_tick"],goals["last_tick"],goals["n_samples"]) == (900,1199,300)


def test_no_alias_of_position_and_target_in_future_comparison():
    orders = [plan.comparison_plan(cell) for cell in range(8)]
    assert Counter(d[0]["task"] for d in orders) == {"spring":4,"transport":4}
    for sequence in orders:
        assert len(sequence) == 32
        for task in plan.TASKS:
            runs = [r for r in sequence if r["task"]==task]
            assert Counter(r["condition"] for r in runs)=={"g_off":4,"s_off":4,"g_on":4,"s_on":4}
            for column in ("order","condition","repetition"):
                for key in {r[column] for r in runs}:
                    subset = [r for r in runs if r[column]==key]
                    if task=="spring":
                        assert Counter(r["target_n"] for r in subset)=={2:2,3:2}
                    else:
                        assert all(r["target_n"] is None for r in subset)
            pairs = Counter((r["condition"],s["condition"]) for r,s in zip(runs,runs[1:]) if r["order"]<4)
            assert len(pairs)==12 and set(pairs.values())=={1}
    for cell in (-1, True, 8):
        with pytest.raises(ValueError):
            plan.comparison_plan(cell)


def test_resume_rejects_changed_version_usage_and_target(tmp_path):
    root = tmp_path/"test"
    paths = plan.make_or_verify(root, "test-revision", True)
    assert paths == plan.make_or_verify(root, "test-revision", True)
    assert plan.read(paths["spring","practice"])["trials"][0]["condition_id"]=="g_on"
    assert plan.read(paths["transport","record"])["transport_criteria"]["hold_support"] == "required"
    with pytest.raises(ValueError, match="実行版"):
        plan.make_or_verify(root,"test-revision",False)
    with pytest.raises(ValueError, match="実行版"):
        plan.make_or_verify(root,"different",True)
    path = paths["spring","record"]
    modified = plan.read(path)
    modified["known_target"]["specs"][0]["target_n"] = 2.5
    path.write_text(json.dumps(modified),encoding="utf8")
    with pytest.raises(ValueError):
        plan.make_or_verify(root,"test-revision",True)


def test_unfinished_practice_preserved_and_other_task_not_blocked(tmp_path):
    plans = plan.make_or_verify(tmp_path,"test",True)
    for attempt in (1,2):
        (number,key,records,_),blocked = study.next_item(tmp_path)
        assert number==1 and key==("spring","practice",1) and not blocked
        p = study.folder(tmp_path,number,attempt)
        p.mkdir(parents=True)
        plan.write(p/"opened.json",{"at":study.now(),"selection":list(key),"contract":plan.DIGEST})
        (p/"trials"/"unfinished").mkdir(parents=True)
        row = study.finish(p,plans[key[:2]],key,records,"")
        assert row["status"]=="technical_invalid" and row["reason"]=="no_terminal"
    (number,key,records,_),blocked = study.next_item(tmp_path)
    assert number==7 and key==("transport","practice",1) and blocked=={"spring"}


def test_never_mark_software_as_physical(tmp_path):
    with pytest.raises(ValueError):
        study.collect(tmp_path,"test",False,prompt=lambda *args:"")


def probe():
    return dict(exampleMs=0,prepareToRunMs=2500,runMs=20000,standardPad=True,hidden=False,meter=False,
                arrow=False,exampleLeak=False,cueAvailable=True,guideVisible=True,resized=False,
                wrongAxis=False,peakRight=0,maxCueGapMs=90,samples=250,width=1366,height=768,
                activeSamples=0,matchedActiveSamples=0)


def test_off_no_leak_on_no_contact_and_technical_gate():
    guide = {"task":"spring","phase":"record","slot":1,"mode":"no_force_cue"}
    base = probe()
    assert results.check_probe(guide,base) is None
    for discrepancy in ({"meter":True},{"arrow":True},{"hidden":True},{"exampleLeak":True},
                        {"resized":True},{"standardPad":False},{"maxCueGapMs":501},{"exampleMs":12}):
        assert results.check_probe(guide,{**base,**discrepancy})
    guide["mode"] = "force_cue"
    assert results.check_probe(guide,dict(base,meter=True)) is None  # 未接触
    assert results.check_probe(guide,dict(base,meter=True,activeSamples=2))=="arrow_mismatch"
    assert results.check_probe(guide,dict(base,meter=True,arrow=True,activeSamples=2,matchedActiveSamples=2)) is None
    with pytest.raises(ValueError):
        results.check_probe(guide,dict(base,meter=True,arrow=True,matchedActiveSamples=1))
    guide["phase"] = "practice"
    assert results.check_probe(guide,dict(base,meter=True,exampleMs=300))=="right_range_not_confirmed"
    assert results.check_probe(guide,dict(base,meter=True,exampleMs=300,peakRight=.95)) is None
    with pytest.raises(ValueError):
        results.check_probe(guide,dict(base,meter=True,exampleMs=float("nan")))


def synthetic_rows():
    for i, (task,phase,slot) in enumerate(plan.schedule()):
        if phase == "record":
            c = plan.STUDY["pilot"]["record_order"][slot-1]
            target = plan.STUDY["spring"]["record_targets_n"][slot-1] if task=="spring" else None
            yield {"usage":"software_validation","status":"valid","trial_id":str(i),"phase":phase,
                   "slot":slot,"task":task,"block":1+(slot-1)//4,"condition":c,"target_n":target,
                   "mae_n":.1 if c=="g_on" else .3,"success":c=="g_on" and slot!=2,
                   "reason":"goal_held" if c=="g_on" and slot!=2 else "deadline"}


def test_report_counts_all_failures_no_pooled_incomplete_contrast():
    rows=list(synthetic_rows())
    summary=results.aggregate(rows)
    assert summary["valid_recorded"]==16
    assert summary["differences"]["spring_all"]==pytest.approx(.2)
    assert summary["differences"]["transport_all"]==pytest.approx(.75)
    assert summary["cells"][-1]["successes"]==3 and summary["cells"][-1]["valid"]==4
    tail=results.aggregate(rows[:-1])["differences"]
    assert tail["transport_all"] is None and tail["transport_2"] is None and tail["transport_1"]==.5
    with pytest.raises(ValueError):
        results.aggregate(rows+[rows[0]])
    with pytest.raises(ValueError):
        results.aggregate([dict(rows[0],usage="operator_pilot"),*rows[1:]])
    assert report.line(summary["cells"][-2]).find("成功 0/4")!=-1
    assert summary["cells"][-1]["deadline"] == 1 and summary["cells"][-2]["deadline"] == 4
    with pytest.raises(ValueError):
        results.aggregate([*rows[:-1], dict(rows[-1], reason="goal_held")])


def test_new_operator_freeze_only_does_not_create_data_or_resume_as_software(tmp_path):
    # 実機を開かず、物理用計画だけを生成して誤集計を防ぐ。
    plan.make_or_verify(tmp_path, "review", False)
    assert study.next_item(tmp_path)[0][0] == 1
    assert report.export(tmp_path, "review", False) is None
    assert not (tmp_path / "a").exists() and not (tmp_path / "reports").exists()
    with pytest.raises(ValueError):
        plan.make_or_verify(tmp_path, "review", True)


def test_connection_check_never_consumes_a_trial(tmp_path):
    from xpotato_sim.runtime.experiment.pilot_session import validate_planned_trial

    path = plan.make_or_verify(tmp_path/"session", "preflight", True)["transport","practice"]
    condition = plan.read(path.parent/"g_on.json")
    check = plan.guide_for("transport:practice:2:software-check", condition)
    assert check["checking"] and check["software"]
    assert not plan.guide_for("transport:practice:2:software", condition)["checking"]
    with pytest.raises(ValueError, match="接続確認"):
        validate_planned_trial(plan.read(path), slot=2, analysis={"input_provenance":{"pilot":check}})
    with pytest.raises(ValueError, match="connection test"):
        plan.guide_for("transport:record:2:software-check", condition)
    with pytest.raises(ValueError, match="模擬入力"):
        study.check_pad("preflight", browser=lambda *args: None)


def test_interruption_keeps_the_raw_record_and_retry_does_not_overwrite(tmp_path,monkeypatch):
    import os
    p = tmp_path/"decision.json"
    def injected(fd):
        raise OSError("injected")
    with monkeypatch.context() as m:
        m.setattr(os, "fsync", injected)
        with pytest.raises(OSError, match="injected"):
            plan.write(p, {"first":True})
        assert not p.exists()
        with pytest.raises(OSError, match="injected"):
            plan.make_or_verify(tmp_path/"fresh","test",True)
        assert not (tmp_path/"fresh").exists()
    plan.write(p, {"first":True})
    with pytest.raises(FileExistsError):
        plan.write(p, {"first":False})
    assert plan.read(p)=={"first":True}
    assert plan.make_or_verify(tmp_path/"fresh","test",True)


def test_unopened_and_missing_decisions_do_not_consume_or_skip(tmp_path):
    plan.make_or_verify(tmp_path,"test",True)
    p = study.folder(tmp_path,1,1)
    p.mkdir(parents=True)
    with pytest.raises(ValueError,match="未確定"):
        report.export(tmp_path,"test",True)
    study.collect(tmp_path,"test",True,prompt=lambda *args:"q")
    assert not p.exists() and list(p.parent.glob("startup-*"))
    assert study.next_item(tmp_path)[0][0]==1
    study.folder(tmp_path,2,1).mkdir(parents=True)
    with pytest.raises(ValueError,match="順序"):
        report.export(tmp_path,"test",True)


@pytest.mark.parametrize("task",["spring","transport"])
def test_full_trial_requires_observations_without_requiring_contact(task):
    spec = plan.STUDY[task]
    obj = spec["object"] if task=="spring" else spec["criteria"]["object_id"]
    d = {"objects":[{"instance_id":obj, "motion_type":"spring" if task=="spring" else "dynamic",
                     "orientation_wxyz":[1,0,0,0]}],"contacts":[],
         "springs":[{"instance_id":obj,"restoring_force_n":0}]}
    tick = {"host_monotonic_s":1, "dynamics":d}
    assert results.trial_stamps([tick],task)==([1],None)
    assert results.trial_stamps([dict(tick,dynamics=None),tick],task)==([],"missing_dynamics")
    assert results.trial_stamps([dict(tick,dynamics=dict(d,objects=[]))],task)==([],"missing_target")
    if task=="spring":
        assert results.trial_stamps([dict(tick,dynamics=dict(d,springs=[]))],task)==([],"missing_elastic_load")


def test_transport_practice_cannot_be_linked_to_a_scored_slot(tmp_path):
    from xpotato_sim.runtime.experiment.pilot_session import validate_planned_trial
    path = plan.make_or_verify(tmp_path/"s","v",True)["transport","record"]
    session = plan.read(path)
    spec = plan.read(path.parent/"g_on.json")
    for selection in ("transport:practice:2:software","transport:record:3:software",None):
        guide = plan.guide_for(selection,spec) if selection else None
        with pytest.raises(ValueError,match="試行番号"):
            validate_planned_trial(session,slot=2,analysis={"input_provenance":{"pilot":guide}})
