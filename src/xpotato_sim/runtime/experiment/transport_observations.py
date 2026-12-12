"""双腕搬送の観測事実を検証済みsnapshotから再抽出する。成功条件は仮定しない。"""
from math import dist

from xpotato_sim.runtime.scene.objects import vector


def _interactions(contacts, endpoints, target, support):
    sides = {endpoint: side for side, endpoint in endpoints.items()}
    tools = {side: {"points": 0, "resultant_on_tool_n": None, "contacts": []} for side in sides.values()}
    on_support = other_contact = False
    for contact in contacts:
        first, second = ((item["kind"], item["id"]) for item in (contact["role1"], contact["role2"]))
        if target not in (first, second):
            continue
        # ログはgeom2が受けた力。対象物でない方（手先）へ符号を揃える。
        peer, sign = (second, 1) if first == target else (first, -1)
        if peer == support:
            on_support = True
        elif peer[0] == "tool" and peer[1] in sides:
            entry = tools[sides[peer[1]]]
            previous = entry["resultant_on_tool_n"] if entry["points"] else (0., 0., 0.)
            entry["points"] += 1
            force = contact["force_on_geom2_world_n"]
            point = contact.get("point_world_m")
            entry["contacts"].append({
                "position_world_m": None if point is None else list(vector(point, 3)),
                "force_on_tool_world_n": None if force is None else [sign * x for x in vector(force, 3)]})
            entry["resultant_on_tool_n"] = (None if previous is None or force is None else
                [a + sign * b for a, b in zip(previous, vector(force, 3))])
        else:
            other_contact = True
    return {**tools, "named_support_contact": on_support, "other_contact": other_contact,
            "both": all(tool["points"] for tool in tools.values())}


def summarize(rows, *, endpoints, object_id, support, initial):
    samples = []
    summary = {"both_ticks": 0, "both_with_support_ticks": 0,
        "both_without_other_contacts_after_support_ticks": 0, "first_both_tick": None,
        "both_loss_count": 0, "both_recontact_count": 0, "longest_both_span_s": 0.,
        "xy_path_m": 0., "max_delta_z_m": None}
    previous = initial
    since = None
    support_seen = False
    for row in rows:
        dynamics = row["dynamics"]
        if dynamics is None:
            raise ValueError("missing transport dynamics")
        targets = [obj for obj in dynamics["objects"] if obj["instance_id"] == object_id]
        if len(targets) != 1 or targets[0]["motion_type"] != "dynamic":
            raise ValueError("missing or ambiguous dynamic target observation")
        position = vector(targets[0]["position_m"], 3)
        orientation = targets[0].get("orientation_wxyz")
        t = row["simulation_time_s"]
        sample = _interactions(dynamics["contacts"], endpoints, ("object", object_id), support)
        dz = position[2] - initial[2]
        free = support_seen and not (sample["named_support_contact"] or sample["other_contact"])
        sample.update(tick=row["tick"], simulation_time_s=t, position_world_m=list(position),
            orientation_wxyz=None if orientation is None else list(vector(orientation, 4)),
            delta_z_m=dz, xy_displacement_m=dist(initial[:2], position[:2]),
            without_other_contacts_after_support=free)
        summary["xy_path_m"] += dist(previous[:2], position[:2])
        summary["max_delta_z_m"] = max(summary["max_delta_z_m"], dz) if samples else dz
        if sample["both"]:
            if since is None:
                since = t
                if summary["first_both_tick"] is None:
                    summary["first_both_tick"] = row["tick"]
                else:
                    summary["both_recontact_count"] += 1
            summary["both_ticks"] += 1
            summary["both_with_support_ticks"] += int(sample["named_support_contact"])
            summary["both_without_other_contacts_after_support_ticks"] += int(free)
            summary["longest_both_span_s"] = max(summary["longest_both_span_s"], t - since)
        elif since is not None:
            summary["both_loss_count"] += 1
            since = None
        sample["both_span_s"] = None if since is None else t - since
        samples.append(sample)
        previous = position
        support_seen |= sample["named_support_contact"]
    return samples, summary


def transport_scene(condition, object_id, support_id):
    """準備時と再解析時で同じ手先・動的対象・固定支持物を要求する。"""
    endpoints = condition.get("side_to_endpoint") or {}
    scene = condition.get("scene")
    if set(endpoints) != {"left", "right"} or len(set(endpoints.values())) != 2 or not scene:
        raise ValueError("two distinct endpoints and a scene are required")
    objects = scene["objects"]
    targets = [o for o in objects if o["instance_id"] == object_id and o.get("motion_type") == "dynamic"]
    supports = [("object", support_id) for o in objects
                if o["instance_id"] == support_id and o.get("motion_type") == "fixed"]
    supports += [("support", support_id) for p in scene.get("world", {}).get("support_planes", [])
                 if p["plane_id"] == support_id]
    if len(targets) != 1 or len(supports) != 1 or object_id == support_id:
        raise ValueError("one dynamic target and one explicit fixed support or plane required")
    initial = vector(targets[0]["pose"]["position_m"], 3)
    return endpoints, supports[0], initial


def observe(trial, *, object_id, support_id):
    """元の完了分類は残す。観測抽出だけでは搬送の成否・到達・落下を決めない。"""
    analysis = trial.analysis()
    endpoints, support, initial = transport_scene(analysis["condition"], object_id, support_id)
    samples, summary = summarize(trial.iter_rows(kind="tick"), endpoints=endpoints,
        object_id=object_id, support=support, initial=initial)
    return {"schema_version": "transport-observations/v1",
        **{key: analysis[key] for key in ("trial_id", "epoch", "software_revision",
            "condition_sha256", "terminal_sha256", "runner_stop_reason")},
        "frame": "mujoco_world", "side_to_endpoint": endpoints, "object_id": object_id,
        "initial_position_m": list(initial), "support_id": support_id, "support_kind": support[0],
        "outcome": None, "reason": "transport_protocol_not_defined",
        "summary": summary if samples else None, "samples": samples}
