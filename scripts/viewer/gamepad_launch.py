"""1試行に1つのローカルWorkbench。制御用の値は画面のフラグメント以外へ保存しない。"""
from __future__ import annotations

from pathlib import Path
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser

from gamepad_plan import read
from xpotato_sim.runtime.composition.launch_profile import repository_workspace


def ports():
    with socket.socket() as web, socket.socket() as back:
        for item in (web, back):
            item.bind(("127.0.0.1", 0))
        return str(web.getsockname()[1]), str(back.getsockname()[1])


def open_gui(origin, backend, capability):
    if not webbrowser.open(f"{origin}?workbench={backend}#capability={capability}"):
        raise RuntimeError("標準ブラウザを開けません。ブラウザ設定を確認してください。")


def launch(folder, session_path, key, *, check=False, pad_check=False, browser=open_gui):
    task, phase, slot = key
    session = read(session_path)
    trial = session["trials"][slot - 1]
    mode = "software" if session["usage"] == "software_validation" else "physical"
    if mode != "software" and (check or browser is not open_gui):
        raise ValueError("テスト入力はsoftware_validation専用です")
    if pad_check:
        if key != ("transport","practice",2):
            raise ValueError("接続確認の固定場面ではありません")
        mode += "-check"
    web, back = ports()
    trials = folder / "trials"
    trials.mkdir(parents=True, exist_ok=False)
    root = repository_workspace()
    cli = [sys.executable, "-B", "-X", "utf8", "-c",
           "from xpotato_sim.cli import main;raise SystemExit(main())",
           "workbench", "--temporary-root", str(folder), "--result-root", str(trials),
           "--software-revision", session["software_revision"], "--web-port", web, "--backend-port", back,
           "--condition", str(session_path.parent / (trial["condition_id"]+".json")),
           "--web-dist", str(root/"dist/browser"), "--startup-check" if check else "--control-stdin"]
    env = {**os.environ, "OPENBLAS_NUM_THREADS":"1", "MKL_NUM_THREADS":"1", "OMP_NUM_THREADS":"1", "XPOTATO_GAMEPAD_PILOT":f"{task}:{phase}:{slot}:{mode}"}
    if check:
        subprocess.run(cli, env=env, cwd=root, check=True, timeout=65)
        return None
    with (folder/"launch.log").open("x", encoding="utf-8") as log:
        proc = subprocess.Popen(cli, env=env, cwd=root, stdin=subprocess.PIPE,
            stdout=log, stderr=subprocess.STDOUT,
            **({"creationflags":subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=="nt" else {"start_new_session":True}))
        try:
            control=secrets.token_urlsafe(32)
            proc.stdin.write((control+"\n").encode("ascii"))
            proc.stdin.close()
            origin=f"http://127.0.0.1:{web}/apps/mujoco-viewer/"
            opener=build_opener(ProxyHandler({}))
            limit=time.monotonic()+50
            while time.monotonic()<limit:
                if proc.poll() is not None:
                    raise RuntimeError(f"Workbench起動失敗。記録先：{folder}")
                try:
                    with opener.open(origin, timeout=.6) as response:
                        if response.status==200 and b'id="app"' in response.read(8192):
                            break
                except OSError:
                    pass
                time.sleep(.12)
            else:
                raise RuntimeError("画面の起動待ちが上限に達しました")
            # Web起動直後のworker接続待ち。操作権や試行開始を自動で代行しない。
            time.sleep(.45)
            browser(origin,back,control)
            del control
            terminal_at=None
            limit=time.monotonic()+660
            while time.monotonic()<limit and proc.poll() is None:
                children=[p for p in trials.iterdir() if p.is_dir()]
                if len(children)>1:
                    raise RuntimeError("1枠に複数の実行記録があります。手動監査が必要です。")
                if children and (children[0]/"terminal.json").is_file():
                    if terminal_at is None:terminal_at=time.monotonic()
                    if (children[0]/"operator.json").is_file() or time.monotonic()-terminal_at>8:
                        time.sleep(.55)
                        return children[0]
                time.sleep(.15)
            raise RuntimeError(f"途中停止しました。再開時に未完了の記録を保全します。{folder}")
        finally:
            if proc.poll() is None:
                if os.name=="nt":
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=6)
