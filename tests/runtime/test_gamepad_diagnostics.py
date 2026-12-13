"""模擬データによる記述指標の境界検査。人の操作成績を示すものではない。"""
from collections import Counter
from hashlib import sha256
from math import cos, radians, sin
from pathlib import Path
import sys
import json

import pytest

from xpotato_sim.runtime.experiment import pilot_diagnostics as metrics
from xpotato_sim.runtime.experiment.transport_score import classify

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"scripts"/"viewer"))
try:
    import gamepad_plan as plan
    import gamepad_study as study
    import gamepad_supplement as supplement
finally:
    sys.path.pop(0)

STUDY = plan.STUDY
TASK = STUDY["transport"]
SPEC = TASK["criteria"]


def _rotation(angle):
    half = radians(angle)/2
    return [cos(half), 0., 0., sin(half)]


def _point(x, sign, *, offset, force, side=.05):
    vector = None if force is None else [0., sign*force, 0.]
    return {"points": 1, "resultant_on_tool_n": vector,
            "contacts": [{"position_world_m": [x+offset, sign*side, .46],
                          "force_on_tool_world_n": vector}]}


def _table(left=5., right=5., dx=.005, approach=120):
    rows = []
    for tick in range(1, 1201):
        center = list(TASK["start_position_m"] if tick <= approach else SPEC["goal_position_m"])
        rows.append({"tick": tick, "position_world_m": center, "orientation_wxyz": [-1., 0., 0., 0.],
                     "named_support_contact": True, "without_other_contacts_after_support": False,
                     "left": _point(center[0], 1, offset=dx, force=left),
                     "right": _point(center[0], -1, offset=-dx, force=right)})
    return rows


def _score(samples):
    return classify(samples, SPEC, initial=TASK["start_position_m"], dt=1/60,
                    stop_reason="simulation_budget")


def _transport(samples):
    return metrics.transport(samples, _score(samples), STUDY)


def test_rotation_recovers_before_hold_and_reappears_after_decision():
    rows = _table()
    rows[12]["orientation_wxyz"] = _rotation(40)
    rows[500]["orientation_wxyz"] = _rotation(-70)
    rows[158]["orientation_wxyz"] = _rotation(6.1)
    rows[158]["position_world_m"][0] += .0061
    values, trace = _transport(rows)
    assert values["max_angle_deg"] == pytest.approx(40)
    assert values["max_angle_deg_tick"] == 13
    assert values["p95_angle_deg"] == 0.
    assert values["full_max_angle_deg"] == pytest.approx(70)
    assert values["success_s"] == 181/60 and len(trace) == 181
    assert values["hold_samples"] == 61
    assert values["terminal_position_mm"] == values["terminal_orientation_deg"] == 0.
    assert values["hold_orientation_mean_deg"] == pytest.approx(.1)
    assert values["hold_position_mean_mm"] == pytest.approx(.1)
    assert values["approach_position_mean_mm"] == pytest.approx((70**2+1)**.5)
    assert values["approach_orientation_mean_deg"] == 0.
    assert values["mean_shared_n"] == 5 and values["max_imbalance_n"] == 0
    assert trace[127]["moment_z_nm"] == pytest.approx(-.05)
    assert values["p95_moment_nm"] == pytest.approx(.05)


def test_opposing_force_on_same_axis_cancels_but_high_grip_can_still_pass():
    values, trace = _transport(_table(left=80, right=80, dx=0., approach=1))
    assert values["max_moment_nm"] == 0. and values["mean_shared_n"] == 80.
    assert trace[-1]["side_only_after_grasp"] and values["success_s"] == 62/60
    assert values["approach_position_mean_mm"] is None
    values, _ = _transport(_table(left=7, right=3))
    assert (values["mean_shared_n"], values["mean_imbalance_n"]) == (3, 4)


