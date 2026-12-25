---
status: canonical
owner: operations
last_verified: 2026-12-13
canonical_for:
  - S/Gと画面力表示の4条件自己pilotの準備・試行対応・再解析手順
related:
  - docs/contracts/finite-trial-runtime.md
  - docs/contracts/selfrionette-device-input.md
  - docs/architecture/research-execution-roadmap.md
  - docs/operations/unified-cli.md
---

# 4条件の自己pilotとGamepad単独予備を準備・記録・集計する

## 目標値を見ながら実施する本人用の予備試行

現在の本人用計画は[既知の目標でのばね押圧と台上搬送](../experiment-notes/2026-12-12-gamepad-v1.md)。操作手順は[同梱案内](../../scripts/viewer/gamepad_operator.txt)に従う。練習と計測、実物とソフトウェア検証を分け、予定表と各試行を再読込時にも照合する。下記の個別例は別の基準図・条件を使うため、この予備の実施・集計には使用しない。

計測を終えた後、保存先全体のコピーから[成否・力・時間・順序の副解析](../experiment-notes/2026-12-13-pilot-diagnostics.md)を行える。採取版と当初の採点を変えず、成功条件付きの誤差・時間と、失敗を含む途中の運動を分けて読む。副解析はゲームパッドの操作中には実行しない。

開発時はビルド済みの固定Viewerとクリーンな作業ツリーから、プロジェクトのPython環境で以下を実行する。起動確認は実物や人の試行を代行しない。

~~~powershell
python -B -X utf8 scripts/viewer/gamepad_study.py --check
~~~

## Gamepadだけで可動板の手順を先に確かめる（旧手順の動作確認）

Selfrionetteの個体設定・bridgeを用意せず、同じGamepadのOFF/ONを独立した予備として実施できる。実物を使うときは `--software-fixture` を付けない。自動入力やブラウザの模擬Gamepadは必ずこのオプションを付ける。入力経路の記録だけでは実物かどうかを認定できない。

以下は固定Viewerをビルド済みの清潔なcheckoutで、右スティックを使う例。値を決めてから実施する。開始行0はOFF→ON、1はON→OFF。反復ごとに反転する。

```powershell
$out = Join-Path $env:LOCALAPPDATA ("Xpotato-Sim/gamepad/" + (Get-Date -Format yyyyMMddHHmmss))
$rev = git rev-parse HEAD
$speed = Read-Host '速度係数 m/s'
$duration = Read-Host '試行長 秒（60秒以内、1/60秒の整数倍）'
$target = Read-Host '仮想ばねの基準 N'
$a = Read-Host '保持開始 秒'
$b = Read-Host '保持終了 秒'
uv run xpotato-sim experiment prepare --gamepad-only --plate-side right --duration-s $duration `
  --spring-object plate --target-force-n $target --window-start-s $a --window-end-s $b `
  --speed-m-s $speed --output "$out/plan" --participant-id self --session-id preflight `
  --repetitions 1 --order-row 0 --software-revision $rev --protocol-note '単独自己予備。基準位置を再現して保持'
uv run xpotato-sim workbench --condition "$out/plan/g_off.json" --temporary-root $out `
  --result-root "$out/trials" --software-revision $rev --open-browser
```

下記の実験モードで基準を確認し、右スティックを中立に戻して開始。右へ倒すと板の圧縮方向（世界−Y）へ速度を指令する。保存後に同じ画面で `g_on.json` を取り込む。両試行に対して後述の `attach` を行い、`score`・`analyze` を使う。sessionは `$out/plan/session.json`、記録先は `$out/trials`。Gのみの `gamepad-pilot-session/v1` の全予定が揃っても、S/Gの比較4条件が揃ったことにはならない。

既存のGamepad設定を使う場合は `--plate-side` と `--duration-s` に代えて `--gamepad-condition` を渡す。試行長は元条件に従う。S/G比較には以下の4条件手順を使い、単独予備とは別sessionにする。

