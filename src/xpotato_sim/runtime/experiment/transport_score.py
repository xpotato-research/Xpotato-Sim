"""事前に指定した双腕搬送の判定。物理の再実行や既定の研究閾値は持たない。"""
from math import acos, dist, hypot, pi

from xpotato_sim.runtime.experiment.transport_observations import observe, transport_scene
from xpotato_sim.runtime.scene.objects import fields, number, vector


def _unit(values, length):
    values = vector(values, length)
    norm = hypot(*values)
    if abs(norm - 1) > 1e-6:
        raise ValueError("unit vector or unit quaternion required")
    return tuple(x / norm for x in values)


def validate_criteria(criteria, condition):
    fields(criteria, {"schema_version", "object_id", "support_id", "hold_support",
        "acquire_radius_m", "left_direction_world", "min_side_distance_m", "max_gap_s",
        "goal_position_m", "goal_orientation_wxyz", "position_tolerance_m",
        "orientation_tolerance_rad", "hold_s", "deadline_s", "drop_below_z_m"}, "transport criteria")
    if (criteria["schema_version"] != "transport-criteria/v1"
            or criteria["hold_support"] not in ("required", "clear", "any")):
        raise ValueError("transport-criteria/v1 and explicit hold support required")
    _, _, initial = transport_scene(condition, criteria["object_id"], criteria["support_id"])
    task = condition["task"]["parameters"]
    if criteria["object_id"] not in task["target_object_ids"]:
        raise ValueError("transport object must be a task target")
    goal = vector(criteria["goal_position_m"], 3)
    _unit(criteria["goal_orientation_wxyz"], 4)
    _unit(criteria["left_direction_world"], 3)
    number(criteria["min_side_distance_m"], positive=True)
    if (number(criteria["acquire_radius_m"], positive=True)
            + number(criteria["position_tolerance_m"], positive=True) >= dist(initial, goal)):
        raise ValueError("acquisition and goal regions must be disjoint")
    if (number(criteria["drop_below_z_m"]) >= min(initial[2], goal[2])
            or number(criteria["orientation_tolerance_rad"], positive=True) > pi):
        raise ValueError("invalid drop plane or orientation tolerance")
    deadline = number(criteria["deadline_s"], positive=True)
    if (deadline > min(task["duration_s"], condition["simulation_budget_s"])
            or number(criteria["max_gap_s"], nonnegative=True) >= deadline
            or number(criteria["hold_s"], positive=True) + condition["dt_s"] > deadline):
        raise ValueError("invalid transport deadline, gap or hold duration")


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def classify(samples, spec, *, initial, dt, stop_reason):
    """両工具が初期域で所定側に接触した後だけ追跡。記録終了理由と課題成否を分離する。"""
    acquired = hold = None
    absent = 0

    def result(outcome, reason, tick):
        return {"outcome": outcome, "reason": reason, "acquired_tick": acquired,
                "decision_tick": tick, "hold_from_tick": hold}

    if stop_reason not in ("task_success", "task_failure", "simulation_budget"):
        return result(None, stop_reason, None)
    direction = _unit(spec["left_direction_world"], 3)
    orientation = _unit(spec["goal_orientation_wxyz"], 4)
    for sample in samples:
        tick, p = sample["tick"], sample["position_world_m"]
        if tick * dt > spec["deadline_s"] + 1e-9:
            break
        if p[2] < spec["drop_below_z_m"]:
            return result(False, "drop", tick)
        if sample["orientation_wxyz"] is None:
            return result(None, "missing_orientation", tick)
        q = _unit(sample["orientation_wxyz"], 4)
        both = True
        for side, sign in (("left", 1), ("right", -1)):
            points = [c["position_world_m"] for c in sample[side]["contacts"]]
            if None in points:
                return result(None, "missing_contact_position", tick)
            both &= any(sign * _dot(direction, [a-b for a, b in zip(point, p)])
                        >= spec["min_side_distance_m"] for point in points)
        if acquired is None:
            if not both or dist(p, initial) > spec["acquire_radius_m"]:
                continue
            acquired = tick
        absent = 0 if both else absent + 1
        if absent * dt > spec["max_gap_s"] + 1e-9:
            return result(False, "lost_contact", tick)
        support_ok = {"any": True, "required": sample["named_support_contact"],
                      "clear": sample["without_other_contacts_after_support"]}[spec["hold_support"]]
        if (both and support_ok and dist(p, spec["goal_position_m"]) <= spec["position_tolerance_m"]
                and 2 * acos(min(1., abs(_dot(orientation, q)))) <= spec["orientation_tolerance_rad"]):
            if hold is None:
                hold = tick
            if (tick - hold) * dt + 1e-9 >= spec["hold_s"]:
                return result(True, "goal_held", tick)
        else:
            hold = None
    if not samples or samples[-1]["tick"] * dt + 1e-9 < spec["deadline_s"]:
        return result(None, "incomplete", None)
    return result(False, "deadline", None)


def score_transport(trial, criteria):
    """呼出側がsession照合を終えた試行にだけ使用する。"""
    condition = trial.analysis()["condition"]
    validate_criteria(criteria, condition)
    data = observe(trial, object_id=criteria["object_id"], support_id=criteria["support_id"])
    result = classify(data["samples"], criteria, initial=data["initial_position_m"],
                      dt=condition["dt_s"], stop_reason=data["runner_stop_reason"])
    return {**result, "summary": data["summary"], "criteria": criteria}
