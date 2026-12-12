import {useEffect,useLayoutEffect,useRef,useState} from "react";
import type {Condition} from "./ConditionEditor.js";
import {SpringReference,springExample} from "./SpringReference.js";
import type {submittedPilotFrame} from "../wasm-scene/forcePresentation.js";
import "./pilotGuide.css";

type Point = [number, number, number];
export type PilotPlan = {
  task:"spring"|"transport"; phase:"practice"|"record"; slot:number; total:number;
  software:boolean; checking:boolean; mode:"force_cue"|"no_force_cue"; target:number|null;
  holdStart:number|null; goal:Point|null; edge:number|null; duration:number;
  camera:{target:Point;position:Point};
};
type Props = {
  plan:PilotPlan; owned:boolean; connected:boolean; busy:boolean; stopPending:boolean;
  phase:string; time:number; edited:Condition|null; ready:boolean; saved:boolean;
  prepare:()=>void; start:()=>void; stop:()=>void; submit:(record:object)=>void;
  frame:()=>ReturnType<typeof submittedPilotFrame>|null;
};

function checkPad() {
  const pads=Array.from(navigator.getGamepads?.()??[]).filter((p):p is Gamepad=>!!p&&p.connected);
  if(pads.length!==1||pads[0].mapping!=="standard"||pads[0].axes.length<4||pads[0].buttons.length<8)
    return {state:"標準Gamepadを1台だけ接続し、ボタンを押して離してください",pad:null};
  const pad=pads[0];
  const neutral=pad.axes.slice(0,4).every(v=>Math.abs(v)<=.1)&&pad.buttons.every(b=>!b.pressed&&b.value<=.1);
  return {state:neutral?"中立を確認":"スティック・ボタンから指を離してください",pad};
}

