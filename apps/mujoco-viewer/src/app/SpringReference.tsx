import type {Condition} from "./ConditionEditor.js";

/** 静止例だけを描く。シーン、センサ、trial時計は読まず、試行中はマウントしない。 */
export function springExample(condition:Condition) {
  const spec=condition.spring_reference;
  const spring=condition.environment?.parameters?.scene?.objects?.find(
    (o:{instance_id:string})=>o.instance_id===spec?.object_id)?.spring;
  if(!spec||!spring||!Number.isFinite(spring.stiffness_n_m)||spring.stiffness_n_m<=0
    ||spring.initial_displacement_m!==0||spring.initial_velocity_m_s!==0||spring.range_m?.[0]!==0)return null;
  const travel=spring.range_m[1];
  const displacement=spec.target_n/spring.stiffness_n_m;
  if(!Number.isFinite(travel)||!Number.isFinite(displacement)||displacement<=0||displacement>travel)return null;
  return {target:spec.target_n,mm:displacement*1000,travelMm:travel*1000};
}

export function SpringReference({example,training=false}:{example:NonNullable<ReturnType<typeof springExample>>;training?:boolean}) {
  const {mm,travelMm,target}=example;
  const origin=28, stroke=236, goal=origin+stroke*mm/travelMm;
  const length=(value:number)=>Number(value.toPrecision(4));
  return <section aria-label="押し込みの基準例">
    <h3>{training?"練習：板の移動量と目標荷重の関係":"この位置まで押し込んだ状態を覚えてください"}</h3>
    <svg role="img" aria-label={`初期位置から${length(mm)} mm押し込んだときのばねの復元荷重は${target} N`}
      viewBox="0 0 320 106" width="100%" style={{maxWidth:470}}>
      {[origin,goal].map((x,i)=><g key={i} transform={`translate(0,${i*46})`}>
        <path d="M28 27H264" stroke="currentColor" strokeOpacity=".35" strokeDasharray="3 3"/>
        <line x1={origin} y1="18" x2={x} y2="18" stroke="#156cad" strokeWidth={3}/>
        <path d="M299 13V41" stroke="currentColor" strokeWidth={4}/>
        <polyline points={Array.from({length:17},(_,k)=>`${x+(299-x)*k/16},${k===0||k===16?27:k%2?18:36}`).join(" ")}
          fill="none" stroke="currentColor" strokeWidth={1.5}/>
        <rect x={x-4} y="12" width="8" height="30" rx="2" fill={i?"#156cad":"#64748b"}/>
        <text x="8" y="10" fill="currentColor" fontSize="10">{i?`基準　${length(mm)} mm ／ ${target} N`:"初期位置　0 mm"}</text>
      </g>)}
      <text x="28" y="103" fill="currentColor" fontSize="10">0</text>
      <text x="264" y="103" textAnchor="end" fill="currentColor" fontSize="10">公称ストローク {length(travelMm)} mm</text>
    </svg>
    {training?<p>荷重は板の押し込みに比例します。画面の矢印は手先が受ける接触反力で、動いている間などは荷重と異なります。記録時は例図を消し、目標の数字は反力表示の有無によらず残します。</p>:<><p>図は同じ仮想ばねの押し込み方向を右にそろえた模式図です。本番ではこの押し込みを再現します。指で何N出したかを答える課題ではありません。</p>
    <p>この例は採点されません。実際の入力の校正は準備後に別途行います。</p></>}
  </section>;
}
