"""ばね復元荷重の再現基準。教示と正式trialの集計で同じ定義を使う。"""
from math import ceil, isfinite

from xpotato_sim.runtime.scene.objects import fields


def target_spec(spring_object, target_force_n, window_start_s, window_end_s):
    values = (spring_object, target_force_n, window_start_s, window_end_s)
    if all(value is None for value in values):
        return None
    if any(value is None for value in values):
        raise ValueError("ばねの基準にはspring object、目標N、開始秒、終了秒をすべて明示してください")
    if type(spring_object) is not str or not spring_object or len(spring_object) > 128:
        raise ValueError("bounded spring object ID required")
    if any(type(value) not in (int, float) or not isfinite(value) for value in values[1:]):
        raise ValueError("finite target and analysis interval required")
    if target_force_n < 0 or not 0 <= window_start_s < window_end_s:
        raise ValueError("非負目標と0 <= 開始 < 終了の解析区間が必要です")
    return {"quantity": "spring_restoring_load_n", "sign": "minus_restoring_force_n",
        "object_id": spring_object, "target_n": float(target_force_n),
        "start_s": float(window_start_s), "end_s": float(window_end_s),
        "sampling": "post_control_commit_last_substep", "interval": "start_inclusive_end_exclusive"}


def validate_reference(spec, condition):
    """実物入力やcontact solverの値ではなく、静止した仮想ばねの押込み例を扱う。"""
    fields(spec, {"quantity", "sign", "object_id", "target_n", "start_s", "end_s",
                  "sampling", "interval"}, "spring reference")
    expected = target_spec(spec["object_id"], spec["target_n"], spec["start_s"], spec["end_s"])
    if expected is None or expected != spec or condition["preset_id"] not in {
            "tasks/research-spring", "tasks/research-spring-plate"}:
        raise ValueError("押込ばね課題の基準を指定してください")
    params = condition["task"]["parameters"]
    objects = condition["environment"]["parameters"]["scene"]["objects"]
    spring = next((o["spring"] for o in objects if o["motion_type"] == "spring"
                   and o["instance_id"] == spec["object_id"]), None)
    if (not spring or spec["object_id"] not in params["target_object_ids"]
            or spring["initial_displacement_m"] != 0 or spring["initial_velocity_m_s"] != 0
            or spring["range_m"][0] != 0):
        raise ValueError("基準は無負荷・静止から始まる課題対象の圧縮ばねに限ります")
    if not 0 < spec["target_n"] <= spring["stiffness_n_m"] * spring["range_m"][1]:
        raise ValueError("基準荷重は正で、ばねの公称可動域内にしてください")
    dt = condition["configuration"]["execution"]["dt_s"]
    end = min(params["duration_s"], condition["limits"]["max_ticks"] * dt)
    if spec["end_s"] > end or max(1, ceil(spec["start_s"]/dt))*dt >= spec["end_s"]:
        raise ValueError("基準の採点区間は試行内で、少なくとも1点の観測が必要です")
    return expected


def reference_event(spec):
    """prepare前の操作者確認。実入力校正や習熟の認定ではない。"""
    return {"phase": "confirmed_before_prepare", "specification": spec}


def check_confirmation(condition, request):
    if "spring_reference" in condition:
        if request.get("spring_reference_confirmed") is not True:
            raise ValueError("ばねの基準例を確認してから検証・準備してください")
    elif "spring_reference_confirmed" in request:
        raise ValueError("基準のない条件に確認を付けることはできません")