## S/G比較の準備

`xpotato-sim experiment`は、S-rate / G-rate × 画面力表示ON / OFFの条件と順序を準備し、Workbenchで保存した試行を対応付けて再解析する入口である。条件準備だけでは入力装置へ接続せず、試行も開始しない。**準備 → Workbenchで各条件を実行 → 保存試行を対応付け → 集計**の順で進める。

研究範囲は[研究実行ロードマップ](../architecture/research-execution-roadmap.md)に従う。追加の力覚提示デバイス開発は凍結している。画面の力表示は比較対象として残す。押圧再現と強弱判断のどちらを使うか、主指標、成功閾値、反復数、待機・練習・休止規則は未確定であり、このCLIは採択しない。

## 1. 実行前に揃えるもの

単腕のばね板で右手を使う場合、新規の保存先に次のコマンドでひな形を作れる。

```powershell
$pilotSource = Join-Path $env:LOCALAPPDATA 'Xpotato-Sim/pilot-source'
uv run xpotato-sim experiment templates --side right --output $pilotSource
```

出力の `gamepad.json` と `selfrionette.json` はいずれも `right → arm`（右側入力→単腕モデルの唯一の先端）。右スティック・トリガーまたは右の Device を使う。モデル自体の左右反転ではない。左手なら `--side left` を選ぶ。既存ファイルを上書きせず、USBには接続しない。**同梱 Device の個体・校正情報と軸重みはソフトウェア試験専用**。操作者用には確認済みの Device 設定・指軸対応を入れ、別ファイルの接続設定にも同じ側の role を指定する。Workbench で入力種別を切り替えると対応するひな形に戻るので、実施時は必ず準備済み slot の条件を読み直す。

準備済みのPython環境と対応するproduction Viewer buildを使う。環境準備は[root README](../../README.md)、Deviceの校正・接続設定は[Device入力契約](../contracts/selfrionette-device-input.md)を参照する。

| 入力 | 内容 |
|---|---|
| Gamepad条件JSON | Workbenchからexportした`workbench-condition/v1`。providerは`gamepad/v1`、Mappingは`viewer_keyboard_gamepad_mapping/v1` |
| Selfrionette条件JSON | 同じモデル・ばね・Task・予算を使うexport。providerは`selfrionette-device/v1`、Mappingは`normalized_endpoint_velocity/v1`。実物から確認した個体・校正・指軸対応を使用 |
| Device接続設定 | 既存bridge executable、port、校正profileの絶対path。条件JSONとは別の個人用file |
| 手順メモ | 課題、目標、基準提示、待機、練習、休止、回答方法、未確定事項を記した版 |
| 実行revision | 条件準備とWorkbenchへ同じ値を渡す。未commit変更をclean HEADと偽らない |

同梱の[比較条件例](../../profiles/experiments/simulation-comparison/README.md)は、Gamepadの速度係数が0.1 m/s、Selfrionetteが0.02 m/sであり、そのまま同一速度の比較にはならない。`prepare --speed-m-s`で共通係数を明示する。Selfrionetteの同梱identityは合成fixtureで、実物の校正・識別値として使えない。

prepareはモデル、scene、Task、Evaluation、制御周期、左右対応、有限予算、command Mapping、表示縮尺等の共通条件を照合する。S側はworld座標に限定し、各出力軸の重みの絶対値和が1以下であることを要求する。重みや校正値を自動修正しない。G/Sの単軸速度係数を指定値に揃え、Sの速度norm上限をその√3倍にする。Gの変位上限がこの範囲を切り詰める場合は拒否する。同じ係数でも、装置固有の前処理・入力応答まで等しいと証明したことにはならない。

## 2. 条件と試行順を準備する

