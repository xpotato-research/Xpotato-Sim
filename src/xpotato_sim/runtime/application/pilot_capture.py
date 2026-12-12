"""有限試行の外で、明示的なGamepad予備だけに教示とブラウザ観察を加える。"""
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re

from xpotato_sim.runtime.composition.launch_profile import repository_workspace
from xpotato_sim.runtime.experiment.pilot_session import write_pilot_record


def pilot_contract():
    raw = (repository_workspace() / "profiles/experiments/self-pilot-v1.json").read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def guide_for(selection, condition):
    """画面条件は固定プロファイルから作る。入力値のURLやHTMLを受け取らない。"""
    if not re.fullmatch(r"(spring|transport):(practice|record):([1-8]):(physical|software)(?:-check)?", selection):
        raise ValueError("invalid self-pilot selection")
    task, phase, number, source = selection.split(":")
    checking = source.endswith("-check")
    if checking and (task,phase,number) != ("transport","practice","2"):
        raise ValueError("pilot connection test must use the bilateral scene with cues")
    study, digest = pilot_contract()
    spec = study[task]
    order = spec.get(phase + "_order", study["pilot"][phase + "_order"])
    slot = int(number)
    if slot > len(order) or not condition or condition["preset_id"] != spec["preset"]:
        raise ValueError("pilot task/slot mismatch")
    mode = study["cue_modes"][order[slot - 1]]
    if (condition["configuration"]["input"]["provider"] != "gamepad/v1"
            or condition["display_comparison"]["mode"] != mode
            or condition["task"]["parameters"]["duration_s"] != study["duration_s"]
            or condition["limits"]["max_ticks"] != study["control_hz"] * study["duration_s"]
            or condition["configuration"]["mapping"]["parameters"]["gamepad_speed_m_s"] != spec["speed_m_s"]
            or any(condition["display_comparison"][k] != v for k, v in spec["cue"].items())
            or "spring_reference" in condition):
        raise ValueError("pilot instruction/condition mismatch")
    objects = condition["environment"]["parameters"]["scene"]["objects"]
    if task == "spring":
        if objects[0]["spring"]["stiffness_n_m"] != spec["stiffness_n_m"]:
            raise ValueError("pilot stiffness/target mismatch")
    elif objects[0]["pose"]["position_m"] != spec["start_position_m"]:
        raise ValueError("pilot cube origin mismatch")
    return {"selection": selection, "sha256": digest, "mode": mode, "task": task, "phase": phase,
            "slot": slot, "total": len(order), "software": source.startswith("software"), "checking": checking,
            "duration": study["duration_s"], "camera": spec["camera"],
            "target": spec[phase + "_targets_n"][slot - 1] if task == "spring" else None, "holdStart": spec.get("window_s", [None])[0],
            "goal": spec.get("criteria", {}).get("goal_position_m"), "edge": spec.get("edge_m")}


def validate_probe(data):
    """実ブラウザの観測。描画が目に入ったことや入力装置の実在は保証しない。"""
    clocks = {"exampleMs", "prepareToRunMs", "runMs", "maxCueGapMs"}
    flags = {"standardPad", "hidden", "meter", "arrow", "exampleLeak", "cueAvailable",
             "guideVisible", "resized", "wrongAxis"}
    sizes = {"width", "height", "samples", "activeSamples", "matchedActiveSamples"}
    if type(data) is not dict or set(data) != flags | clocks | sizes | {"peakRight"}:
        raise ValueError("unexpected pilot observation")
    if (type(data["peakRight"]) not in (int, float) or not 0 <= data["peakRight"] <= 1
            or any(type(data[k]) is not bool for k in flags)
            or any(type(data[k]) is not int or not 0 <= data[k] <= 32768 for k in sizes)
            or not data["matchedActiveSamples"] <= data["activeSamples"] <= data["samples"]
            or any(type(data[k]) not in (float, int) or not isfinite(data[k])
                   or not 0 <= data[k] < 86400000 for k in clocks)):
        raise ValueError("invalid pilot observation values")


def record_observation(control, peer, request, root):
    """同一所有者・確定済みticketの観測だけを保存。連続試行ログは変更しない。"""
    control.authorize(peer, request)
    state = control.state
    ticket = state.get("ticket") or {}
    if (set(request) != {"op", "capability", "ticket", "observation"}
            or not state.get("pilot") or state["phase"] != "terminal"
            or state["session_mode"] != "experiment" or control.busy
            or request["ticket"] != ticket or not re.fullmatch("[a-f0-9]{32}", ticket.get("trial_id", ""))
            or state.get("initial_condition") != state.get("applied_condition")):
        raise ValueError("pilot observation requires the original closed trial")
    validate_probe(request["observation"])
    directory = Path(root) / ticket["trial_id"]
    if directory.is_symlink() or directory.resolve().parent != Path(root).resolve():
        raise ValueError("invalid trial root")
    terminal = (directory / "terminal.json").read_bytes()
    record = {"schema_version": "pilot-observation/v1", "ticket": ticket,
              "terminal_sha256": sha256(terminal).hexdigest(),
              "guide": state["pilot"], "observation": request["observation"]}
    write_pilot_record(directory / "operator.json", record)
    return {"type": "pilot_saved", "trial_id": ticket["trial_id"]}
