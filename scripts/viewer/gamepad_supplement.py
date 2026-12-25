"""本人予備の計測後に使う読取専用の副解析。配布版の起動・採取・採否を変更しない。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from statistics import fmean
import tempfile

from gamepad_plan import DIGEST, STUDY, make_or_verify, read, schedule, write
from gamepad_report import write_csv
from gamepad_results import aggregate, audit, digest, slot_row
from gamepad_study import folder, history, next_item
from xpotato_sim.runtime.experiment import pilot_diagnostics as extra
from xpotato_sim.runtime.experiment.pilot_session import load_session
from xpotato_sim.runtime.experiment.trial_analysis import MAX_ARTIFACT_BYTES, MAX_CONTINUOUS_BYTES, load_validated_trial
from xpotato_sim.runtime.scene.objects import canonical

CONTRACT = "647c086cf766ca9a9bcc344bba0e4ecda66e3c5da3c17402f7541e56defd4fc5"
COLLECTORS = ("fa59cd929f8b5177b34a2fa1c21628a9cc6a0d98", "78ecdf2fc02373f33184025e2abca2a1df854db1")
# 片側の成功例だけから速さを推論しないよう、有効回数と条件付きの分母を同時に残す。
FIELDS = {
    "spring": ("hold_mae_n", "hold_bias_n", "hold_sd_n", "hold_overshoot_n", "full_overshoot_n",
               "hold_noncontact_s", "full_noncontact_s",
               *(f for b in extra.BANDS_N for f in (f"settled_{round(1000*b)}mN", f"settling_{round(1000*b)}mN_s"))),
    "transport": ("success_s", "terminal_position_mm", "terminal_orientation_deg",
                  "hold_position_mean_mm", "hold_orientation_mean_deg",
                  "approach_position_mean_mm", "approach_orientation_mean_deg",
                  "observed_to_s", "max_angle_deg", "p95_angle_deg", "full_max_angle_deg", "paired_ticks",
                  "mean_left_inward_n", "mean_right_inward_n", "mean_shared_n", "max_shared_n",
                  "p95_left_inward_n", "p95_right_inward_n", "p95_shared_n", "mean_imbalance_n",
                  "max_imbalance_n", "p95_imbalance_n", "mean_moment_nm", "max_moment_nm", "p95_moment_nm")}


def _index(number, row, previous, count):
    """実行回はやり直しも含む。直前の条件を補完・並べ替えしない。"""
    pos = (row["slot"]-1)%STUDY["pilot"]["block_slots"]+1 if row["phase"] == "record" else None
    index = {"scheduled": number, "sequence": count, "in_block": pos}
    for key in ("task", "phase", "condition", "target_n", "status"):
        index["previous_" + key] = previous[key] if previous else None
    gap = None
    started = datetime.fromisoformat(row["started"])
    closed = datetime.fromisoformat(row["closed"])
    if not started.tzinfo or not closed.tzinfo:
        raise ValueError("時刻にオフセットがありません")
    if previous:
        gap = (started - datetime.fromisoformat(previous["closed"])).total_seconds()
    return {**index, "decision_to_open_s": gap,
            "clock_reversal": closed < started or (gap is not None and gap < 0)}


def _cells(rows, primary):
    """試行を等しく重み付けし、各量の利用可能数を示す。平均値の欠測を0で埋めない。"""
    for cell in primary["cells"]:
        task = cell["task"]
        trials = [r for r in rows if r["phase"] == "record"
                  and all(r[k] == cell[k] for k in ("task", "condition", "target_n"))]
        valid = [r for r in trials if r["status"] == "valid"]
        if len(valid) != cell["valid"]:
            raise ValueError("元の有効数と一致しません")
        row = {**cell,
               "technical_invalid_attempts": sum(r["status"] == "technical_invalid" for r in trials),
               "missing_or_remaining": cell["planned"]-len(valid)}
        if task == "spring":
            row["entirely_noncontact"] = sum(
                r["no_contact_entire_trial"] for r in valid)
        else:
            if valid:
                reasons = Counter(r["reason"] for r in valid)
                if (reasons["goal_held"] != cell["successes"]
                        or any(reasons[k] != cell[k] for k in ("drop", "lost_contact", "deadline"))
                        or sum(reasons[k] for k in ("goal_held", "drop", "lost_contact", "deadline"))
                        != len(valid)):
                    raise ValueError("判定理由の内訳が合いません")
            row["deadline_before_acquisition"] = sum(
                r["reason"] == "deadline" and not r["acquired"] for r in valid)
            row["deadline_after_acquisition"] = sum(
                r["reason"] == "deadline" and r["acquired"] for r in valid)
        for name in FIELDS[task]:
            values = [r[name] for r in valid if r[name] is not None]
            row["available_" + name] = len(values)
            row["trial_mean_" + name] = fmean(values) if values else None
        yield row


def _long(cells):
    for cell in cells:
        for name in FIELDS[cell["task"]]:
            yield {**{key: cell[key] for key in
                      ("usage", "task", "target_n", "condition", "planned", "valid", "successes")},
                   "metric": name, "available": cell["available_" + name],
                   "trial_mean": cell["trial_mean_" + name]}


def _report(cells, software, rows):
    yield "ソフト試験のみ。人の成績ではありません。" if software else "ゲームパッド本人予備・副解析"
    yield "計測枠の記述値。各値の括弧は算出できた試行数です。未取得と0を区別します。"
    for c in cells:
        def show(metric, unit):
            n = c["available_"+metric]
            return f'{c["trial_mean_"+metric]:.3f} {unit}（{n}）' if n else "算出せず"

        cue = "表示あり" if c["condition"] == "g_on" else "表示なし"
        count = f'有効 {c["valid"]}/{c["planned"]}、技術的無効 {c["technical_invalid_attempts"]} 回'
        if not c["valid"]:
            name = f'ばね {c["target_n"]} N' if c["task"] == "spring" else "台上搬送"
            yield f"\n{name}・{cue}　{count}。成績は算出せず。"
            continue
        if c["task"] == "spring":
            yield f'\nばね {c["target_n"]} N・{cue}　{count}'
            yield (f'保持中の平均絶対誤差 {show("hold_mae_n","N")}、偏り {show("hold_bias_n","N")}、'
                   f'ばらつき {show("hold_sd_n","N")}、全く接触しなかった試行 {c["entirely_noncontact"]} 回。')
        else:
            success = f'{c["successes"]}/{c["valid"]}' if c["valid"] else "算出せず"
            yield f'\n台上搬送・{cue}　{count}、成功 {success}'
            yield (f'落下 {c["drop"]}、把持喪失 {c["lost_contact"]}、'
                   f'時間切れ（両側未取得 {c["deadline_before_acquisition"]}、取得後 {c["deadline_after_acquisition"]}）。')
            yield (f'成功時のみ：達成 {show("success_s","秒")}、'
                   f'保持中の位置誤差 {show("hold_position_mean_mm","mm")}、姿勢誤差 {show("hold_orientation_mean_deg","度")}。')
            yield (f'成否を問わず：判定までの最大回転角 {show("max_angle_deg","度")}、'
                   f'共通挟持成分 {show("mean_shared_n","N")}、手先モーメント最大値 {show("max_moment_nm","N·m")}。')
    yield "\n速さ・精度は成功例の選別を受けます。挟持は両側成立時だけ、モーメントは手先接触時だけの値です。"
    yield "力の集計には台に触れている時と離れている時の両方を含みます。台の有無は時系列の table 列で確かめます。"
    yield "ピークの観測時間は一定ではありません。床の力や破損は評価せず、使いやすさや疲労の原因は決めません。"

    yield "ばねの整定時刻は操作開始から計測し接近も含みます。全試行最大超過は20秒の終端標本も含みます。"
    yield "搬送の最大角は判定まで、full_max_angle_deg は判定後を含む20秒です。観測秒数は observed_to_s です。"
    block = STUDY["pilot"]["block_slots"]
    yield f"\n順番の点検（予定枠、課題、現在の表示と目標、同じ{block}枠内での順番、直前の操作、成績）"
    yield "技術的無効とやり直しを残し、直前には練習も含みます。決定から次の開始までの秒数は休憩時間ではありません。"
    cue_names = {"g_off": "なし", "g_on": "あり"}
    task_names = {"spring": "ばね", "transport": "搬送"}
    for r in rows:
        if r["phase"] != "record":
            continue
        goal = f' {r["target_n"]} N' if r["task"] == "spring" else ""
        previous = "なし"
        if r["previous_task"]:
            previous = task_names[r["previous_task"]] + "・表示" + cue_names[r["previous_condition"]]
            if r["previous_status"] == "technical_invalid":
                previous += "（無効）"
            elif r["previous_phase"] == "practice":
                previous += "（練習）"
        score = "技術的無効"
        if r["status"] == "valid":
            score = (f'絶対誤差 {r["mae_n"]:.3f} N' if r["task"] == "spring"
                     else "成功" if r["success"] else "失敗")
        yield (f'{r["scheduled"]:02d}-{r["attempt"]}　{task_names[r["task"]]}・表示'
               f'{cue_names[r["condition"]]}{goal}　{r["in_block"]}番目　直前: {previous}　{score}')
    order = "・".join(cue_names[k] for k in STUDY["pilot"]["record_order"])
    yield f"各課題の計画上の表示順は {order}。疲れ・慣れ・前の表示の影響と結果を切り分けられません。"
    if any(r["clock_reversal"] for r in rows):
        yield "注意：時刻が逆転している箇所があります。そこから休憩や時間変化を推定できません。"


def _read_all(source, plans, out):
    pending, blocked = next_item(source)
    rows, slots = [], []
    for i, key in enumerate(schedule(), 1):
        task, phase, slot = key
        path = plans[task, phase]
        records = history(source, i, key)
        # 練習未成立時のスキップと、まだ開始していない場合を分ける。
        for attempt in range(1, STUDY["technical_retries"] + 2):
            p = folder(source, i, attempt)
            if p.exists() and (attempt > len(records) or p.is_symlink()):
                raise ValueError(f"未確定または不正な保存先です: {i}/{attempt}")
        if pending and i > pending[0] and records:
            raise ValueError("途中の予定枠が未確定です")
        verified = []
        for saved in records:
            p = folder(source, i, saved["attempt"])
            opened = read(p/"opened.json")
            if opened["selection"] != list(key) or opened["contract"] != CONTRACT:
                raise ValueError("試行を開いたときの計画が異なります")
            row = audit(p, path, key, saved["attempt"], verified)
            if canonical(row) != canonical(saved):
                raise ValueError(f"照合失敗：予定枠{i}")
            verified.append(row)
            info = _index(i, row, rows[-1] if rows else None, len(rows)+1)
            if phase == "record":
                past = [s for s in slots if s["phase"] == "record" and s["task"] == task
                        and s["condition"] == row["condition"]]
                info["display_repeat"] = len(past)+1
                info["display_target_repeat"] = 1+sum(s["target_n"] == row["target_n"] for s in past)
            if row["status"] == "valid":
                trial = load_validated_trial(p/"trials"/row["trial_id"])
                metrics, trace = extra.diagnostics(trial, row, STUDY)
                name = f"{i:02d}-{row['attempt']}-{task}.csv"
                write_csv(out/name, [{"usage": row["usage"], "scheduled": i, **sample}
                                     for sample in trace])
                info.update(series=name, **metrics)
            rows.append({**row, **info})
        planned = slot_row(read(path), key, 1)
        state = "not_attempted"
        if verified:
            state = verified[-1]["status"]
            if state == "technical_invalid":
                state = "missing" if len(verified) > STUDY["technical_retries"] else "retry_pending"
        elif task in blocked:
            state = "skipped_after_invalid_practice"
        slots.append({k: planned[k] for k in ("usage","task","phase","block","slot","condition","target_n")}
                     | {"scheduled": i, "slot_state": state, "attempts": len(verified)})
    return rows, slots


def _signature(path):
    """集計中の追記・採否変更を検知。元のログは既存検証器が終端から照合する。"""
    files = [path/"study.json", *(path/"plans").glob("*/*.json"),
             *(path/"plans").glob("*/records/*.json")]
    if (path/"a").exists():
        if any(p.name not in {f"{i:02d}" for i, _ in enumerate(schedule(), 1)} or not p.is_dir()
               or p.resolve() != p for p in (path/"a").iterdir()):
            raise ValueError("予定外の試行フォルダがあります")
    for i, _ in enumerate(schedule(), 1):
        slot = folder(path, i, 1).parent
        attempts = range(1, STUDY["technical_retries"]+2)
        for folder_entry in slot.iterdir() if slot.exists() else ():
            if not folder_entry.is_dir() or folder_entry.resolve() != folder_entry:
                raise ValueError("不正な試行フォルダです")
            if folder_entry.name in {str(n) for n in attempts}:
                continue
            # 起動だけで終わった操作を本来のやり直しや練習に数えない。
            if not (folder_entry.name.startswith("startup-")
                    and folder_entry.name[8:].isdecimal()
                    and not (folder_entry/"decision.json").exists()
                    and not (folder_entry/"fact.json").exists()
                    and not any((folder_entry/"trials").glob("*"))):
                raise ValueError("試行番号が計画にありません")
            if (folder_entry/"opened.json").is_file():
                files.append(folder_entry/"opened.json")
        for n in attempts:
            p = folder(path, i, n)
            if p.resolve() != p:
                raise ValueError("試行ディレクトリのリンクは読めません")
            files.extend(p/f for f in ("opened.json","decision.json","fact.json") if (p/f).exists())
            files.extend((p/"trials").glob("*/*.json"))
            files.extend((p/"trials").glob("*/samples.jsonl"))
    if any(p.resolve() != p or p.stat().st_size >
           (MAX_CONTINUOUS_BYTES if p.suffix == ".jsonl" else MAX_ARTIFACT_BYTES) for p in files):
        raise ValueError("試行一覧の参照先またはサイズが不正です")
    return {file.relative_to(path).as_posix(): digest(file) for file in files}


def export(source, output, *, software=False):
    """受け取った既存計画のみを対象とし、原本の外の新規ディレクトリにだけ公開する。"""
    source = Path(source).resolve(strict=True)
    output = Path(output).resolve()
    if output.exists() or output.is_relative_to(source) or not output.parent.is_dir():
        raise ValueError("入力の外で既存フォルダ配下の未使用の出力名を指定してください")
    snapshot = _signature(source)
    freeze = read(source/"study.json")
    if (freeze["software"] is not software or freeze["contract_sha256"] != CONTRACT
            or DIGEST != CONTRACT or (not software and freeze["revision"] not in COLLECTORS)):
        raise ValueError("版・計画・実機/ソフト区分が不一致です。原本を編集しないでください")
    with tempfile.TemporaryDirectory(prefix=".diagnostics-", dir=output.parent) as tmp:
        # 収集計画を新規作成し得る入口には、原本パスを渡さない。
        check = Path(tmp)/"plan"
        expected = make_or_verify(check, freeze["revision"], software)
        plans = {key: source/path.relative_to(check) for key, path in expected.items()}
        if (canonical(freeze) != canonical(read(check/"study.json"))
                or any(load_session(plans[key])[0] != load_session(path)[0]
                       for key, path in expected.items())):
            raise ValueError("既存の順序・目標・判定条件が変更されています")
        out = Path(tmp)/"results"
        out.mkdir()
        rows, slots = _read_all(source, plans, out)
        primary = aggregate(rows)
        cells = list(_cells(rows, primary))
        for cell in cells:
            cell["usage"] = "software_validation" if software else "operator_pilot"
        write_csv(out/"order.csv", rows)
        write_csv(out/"slots.csv", slots)
        write_csv(out/"diagnostics.csv", list(_long(cells)))
        (out/"readme.txt").write_text("\n".join(_report(cells, software, rows))+"\n", encoding="utf-8-sig")
        if snapshot != _signature(source):
            raise ValueError("集計中に原本の変更を検出しました。試行終了後に再集計してください")
        write(out/"summary.json", {
            "schema": extra.VERSION, "contract_sha256": CONTRACT,
            "revision": freeze["revision"], "software": software, "participant_count":
                int(not software and primary["valid_recorded"] > 0),
            "source_index_sha256": sha256(canonical(snapshot)).hexdigest(),
            "algorithm_sha256": {file.name: digest(file) for file in (Path(__file__), Path(extra.__file__))},
            "primary": primary, "slot_states": slots, "supplement": cells,
            "notes": "副解析。未着手・技術無効・判定不能は失敗や0でない。時刻・終点精度は成功例のみ。"
                     "手先モーメントは床を含まず、変形や破損を測定していない。"})
        write(out/"sha256.json", {file.name: digest(file) for file in out.iterdir()})
        if output.exists():
            raise FileExistsError(output)
        out.rename(output)
    return primary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="収集を終了した pilot-v1 のコピー")
    parser.add_argument("output", type=Path, help="原本の外の未使用の出力先")
    parser.add_argument("--software", action="store_true", help="模擬入力の専用ログだけを読む")
    args = parser.parse_args()
    result = export(args.source, args.output, software=args.software)
    print("ソフト試験・研究データではない" if args.software else "本人予備", "有効計測枠数",
          result["valid_recorded"], "／16・技術的無効", result["technical_invalid"], "回")