/** 通常のclaim・prepare・start・stopをそのまま使用。確認図は練習のみ。 */
export function PilotGuide(p:Props){
  const {plan,phase}=p;
  const check=plan.checking;
  const practice=plan.phase==="practice",spring=plan.task==="spring";
  const example=practice&&spring&&p.edited?springExample({...p.edited,spring_reference:{object_id:"plate",target_n:plan.target}}):null;
  const [padStatus,setPadStatus]=useState("接続を確認中");
  const checkRange=practice&&spring&&plan.slot===1;
  const [peak,setPeak]=useState(0);
  const initial=phase==="unselected"&&p.owned;
  const visible=initial&&!!example&&!p.busy;
  const running=phase==="running";
  const waiting=phase==="waiting_input";
  const ended=phase==="terminal";
  const clock=useRef({example:0,prepared:0,running:0,submitted:false,lastGood:0,lastFrame:-1,lastPanel:-1});
  const obs=useRef({exampleMs:0,prepareToRunMs:0,runMs:0,standardPad:false,hidden:false,
    meter:false,arrow:false,exampleLeak:false,cueAvailable:false,guideVisible:false,
    activeSamples:0,matchedActiveSamples:0,resized:false,wrongAxis:false,peakRight:0,maxCueGapMs:0,samples:0,width:window.innerWidth,height:window.innerHeight});
  useLayoutEffect(()=>{if(visible)clock.current.example=performance.now();},[visible]);
  useEffect(()=>{
    if(!p.owned||ended||running||waiting)return;
    const handle=()=>{
      const {state,pad}=checkPad();
      setPadStatus(state);
      if(checkRange&&initial&&!p.busy&&pad){
        obs.current.peakRight=Math.max(obs.current.peakRight,pad.axes[2]);
        setPeak(obs.current.peakRight);
      }
    };
    handle(); const id=window.setInterval(handle,125);return ()=>window.clearInterval(id);
  },[p.owned,ended,running,waiting,initial,p.busy]);
  useEffect(()=>{
    if(!running&&!waiting)return;
    const c=clock.current,r=obs.current;
    if(running&&!c.running){c.running=performance.now();c.lastGood=c.running;r.prepareToRunMs=c.running-c.prepared;}
    const hidden=()=>{if(document.hidden)r.hidden=true;};
    document.addEventListener("visibilitychange",hidden);
    const sample=()=>{
      hidden();r.resized||=window.innerWidth!==r.width||window.innerHeight!==r.height;
      if(!running)return;
      const {pad,state}=checkPad();r.standardPad&&=!!pad;
      if(pad) r.wrongAxis||=pad.buttons[6].value>.1||pad.buttons[7].value>.1
            ||(spring&&(Math.abs(pad.axes[3])>.1))||(check&&state!=="中立を確認");
      const panel=document.querySelector<HTMLElement>(".force-cue-panel");
      const meters=panel?.querySelectorAll("meter").length??0;
      const frame=p.frame(), on=plan.mode==="force_cue", needed=on?(spring?1:2):0;
      const target=!!document.querySelector("[data-pilot-target]");
      const received=Number(panel?.dataset.receivedAtMs);
      const ok=target&&frame?.valid&&frame.on===on&&frame.pairs===needed&&meters===needed
        &&panel?.dataset.status===(on?"available":"hidden")&&Number.isFinite(received);
      r.meter||=meters>0;
      r.arrow||=!!frame&&frame.visible>0;
      if(on&&frame&&frame.expected>0){
        r.activeSamples++;
        if(frame.valid&&frame.pairs===needed)r.matchedActiveSamples++;
      }
      r.cueAvailable||=!!ok;
      r.guideVisible||=target;
      r.samples++;
      const now=performance.now();
      r.maxCueGapMs=Math.max(r.maxCueGapMs,now-c.lastGood);
      // 最後に両方の更新を確認できた時刻。表示遅延を確認間隔に二重加算しない。
      if(ok&&frame.at>c.lastFrame&&received>c.lastPanel){
        c.lastFrame=frame.at;c.lastPanel=received;c.lastGood=now;
      }
      r.exampleLeak||=!!document.querySelector('[aria-label="押し込みの基準例"]');
    };
    sample();const id=window.setInterval(sample,80);
    return ()=>{
      if(running)r.maxCueGapMs=Math.max(r.maxCueGapMs,performance.now()-c.lastGood);
      window.clearInterval(id);document.removeEventListener("visibilitychange",hidden);
    };
  },[running,waiting]);
  useEffect(()=>{
    if(!ended||!p.owned||p.busy||clock.current.submitted)return;
    const c=clock.current;c.submitted=true;
    if(c.running)obs.current.runMs=performance.now()-c.running;
    p.submit(obs.current);
  },[ended,p.owned,p.busy]);
  const prepare=()=>{
    if(practice&&spring&&!example)return;
    const c=clock.current;c.prepared=performance.now();
    obs.current.exampleMs=visible?c.prepared-c.example:0;
    p.prepare();
  };
  const begin=()=>{
    if(checkPad().state!=="中立を確認")return;
    obs.current.standardPad=true;obs.current.width=innerWidth;obs.current.height=innerHeight;
    p.start();
  };
  return <>
    <nav className="pilot-controls" aria-label="試行操作">
      <strong>{check?"接続・描画の確認（試行には含みません）":
        (spring?"ばね押圧":"双腕・台上搬送")+"　"+(practice?"練習":"記録")+" "+plan.slot+"/"+plan.total}</strong>
      <span>反力表示 {plan.mode==="force_cue"?"あり":"なし"}</span>
      {plan.software&&<strong>ソフト試験・研究データ外</strong>}
      {initial&&<button className="primary-control" disabled={p.busy||!p.edited||practice&&spring&&!example||checkRange&&(peak<.95||padStatus!=="中立を確認")}
        onClick={prepare}>{example?"基準を確認して準備":"準備"}</button>}
      {phase==="ready"&&<button className="primary-control" disabled={!p.ready||padStatus!=="中立を確認"}
        onClick={begin}>開始</button>}
      {phase==="ready"&&<span>{p.ready?padStatus:"初期画面を準備中"}</span>}
      {(running||waiting||phase==="ready")&&<button className="stop-control"
        disabled={!p.owned||p.busy||p.stopPending} onClick={p.stop}>停止を要求</button>}
    </nav>
    <div className="pilot-target">
      <strong data-pilot-target>{check?"スティックとボタンから指を離します":spring?"目標荷重 "+plan.target+" N":"目標　水色の枠に重ねて静止"}</strong>
      <span>{p.time.toFixed(1)} / {plan.duration} 秒</span>
      <span>{!p.connected&&!p.saved?"接続待ち":ended?(p.saved?"保存済み。このタブを閉じ、起動画面へ戻ってください。":"保存確認中") :
        !p.owned?"上の「操作権を取得」を押します":waiting?"スティックを離して中立で待機":
        phase==="finalizing"?"保存中":check?"20秒の間そのままお待ちください":spring?(p.time>=(plan.holdStart??0)?"そのまま保持":
        "右スティックを右に倒して押し、中央に戻して保持。左で戻します。"):
        "左右のスティックを内側に倒して挟み、両方を上に倒して奥へ運びます。"}</span>
    </div>
    {initial&&!p.busy&&<section className="pilot-before">
      {example&&<SpringReference example={example} training/>}
      <h2>{check?"機器だけを確認します":spring?"板を押して目標の荷重を保ちます":"立方体を1個、台の上で運びます"}</h2>
      <p>{check?"画面はそのままで、操作をしないで20秒待ちます。負荷の高い場面で入力や描画が途切れないかを確かめます。":spring?"接触したら小さく調整し、最後の5秒間は目標を保ってください。板を押せなくても、そのまま終了まで続けてください。":
        "立方体を回さず、水色の枠まで運んで左右の接触を保ったまま1秒以上静止。途中で外れても終了まで続けてください。"}</p>
      <p>ボタンを一度押して離し、トリガーに触れずに「{example?"基準を確認して準備":"準備"}」を押します。開始後は表示が終わるまで他の画面に切り替えないでください。</p>
      {checkRange&&<p><b>右スティックを右端まで一度倒して中央へ戻します（最大 {Math.round(100*peak)}% / 確認基準 95%）。</b><br/>倒す量は手先の速さを決めます。端まで倒しても目標荷重にはなりません。</p>}
      <p>{padStatus}</p>
    </section>}
  </>;
}