ばねの**押圧再現**では、基準にする仮想ばね、復元荷重、集計の時間窓を下のように試行前に指定する。目標に既定値はない。条件の対象ID（可動板は `plate`、旧立方体は `cube`）、初期変位・初速がゼロの圧縮ばね、正の公称範囲内の目標、採点可能な区間が必要になる。別課題や従来の診断ではこれら4引数をまとめて省略できるが、その記録を基準提示済みの試行には使わない。

以下はWindows PowerShellの例。repository rootで実行する。先に、上記の実物条件を`%LOCALAPPDATA%/Xpotato-Sim/pilot-source/`へ`gamepad.json`、`selfrionette.json`、`device-connections.json`、`protocol.md`として保存する。氏名を含まないIDを使い、出力先はまだ存在しないdirectoryを指定する。

```powershell
$pilotSource = Join-Path $env:LOCALAPPDATA 'Xpotato-Sim/pilot-source'
$pilotPlan = Join-Path $env:LOCALAPPDATA 'Xpotato-Sim/pilots/P001/S001'
$pilotResults = Join-Path $env:LOCALAPPDATA 'Xpotato-Sim/results/P001/S001'
$pilotTemp = Join-Path $env:TEMP 'xpotato-sim-pilot'
New-Item -ItemType Directory -Force -Path $pilotResults, $pilotTemp | Out-Null
$pilotRevision = Read-Host '実行sourceのrevision（未commit変更があればそのidentityも含める）'
$pilotSpeed = [double](Read-Host '予備確認で選んだ共通速度係数 [m/s]')
$pilotRepetitions = [int](Read-Host '4条件を実施する反復数 [1..100]')
$pilotOrderRow = [int](Read-Host '順序の開始行 [0..3]')
$pilotProtocol = Join-Path $pilotSource 'protocol.md'
$objectId = Read-Host '対象のばねID'
$targetN = [double](Read-Host '手順で定めた基準の復元荷重 [N]')
$fromS = [double](Read-Host '採点開始 [simulation秒、含む]')
$untilS = [double](Read-Host '採点終了 [simulation秒、含まない]')
uv run xpotato-sim experiment prepare `
  --gamepad-condition (Join-Path $pilotSource 'gamepad.json') `
  --selfrionette-condition (Join-Path $pilotSource 'selfrionette.json') `
  --output $pilotPlan --participant-id P001 --session-id S001 `
  --repetitions $pilotRepetitions --order-row $pilotOrderRow `
  --speed-m-s $pilotSpeed --software-revision $pilotRevision `
  --spring-object $objectId --target-force-n $targetN --window-start-s $fromS --window-end-s $untilS `
  --protocol-note $pilotProtocol
```

`--protocol-note`は空でない記述を保存する。指定先の文書を読み込んだり、hashで固定したりはしないため、メモ自体の版も保管する。人数・反復数・速度に研究上の推奨値は設けていない。

出力は`g_off.json`、`s_off.json`、`g_on.json`、`s_on.json`と、最後に公開する`session.json`である。`session.json`に条件fileのSHA-256、意味条件、匿名ID、実行revision、予定slotが保存される。準備途中のfileだけが残り、`session.json`がない場合は準備未完了である。再準備では新しい出力先を使う。

| 開始行 | その反復内の順序 |
|---|---|
| 0 | G/OFF → S/OFF → S/ON → G/ON |
| 1 | S/OFF → G/ON → G/OFF → S/ON |
| 2 | G/ON → S/ON → S/OFF → G/OFF |
| 3 | S/ON → G/OFF → G/ON → S/OFF |

反復ごとに次の行へ進む。4行全体で位置と直前条件を釣り合わせる設計であり、一人が1行だけ実施して順序効果を相殺できたとは扱わない。予定の確認は次のとおり。

```powershell
$pilotSessionFile = Join-Path $pilotPlan 'session.json'
$pilotSession = Get-Content -Raw $pilotSessionFile | ConvertFrom-Json
$pilotSession.trials | Format-Table slot, repetition, order_row, condition_id
```

### 合成入力だけで準備する場合

同梱条件を使うソフトウェア確認では`--software-fixture`を必ず指定する。次の0.02 m/s、1反復、開始行0はコマンド確認の例で、実操作者の採択条件ではない。

```powershell
$softwarePlan = Join-Path $env:TEMP 'xpotato-sim-software-pilot-01'
uv run xpotato-sim experiment prepare `
  --gamepad-condition profiles/experiments/simulation-comparison/gamepad-no-force-cue.json `
  --selfrionette-condition profiles/experiments/simulation-comparison/selfrionette-fixture-no-force-cue.json `
  --output $softwarePlan --participant-id software_fixture --session-id software_01 `
  --repetitions 1 --order-row 0 --speed-m-s 0.02 `
  --software-revision software-validation-only `
  --protocol-note '合成入力の確認専用。研究条件と実機受入は未確定。' --software-fixture
