/** 同じsceneの全paneへ固定scaleの矢印を描く。GPU資源はpoolに保持する。 */
import {ArrowHelper,Group,Mesh,PerspectiveCamera,Shape,ShapeGeometry,Vector2,Vector3,type OrthographicCamera} from "three";
import type {ForcePresentation} from "./forcePresentation.js";

// 短い投影の先端だけを補う。記号の大きさは力の大きさを表さない。
const MARK_PX=16;
function directionMarks(){
  const polygon=(...points:number[][])=>new Shape(points.map(([x,y])=>new Vector2(x,y)));
  const circle=(r:number)=>new Shape().absarc(0,0,r,0,2*Math.PI,false);
  const ring=circle(.5);ring.holes.push(circle(.38));
  return {
    direction:new ShapeGeometry(polygon([0,0],[-.58,.45],[-.58,.23],[-.29,0],[-.58,-.23],[-.58,-.45])),
    toward:new ShapeGeometry([ring,circle(.18)]),
    away:new ShapeGeometry([ring,polygon([-.27,-.18],[-.18,-.27],[.27,.18],[.18,.27]),
      polygon([-.27,.18],[-.18,.27],[.27,-.18],[.18,-.27])]),
  };
}

export class ForceOverlay {
  readonly group=new Group();
  private readonly marks=directionMarks();
  private pool:{arrow:ArrowHelper;mark:Mesh;direction:Vector3}[]=[];
  private origin=new Vector3();
  private direction=new Vector3();
  private count=0;
  private disposed=false;
  private reserve(capacity:number):void {
    if(capacity>1024)throw new Error("bounded force overlay required");
    while(this.pool.length<capacity){
      const arrow=new ArrowHelper(new Vector3(1,0,0),new Vector3(),.05,0xe11d48,.012,.007);
      for(const part of [arrow.line,arrow.cone]) {
        part.renderOrder=1000;
        for(const material of (Array.isArray(part.material)?part.material:[part.material])) {
          material.depthTest=false;material.depthWrite=false;material.transparent=true;
        }
      }
      const mark=new Mesh(this.marks.direction,arrow.cone.material);
      mark.visible=false;mark.renderOrder=1001;arrow.add(mark);
      this.pool.push({arrow,mark,direction:new Vector3()});this.group.add(arrow);
    }
  }
  /** 両比較条件で同じshaderを入力開始前に準備する。 */
  async prepare(compile:(objects:Group)=>Promise<unknown>):Promise<void> {
    if(this.disposed)return;
    this.reserve(1);this.pool[0].arrow.visible=true;
    try {await compile(this.group);} finally {this.pool[0].arrow.visible=false;}
  }
  update(value:ForcePresentation):void {
    if(this.disposed)return;
    const pairs=value.comparison&&value.mode==="force_cue"&&value.status==="available"
      ?value.pairs.filter(p=>p.status==="active"&&p.force&&p.point&&p.length>0):[];
    this.reserve(pairs.length);
    this.count=pairs.length;
    this.pool.forEach(({arrow,mark,direction},i)=>{
      mark.visible=false;
      const p=pairs[i];arrow.visible=!!p;if(!p)return;
      arrow.position.set(...p.point as [number,number,number]);
      const force=p.force!,magnitude=Math.hypot(...force);
      direction.set(force[0]/magnitude,force[1]/magnitude,force[2]/magnitude);
      arrow.setDirection(direction);arrow.setLength(p.length,Math.min(.015,p.length*.3),Math.min(.008,p.length*.2));
      mark.position.set(0,p.length,0);
      arrow.setColor(p.saturated?0xf59e0b:0xe11d48);arrow.name=`object_on_tool ${p.endpoint}/${p.object}`;
    });
  }
  /** 各paneで投影直前に呼ぶ。camera座標の正のZは手前。手先・矢印のworld位置は変えない。 */
  forPane(camera:PerspectiveCamera|OrthographicCamera,height:number):void {
    if(!this.count||!this.group.visible||this.disposed)return;
    camera.updateMatrixWorld();
    const perspective=camera instanceof PerspectiveCamera;
    const scale=height*camera.projectionMatrix.elements[5]/2;
    for(let i=0;i<this.count;i++){
      const {arrow,mark,direction}=this.pool[i],p=arrow.position;
      const a=this.origin.set(p.x,p.y,p.z).applyMatrix4(camera.matrixWorldInverse);
      const d=this.direction.set(direction.x,direction.y,direction.z).transformDirection(camera.matrixWorldInverse);
      const length=arrow.cone.position.y,depth=-(a.z+length*d.z);
      mark.visible=false;
      if(a.z>=0||depth<=0)continue;
      // 透視投影では光軸ではなく、カメラから接触点へ向かう視線に沿う成分を除く。
      const x=perspective?d.x-d.z*a.x/a.z:d.x,y=perspective?d.y-d.z*a.y/a.z:d.y;
      const planar=Math.hypot(x,y),pixelsPerM=perspective?scale/depth:scale;
      const kind=planar<.1?(d.z>0?"toward":"away"):"direction";
      // 長い矢印でも、world幅に上限のある矢尻は遠景でつぶれる。
      const head=arrow.cone.scale;
      if(kind==="direction"&&Math.min(head.x,head.y*planar)*pixelsPerM>=MARK_PX/2)continue;
      const size=MARK_PX/pixelsPerM;
      mark.geometry=this.marks[kind];mark.name=kind;mark.scale.set(size,size,size);
      mark.quaternion.copy(arrow.quaternion).invert().multiply(camera.quaternion);
      if(kind==="direction")mark.rotateZ(Math.atan2(y,x));
      mark.visible=true;
    }
  }
  dispose():void {
    if(this.disposed)return;this.disposed=true;
    const disposed=new Set<object>();
    for(const geometry of Object.values(this.marks))geometry.dispose();
    for(const {arrow} of this.pool)for(const part of [arrow.line,arrow.cone]){
      for(const resource of [part.geometry,...(Array.isArray(part.material)?part.material:[part.material])])
        if(!disposed.has(resource)){resource.dispose();disposed.add(resource);}
    }
    this.pool=[];this.group.clear();
  }
}
