"""自己予備の読取専用副解析。既存の採否・仮説・試行順を変更しない。"""
from __future__ import annotations

from math import acos, ceil, degrees, dist, fsum, hypot, isclose
from statistics import fmean, pstdev

from xpotato_sim.runtime.experiment.transport_observations import observe
from xpotato_sim.runtime.scene.objects import number, vector

VERSION = "self-pilot-diagnostics/v1"
# 結果を見て動かさない探索幅。0.2 N は固定 k で 2 mm、他の幅は感度確認だけ。
BANDS_N = (0.1, 0.2, 0.3)
MIN_STABLE_S = 1.0


def _sequence(rows, study):
    hz = study["control_hz"]
    size = hz * study["duration_s"]
    if len(rows) != size or any(s["tick"] != i for i, s in enumerate(rows, 1)):
        raise ValueError("全制御標本が連続していません")
    return hz


def _angle(q, goal):
    q = vector(q, 4)
    norm = hypot(*q)
    if abs(norm - 1.) > 1e-6:
        raise ValueError("姿勢四元数が単位長ではありません")
    dot = fsum(a / norm * b for a, b in zip(q, goal))
    return degrees(2 * acos(min(1., abs(dot))))


def _grip(sample, criteria):
    """中心から見た所定の側を両方満たすときだけ、各手の全接触力を固定軸へ射影。"""
    direction = criteria["left_direction_world"]
    center = sample["position_world_m"]
    pair, outward = {}, {}
    for side, sign in (("left", 1), ("right", -1)):
        contacts = sample[side]["contacts"]
        # 元の判定と同じ側判定。法線荷重を計測したことにはならない。
        if not any(sign * sum((x - y) * z for x, y, z in
                              zip(vector(c["position_world_m"], 3), center, direction))
                   >= criteria["min_side_distance_m"] for c in contacts):
            return None
        force = sample[side]["resultant_on_tool_n"]
        # 手先が受けた力の反対が物体への力。内向き軸は左で−Y、右で＋Y。
        signed = None if force is None else sign * fsum(a*b for a, b in zip(vector(force, 3), direction))
        outward[side + "_outward"] = None if signed is None else signed < 0
        pair[side] = None if signed is None else max(0., signed)
    left, right = pair["left"], pair["right"]
    return {**outward, "left_inward_n": left, "right_inward_n": right,
            "shared_n": None if None in (left, right) else min(left, right),
            "imbalance_n": None if None in (left, right) else abs(left - right)}


def _moment(points, center):
    """物体中心まわりで合成してから大きさをとる。台・他物体・直接の偶力は含めない。"""
    terms = []
    for p in points:
        if p["position_world_m"] is None or p["force_on_tool_world_n"] is None:
            return None
        x, y, z = (a-b for a, b in zip(vector(p["position_world_m"], 3), center))
        fx, fy, fz = (-v for v in vector(p["force_on_tool_world_n"], 3))
        terms.append((y*fz - z*fy, z*fx - x*fz, x*fy - y*fx))
    return [fsum(axis) for axis in zip(*terms)]


def _stats(series, field):
    """候補時刻そのものが無い場合と、そのうち一部の値が欠けた場合を区別する。"""
    known = [s for s in series if s[field] is not None]
    complete = bool(series) and len(known) == len(series)
    peak = max(known, key=lambda row: row[field]) if complete else None
    p95 = sorted(item[field] for item in known)[ceil(.95*len(known))-1] if complete else None
    return {f"n_{field}": len(known), f"p95_{field}": p95,
            f"missing_fraction_{field}": 1 - len(known)/len(series) if series else None,
            f"mean_{field}": fmean(item[field] for item in known) if complete else None,
            f"max_{field}": peak[field] if peak else None,
            f"max_{field}_tick": peak["tick"] if peak else None}