def test_contact_data_missing_is_not_zero_and_not_failure():
    rows = _table()
    rows[9]["left"] = _point(.245, 1, offset=.005, force=None)
    values, trace = _transport(rows)
    assert values["success_s"] == 181/60 and values["paired_ticks"] == 181
    assert values["n_shared_n"] == values["n_moment_nm"] == 180
    assert values["missing_fraction_shared_n"] == pytest.approx(1/181)
    assert values["mean_right_inward_n"] == 5
    assert values["mean_left_inward_n"] is None and trace[9]["moment_nm"] is None
    for key in ("max_moment_nm", "mean_shared_n", "p95_moment_nm", "p95_shared_n"):
        assert values[key] is None


@pytest.mark.parametrize("gap,why", [(6, "goal_held"), (7, "lost_contact")])
def test_side_loss_is_not_just_absence_of_contact(gap, why):
    rows = _table()
    for row in rows[126:126+gap]:
        row["right"] = _point(.315, -1, offset=-.005, force=5, side=.029)
    assert _score(rows)["reason"] == why
    values, trace = _transport(rows)
    assert trace[126]["hand_contact"] and not trace[126]["side_only_after_grasp"]
    assert values["gap_ticks"] == gap and values["hand_contact_ticks"] == len(trace)
    if gap == 7:
        assert values["success_s"] is values["hold_samples"] is None
        assert values["hold_position_mean_mm"] is values["approach_position_mean_mm"] is None
    else:
        # 6標本でも保持を再開する。133点目が新しい起点。
        assert values["success_s"] == 193/60


def test_drop_and_deadlines_are_performance_failures_without_imputed_time():
    rows = _table()
    rows[25]["position_world_m"][2] = .379
    assert _score(rows)["reason"] == "drop"
    values, _ = _transport(rows)
    assert values["observed_to_s"] == 26/60 and values["success_s"] is None
    rows[25]["left"]["contacts"][0]["position_world_m"] = None
    values, _ = _transport(rows)
    assert values["unknown_side_ticks"] == 1 and values["gap_ticks"] is None
    assert values["pre_drop_mean_shared_n"] == 5 and values["pre_drop_gap_ticks"] == 0
    assert values["pre_drop_n_shared_n"] == 25
    assert values["max_moment_nm"] is None and values["mean_shared_n"] is None
    rows = _table(approach=1200)
    values, _ = _transport(rows)
    assert values["acquired"] and values["success_s"] is None
    for row in rows:
        row["right"] = {"contacts": [], "points": 0, "resultant_on_tool_n": None}
    values, trace = _transport(rows)
    assert _score(rows)["decision_tick"] is None
    assert not values["acquired"] and values["observed_to_s"] == 20.
    assert values["mean_shared_n"] is None and values["hand_contact_ticks"] == 1200
    assert values["max_moment_nm"] == pytest.approx(5*(.005**2+.001**2)**.5)
    assert len(trace) == 1200 and values["success_s"] is None


def test_incomplete_and_unclassifiable_are_not_transport_results():
    rows = _table()
    with pytest.raises(ValueError):
        _transport(rows[:-1])
    rows[9]["orientation_wxyz"] = None
    assert _score(rows)["outcome"] is None
    with pytest.raises(ValueError):
        _transport(rows)


def _plate():
    return [{"tick": t, "dynamics": {
        "contacts": [{"role1":{"kind":"tool","id":"arm"}, "role2":{"kind":"object","id":"plate"}}],
        "springs": [{"instance_id":"plate","restoring_force_n":-2.}]}} for t in range(1,1201)]


def test_spring_window_bias_variability_and_recovery():
    rows = _plate()
    for row in rows[899:1199]:
        row["dynamics"]["springs"][0]["restoring_force_n"] = -2.5 if row["tick"]%2 else -1.9
    rows[-1]["dynamics"]["springs"][0]["restoring_force_n"] = -3.
    values, trace = metrics.spring(rows, 2, "arm", STUDY)
    assert sum(r["window"] for r in trace) == 300 and not trace[-1]["window"]
    assert values["hold_mae_n"] == pytest.approx(.3)
    assert values["hold_bias_n"] == pytest.approx(.2)
    assert values["hold_sd_n"] == pytest.approx(.3)
    assert values["hold_overshoot_n"] == .5 and values["full_overshoot_n"] == 1.
    assert values["settling_200mN_s"] is None and not values["settled_200mN"]


