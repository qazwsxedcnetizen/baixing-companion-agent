import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import {fileURLToPath} from 'node:url';
const base=path.dirname(fileURLToPath(import.meta.url));
const out=path.resolve(base,'../stage/student');
const read=(name)=>JSON.parse(fs.readFileSync(path.join(base,name),'utf8'));
const writer=fs.readFileSync(path.resolve(base,'moc3writer.mjs'));
const {generateMoc3}=await import('data:text/javascript;base64,'+writer.toString('base64'));
const layers=read('网格定位.json'), rig=read('骨架.json');
const [W,H]=rig.canvas, size=2048;
const settings=[
 ['ParamAngleZ','头部倾斜',[-4,0,4],0],['ParamAngleY','低头与抬眼',[-1,0,1],0],
 ['ParamBreath','呼吸',[0,1],0],['ParamEyeLOpen','画面左眼开合',[0,.14,.9,1],1],
 ['ParamEyeROpen','画面右眼开合',[0,.14,.9,1],1],['ParamMouthOpenY','开口',[0,.28,1],0],
 ['ParamMouthForm','唇角与口型',[-1,0,1],0],['ParamBrow','眉形',[-1,0,1],0],
 ['ParamHairSwing','鬓发随动',[-1,0,1],0],['ParamGesture','肩肘带动',[-1,0,1],0],['ParamHandFollow','腕与书的跟随',[-1,1],0],
 ['ParamBodyLean','上身重心',[-1,1],0],['ParamFreeArm','空手一侧的手臂',[-1,1],0]];
