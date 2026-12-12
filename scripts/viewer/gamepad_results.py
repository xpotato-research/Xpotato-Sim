"""観測・試行原本・採否を照合して、練習を除く記述値を再計算する。"""
from __future__ import annotations

from hashlib import sha256
import statistics

from gamepad_plan import DIGEST, STUDY, TASKS, read
from xpotato_sim.runtime.application.pilot_capture import guide_for, validate_probe
from xpotato_sim.runtime.experiment.pilot_export import _force_errors, _spring_series
from xpotato_sim.runtime.experiment.pilot_session import attach_trial, validate_planned_trial
from xpotato_sim.runtime.experiment.transport_score import score_transport
from xpotato_sim.runtime.experiment.trial_analysis import load_validated_trial

OPTIONS = {"": "reported_ok", "d": "observed_display_fault", "g": "pad_connection_lost",
           "w": "wrong_window_or_interruption", "e": "stopped_for_safety"}
LABEL = {"spring": "ばね", "transport": "双腕・台上搬送"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def slot_row(session, key, attempt):
    task, phase, slot = key
    trial = session["trials"][slot - 1]
    return {"usage": session["usage"], "task": task, "phase": phase, "slot": slot,
            "block": 0 if phase == "practice" else (slot - 1)//STUDY["pilot"]["block_slots"] + 1,
            "condition": trial["condition_id"], "target_n":
                session["known_target"]["specs"][slot - 1]["target_n"] if task == "spring" else None,
            "attempt": attempt, "status": "technical_invalid", "reason": "unfinished"}


def check_probe(guide, observation):
    validate_probe(observation)
    p, on = observation, guide["mode"] == "force_cue"
    example = guide["task"] == "spring" and guide["phase"] == "practice"
    if p["hidden"] or p["resized"] or min(p["width"], p["height"]) <= 0:
        return "visibility_change"
    if not p["standardPad"]:
        return "pad_missing_or_multiple"
    if example and guide["slot"] == 1 and p["peakRight"] < STUDY["pilot"]["range_min"]:
        return "right_range_not_confirmed"
    if p["exampleLeak"] or (p["exampleMs"] > 0) != example or not p["guideVisible"]:
        return "instruction_mismatch"
    if p["runMs"] <= 0 or p["prepareToRunMs"] <= 0 or p["samples"] < 1:
        return "missing_clock_or_samples"
    if not p["cueAvailable"] or p["meter"] != on or (not on and p["arrow"]):
        return "cue_mismatch"
    if p["activeSamples"] and (not on or not p["matchedActiveSamples"] or not p["arrow"]):
        return "arrow_mismatch"
    if p["maxCueGapMs"] > STUDY["pilot"]["max_panel_gap_ms"]:
        return "cue_or_browser_stalled"
    return None  # ONで非接触なら矢印なしが正しい。押し損ねも成績に含める。


def check_connection(folder, session_path):
    """無操作で機器と描画を点検する。練習・計測へのリンクは作成しない。"""
    data = load_validated_trial(folder).analysis()
    session = read(session_path)
    physical = session["usage"] == "operator_pilot"
    kind = "physical" if physical else "software"
    expected = guide_for(f"transport:practice:2:{kind}-check", read(session_path.parent / "g_on.json"))
    observation = read(folder / "operator.json")
    if (data["input_provenance"].get("pilot") != expected or observation["guide"] != expected
            or data["input_provenance"].get("source") != "workbench-gamepad/v1"
            or data["software_revision"] != session["software_revision"]
            or (physical and data["condition"]["display_comparison"]["viewer"]["mode"] != "production")
            or observation["schema_version"] != "pilot-observation/v1"
            or observation["ticket"] != {k: data[k] for k in ("trial_id", "epoch", "condition_sha256")}
            or observation["terminal_sha256"] != data["terminal_sha256"]):
        raise ValueError("接続確認の記録が一致しません")
    probe = observation["observation"]
    if (data["runner_stop_reason"] not in ("task_success","task_failure","simulation_budget")
            or data["metrics"]["ticks"] != STUDY["control_hz"] * STUDY["duration_s"]):
        raise ValueError("接続確認中に入力または記録が中断しました")
    fault = check_probe(expected, probe)
    if fault or probe["wrongAxis"]:
        raise ValueError("画面・接続が不安定、またはスティックが中立ではありません")
    return probe["maxCueGapMs"]


def trial_stamps(rows, task):
    """窓外を含む全制御時刻で採点対象を要求する。未接触は欠測ではない。"""
    times = []
    target = STUDY["spring"]["object"] if task == "spring" else STUDY["transport"]["criteria"]["object_id"]
    for r in rows:
        d = r.get("dynamics")
        if not d:
            return [], "missing_dynamics"
        objects = [obj for obj in d["objects"] if obj["instance_id"] == target]
        if len(objects) != 1 or objects[0]["motion_type"] != ("spring" if task == "spring" else "dynamic"):
            return [], "missing_target"
        if task == "spring":
            loads = [s for s in d.get("springs",[]) if s["instance_id"] == target]
            if len(loads) != 1 or loads[0].get("restoring_force_n") is None:
                return [], "missing_elastic_load"
        elif objects[0].get("orientation_wxyz") is None:
            return [], "missing_orientation"
        times.append(r["host_monotonic_s"])
    return times, None


def audit(directory, path, key, attempt, previous, *, link=False):
    """入力済みの採否申告と同じ試行IDを照合する。再読込時に採点し直す。"""
    session = read(path)
    row = slot_row(session, key, attempt)
    decision = read(directory / "decision.json")
    if (decision["outcome"] not in OPTIONS.values() or decision["selection"] != list(key)
            or decision["attempt"] != attempt or decision["contract"] != DIGEST):
        raise ValueError("採否の記録が計画と一致しません")
    row.update(started=read(directory / "opened.json")["at"], closed=decision["at"],
               operator=decision["outcome"])
    children = sorted(d for d in (directory / "trials").glob("*") if d.is_dir())
    if len(children) > 1:
        raise ValueError("1回の操作に複数の試行があります")
    if not children or not (children[0] / "terminal.json").is_file():
        return {**row, "reason": "no_terminal"}
    folder = children[0]
    if folder.is_symlink() or folder.resolve().parent != (directory/"trials").resolve():
        raise ValueError("試行の保存先が不正です")
    try:
        verified = load_validated_trial(folder)
        data = verified.analysis()
        validate_planned_trial(session, slot=key[2], analysis=data)
        if data["trial_id"] != folder.name:
            raise ValueError("ID mismatch")
    except (ValueError, OSError, KeyError, TypeError):
        return {**row, "reason": "raw_or_condition_invalid", "trial_id": folder.name}
    kind = "software" if session["usage"] == "software_validation" else "physical"
    expected = guide_for(":".join([key[0], key[1], str(key[2]), kind]),
                         read(path.parent / (row["condition"] + ".json")))
    if data["input_provenance"].get("pilot") != expected:
        return {**row, "reason": "unmatched_guide", "trial_id": folder.name}
    previous_links = [r for r in previous if r.get("linked_attempt")]
    selected = len(previous_links) + 1
    record = path.parent / "records" / f"slot-{key[2]:03d}-attempt-{selected:03d}.json"
    response = {"operator": decision["outcome"], "attempt_index": attempt}
    if link and not record.exists():
        attach_trial(session_path=path, slot=key[2], trial_directory=folder, attempt=selected,
                     retry_reason=previous_links[-1]["reason"] if previous_links else None,
                     response=response)
    binding = read(record)
    if (any(binding[f] != data[f] for f in ("trial_id", "condition_sha256", "terminal_sha256",
                                             "epoch", "runner_stop_reason"))
            or binding["session_sha256"] != digest(path)
            or binding["slot"] != key[2] or binding["attempt"] != selected
            or binding["response"] != response or binding["condition_id"] != row["condition"]):
        raise ValueError("リンクと検証済み記録が一致しません")
    metrics = data["metrics"]
    row.update(trial_id=folder.name, linked_attempt=selected, condition_sha256=data["condition_sha256"],
               terminal_sha256=data["terminal_sha256"], runner_stop=data["runner_stop_reason"],
               sim_s=metrics["simulation_time_s"], wall_s=metrics["wall_elapsed_s"],
               prep_s=metrics["input_preparation_s"], ticks=metrics["ticks"])
    obs_file = folder / "operator.json"
    if not obs_file.is_file():
        return {**row, "reason": "no_viewer_observation"}
    try:
        observation = read(obs_file)
        if (observation["schema_version"] != "pilot-observation/v1"
                or observation["ticket"] != {k: data[k] for k in ("trial_id", "epoch", "condition_sha256")}
                or observation["terminal_sha256"] != data["terminal_sha256"]
                or observation["guide"] != expected):
            raise ValueError("unmatched browser")
        probe = observation["observation"]
        fault = check_probe(expected, probe)
    except (KeyError, ValueError, TypeError):
        return {**row, "reason": "bad_viewer_observation"}
    row.update(observation_sha256=digest(obs_file), **probe)
    if data["runner_stop_reason"] not in ("task_success", "task_failure", "simulation_budget"):
        return {**row, "reason": "stop_" + data["runner_stop_reason"]}
    if row["ticks"] != STUDY["control_hz"] * STUDY["duration_s"]:
        return {**row, "reason": "incomplete_duration"}
    if fault or row["operator"] != "reported_ok":
        return {**row, "reason": fault or row["operator"]}
    stamps, fault = trial_stamps(verified.iter_rows(kind="tick"), key[0])
    if fault:
        return {**row, "reason": fault}
    active = stamps[-1] - stamps[0]
    if active <= 0:
        return {**row, "reason": "missing_active_duration"}
    row.update(host_tick_span_s=active, rtf=(len(stamps)-1)*data["condition"]["dt_s"]/active,
               max_tick_gap_s=max(b-a for a, b in zip(stamps, stamps[1:])))
    if key[0] == "spring":
        series = _spring_series(verified)
        spec = session["known_target"]["specs"][key[2]-1]
        score = _force_errors(series, data, spec)
        if score["status"] != "computed" or score["sample_count"] != STUDY["spring"]["n_samples"]:
            return {**row, "reason": score["reason"] or "invalid_sample_count"}
        span = STUDY["spring"]
        loads = [r["spring_restoring_load_n"] for r in series if r["object_id"] == spec["object_id"]
                 and span["first_tick"] <= r["tick"] <= span["last_tick"]]
        row.update(mae_n=score["mae_n"], bias_n=score["bias_n"], overshoot_n=score["max_overshoot_n"],
                   load_sd_n=statistics.pstdev(loads), sample_count=score["sample_count"], reason="computed")
    else:
        score = score_transport(verified, session["transport_criteria"])
        if score["outcome"] is None:
            return {**row, "reason": score["reason"]}
        row.update(success=score["outcome"], reason=score["reason"], contact_tick=score["acquired_tick"],
                   decision_tick=score["decision_tick"], hold_tick=score["hold_from_tick"])
    row["status"] = "practice" if key[1] == "practice" else "valid"
    return row


def aggregate(rows):
    """本人内・同一ブロック同一目標の揃った差のみ。欠落を平均の残りで埋めない。"""
    valid = [r for r in rows if r["status"] == "valid" and r["phase"] == "record"]
    if (len({(r["task"], r["slot"]) for r in valid}) != len(valid)
            or len({r["trial_id"] for r in valid}) != len(valid)
            or len({r["usage"] for r in rows}) > 1):
        raise ValueError("重複または混用があります")
    cells = []
    for task in TASKS:
        for target in ([2, 3] if task == "spring" else [None]):
            for cue in ("g_off", "g_on"):
                chosen = [r for r in valid if r["task"] == task and r["target_n"] == target
                          and r["condition"] == cue]
                unit = "mae_n" if task == "spring" else "success"
                values = [r[unit] for r in chosen]
                breakdown = {}
                if task == "transport" and values:
                    breakdown = {why: sum(r["reason"] == why for r in chosen)
                                 for why in ("drop", "lost_contact", "deadline")}
                    if (sum(breakdown.values()) + sum(values) != len(chosen)
                            or any(r["success"] != (r["reason"] == "goal_held") for r in chosen)):
                        raise ValueError("搬送の成功・失敗の内訳が一致しません")
                cells.append({"task":task, "target_n":target, "condition":cue, **breakdown,
                              "valid":len(values), "planned":2 if task=="spring" else 4,
                              "successes":sum(values) if task=="transport" and values else None,
                              "measure":unit, "estimate":statistics.fmean(values) if values else None})
    diff = {}
    for block in [1, 2, "all"]:
        for task in TASKS:
            chosen = [r for r in valid if r["task"] == task and (block == "all" or r["block"] == block)]
            value = None
            if len(chosen) == (8 if block == "all" else 4):
                measure = "mae_n" if task == "spring" else "success"
                off, on = [statistics.fmean(r[measure] for r in chosen if r["condition"] == cue)
                           for cue in ("g_off", "g_on")]
                value = off - on if task == "spring" else on - off
            diff[f"{task}_{block}"] = value
    return {"cells":cells, "differences":diff, "valid_recorded":len(valid),
            "technical_invalid":sum(r["status"] == "technical_invalid" for r in rows),
            "practice":sum(r["status"] == "practice" for r in rows)}