```

`usage`はこの場合`software_validation`、通常は`operator_pilot`となる。既知のfixture identityをoperator用へ持ち込むことは拒否するが、任意に書いた別identityの実在性を認定する機能ではない。`readiness.hardware_verified`と`research_protocol_frozen`は常にfalse、追加力覚提示装置は`frozen`である。これらを手書きで認定済みに変更すると読込みを拒否する。

## 3. Workbenchで予定slotを実行する

前節の実操作者用sessionで、最初のslotの条件を選んで起動する。実際の入力装置を接続・操作できる状態で行う。Device設定を指定しても起動時にはserial接続やtareを自動実行しない。

```powershell
$pilotFirst = $pilotSession.trials[0].condition_id
$pilotFirstFile = Join-Path $pilotPlan $pilotSession.conditions.$pilotFirst.file
uv run xpotato-sim workbench --condition $pilotFirstFile `
  --device-config (Join-Path $pilotSource 'device-connections.json') `
  --temporary-root $pilotTemp --result-root $pilotResults `
  --software-revision $pilotRevision --open-browser
```

1. 開いた操作ページで操作権を取得し、モードを**実験**へ切り替える。初期のデモモードは記録を保存しない。
2. slotの条件JSONを確認する。基準付きなら「押し込みの基準を見る」を押し、初期位置と目標位置の図を見比べてもらい、「基準を確認して準備」を押す。基準なしの場合のみ「検証・準備」を押す。S条件では個体確認・接続、無荷重tare、使用姿勢neutral、profile適用をそれぞれ確認する。
3. sceneの準備完了後に設定を閉じ、「開始」する。各試行の新しい中立入力から進む。
4. 終了または「停止を要求」の後、保存完了とtrial IDを確認する。次節のattachで、そのIDを現在slotへ対応付ける。
5. 次slotのJSONをimportし、実験モードのまま手順2から繰り返す。条件は実行中に変更しない。S条件の再準備では表示されたDevice準備を再確認する。

CLIは予定を自動実行せず、次slotへの自動切替や回答取得を行わない。Taskの観測時間満了や`task_success`だけで、押圧再現・強弱判断の成功とは判定しない。予定条件を途中で編集したtrialはattachの意味条件照合を通らないため、条件変更が必要なら理由を記録して別sessionを準備する。

operator用のattachはproduction Viewerとlive入力来歴を要求し、headless・dev表示・合成入力を実操作者結果へ混ぜない。analyzeでも予定slotの意味条件・revision・来歴を再照合し、linkを別条件のslotへ書き換えた記録を受理しない。この検査は機器校正、操作性、正式な研究Task成立の認定ではない。

## 4. 保存したtrialをslotへ対応付ける

保存完了したtrial directoryを指定する。元trialのfileは変更せず、session側の`records/slot-NNN-attempt-NNN.json`へ対応を追加する。**同じsessionへのattachは一つずつ実行する。** 複数processからの同時attachを調停するlockは提供しない。

