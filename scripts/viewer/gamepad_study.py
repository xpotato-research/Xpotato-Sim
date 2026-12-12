"""本人Gamepad予備の起動・再開。デバイス出力と被験者登録の経路を持たない。"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time

from gamepad_plan import DIGEST, STUDY, comparison_plan, make_or_verify, read, schedule, write
from gamepad_launch import launch
from gamepad_results import LABEL, OPTIONS, audit, check_connection, digest, slot_row
from xpotato_sim.runtime.composition.launch_profile import repository_workspace


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def folder(root, number, attempt):
    return root / "a" / f"{number:02}" / str(attempt)


def history(root, number, key):
    data = []
    for attempt in range(1,2+STUDY["technical_retries"]):
        p = folder(root, number, attempt)
        stored = p / "fact.json"
        if not stored.exists():
            if attempt == 1 and folder(root,number,2).exists():
                raise ValueError("先行試行を復元してください")
            break
        row = read(stored)
        if ((row["task"], row["phase"], row["slot"]) != key or row["attempt"] != attempt
                or (attempt > 1 and data[-1]["status"] != "technical_invalid")):
            raise ValueError("試行順・再試行の条件が一致しません")
        data.append(row)
    return data


def next_item(root):
    """無効の回数にだけ上限を適用する。練習未成立の課題は他方を妨げない。"""
    blocked, previous = set(), None
    for number, key in enumerate(schedule(), 1):
        records = history(root, number, key)
        if key[0] in blocked:
            if records:
                raise ValueError("練習未成立の課題に計測データがあります")
            continue
        if records:
            previous = records[-1]
            if previous["status"] != "technical_invalid":
                continue
            if len(records) > STUDY["technical_retries"]:
                if key[1] == "practice":
                    blocked.add(key[0])
                continue
        return (number, key, records, previous), blocked
    return None, blocked


def finish(directory, session_path, key, previous, choice):
    """事前に決めた技術的理由以外での採否の変更を許さない。"""
    attempt = len(previous) + 1
    selected = directory / "decision.json"
    if not selected.exists():
        write(selected, {"outcome":OPTIONS[choice], "selection":list(key), "attempt":attempt,
                         "contract":DIGEST, "at":now()})
    fact = audit(directory, session_path, key, attempt, previous, link=True)
    file = directory/"fact.json"
    if not file.exists():
        write(file, fact)
    if read(file) != fact:
        raise ValueError("再開時に原本と採否が異なります")
    return fact


def rest_seconds(previous, detail):
    if previous is None:
        return 0
    delay = STUDY["min_intertrial_s"]
    if previous["task"] != detail["task"]:
        delay = STUDY["min_intertask_s"]
    elif previous["block"] != detail["block"]:
        delay = STUDY["min_interblock_s"]
    passed = (datetime.now(timezone.utc)-datetime.fromisoformat(previous["closed"])).total_seconds()
    return max(0, delay - max(0, passed))


def ask(message, options):
    while True:
        answer = input(message + " > ").strip().lower()
        if answer in options:
            return answer


def collect(root, revision, software, *, run=launch, prompt=ask, wait=time.sleep):
    if not software and (run is not launch or prompt is not ask or wait is not time.sleep):
        raise ValueError("模擬入力・自動確認はソフト試験専用です")
    plan = make_or_verify(root, revision, software)
    print("保存先：",root)
    print("予備20枠：ばねと台上搬送の練習各2回＋計測各8回。1回20秒、休憩・準備は別です。")
    print("痛みや疲労があれば中止。開始後に停止する場合は画面の「停止を要求」を押してください。")
    print("接触できない・転がす・時間切れも結果です。失敗しても操作を続け、やり直さないでください。")
    print("操作は1台の標準Gamepadだけ。表示倍率、ウィンドウ、接続方法を変えないでください。")
    while True:
        item, blocked = next_item(root)
        if blocked:
            print("練習が成立せず計測対象外：", "、".join(LABEL[t] for t in sorted(blocked)))
        if item is None:
            print("予定枠を確認しました。未成立の枠を成功扱いにはしません。")
            return
        number, key, records, previous = item
        task, phase, slot = key
        attempt = len(records)+1
        path = plan[task, phase]
        detail = slot_row(read(path), key, attempt)
        name = LABEL[task] + (" 練習" if phase=="practice" else f' 計測・第{detail["block"]}部')
        target = "" if task=="transport" else f' 目標{detail["target_n"]:g} N'
        cue = "あり" if detail["condition"] == "g_on" else "なし"
        print(f"\n{number}/20　{name}　{slot}回目　表示{cue}{target}　試行{attempt}")
        if number==13 and not records:
            print("前半が終わりました。朝と夜に分けるときはここで Q。再開は同じ 02-Start.cmd。")
        p = folder(root,number,attempt)
        if not p.exists():
            if prompt("Enter：進む　Q：保存して休憩", {"","q"}) == "q":
                return
            delay = rest_seconds(previous, detail)
            if delay > 0:
                print(f"休憩 残り{int(delay)+1}秒。この後に自動で画面が開きます。",flush=True)
                wait(delay)
            p.mkdir(parents=True, exist_ok=False)
            write(p/"opened.json",{"at":now(),"selection":list(key),"contract":DIGEST})
            print("起動中… 画面で「操作権を取得」→「準備」→スティックを離し「開始」。",flush=True)
            try:
                run(p, path, key)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print("実行が中断しました：",exc)
        else:
            print("前回の未確定分を確認します。保存済みの原本は変更しません。")
        if not any((p/"trials").glob("*")) and not (p/"decision.json").exists():
            # 試行IDの発行前。履歴だけを保管し、試行には数えない。
            failed = p.parent / f"startup-{time.time_ns()}"
            if failed.resolve().parent != p.resolve().parent or p.is_symlink():
                raise ValueError("保存先の確認が必要です")
            p.rename(failed)
            print("試行開始前の中断です。画面を閉じ、接続と表示を確認後に再度開始してください。")
            return
        if not (p/"opened.json").exists():
            raise ValueError("開いた記録がありません。保存先を保全してください。")
        choice = ""
        if not (p/"decision.json").exists() and any((p/"trials").glob("*/terminal.json")):
            print("今回のタブを閉じてください。成績ではなく機器と表示を確認します。")
            print("D：画面故障　G：切断　W：別画面・外乱　E：体調による中止")
            choice = prompt("異常なしなら Enter", OPTIONS)
        result = finish(p,path,key,records,choice)
        if result["status"] == "technical_invalid":
            print("技術的に無効：",result["reason"])
            if attempt <= STUDY["technical_retries"]:
                print("同じ条件を1回だけ再試行できます。原因を解消してから進めてください。")
            else:
                print("再試行上限です。この枠は欠測として残します。")
        else:
            print("記録を保存しました。")
        if result["operator"]=="stopped_for_safety":
            print("中止しました。安全を確認できるまで再開しないでください。")
            return


def check_pad(revision, *, software=False, browser=None):
    """課題開始前の無操作点検。成績の採取も予定枠の消費もしない。"""
    if not software and browser is not None:
        raise ValueError("物理パッドの点検に模擬入力は使えません")
    print("接続・描画を先に確認します（試行数には含みません）。",flush=True)
    print("操作権を取得し、ボタンを1回押して離し、準備 → 開始。20秒間操作しないでください。",flush=True)
    with tempfile.TemporaryDirectory(prefix="pad-check-") as tmp:
        root = Path(tmp)
        path = make_or_verify(root/"config",revision,software)["transport","practice"]
        opts = {} if browser is None else {"browser":browser}
        folder = launch(root/"check", path, ("transport","practice",2), pad_check=True, **opts)
        gap = check_connection(folder,path)
        print(f"接続確認完了（表示の最大確認間隔 {gap:.0f} ms）。点検用タブを閉じてください。")


def revision_for(source):
    metadata = source/"SHA256.json"
    if metadata.exists():
        checks = read(metadata)
        for name, expected in checks.items():
            candidate = source/name
            if (not candidate.resolve().is_relative_to(source) or not candidate.is_file()
                    or digest(candidate) != expected):
                raise ValueError(f"配布ファイルの不一致：{name}。新しい場所で展開し直してください。")
        return (source/"REVISION.txt").read_text(encoding="ascii").strip()
    if subprocess.check_output(["git","status","--porcelain"],cwd=source).strip():
        raise ValueError("未記録の変更を含む作業ツリーは計測に使えません")
    return subprocess.check_output(["git","rev-parse","HEAD"],cwd=source,text=True).strip()


def check(revision):
    with tempfile.TemporaryDirectory(prefix="pilot-check-") as tmp:
        root = Path(tmp)
        plans = make_or_verify(root, revision, True)
        if make_or_verify(root,revision,True) != plans:
            raise ValueError("計画を再現できません")
        for i in range(STUDY["future_comparison"]["schedule_cells"]):
            if len(comparison_plan(i)) != 32:
                raise ValueError("割付の不整合")
        for task, phase, slot in [("spring","practice",1), ("spring","record",1),
                                  ("transport","record",1), ("transport","record",2)]:
            p = root/f"{task}-{slot}-{phase}"
            p.mkdir()
            launch(p,plans[task,phase],(task,phase,slot),check=True)
        print("起動確認完了。接続・表示・操作・実時間比は実物の練習時に確認します。")


@contextlib.contextmanager
def exclusive(base):
    """同一作業者の二重起動を防ぎ、クラッシュ時にもOSにロックを返す。"""
    base.mkdir(parents=True, exist_ok=True)
    with (base / ".active").open("a+b") as fh:
        fh.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--report", action="store_true")
    args = parser.parse_args()
    source = repository_workspace().resolve()
    revision = revision_for(source)
    print("版：",revision,"／計画：",STUDY["id"],flush=True)
    if args.check:
        return check(revision)
    base = Path(os.getenv("LOCALAPPDATA",str(Path.home()))) / "SimG"
    root = base / "pilot-v1"
    with exclusive(base):
        if args.report and not (root/"study.json").exists():
            print("02-Start.cmd で計測した記録がありません。")
            return
        if not args.report:
            print("本人の予備試行限定。他者を対象にした試験ではありません。")
            if ask("実物のGamepadを1台だけ使いますか？ Y：はい、Q：終了",{"y","q"}) != "y":
                return
            if next_item(root)[0] is not None:
                try:
                    check_pad(revision)
                except (OSError,ValueError,RuntimeError,KeyError,subprocess.SubprocessError):
                    print("接続確認で停止。新しい練習・計測枠は消費していません。")
                    print("画面を閉じ、電源・標準パッド1台・ブラウザの描画支援・他のアプリを確認し、02で再開してください。")
                    raise
            collect(root,revision,False)
        from gamepad_report import export
        print("保存済みの原本を照合しています。")
        out = export(root,revision,False,authorize_preview=args.report)
        if out and args.report and os.name=="nt":
            os.startfile(str(out))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("中断しました。同じ起動ファイルで再開できます。")
        sys.exit(2)
    except (ValueError,OSError,KeyError,RuntimeError,subprocess.SubprocessError) as exc:
        print("未完了：",exc,"\n二重起動や展開先を確認し、原本を残して再開してください。")
        sys.exit(1)
