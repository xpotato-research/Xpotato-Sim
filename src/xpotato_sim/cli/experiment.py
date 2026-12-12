"""自己pilotの条件準備・試行対応・保存値の再解析を行うCLI。"""
from pathlib import Path
import json


def add_experiment_parser(commands):
    parser = commands.add_parser("experiment", help="自己pilotの4条件・試行順・結果解析（実機操作なし）")
    actions = parser.add_subparsers(dest="experiment_action", required=True)
    templates = actions.add_parser("templates", help="単腕ばね板の左右を指定し、実機設定前のS/Gひな形を作成")
    templates.add_argument("--side", choices=("left", "right"), required=True)
    templates.add_argument("--output", type=Path, required=True, help="新規の出力directory")
    prepare = actions.add_parser("prepare", help="S/Gの4条件またはGamepad単独の予備2条件と試行順を保存")
    source = prepare.add_mutually_exclusive_group(required=True)
    source.add_argument("--gamepad-condition", type=Path)
    source.add_argument("--plate-side", choices=("left", "right"), help="Gamepad単独の可動板。使用スティックを指定")
    scope = prepare.add_mutually_exclusive_group(required=True)
    scope.add_argument("--selfrionette-condition", type=Path)
    scope.add_argument("--gamepad-only", action="store_true", help="Gのみの予備。Sの設定・接続不要")
    prepare.add_argument("--duration-s", type=float, help="Gamepad単独の可動板の試行長。制御周期の整数倍")
    prepare.add_argument("--output", type=Path, required=True, help="新規の出力directory")
    prepare.add_argument("--participant-id", required=True, help="氏名を含まない匿名ID")
    prepare.add_argument("--session-id", required=True)
    prepare.add_argument("--repetitions", type=int, required=True, help="全条件を実施する反復数。研究上の推奨値は設定しない")
    prepare.add_argument("--order-row", type=int, choices=range(4), required=True, help="釣合い順序の開始行0..3（G単独は0..1）。反復ごとに次行へ進む")
    prepare.add_argument("--speed-m-s", type=float, required=True, help="明示する共通の単軸速度係数")
    prepare.add_argument("--software-revision", required=True)
    prepare.add_argument("--protocol-note", required=True, help="課題・目標・基準提示/待機/練習/休止規則の所在と未確定事項")
    prepare.add_argument("--spring-object", help="試行前に押込みの基準例を提示するばねobject ID")
    prepare.add_argument("--transport-criteria", type=Path, help="双腕搬送の判定条件JSON。指定なしは未評価")
    prepare.add_argument("--target-force-n", type=float, help="基準と採点に共用するばね復元荷重N")
    prepare.add_argument("--window-start-s", type=float, help="採点開始（simulation秒、含む）")
    prepare.add_argument("--window-end-s", type=float, help="採点終了（simulation秒、含まない）")
    prepare.add_argument("--software-fixture", action="store_true", help="合成入力の検証専用session。実操作者結果とは区別")
    attach = actions.add_parser("attach", help="完了trialを条件・revision照合後にslotへ対応付ける")
    attach.add_argument("--session", type=Path, required=True)
    attach.add_argument("--slot", type=int, required=True)
    attach.add_argument("--trial-directory", type=Path, required=True)
    attach.add_argument("--attempt", type=int, default=1)
    attach.add_argument("--retry-reason")
    attach.add_argument("--response", type=Path, help="感覚報告・推定回答・phase区間等の明示JSON。元trialは変更しない")
    transport = actions.add_parser("transport", help="双腕試行の接触・変位を再抽出する（搬送成否は未評価）")
    transport.add_argument("--trial-directory", type=Path, required=True)
    transport.add_argument("--object-id", required=True)
    transport.add_argument("--support-id", required=True)
    transport.add_argument("--output", type=Path, required=True, help="新規の出力JSONファイル")
    score = actions.add_parser("score", help="対応済みの1試行を事前指定のばね・搬送基準で再採点する（実施者用）")
    score.add_argument("--session", type=Path, required=True)
    score.add_argument("--trial-directory", type=Path, required=True)
    analyze = actions.add_parser("analyze", help="保存の整合性を検査し全試行のJSON/CSV/ばね時系列図を再生成")
    analyze.add_argument("--result-root", type=Path, required=True)
    analyze.add_argument("--output", type=Path, required=True)
    analyze.add_argument("--session", type=Path)
    analyze.add_argument("--spring-object", help="誤差の対象となるばねobject ID")
    analyze.add_argument("--target-force-n", type=float, help="ばね復元荷重kqの目標N。接触力や入力力ではない")
    analyze.add_argument("--window-start-s", type=float)
    analyze.add_argument("--window-end-s", type=float)
    analyze.add_argument("--no-plots", action="store_true")


