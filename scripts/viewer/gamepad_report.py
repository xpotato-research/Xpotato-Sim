"""自己予備の生データからのみ、貼り付け用の記述とCSVを作成する。"""
from __future__ import annotations

import csv
from datetime import datetime

from gamepad_plan import STUDY, DIGEST, TASKS, make_or_verify, schedule, write
from gamepad_results import LABEL, aggregate, audit, digest


def line(cell):
    label = LABEL[cell["task"]]
    if cell["target_n"] is not None:
        label += f' {cell["target_n"]:g} N'
    label += "・表示" + ("あり" if cell["condition"] == "g_on" else "なし")
    n, goal = cell["valid"], cell["planned"]
    if n == 0:
        result = "有効試行なし"
    elif cell["task"] == "spring":
        result = f'平均絶対誤差 {cell["estimate"]:.3f} N'
    else:
        result = f'成功 {cell["successes"]}/{n} 回（{cell["estimate"]*100:.1f}%）'
        result += f'、落下{cell["drop"]}、把持喪失{cell["lost_contact"]}、時間切れ{cell["deadline"]}'
    return f"{label}：{result}［有効 {n}/{goal} 回］"


def narrative(summary):
    a = summary["analysis"]
    d = a["differences"]
    yield ("ソフトウェア検証用。実測として使用不可。" if summary["software"]
           else "本人1名のゲームパッド予備試行。入力装置間の比較ではない。")
    yield f'計測の有効試行は {a["valid_recorded"]}/16 回。別に練習 {a["practice"]} 回、練習を含む技術的無効 {a["technical_invalid"]} 回。'
    for cell in a["cells"]:
        yield line(cell)
    yield ""
    for block in ("all",1,2):
        name = {"all":"全体", 1:"前半", 2:"後半"}[block]
        s, t = d[f"spring_{block}"], d[f"transport_{block}"]
        spring = "算出せず" if s is None else f"{s:+.3f} N"
        table = "算出せず" if t is None else f"{100*t:+.1f} ポイント"
        yield f"{name}｜ばね誤差の差（なし－あり）{spring}。搬送成功率の差（あり－なし）{table}。"
    yield "差は全予定枠がそろった単位だけで計算。前半・後半は同一人物の繰り返し。"
    yield "採点したのは板の復元荷重 kq。矢印は仮想の接触反力。表示なしでも板の移動は見える。"
    yield "ばね定数が一定なので荷重誤差は位置誤差に比例し、力知覚や擬似反力単独の効果は示さない。"
    yield "搬送は1試行1個。落下・接触喪失・時間切れも分母に含む。"
    if len(summary["attempts"]) == 0:
        yield "試行の記録はまだありません。"
    for task in TASKS:
        for cue in ("g_off","g_on"):
            valid = [r for r in summary["attempts"] if r["status"] == "valid"
                     and r["task"] == task and r["condition"] == cue]
            if not valid:
                continue
            c = "あり" if cue == "g_on" else "なし"
            rtf = [r["rtf"] for r in valid]
            yield (f'{LABEL[task]}・表示{c}｜実時間比（RTF）{min(rtf):.3f}～{max(rtf):.3f}、'
                   f'最大制御間隔 {1000*max(r["max_tick_gap_s"] for r in valid):.1f} ms。')
    yield "RTFは最初と最後の制御時刻間のシミュレーション秒／実秒。1に近いほど実時間に近い。"
    yield "画面・接続の記録はブラウザの観測であり、注視や機器の真正性を保証しない。"