def transport(samples, score, study):
    """判定は既存採点器の結果だけを使う。期限切れの観測末と成功時刻を混同しない。"""
    hz = _sequence(samples, study)
    spec = dict(study["transport"]["criteria"])
    for key, size in (("left_direction_world", 3), ("goal_orientation_wxyz", 4)):
        axis = vector(spec[key], size)
        norm = hypot(*axis)
        if abs(norm-1.) > 1e-6:
            raise ValueError("基準方向・姿勢が単位長ではありません")
        spec[key] = tuple(v/norm for v in axis)
    passed = score["outcome"]
    end = score["decision_tick"]
    if passed is False and score["reason"] == "deadline" and end is None:
        end = round(spec["deadline_s"] * hz)
    if (type(passed) is not bool or type(end) is not int or not 1 <= end <= len(samples)
            or passed != (score["reason"] == "goal_held")):
        raise ValueError("課題の判定または区間が確定していません")
    grasp = score["acquired_tick"]
    trace = []
    for item in samples[:end]:
        t = item["tick"]
        center = vector(item["position_world_m"], 3)
        points = item["left"]["contacts"] + item["right"]["contacts"]
        moment = _moment(points, center) if points else None
        active = grasp is not None and t >= grasp
        # 落下は接触位置の検査より先に確定するため、判定だけが有効な終端があり得る。
        missing_side = active and any(c["position_world_m"] is None for c in points)
        grip = _grip(item, spec) if active and not missing_side else None
        trace.append({
            "tick": t, "time_s": t/hz,
            "goal_error_mm": dist(center, spec["goal_position_m"])*1000,
            "angle_deg": _angle(item["orientation_wxyz"], spec["goal_orientation_wxyz"]),
            "hand_contact": bool(points),
            "moment_nm": None if moment is None else hypot(*moment),
            "moment_z_nm": None if moment is None else moment[2],
            "side_only_after_grasp": None if missing_side else grip is not None,
            "table": item["named_support_contact"],
            "gap_after_grasp": None if missing_side else active and grip is None, **(grip or {})})

    contacts = [s for s in trace if s["hand_contact"]]
    paired = [s for s in trace if s["side_only_after_grasp"]]
    unknown = [s for s in trace if s["side_only_after_grasp"] is None]
    hold, approach = [], []
    if passed:
        start = score["hold_from_tick"]
        if grasp is None or start is None or not grasp <= start <= end or end-start != round(spec["hold_s"]*hz):
            raise ValueError("成功時の保持区間が判定値と一致しません")
        hold = trace[start-1:end]
        if start > hz:
            approach = trace[start-1-hz:start-1]
    metrics = {
        "observed_to_s": end/hz,
        "success_s": end/hz if passed else None,
        "terminal_position_mm": trace[-1]["goal_error_mm"] if passed else None,
        "terminal_orientation_deg": trace[-1]["angle_deg"] if passed else None,
        "hold_samples": len(hold) if hold else None,
        "hold_position_mean_mm": fmean(s["goal_error_mm"] for s in hold) if hold else None,
        "hold_orientation_mean_deg": fmean(s["angle_deg"] for s in hold) if hold else None,
        "approach_position_mean_mm": fmean(s["goal_error_mm"] for s in approach) if approach else None,
        "approach_orientation_mean_deg": fmean(s["angle_deg"] for s in approach) if approach else None,
        "full_max_angle_deg": max(_angle(s["orientation_wxyz"], spec["goal_orientation_wxyz"])
                                  for s in samples),
        "acquired": grasp is not None,
        "unknown_side_ticks": len(unknown),
        "gap_ticks": sum(s["gap_after_grasp"] for s in trace) if grasp is not None and not unknown else None,
        "paired_ticks": len(paired), "hand_contact_ticks": len(contacts),
        "paired_with_table_ticks": sum(s["table"] for s in paired),
        "left_outward_ticks": sum(s["left_outward"] is True for s in paired),
        "right_outward_ticks": sum(s["right_outward"] is True for s in paired),
        **_stats(trace, "angle_deg"), **_stats(contacts, "moment_nm")}
    for field in ("left_inward_n", "right_inward_n", "shared_n", "imbalance_n"):
        # 側が不明な時刻が残る場合は、既知の側に基づく不完全な平均・極値を返さない。
        metrics.update(_stats(paired + [{"tick": s["tick"], field: None} for s in unknown], field))
    if score["reason"] == "drop":
        # 判定標本で接触点だけ欠けた場合にも過程を読めるよう、全落下試行で別窓を残す。
        before = [s for s in trace[:-1] if s["side_only_after_grasp"] is not False]
        stats = _stats([{**s, "shared_n": s.get("shared_n")} for s in before], "shared_n")
        metrics.update(pre_drop_mean_shared_n=stats["mean_shared_n"],
                       pre_drop_max_shared_n=stats["max_shared_n"],
                       pre_drop_n_shared_n=stats["n_shared_n"],
                       pre_drop_gap_ticks=(sum(s["gap_after_grasp"] for s in trace[:-1])
                                           if grasp is not None
                                           and all(s["gap_after_grasp"] is not None for s in trace[:-1])
                                           else None))
    return metrics, trace