def run_experiment(args):
    if args.experiment_action == "templates":
        from xpotato_sim.runtime.experiment.edited_condition import (
            SHARED_SPRING_TASK, preset_condition, resolve_condition,
        )
        documents = {name: resolve_condition(preset_condition(SHARED_SPRING_TASK,
            input_provider=provider, single_side=args.side))[2] for name, provider in
            (("gamepad", "gamepad/v1"), ("selfrionette", "selfrionette-device/v1"))}
        args.output.mkdir(parents=True, exist_ok=False)
        for name, document in documents.items():
            with (args.output / f"{name}.json").open("x", encoding="utf-8") as stream:
                json.dump(document, stream, ensure_ascii=False, allow_nan=False, indent=2)
                stream.write("\n")
        print("ひな形のみ。Selfrionetteの個体・校正・指軸対応は実機で確認した値へ変更してください。")
        return 0
    if args.experiment_action == "prepare":
        from xpotato_sim.runtime.experiment.pilot_session import create_session, read_condition
        if args.plate_side:
            from xpotato_sim.runtime.experiment.pilot_session import gamepad_plate
            if not args.gamepad_only or args.spring_object != "plate":
                raise ValueError("--plate-sideには--gamepad-onlyと--spring-object plateが必要です")
            gamepad = gamepad_plate(args.plate_side, args.duration_s)
        else:
            if args.duration_s is not None:
                raise ValueError("既存の条件ファイルの試行長は上書きしません")
            gamepad = read_condition(args.gamepad_condition)
        criteria = None
        if args.transport_criteria is not None:
            from xpotato_sim.runtime.scene.objects import strict_json
            with args.transport_criteria.open("rb") as stream:
                criteria = strict_json(stream.read(8193), max_bytes=8192)
            if type(criteria) is not dict:
                raise ValueError("搬送判定にはJSON objectが必要です")
        result = create_session(gamepad=gamepad, gamepad_only=args.gamepad_only, transport_criteria=criteria,
            selfrionette=None if args.gamepad_only else read_condition(args.selfrionette_condition),
            output=args.output,
            participant_id=args.participant_id, session_id=args.session_id,
            repetitions=args.repetitions, order_row=args.order_row, speed_m_s=args.speed_m_s,
            software_revision=args.software_revision, software_fixture=args.software_fixture,
            protocol_note=args.protocol_note, spring_object=args.spring_object,
            target_force_n=args.target_force_n, window_start_s=args.window_start_s, window_end_s=args.window_end_s)
        print(json.dumps({"session_file": str(args.output.resolve() / "session.json"),
            "trial_slots": len(result["trials"]), "usage": result["usage"],
            "schema_version": result["schema_version"], "first_condition": result["trials"][0]["condition_id"],
            "readiness": result["readiness"]}, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    if args.experiment_action == "attach":
        from xpotato_sim.runtime.experiment.pilot_session import attach_trial
        from xpotato_sim.runtime.scene.objects import strict_json
        response = None
        if args.response is not None:
            with args.response.open("rb") as stream:
                response = strict_json(stream.read(8193), max_bytes=8192)
        result = attach_trial(session_path=args.session, slot=args.slot, trial_directory=args.trial_directory,
            attempt=args.attempt, retry_reason=args.retry_reason, response=response)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    if args.experiment_action == "transport":
        from xpotato_sim.runtime.experiment.trial_analysis import load_validated_trial
        from xpotato_sim.runtime.experiment.transport_observations import observe
        result = observe(load_validated_trial(args.trial_directory), object_id=args.object_id,
                         support_id=args.support_id)
        data = json.dumps(result, ensure_ascii=False, allow_nan=False)
        with args.output.open("x", encoding="utf8") as stream:
            stream.write(data + "\n")
        print(json.dumps({k: v for k, v in result.items() if k != "samples"}, ensure_ascii=False,
                         allow_nan=False, indent=2))
        return 0
    if args.experiment_action == "score":
        from xpotato_sim.runtime.experiment.pilot_export import score_trial
        result = score_trial(session_path=args.session, trial_directory=args.trial_directory)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        if "transport" in result:
            return int(result["transport"]["outcome"] is None)
        return 0 if result["force_error"]["status"] == "computed" else 1
    from xpotato_sim.runtime.experiment.pilot_export import export_results
    report = export_results(result_root=args.result_root, output=args.output, session_path=args.session,
        spring_object=args.spring_object, target_force_n=args.target_force_n,
        window_start_s=args.window_start_s, window_end_s=args.window_end_s, plots=not args.no_plots)
    print(json.dumps({"analysis_file": str(args.output.resolve() / "analysis.json"),
        **{key: report[key] for key in ("trial_count", "verified_count", "invalid_or_incomplete_count", "stop_reasons", "participant_count", "software_fixture_id_count", "missing_linked_trial_ids", "unlinked_trial_ids", "unattempted_slots", "session_linkage_complete")}},
        ensure_ascii=False, indent=2, allow_nan=False))
    return 1 if report["invalid_or_incomplete_count"] or report["session_linkage_complete"] is False else 0
