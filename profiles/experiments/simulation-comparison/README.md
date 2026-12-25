# 押し板の比較用4条件と旧立方体の再現方法

このフォルダ直下の4件は、可動端が100 × 10 × 100 mmの押し板（`tasks/research-spring-plate`）を使う。
Workbench の JSON import で読み込み、`single_original` と `contact_observation_task` を共通にして、
入力方式と画面上の力表示を切り替える。速度係数は Gamepad が 0.1 m/s、合成 Selfrionette が 0.02 m/s である。
同一速度で比較する場合は準備時に共通係数を指定する。

| 条件 | 入力 | 表示 |
| --- | --- | --- |
| `gamepad-no-force-cue.json` | Gamepad | OFF |
| `gamepad-force-cue.json` | Gamepad | ON |
| `selfrionette-fixture-no-force-cue.json` | 合成 Selfrionette fixture | OFF |
| `selfrionette-fixture-force-cue.json` | 合成 Selfrionette fixture | ON |

Selfrionette の identity・校正・mapping は software fixture の例示値であり、
実機の識別値や校正値ではない。実機では正規 profile と接続設定を別途取得・入力し、
role・neutral の検証を通す。フォルダ名は実験データの取得を意味しない。
Workbench でデモを選んだ場合、実験記録は作られない。実験の閾値や知覚結果は定義しない。

条件と順序の準備には`xpotato-sim experiment prepare`を使う。
このフォルダの`gamepad-no-force-cue.json`と`selfrionette-fixture-no-force-cue.json`を入力し、
`--speed-m-s`で共通係数を、`--software-fixture`で合成入力の確認用途を明示する。
共通モデル・scene・Task・有限予算・表示縮尺等を照合し、G/S × ON/OFFの4条件を新しいdirectoryへ出力する。
重みや校正値は推測・修正しない。実操作者用sessionでは、実物から確認したSelfrionette条件へ置き換える。

追加の力覚提示デバイス開発は凍結中で、画面力表示の比較は継続する。
Taskの観測時間満了は押圧成功を意味せず、ばね復元荷重`kq`は接触力や指先入力力とは別量である。
正式課題の選択、主指標・閾値、反復・待機・練習・休止規則は、この例では決定しない。
prepare → Workbenchの実験モードで記録 → attach → analyzeのコマンドと制約は
[自己pilotの実行手順](../../../docs/operations/experiment-pilot.md)を参照。

[有限試行](../../../docs/contracts/finite-trial-runtime.md)、
[Workbench](../../../docs/contracts/workbench.md)、
[profile 配置と移行](../../../docs/operations/profile-roles-and-migration.md)を参照。

## 過去の立方体条件を再現する場合

旧条件は [legacy-cube](legacy-cube/gamepad-no-force-cue.json) 配下に、表と同じ4つのファイル名で保存した。
一辺100 mmの立方体（`tasks/research-spring`）を使う場合は、両方の入力ファイルをこの配下から選ぶ。
現行の押し板を指定するコマンドやパスはそのまま使える。

再解析では保存済みの条件を優先する。ファイル名だけで形状を決めず、`preset_id`、物体名
（`plate` または `cube`）、シーンのダイジェストを照合する。形状の違う記録を同一条件として集計しない。
元の結果を上書きせず、再現用の出力先を分ける。

記録から装飾なしの動画を出す手順は[raw動画出力](../../../docs/operations/offline-video-export.md)を参照する。