@pytest.mark.parametrize("first,settled", [(1139, True), (1140, False)])
def test_only_final_uninterrupted_band_counts(first, settled):
    ticks = _plate()
    ticks[first-2]["dynamics"]["springs"][0]["restoring_force_n"] = -2.25
    ticks[-1]["dynamics"]["springs"][0]["restoring_force_n"] = -4.
    values, _ = metrics.spring(ticks, 2, "arm", STUDY)
    assert values["settled_200mN"] is settled
    assert values["settling_200mN_s"] == (first/60 if settled else None)
    assert values["settled_300mN"] and values["settling_300mN_s"] == 1/60


def test_noncontact_is_measured_not_missing():
    ticks = _plate()
    for row in ticks:
        row["dynamics"]["contacts"][0]["role1"]["id"] = "unrelated"
        row["dynamics"]["springs"][0]["restoring_force_n"] = 0.
    values, _ = metrics.spring(ticks, 2, "arm", STUDY)
    assert values["no_contact_entire_trial"]
    assert values["hold_noncontact_s"] == 5 and values["full_noncontact_s"] == 20
    assert values["hold_mae_n"] == 2 and values["hold_bias_n"] == -2
    ticks[0]["dynamics"]["springs"] = []
    with pytest.raises(ValueError):
        metrics.spring(ticks, 2, "arm", STUDY)


def _snapshot(root):
    return {p: sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()}


def test_exhausted_practice_and_unstarted_slots_do_not_create_results(tmp_path):
    root = tmp_path/"study"
    out = tmp_path/"sidecar"
    plans = plan.make_or_verify(root, "test", True)
    for attempt in (1, 2):
        (number, key, records, _), _ = study.next_item(root)
        p = study.folder(root, number, attempt)
        p.mkdir(parents=True)
        plan.write(p/"opened.json", {"at": study.now(), "selection": list(key), "contract": plan.DIGEST})
        (p/"trials"/"unfinished").mkdir(parents=True)
        study.finish(p, plans[key[:2]], key, records, "")
    before = _snapshot(root)
    primary = supplement.export(root, out, software=True)
    assert _snapshot(root) == before
    assert primary["valid_recorded"] == 0 and primary["technical_invalid"] == 2
    report = plan.read(out/"summary.json")
    assert report["participant_count"] == 0
    assert Counter(r["slot_state"] for r in report["slot_states"]) == {
        "missing": 1, "skipped_after_invalid_practice": 9, "not_attempted": 10}
    assert all(r["estimate"] is None for r in report["supplement"])
    for name, expected in plan.read(out/"sha256.json").items():
        assert sha256((out/name).read_bytes()).hexdigest() == expected
    with pytest.raises(ValueError):
        supplement.export(root, out, software=True)


def test_edited_or_unapproved_sources_fail_without_writing_partial_output(tmp_path):
    root = tmp_path/"study"
    out = tmp_path/"sidecar"
    plans = plan.make_or_verify(root, "test", True)
    with pytest.raises(ValueError):
        supplement.export(root, out)
    with pytest.raises(ValueError):
        supplement.export(root, root/"child", software=True)
    other = tmp_path/"other"
    plan.make_or_verify(other, "unverified-revision", False)
    with pytest.raises(ValueError):
        supplement.export(other, out)
    path = plans["spring", "record"]
    edited = plan.read(path)
    edited["known_target"]["specs"][0]["target_n"] = 8
    path.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(ValueError):
        supplement.export(root, out, software=True)
    assert not out.exists()