```powershell
$pilotSlot = [int](Read-Host '実行したslot番号')
$pilotTrialId = Read-Host '保存完了したtrial ID'
uv run xpotato-sim experiment attach --session $pilotSessionFile `
  --slot $pilotSlot --trial-directory (Join-Path $pilotResults $pilotTrialId)
```

記録が完了していれば、`operator_abort`、timeout、`technical_invalid`等も対応付けられる。成功試行だけを残さない。保存が不完全で照合できないtrialはattachできないが、元directoryを保持してanalyzeの不完全一覧へ残す。

同じslotを再試行する場合は、前のattemptの対応付け後に`--attempt 2 --retry-reason '再試行した理由'`を追加する。attemptは連番とし、前の結果は上書きしない。同じtrialを別slotや別attemptへ重複登録できない。再試行を新しい参加者として数えない。

`--response <回答JSON>`で推定値、自信、提示・回答区間等を任意のJSON objectとして添付できる。上限は8 KiBで、項目の単位・尺度・正解・採点法はCLIが決めない。回答方法を手順メモへ定義し、回答の欠落と0を区別する。添付した回答はanalysis JSONへ保持されるが、自動採点・主観尺度集約は行わない。

## 5. 全試行を検査・集計する

全条件の終了を待たず、ばねの基準付き試行を1件だけ点検する場合は上記の attach 後、実施者側で次を使う。参加者の画面には表示しない。

```powershell
uv run xpotato-sim experiment score --session $pilotSessionFile --trial-directory (Join-Path $pilotResults $pilotTrialId)
```

保存記録と予定条件・教示・revision・試行対応を再照合し、事前指定の時間窓に対するばね復元荷重の誤差を表示する。試行の中断・入力失効・壁時計の時間切れは、すでに窓の全サンプルがあっても採点しない。採点できたことは課題成功・セッション完了を意味しない。全試行の照合は以下を使う。

Workbenchが保存を終え、attachが完了してから実行する。出力は新しいdirectoryだけを受け付ける。

```powershell
$pilotAnalysis = Join-Path $env:LOCALAPPDATA 'Xpotato-Sim/analysis/P001/S001-01'
uv run xpotato-sim experiment analyze --result-root $pilotResults `
  --session $pilotSessionFile --output $pilotAnalysis
```

result rootの直下にあるtrial directoryを全件読む。単一trial directoryも指定できる。再帰探索はせず、1回の上限は1,000 trialである。sessionを指定しても未対応trialを黙って除外せず、次の一覧を出す。

| field | 内容 |
|---|---|
| `missing_linked_trial_ids` | linkがあるが、この解析対象内で検証済みとして確認できないtrial |
| `unlinked_trial_ids` | 保存は整合しているが、このsessionにattachされていないtrial |
| `unattempted_slots` | まだ1件もtrialがattachされていない予定slot |
| `session_linkage_complete` | 上の3一覧が全て空ならtrue、残っていればfalse。session未指定ならnull |

ここでslotの対応完了は課題成功を意味しない。中断や失敗のtrialを対応付けたslotもattempt済みとなる。再試行の採否・除外理由は手順に従い、保存した全attemptから確認する。

| 出力 | 内容 |
|---|---|
| `analysis.json` | 条件・来歴・Task分類・停止理由・指標・回答・不完全一覧。最後に公開する解析完了marker |
| `trials.csv` | 全directoryの一覧。不完全・不正も理由付きで1行残す |
| `series/trial-NNNN.csv` | 保存tickごとのばね変位・速度・復元荷重・減衰荷重・軸荷重。ばね測定がない試行では作らない |
| `figures/trial-NNNN.png` | ばね変位と荷重の時系列。`--no-plots`で省略できる |