def _settling(errors, band, hz):
    """終端直前の連続した帯内区間。短い滞在は未整定、未整定に期限時刻を代入しない。"""
    start = len(errors)
    for index in reversed(range(len(errors))):
        if abs(errors[index]) > band + 1e-12:
            break
        start = index
    return (start+1)/hz if len(errors)-start-1 >= round(MIN_STABLE_S*hz) else None


def spring(ticks, target, endpoint, study):
    """弾性荷重と板への接触を別々に算出する。非接触が確認できる試行も母数に残す。"""
    hz = _sequence(ticks, study)
    spec = study["spring"]
    first, last = spec["first_tick"], spec["last_tick"]
    roles = {("tool", endpoint), ("object", spec["object"])}
    trace = []
    for item in ticks:
        d = item["dynamics"]
        loads = [s for s in d["springs"] if s["instance_id"] == spec["object"]]
        if len(loads) != 1:
            raise ValueError("ばねの復元荷重欠落または重複")
        contact = any({(c[k]["kind"], c[k]["id"]) for k in ("role1", "role2")} == roles
                      for c in d["contacts"])
        load = -number(loads[0]["restoring_force_n"])
        t = item["tick"]
        trace.append({"tick": t, "time_s": t/hz, "target_n": target, "elastic_n": load,
                      "error_n": load-target, "touch": contact, "window": first <= t <= last})
    window = trace[first-1:last]
    if len(window) != spec["n_samples"]:
        raise ValueError("保持区間の標本数が不一致です")
    errors = [s["error_n"] for s in window]
    metrics = {
        "hold_mae_n": fmean(map(abs, errors)), "hold_bias_n": fmean(errors),
        "hold_sd_n": pstdev([s["elastic_n"] for s in window]),
        "hold_overshoot_n": max(0., max(errors)),
        "full_overshoot_n": max(0., max(s["error_n"] for s in trace)),
        "no_contact_entire_trial": not any(s["touch"] for s in trace),
        "hold_noncontact_s": sum(not s["touch"] for s in window)/hz,
        "full_noncontact_s": sum(not s["touch"] for s in trace)/hz}
    for band in BANDS_N:
        seconds = _settling([s["error_n"] for s in trace[:last]], band, hz)
        tag = f"{round(band * 1000)}mN"
        metrics[f"settled_{tag}"] = seconds is not None
        metrics[f"settling_{tag}_s"] = seconds
    return metrics, trace


def diagnostics(trial, row, study):
    """採取時と再検証時の符号・採点窓・試行IDを二重に照合する。"""
    data = trial.analysis()
    if row["status"] != "valid" or row["phase"] != "record" or any(
            row[k] != data[k] for k in ("trial_id", "terminal_sha256", "condition_sha256")):
        raise ValueError("採用した記録と試行が対応していません")
    if row["task"] == "spring":
        endpoint = data["condition"]["side_to_endpoint"][study["spring"]["side"]]
        metrics, trace = spring(list(trial.iter_rows(kind="tick")), row["target_n"], endpoint, study)
        for a, b in (("mae_n", "hold_mae_n"), ("bias_n", "hold_bias_n"),
                     ("load_sd_n", "hold_sd_n"), ("overshoot_n", "hold_overshoot_n")):
            if not isclose(row[a], metrics[b], abs_tol=1e-10, rel_tol=1e-10):
                raise ValueError("従来の保持区間の値と一致しません")
        return metrics, trace
    spec = study["transport"]["criteria"]
    raw = observe(trial, object_id=spec["object_id"], support_id=spec["support_id"])
    score = {"outcome": row["success"], "reason": row["reason"], "decision_tick": row["decision_tick"],
             "acquired_tick": row["contact_tick"], "hold_from_tick": row["hold_tick"]}
    return transport(raw["samples"], score, study)