const levels=settings.map(x=>x[2]);
const params=settings.map(([id,name,keys,rest])=>({id,name,min:keys[0],max:keys.at(-1),default:rest}));
const clamp=x=>Math.min(1,Math.max(0,x));
const smooth=x=>clamp(x)**2*(3-2*clamp(x));
function axis(lo,hi,step){const a=[lo];for(let n=(Math.floor(lo/step)+1)*step;n<hi;n+=step)a.push(n);a.push(hi);return a;}
function rotate(x,y,origin,degrees){
 const [cx,cy]=origin, a=degrees*Math.PI/180,dx=x-cx,dy=y-cy;
 return [cx+dx*Math.cos(a)-dy*Math.sin(a),cy+dx*Math.sin(a)+dy*Math.cos(a)];
}
function interp(xs,ys,x){
 if(x<=xs[0])return ys[0];
 for(let i=1;i<xs.length;i++)if(x<=xs[i])return ys[i-1]+(ys[i]-ys[i-1])*(x-xs[i-1])/(xs[i]-xs[i-1]);
 return ys.at(-1);
}
function position(id,x,y,v){
 const rawX=x,rawY=y;
 if(id.startsWith('Lid')){
   const side=id.at(-1),m=rig.eyes[side],top=interp(m.x,m.top,x)-3;
   y=top+(y-top)*(1-v[side==='L'?3:4]);
 }
 if(/Lip$/.test(id)||id==='MouthInside'){
   const mouth=rig.mouth,left=mouth.x[0],right=mouth.x.at(-1),seam=interp(mouth.x,mouth.seam,x);
   const u=clamp((x-left)/(right-left)),bell=Math.sin(Math.PI*u)**.8,o=v[5],form=v[6];
   const localY=y-seam;
   const influence=id==='MouthInside'?1:smooth(1-Math.abs(localY)/(localY<0?12:19));
   // The outer skin stays anchored as the lip contour follows the aperture.
   x+=(x-(right+left)/2)*(.105*form+o*(.16*form-.15))*influence;
   const jaw=o*(1-.16*form);
   if(id==='MouthInside')y=seam+localY*jaw;
   else if(id==='UpperLip')y-=jaw*3*bell*influence;
   else y+=jaw*17*bell*influence;
   y-=form*4.6*(1-bell)*influence;
 }
 if(id==='Head'){
   for(const [ex,ey] of [[455,333],[623,325]]){
     const q=((x-ex)/59)**2+((y-ey)/15)**2;
     y-=v[7]*(4.5+(x<536?1:-1)*(x-ex)*.047)*Math.exp(-q*1.2);
   }
 }
 if(/^(Head|Lock|Ribbon)/.test(id)){
   const side=rawX<536?-1:1;
   const w=smooth((rawY-407)/270)*smooth((Math.abs(rawX-540)-107)/130);
   x+=side*v[8]*2.15*w;
 }
 if(/^(Coat|Book)/.test(id)){
   const side=rawX<450?'left':'right';
   const u=side==='left'?smooth((380-rawX)/145):smooth((rawX-515)/130);
   const sideSign=side==='left'?1:-1;
   const arm=side==='left'?v[12]:v[9];
   const weight=u*smooth((rawY-715)/215);
   const hand=side==='left'?smooth((rawY-1230)/220):
     smooth((rawY-990)/145)*smooth((895-rawX)/127);
   [x,y]=rotate(x,y,rig.joints[side+'Wrist'].at,sideSign*weight*hand*(side==='left'?arm:v[10])*3.35);
   [x,y]=rotate(x,y,rig.joints[side+'Elbow'].at,sideSign*weight*arm*5.3*smooth((rawY-964)/220));
   [x,y]=rotate(x,y,rig.joints[side+'Shoulder'].at,sideSign*weight*arm*3.65);

 }
 if(/^(Coat|Book)/.test(id)&&rawX>465){
   const lifted=smooth((rawY-900)/220)*smooth((rawX-473)/104)*smooth((1005-rawX)/148);
   y-=v[9]*65*lifted;x-=v[9]*34*lifted;
   const shoulder=smooth((rawX-530)/215)*smooth((rawY-710)/74)*smooth((1180-rawY)/270);
   y-=v[9]*16*shoulder;
 }
 const headWeight=smooth((777-rawY)/150);
 [x,y]=rotate(x,y,rig.joints.neck.at,v[0]*headWeight);
 y+=v[1]*headWeight*(2.4+3.1*smooth((630-rawY)/365));
 const breath=smooth((rig.joints.trunk.at[1]-rawY)/550)*v[2];
 const torso=smooth((1550-rawY)/680);
 x+=(rawX-530)*.0042*breath+v[0]*.75*torso;y-=5.1*breath;
 // All adjoining pieces share this torso field, including the face and book.
 const lean=v[11],reach=smooth((1536-rawY)/815);
 x+=lean*reach*((rawX-520)*.042-39);
 y+=lean*reach*(23+(rawX-520)*.028)*smooth((rawY-8)/190);
 // The illustration is a cropped bust. Keep its lower cut on the canvas edge
 // while allowing the wrists and book above it their full range.
 const hem=smooth((H-rawY)/90);
 y=rawY+(y-rawY)*hem;
 if(x>rawX)x=rawX+(x-rawX)*smooth((W-rawX)/110);
 if(x<rawX)x=rawX+(x-rawX)*smooth(rawX/110);
 return [(x-W/2)/H,(y-H/2)/H];
}
const parts=[];
for(const [id,{box:[x,y,r,b],atlas:[tx,ty],coverage}] of Object.entries(layers)){
 const body=/^(Coat|Book)/.test(id),face=/^(Eye|Lid|UpperLip|LowerLip|Mouth)/.test(id);
 const xs=axis(x-1,r+1,face?4:23),ys=axis(y-1,b+1,face?3:22);
 if(id==='Head'){for(const row of [311,320,330,340,348])if(!ys.includes(row))ys.push(row);ys.sort((a,b)=>a-b);}
 const vertices=[],uvs=[],triangles=[],used=new Map();
 const bits=Buffer.from(coverage,'base64'),cols=Math.ceil((r-x)/8),rows=Math.ceil((b-y)/8);
 function occupied(i,j){
   const x0=Math.max(0,Math.floor((xs[i]-x-1)/8)),x1=Math.min(cols-1,Math.floor((xs[i+1]-x+1)/8));
   const y0=Math.max(0,Math.floor((ys[j]-y-1)/8)),y1=Math.min(rows-1,Math.floor((ys[j+1]-y+1)/8));
   for(let a=y0;a<=y1;a++)for(let c=x0;c<=x1;c++){const bit=a*cols+c;if(bits[bit>>3]&(1<<(bit&7)))return true;}
   return false;
 }
 function index(i,j){
   const key=j*xs.length+i;
   if(!used.has(key)){
     used.set(key,vertices.length);vertices.push({x:xs[i],y:ys[j]});
     uvs.push((tx+xs[i]-x)/size,(ty+ys[j]-y)/size);
   }
   return used.get(key);
 }
 for(let j=0;j+1<ys.length;j++)for(let i=0;i+1<xs.length;i++){
   if(!occupied(i,j))continue;
   const a=index(i,j),b=index(i,j+1),c=index(i+1,j),d=index(i+1,j+1);
   triangles.push([a,b,c],[c,b,d]);
 }
 const keys=[0,1,2];
 keys.push(11);
 if(body){
   if(r>465)keys.push(9,10);
   if(x<450)keys.push(12);
 }
 if(/^(Eye|Lid)/.test(id))keys.push(id.endsWith('L')?3:4);
 if(id.endsWith('Lip')||id==='MouthInside')keys.push(5,6);
 if(id==='Head')keys.push(7);
 if(/^(Head|Lock|Ribbon)/.test(id))keys.push(8);
 parts.push({id,type:'part',draw_order:parts.length,mesh:{vertices,uvs,triangles},keys});
}
function bind(s,c){
 const bands=[],lengths=[],refs=[],starts=[],counts=[],pos=[],offsets=[],alpha=[];
 for(const id of s.get('art_mesh.ids')){
   const part=parts.find(p=>p.id===id), {keys,mesh}=part;
   bands.push(refs.length);lengths.push(keys.length);refs.push(...keys);
   starts.push(alpha.length);const count=keys.reduce((a,k)=>a*levels[k].length,1);counts.push(count);
   for(let n=0;n<count;n++){
     let index=n;const v=params.map(p=>p.default);
     for(const k of keys){v[k]=levels[k][index%levels[k].length];index=Math.floor(index/levels[k].length);}
     let opacity=1;const eye=v[id.endsWith('L')?3:4];
     if(id.startsWith('Eye'))opacity=Math.min(1,eye/.14);
     if(id.startsWith('Lid'))opacity=eye>=1?0:1;
     if(id==='MouthInside')opacity=Math.min(1,v[5]/.28);
     alpha.push(opacity);offsets.push(pos.length);
     for(const p of mesh.vertices){const q=position(id,p.x,p.y,v);pos.push(q[0],q[1]);}
   }
 }
 bands.push(0);lengths.push(0);const seq=params.map((_,i)=>i);
 c[9]=alpha.length;c[10]=pos.length;c[11]=refs.length;c[12]=bands.length;c[13]=params.length;c[14]=levels.flat().length;
 for(const [key,val] of Object.entries({
 'parameter.keyform_binding_begin_indices':seq,'parameter.keyform_binding_counts':seq.map(()=>1),
 'keyform_binding_band.begin_indices':bands,'keyform_binding_band.counts':lengths,
 'keyform_binding_index.indices':refs,'keyform_binding.keys_begin_indices':seq.map(i=>levels.slice(0,i).flat().length),
 'keyform_binding.keys_counts':levels.map(a=>a.length),'keys.values':levels.flat(),
 'art_mesh.keyform_begin_indices':starts,'art_mesh.keyform_counts':counts,'art_mesh_keyform.opacities':alpha,
 'art_mesh_keyform.draw_orders':alpha.map(()=>500),'art_mesh_keyform.keyform_position_begin_indices':offsets,'keyform_position.xys':pos}))s.set(key,val);
}
const full={x:0,y:0,width:size,height:size,srcWidth:size,srcHeight:size,srcX:0,srcY:0,cropW:size,cropH:size,atlasIndex:0};
const moc=Buffer.from(generateMoc3({project:{canvas:{width:W,height:H},parameters:params,nodes:parts},regions:new Map(parts.map(p=>[p.id,full])),atlasSize:size,numAtlases:1,bindKeyforms:bind}));
const output=(file,content)=>fs.writeFileSync(path.join(out,file),content);
output('student.moc3',moc);
output('student.cdi3.json',JSON.stringify({Version:3,Parameters:params.map(p=>({Id:p.id,GroupId:'',Name:p.name})),ParameterGroups:[],Parts:[{Id:'PartRoot',Name:'白星'}]},null,2));
output('student.model3.json',JSON.stringify({Version:3,FileReferences:{Moc:'student.moc3',Textures:['student.2048.png'],DisplayInfo:'student.cdi3.json'},Groups:[{Target:'Parameter',Name:'EyeBlink',Ids:['ParamEyeLOpen','ParamEyeROpen']},{Target:'Parameter',Name:'LipSync',Ids:['ParamMouthOpenY']}]},null,2));
output('offline.js','window.InkstarOffline='+JSON.stringify([zlib.gzipSync(moc).toString('base64'),fs.readFileSync(path.join(out,'student.2048.png')).toString('base64')])+';');
console.log(parts.length+' meshes / '+params.length+' parameters / '+moc.length+' bytes');