整合した記録は`verified`、不完全・不正は`invalid_or_incomplete`となる。`verified`は保存整合性の判定で、Task成功ではない。Task失敗や中断も整合していればverifiedに含む。CLIは不完全・不正または`session_linkage_complete=false`があればexit 1を返す。sessionなしの解析では対応完了判定はnullであり、整合した失敗・中断だけならexit 0になる。集計fileが出ていても件数と理由を確認する。

`analysis.json`はpendingへの書込み、flush/fsync、read-backの一致確認後に排他的に公開する。CSVや図だけで`analysis.json`がない出力は、解析処理が完了していない。

`participant_count`は、検証済みtrialへ結び付いた匿名participant IDの異なり数であり、反復・attempt数ではない。`software_validation`では必ず0とし、合成fixtureのID数は`software_fixture_id_count`に分ける。operator用IDの数も、参加者が実在したことや手続きに適合したことの外部証明ではない。

保存参照、SHA-256、trial/epoch/条件/revision、tickの連続性、時計、状態・物理観測のidentityを照合する。**hash照合は電子署名や外部証明ではなく、全fileを作り替えた記録の真正性を保証しない。** 元データの保全と取得状況の記録は別に必要である。

### 押圧再現の基準提示と採点の境界

- 参加者への教示例：「このくらい押し込んだ位置を覚えて、操作が始まったら同じ押し込みを再現してください」。指先の力を何Nと推定させる課題ではない。図は実際の条件の公称ストロークに対し `目標N / 剛性[N/m]` の位置を示す静止例で、接触力の観測値や実物の反力提示ではない。
- G/S、ON/OFFとも同じ例を各試行前に提示する。表示時間は自動で切らず、確認操作まで待つ。やり直すときも「基準例から再準備」で同じ手順を使う。例の確認後に初めて試行を準備し、別途必要な操作確認・校正を行う。例では物理状態を進めず、試行データも作らない。開始後は図や許容帯・正誤を示さない。OFFでも通常の変形表示は残る。
- `session.json` と4つの条件の `spring_reference` を照合する。開始時は `start.json` の `input_provenance.spring_reference` に `confirmed_before_prepare` と基準仕様を記録する。これは操作者の確認であり、実際の注視時間や習熟を裏付けない。基準付き条件を確認できない古いViewerやheadless起動は使わない。
- 基準付きでは `analyze --session` が保存済みの対象・目標・区間を採用し、矛盾する上書きを拒否する。旧sessionでは次の通り明示する。

### ばね復元荷重の誤差を計算する場合

`--spring-object`、`--target-force-n`、`--window-start-s`、`--window-end-s`を全て明示する。対象は保存したばね復元荷重`kq = -restoring_force_n`であり、接触力や指先入力力ではない。選んだ課題でこの量を評価する場合だけ使い、対象object、目標、区間は結果を見る前に手順へ定める。

区間はsimulation秒で開始を含み、終了を含まない。保存されたcontrol commitの最終substep観測からMAE、符号付きbias、目標超過の最大値を計算する。試行が区間終了前に終わった場合や対象sampleが欠けた場合は`unavailable`と理由を残し、0で補わない。

`kq`、`kq + cv`、contact solverの接触力、指先入力のN校正は別量である。接触原力の全接触点peakは対象以外の接触も含む。対象手先・物体別の集計はanalysis JSONの`metrics.target_contacts`を確認する。保存tick間のpeakやsubstep中の最大衝撃、描画が実際に見えた時刻、人体の知覚をこれらの値から推定しない。

### 双腕搬送の観測を再抽出する場合（ばねとは別課題）

保存済みの `tasks/dynamic-cube-push` なら次のように指定する。対象は動的剛体1個、台は固定物体または支持平面1個を明記する。

```powershell
uv run xpotato-sim experiment transport --trial-directory (Join-Path $pilotResults $pilotTrialId) --object-id cube --support-id pedestal --output observations.json
```

