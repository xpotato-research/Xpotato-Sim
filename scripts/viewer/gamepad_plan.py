"""比較計画の保存と再読込。指定済みパラメータをUIから変更しない。"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

from xpotato_sim.runtime.application.pilot_capture import guide_for, pilot_contract
from xpotato_sim.runtime.experiment.edited_condition import preset_condition
from xpotato_sim.runtime.experiment.pilot_session import create_session, gamepad_plate, load_session, write_pilot_record
from xpotato_sim.runtime.experiment.spring_reference import target_spec

STUDY, DIGEST = pilot_contract()
TASKS = ("spring", "transport")
PHASES = ("practice", "record")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    write_pilot_record(path, value)


def condition(task):
    spec = STUDY[task]
    if task == "spring":
        data = gamepad_plate(spec["side"], STUDY["duration_s"])
        spring = data["environment"]["parameters"]["scene"]["objects"][0]["spring"]
        if spring["stiffness_n_m"] != spec["stiffness_n_m"]:
            raise ValueError("可動板のばね定数が計画と異なります")
    elif task == "transport":
        data = preset_condition(spec["preset"], input_provider="gamepad/v1")
        scene = data["environment"]["parameters"]["scene"]
        cube = next(o for o in scene["objects"] if o["instance_id"] == spec["criteria"]["object_id"])
        shape = next(d for d in scene["definitions"] if d["definition_id"] == cube["definition"]["name"])
        if (shape["geometry"]["half_extents_m"] != [spec["edge_m"]/2]*3
                or shape["inertia"]["mass_kg"] != spec["mass_kg"]):
            raise ValueError("対象物の寸法・質量が計画と異なります")
        cube["pose"]["position_m"] = spec["start_position_m"]
        data["task"]["parameters"]["duration_s"] = float(STUDY["duration_s"])
        data["limits"]["max_ticks"] = STUDY["control_hz"]*STUDY["duration_s"]
    else:
        raise ValueError("不明な課題")
    if data["configuration"]["execution"]["dt_s"] != 1/STUDY["control_hz"]:
        raise ValueError("計画と制御周期が一致しません")
    data["display_comparison"].update(spec["cue"])
    return data


def prepare(path, task, phase, revision, software):
    spec, pilot = STUDY[task], STUDY["pilot"]
    options = {}
    if task == "spring":
        options["known_target"] = {"phase": phase, "specs": [
            target_spec(spec["object"], target, *spec["window_s"])
            for target in spec[phase + "_targets_n"]]}
    else:
        options["transport_criteria"] = spec["criteria"]
    tag = "software" if software else "physical"
    session = create_session(gamepad=condition(task), selfrionette=None, gamepad_only=True,
        output=path, participant_id="software" if software else "self",
        session_id=f"{tag}-{task}-{phase}", repetitions=1 if phase == "practice" else pilot["repetitions"],
        order_row=pilot["order_row"], speed_m_s=spec["speed_m_s"],
        software_revision=revision, software_fixture=software,
        protocol_note=f'{STUDY["id"]}/{DIGEST}/{task}/{phase}/{tag}', **options)
    order = spec.get(phase + "_order", pilot[phase + "_order"])
    if [t["condition_id"] for t in session["trials"]] != order:
        raise ValueError("実装の試行順と事前計画が不一致")
    for trial in session["trials"]:
        actual = read(path / (trial["condition_id"] + ".json"))
        guide_for(f'{task}:{phase}:{trial["slot"]}:{tag}', actual)
    return session


def make_or_verify(root, revision, software):
    """乱数や日付を条件に用いず、再開時は同一計画を再生成して比較する。"""
    if not root.exists():
        # 最初は同じファイルシステム上で全計画を準備し、そろってから公開する。
        # 起動途中の中断で試行枠を失わない。既存の保存先は置換しない。
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".g-prepare-",dir=root.parent) as tmp:
            staged = Path(tmp)/"new"
            staged.mkdir()
            prepared = _plans(staged,revision,software)
            if root.exists():
                raise FileExistsError(root)
            staged.rename(root)
            return {key:root/path.relative_to(staged) for key,path in prepared.items()}
    return _plans(root,revision,software)


def _plans(root, revision, software):
    freeze = root / "study.json"
    marker = {"study": STUDY, "contract_sha256": DIGEST, "revision": revision, "software": software}
    previous = freeze.exists()
    if previous:
        if read(freeze) != marker:
            raise ValueError("既存の計画と実行版が一致しません。元の版で再開してください")
    elif any(root.iterdir()):
        raise ValueError("準備未完了の保存先です。残っているファイルを退避し、計画を再作成してください")
    plans = {}
    with tempfile.TemporaryDirectory(prefix="g-compare-") as tmp:
        for task in TASKS:
            for phase in PHASES:
                rel = task + "-" + phase
                folder = root / "plans" / rel
                original = prepare((Path(tmp)/rel if previous else folder), task, phase, revision, software)
                session = folder / "session.json"
                if load_session(session)[0] != original:
                    raise ValueError("既存の順序・目標・判定条件が変更されています")
                plans[(task, phase)] = session
    if not previous:
        write(freeze, marker)
    return plans


def schedule():
    p = STUDY["pilot"]
    for block, tasks in enumerate(p["tasks_per_block"]):
        for task in tasks:
            if block == 0:
                for slot in range(1, len(p["practice_order"])+1):
                    yield task, "practice", slot
            for slot in range(1+block*p["block_slots"], 1+(block+1)*p["block_slots"]):
                yield task, "record", slot


def comparison_plan(cell):
    """将来の4条件用の割付だけ。参加者募集許可・ハードウェア認定はしない。"""
    design = STUDY["future_comparison"]
    if type(cell) is not int or not 0 <= cell < design["schedule_cells"]:
        raise ValueError("割付セルは0～7")
    task_order = TASKS if cell < 4 else TASKS[::-1]
    result = []
    for j, task in enumerate(task_order):
        first = (cell + 2*j) % 4
        for rep in range(4):
            letters = design["row_order"][(first+rep)%4]
            for pos, letter in enumerate(letters):
                # 1～2巡と3～4巡で同じ条件に2 Nと3 Nを1回ずつ。
                # ADとBCに分けると、4巡のどの提示位置も2 Nと3 Nが2回ずつになる。
                targets = sorted(set(STUDY["spring"]["record_targets_n"]))
                index = (rep + (letter in "BC") + cell%2 + cell//4)%2
                target = targets[index] if task == "spring" else None
                result.append({"task":task, "repetition":rep+1, "order":pos+1,
                               "condition":design["conditions"][letter], "target_n":target})
    return result