def test_future_candidate_not_silently_applied():
    """先行計画は巡内で荷重と交互作用が同一。候補の検討だけで収集計画を変えない。"""
    starts = []
    for cell in range(8):
        rows = [r for r in plan.comparison_plan(cell) if r["task"] == "spring"]
        candidate = [{**r, "target_n": 2 + int((r["repetition"] in (2,3))
                      ^ (cell%4 >= 2) ^ r["condition"].startswith("s"))} for r in rows]
        starts.append(candidate[0]["target_n"])
        for rep in range(1,5):
            fixed = {r["condition"]:r["target_n"] for r in rows if r["repetition"] == rep}
            new = {r["condition"]:r["target_n"] for r in candidate if r["repetition"] == rep}
            assert fixed["g_off"] == fixed["s_on"] != fixed["g_on"] == fixed["s_off"]
            assert new["g_off"] == new["g_on"] != new["s_off"] == new["s_on"]
        for column in ("repetition", "order", "condition"):
            for level in {r[column] for r in candidate}:
                assert Counter(r["target_n"] for r in candidate if r[column] == level) == {2:2,3:2}
    for first in (0, 4):
        assert Counter(starts[first:first+4]) == {2:2, 3:2}


def test_outward_and_table_contact_are_not_silent_zero_or_success():
    rows = _table(left=-2, right=5)
    for row in rows[120:135]:
        row["named_support_contact"] = False
    values, trace = _transport(rows)
    assert values["success_s"] == 196/60
    assert values["paired_ticks"] == values["left_outward_ticks"] == 196
    assert values["paired_with_table_ticks"] == 181
    assert values["mean_shared_n"] == 0 and values["mean_imbalance_n"] == 5.
    assert trace[121]["side_only_after_grasp"] and not trace[121]["table"]


def test_order_and_predecessor_include_retry_not_replaced_with_imagined_break():
    row = {"task": "spring", "phase": "record", "condition": "g_off",
           "target_n": 2, "slot": 5, "status": "valid",
           "started": "2026-12-13T13:00:00+09:00", "closed": "2026-12-13T13:01:00+09:00"}
    previous = {**row, "status": "technical_invalid"}
    record = supplement._index(13, row, previous, 14)
    assert record["previous_status"] == "technical_invalid" and record["in_block"] == 1
    assert record["clock_reversal"] and record["decision_to_open_s"] == -60
    assert supplement._index(1, {**row, "phase":"practice"}, None, 1)["in_block"] is None
    with pytest.raises(ValueError):
        supplement._index(1, {**row, "started":"2026-12-13T13:00:00"}, None, 1)


def test_new_attempt_mid_export_is_rejected(tmp_path, monkeypatch):
    source = tmp_path/"study"
    out = tmp_path/"aux"
    plan.make_or_verify(source, "test", True)
    original = supplement._read_all

    def begin_while_reading(*args):
        result = original(*args)
        p = study.folder(source, 1, 1)
        p.mkdir(parents=True)
        plan.write(p/"opened.json", {"at": study.now()})
        return result

    monkeypatch.setattr(supplement, "_read_all", begin_while_reading)
    with pytest.raises(ValueError, match="原本の変更"):
        supplement.export(source, out, software=True)
    assert not out.exists()


def test_prelaunch_interrupt_not_counted_and_not_overwritten(tmp_path):
    source = tmp_path/"study"
    out = tmp_path/"sidecar"
    plan.make_or_verify(source, "test", True)
    p = study.folder(source, 1, 1)
    p.mkdir(parents=True)
    plan.write(p/"opened.json", {"at": study.now(), "selection": list(next(plan.schedule())),
                                 "contract": plan.DIGEST})
    study.collect(source, "test", True, prompt=lambda *args:"q")
    (p.parent/"startup-123").mkdir()
    before = _snapshot(source)
    supplement.export(source, out, software=True)
    assert _snapshot(source) == before
    report = plan.read(out/"summary.json")
    assert report["primary"]["technical_invalid"] == 0
    assert report["slot_states"][0]["slot_state"] == "not_attempted"