`transport-observations/v1` は保存記録を検証してから各制御tickの観測を抽出する。元の trial ID、条件・終端のハッシュ、終了理由を残す。物理計算は再実行しない。

- `position_world_m` は対象の世界座標。水平距離・高さ変化は指定初期姿勢との差で、XY経路長は初期位置から各tickへの平面距離の和。台と物体の隙間ではない。
- `left` / `right` は条件中の手先対応を使い、対象との接触点数と手先が受ける仮想接触力のベクトル和 [N] を保存する。接触なし、または一点でも力が欠測なら合力は null。点数により両者を区別する。
- `both` は両手先が同じ対象に接触した時点。両側接触を失った回数と再接触回数を計数する。連続区間は最初と最後のサンプルの時刻差で、単発は0秒。制御周期未満の持続や把持力を保証しない。
- `named_support_contact` は指定台との接触。`without_other_contacts_after_support` は台との接触を一度観測した後、台や手先以外の物体・床とも接触がない時点。これらを両側接触と組み合わせて分けて数える。位置・高さと併せて見ても、非接触だけで持上げや落下と判定できない。
- 欠損した対象観測は拒否し、tickなしでは集計を null とする。この観測コマンド単独では `outcome` は常に null。入力失効などの試行も終了理由を確認し、成功率には数えない。

### 双腕の判定条件を事前指定して試す場合

上記とは別に、双腕・動的物体の条件JSONを用意し、`experiment prepare` に `--transport-criteria criteria.json` を追加すると、判定条件もsessionに記録する。ばね基準とは併用しない。試行を `attach` してから同じ `score` と `analyze` で採点する。判定条件は試行ごとに変更しない。未指定のsessionには後付けしない。

判定JSONは以下の全項目が必須。実験の閾値に既定値はない。テスト用の数値は `tests/runtime/test_transport_score.py` にあり、参加者に使う値ではない。

- `schema_version` は `transport-criteria/v1`。対象 `object_id` と支持物 `support_id` を明記する。
- 取得域は初期位置中心・半径 `acquire_radius_m` の球。対象の中心から各接触点までの世界座標変位を単位軸 `left_direction_world` に射影し、左は正、右は負の側でそれぞれ `min_side_distance_m` 以上の距離が必要。両手先が同時に満たした時点から追跡する。
- 到達域は中心 `goal_position_m`、半径 `position_tolerance_m` の球で取得域と重ねない。単位クォータニオン `goal_orientation_wxyz` からの姿勢誤差が `orientation_tolerance_rad` 以内で、両側接触と支持条件を同時に満たす連続観測区間が `hold_s` 秒以上なら成功。
- `hold_support` は保持時の条件。`required` は指定台との接触、`clear` は指定台との接触を一度観測後に両手先以外との接触なし、`any` は問わない。`clear` のみで離床高さを保証しない。
- 取得後の両側接触の途切れが `max_gap_s` 秒を超えた場合、対象位置のZが `drop_below_z_m` を下回った場合、または試行開始から `deadline_s` 秒までに保持できなかった場合は失敗。短い途切れも保持時間は数え直す。

試行単位の `transport.outcome` は成功 true／失敗 false／中断・技術的不成立等 null。`score` の終了コード0は成否の判定ができた意味で、成功のみを示すものではない。仮の条件での動作確認は `--software-fixture` を付け、研究条件の選定や実機の受入と区別する。画面での到達域の教示、再試行の採用規則や参加者ごとの成功率の決定はこの処理では行わない。

## 6. 変更・再開の扱い

sessionやtrialを手書き修正して整合検査を通さず、条件・revision・手順を変える場合は新しいsessionを作る。保存失敗や再試行の元fileを残し、原因と再開点を記録する。計測と課題が成立しているかの判断、主指標の採択、実装変更後の実入力受入はこの手順の外側で行う。ソフトウェア準備の完了を、自己pilotや本実験の実施済み記録に置き換えない。