def charts(summary):
    """順番を保持し、失敗と未取得を視覚的に区別する。外部参照は持たない。"""
    valid = [r for r in summary["attempts"] if r["status"] == "valid"]
    yield '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 570" font-family="Yu Gothic, sans-serif" font-size="16" fill="#172638">'
    yield '<rect width="920" height="570" fill="white"/>'
    title = "ソフト試験｜研究データではない" if summary["software"] else "ゲームパッド｜本人1名の予備試行"
    yield f'<text x="24" y="36" font-weight="bold" font-size="22">{title}</text>'
    yield '<text x="24" y="69">ばね押圧　最後の5秒間の平均絶対誤差 [N]（小さいほど目標に近い）</text>'
    scale = max(1, int(max([r.get("mae_n",0) for r in valid] + [0]) + 1))
    for i in range(5):
        y = 280-i*44
        yield f'<text x="64" y="{y+5}" text-anchor="end">{scale*i/4:g}</text>'
        yield f'<path d="M74 {y}H886" stroke="#c2cad5"/>'
    yield '<text x="24" y="396">双腕・台上搬送　1試行に立方体1個</text>'
    yield '<path d="M480 84V356M480 408V506" stroke="#a6b4c0" stroke-dasharray="5 4"/>'
    for task in TASKS:
        base_y = 308 if task=="spring" else 472
        for slot, condition in enumerate(STUDY["pilot"]["record_order"],1):
            on = condition=="g_on"
            c = "#0b63a0" if on else "#4c525a"
            x = 130 + (slot-1)*100
            row = next((r for r in valid if r["task"]==task and r["slot"]==slot),None)
            label = "あり" if on else "なし"
            yield f'<text fill="{c}" x="{x}" y="{base_y}" text-anchor="middle">#{slot} {label}</text>'
            if task == "spring":
                target = STUDY["spring"]["record_targets_n"][slot-1]
                yield f'<text x="{x}" y="{base_y+25}" text-anchor="middle">{target} N</text>'
            if not row:
                yield f'<text x="{x}" y="{base_y-40}" text-anchor="middle">未取得</text>'
            elif task == "spring":
                y = 280-row["mae_n"]*176/scale
                yield f'<rect x="{x-18}" y="{y}" width="36" height="{280-y}" fill="{c}"/>'
                yield f'<text x="{x}" y="{y-9}" text-anchor="middle">{row["mae_n"]:.3f}</text>'
            else:
                result = {"goal_held":"成功","drop":"落下","lost_contact":"把持喪失","deadline":"時間切れ"}[row["reason"]]
                yield f'<text x="{x}" fill="{c}" font-weight="bold" y="{base_y-35}" text-anchor="middle">{result}</text>'
    yield '<text x="24" y="532">横軸：各課題の試行順（中央の破線で前後半を区切る）。あり／なしは接触反力の補助表示。</text>'
    yield '<text x="24" y="556">練習と技術的無効は除く。未取得は0 Nや搬送失敗を意味しない。</text></svg>'


def write_csv(path, rows):
    with path.open("x",encoding="utf-8-sig",newline="") as fp:
        names = list(dict.fromkeys(k for row in rows for k in row))
        if names:
            writer = csv.DictWriter(fp,fieldnames=names)
            writer.writeheader()
            writer.writerows(rows)


def export(root, revision, software, *, authorize_preview=False):
    plans = make_or_verify(root, revision, software)
    from gamepad_study import history, next_item, folder
    pending, blocked = next_item(root)
    rows = []
    for number, key in enumerate(schedule(),1):
        original = history(root, number, key)
        if pending and number == pending[0] and folder(root, number, len(original)+1).exists():
            raise ValueError(f"試行{number}の未確定記録があります。先に02で再開してください。")
        if pending and number > pending[0] and (original or folder(root,number,1).exists()):
            raise ValueError(f"試行{pending[0]}以降の順序が不正です。原本を保全してください。")
        if key[0] in blocked and key[1] == "record" and original:
            raise ValueError("練習未成立の課題に計測データがあります")
        recomputed = []
        for saved in original:
            directory = root/"a"/f"{number:02}"/str(saved["attempt"])
            new = audit(directory, plans[key[:2]], key, saved["attempt"], recomputed)
            if new != saved:
                raise ValueError(f"試行{number}の原本・観測・採否に変更があります。集計は無効です")
            recomputed.append(new)
        rows.extend(recomputed)
    if not any(r["phase"] == "record" for r in rows):
        print("計測試行がありません。練習や起動確認は数値にしません。")
        return None
    report = {"schema":"single-operator-report/v1", "contract_sha256":DIGEST,
              "revision":revision,"software":software, "analysis":aggregate(rows), "attempts":rows}
    out = root / "reports" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    out.mkdir(parents=True,exist_ok=False)
    write(out/"report.json",report)
    write_csv(out/"attempts.csv",rows)
    write_csv(out/"cells.csv",report["analysis"]["cells"])
    lines = "\n".join(narrative(report)) + "\n"
    (out/"readme.txt").write_text(lines,encoding="utf-8-sig")
    (out/"by-order.svg").write_text("\n".join(charts(report)),encoding="utf-8")
    write(out/"sha256.json",{p.name:digest(p) for p in out.iterdir() if p.is_file()})
    if authorize_preview:
        print(lines)
    print("結果の保存先：",out)
    return out
