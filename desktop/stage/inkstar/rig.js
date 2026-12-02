/* Baixing's single, continuously deformed Cubism model. */
(() => {
  const script=document.currentScript;
  const modelName=script.dataset.model||'inkstar';
  const here=new URL(script.dataset.base||'./',script.src);
  async function resources() {
    const packed=window.InkstarOffline, picture=new Image();
    if(packed){
      picture.src='data:image/png;base64,'+packed[1];
      const stream=new Blob([Uint8Array.from(atob(packed[0]),c=>c.charCodeAt(0))]).stream().pipeThrough(new DecompressionStream('gzip'));
      return Promise.all([new Response(stream).arrayBuffer(),picture.decode().then(()=>picture)]);
    }
    const config=await fetch(new URL(modelName+'.model3.json',here)).then(r=>r.json());
    const files=config.FileReferences;picture.src=new URL(files.Textures[0],here).href;
    return Promise.all([fetch(new URL(files.Moc,here)).then(r=>{if(!r.ok)throw Error('模型读取失败');return r.arrayBuffer();}),picture.decode().then(()=>picture)]);
  }
  const clip=x=>Math.min(1,Math.max(0,x));
  const ease=x=>clip(x)**2*(3-2*clip(x));
  async function mount(canvas,sample){
    const [bytes,im]=await resources(),core=window.Live2DCubismCore;
    if(!core.Moc.prototype.hasMocConsistency(bytes))throw Error('Cubism Core 未通过模型校验');
    const moc=core.Moc.fromArrayBuffer(bytes),model=core.Model.fromMoc(moc);
    model.update();
    const capture=window.baixingCapture===true;
    const gl=canvas.getContext('webgl',{alpha:true,antialias:false,preserveDrawingBuffer:capture,premultipliedAlpha:true});
    if(!gl)throw Error('WebGL 不可用');
    const drawableCount=model.drawables.ids.length;
    const program=gl.createProgram();
    for(const [type,source] of [[gl.VERTEX_SHADER,`attribute vec2 p;attribute vec3 uvMesh;uniform float fades[${drawableCount}];varying vec2 st;varying float alpha;
      void main(){gl_Position=vec4(p*vec2(3.,2.),0.,1.);st=uvMesh.xy;alpha=fades[int(uvMesh.z)];}`],[gl.FRAGMENT_SHADER,'precision mediump float;varying vec2 st;uniform sampler2D tex;varying float alpha;void main(){gl_FragColor=texture2D(tex,st)*alpha;}']]){
      const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader);
      if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program,shader);gl.deleteShader(shader);
    }
    gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);gl.viewport(0,0,canvas.width,canvas.height);
    const texture=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,texture);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
    for(const n of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,n,gl.CLAMP_TO_EDGE);
    for(const n of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,n,gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,im);
    gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
    const p=gl.getAttribLocation(program,'p'),uv=gl.getAttribLocation(program,'uvMesh'),alpha=gl.getUniformLocation(program,'fades[0]');
    const d=model.drawables,params=model.parameters,positions=d.vertexPositions,opacities=d.opacities;
    // The atlas has a fixed draw order, normal blending and no clipping masks.
    // Keep that order in one element buffer; only animated positions and opacities change.
    const ordered=Array.from(d.ids,(_,i)=>i).sort((a,b)=>d.renderOrders[a]-d.renderOrders[b]);
    const offsets=[],texcoords=[],elements=[];let count=0;
    for(const i of ordered){
      offsets[i]=count*2;
      const source=d.vertexUvs[i];
      for(let j=0;j<source.length;j+=2)texcoords.push(source[j],source[j+1],i);
      for(const j of d.indices[i])elements.push(count+j);
      count+=source.length/2;
    }
    const points=new Float32Array(count*2),wide=count>65535;
    if(wide&&!gl.getExtension('OES_element_index_uint'))throw Error('当前 WebGL 无法绘制该网格');
    function buffer(target,bytes,usage){const b=gl.createBuffer();gl.bindBuffer(target,b);gl.bufferData(target,bytes,usage);return b;}
    const pos=buffer(gl.ARRAY_BUFFER,points,gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(p);gl.vertexAttribPointer(p,2,gl.FLOAT,false,0,0);
    const coords=buffer(gl.ARRAY_BUFFER,new Float32Array(texcoords),gl.STATIC_DRAW);
    gl.enableVertexAttribArray(uv);gl.vertexAttribPointer(uv,3,gl.FLOAT,false,0,0);
    const idx=buffer(gl.ELEMENT_ARRAY_BUFFER,wide?new Uint32Array(elements):new Uint16Array(elements),gl.STATIC_DRAW);
    const indexType=wide?gl.UNSIGNED_INT:gl.UNSIGNED_SHORT,elementCount=elements.length;
    gl.bindBuffer(gl.ARRAY_BUFFER,pos);
    let quality=1,slow=0,fast=0;
    function resize(){
      if(capture)return;
      const rect=canvas.getBoundingClientRect();
      if(!rect.width||!rect.height)return;
      const logical=Math.min(rect.width,rect.height*2/3);
      const width=Math.max(2,Math.round(Math.min(820,logical*Math.min(1.65,devicePixelRatio||1)*quality)/2)*2);
      if(canvas.width!==width){canvas.width=width;canvas.height=width*1.5;gl.viewport(0,0,width,canvas.height);}
    }
    const observer=new ResizeObserver(resize);observer.observe(canvas);
    canvas.addEventListener('transitionend',resize);
    const parameterIds=Array.from(params.ids),defaults=params.defaultValues,parameterValues=params.values;
    function draw(values){
      for(let i=0;i<parameterIds.length;i++)parameterValues[i]=values[parameterIds[i]]??defaults[i];
      model.update();gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
      for(const i of ordered)points.set(positions[i],offsets[i]);
      gl.bufferSubData(gl.ARRAY_BUFFER,0,points);gl.uniform1fv(alpha,opacities);
      gl.drawElements(gl.TRIANGLES,elementCount,indexType,0);
    }
    let last=performance.now()/1000,frame=0;
    const origin=last,smoothed={},motion=matchMedia('(prefers-reduced-motion: reduce)');
    let blinkAt=1.69,blinks=0,shoulder=0,wrist=0,hair=0,accent=0,phaseAt=0,previousPhase='',brow=0;
    // Body lean, book arm, free arm, head roll/pitch, brow, eyes, mouth corners.
    const poses={
      plain:   [0,0,0,0,0,0,1,0],
      repair:  [-.55,.45,-.69,-1.85,.75,.58,.77,-.40],
      comfort: [.90,-.68,.39,1.55,.37,.73,.85,.08],
      delight: [-.87,.94,-.46,-1.05,-.68,.87,.89,.92],
      ponder:  [-.44,.47,-.64,1.60,.07,-.44,.89,-.08],
      affirm:  [.44,-.24,.30,.65,.46,.18,.94,.39],
      reserve: [-.70,.57,-.56,-.24,.37,-.20,.89,-.16],
      greeting:[.48,-.31,.72,-.82,-.35,.58,.98,.48]
    };
    let activeBeat='plain',beatAt=0,beatTurn=-1,holdUntil=0,freeArm=0;
    function animate(ms){
      const now=ms/1000,t=now-origin,elapsed=now-last,dt=Math.max(.001,Math.min(.09,elapsed));last=now;
      if(!capture&&elapsed>0&&elapsed<.2){
        slow=elapsed>.027?slow+1:Math.max(0,slow-1);fast=elapsed<.019?fast+1:0;
        if(slow>25&&quality>.76){quality=Math.max(.76,quality-.12);slow=0;resize();}
        if(fast>240&&quality<1){quality=Math.min(1,quality+.08);fast=0;resize();}
      }
      const state=sample(now),{phase,expression}=state;
      if(phase!==previousPhase){phaseAt=t;previousPhase=phase;}
      const still=motion.matches,quiet=still?0:1;
      if(t>blinkAt+.34){blinks++;blinkAt=t+3.3+1.9*(.5+.5*Math.sin(2.39996*blinks));}
      const blink=u=>u<0?0:u<.103?ease(u/.103):1-ease((u-.103)/.175);
      const thought=phase==='thinking',listening=phase==='listening',warm=expression==='warm',care=expression==='concern',reserved=expression==='reserved';
      const attentive=thought||listening;
      const listenLean=attentive?(state.attending==='comfort'?.24:state.attending==='repair'?-.17:state.attending==='delight'?.12:0):0;
      const level=phase==='responding'?clip(state.level||0):0;
      if(beatTurn!==state.turn||phase!=='responding'){
        activeBeat='plain';beatTurn=state.turn;holdUntil=0;
      }
      const next=state.beat||'plain';
      if(phase==='responding'&&next!=='plain'){
        if(next!==activeBeat){beatAt=t;activeBeat=next;}
        holdUntil=t+.42;
      }else if(t>=holdUntil||state.explicitPlain){activeBeat='plain';}
      const pose=poses[activeBeat]||poses.plain;
      const beatAge=Math.max(0,t-beatAt);
      const attack=ease(beatAge/(activeBeat==='delight'?.42:.72));
      const emphasis=attack*(1-.24*ease((beatAge-.97)/1.20));
      const weight=activeBeat==='plain'?0:emphasis;
      const breath=.5-.48*Math.cos(t*1.19+.17*Math.sin(t*.43));
      const settle=Math.sin(t*.63+.32*Math.sin(t*.21));
      const follow=(old,value,rate)=>old+(value-old)*(1-Math.exp(-dt*rate));
      accent=follow(accent,level,3.1);
      shoulder=follow(shoulder,quiet*((breath-.5)*.19+.048*settle+pose[1]*weight+(listening?.075:0)+accent*.055),5.0);
      wrist=follow(wrist,shoulder*.87+quiet*.04*Math.sin(t*.81-.65),3.05);
      freeArm=follow(freeArm,quiet*(pose[2]*weight+.13*(breath-.5)-.05*settle),3.65);
      hair=follow(hair,quiet*(.34*settle+.2*(breath-.5)+.35*pose[3]*weight),2.55);
      brow=follow(brow,(activeBeat==='plain'?(care?.45:reserved?-.2:warm?.28:thought?-.26:0):pose[5]*attack),3.6);
      const nod=quiet*(listening?.42:thought?-.27:.11)*Math.sin(Math.min(1,(t-phaseAt)/1.35)*Math.PI);
      const acknowledgment=activeBeat==='repair'||activeBeat==='affirm'?.44*Math.sin(Math.min(1,beatAge/1.25)*Math.PI):0;
      const target={ParamAngleZ:(thought?-1.20:listening?.83:0)+quiet*(pose[3]*weight+.33*settle+.13*Math.sin(t*1.14))+nod,
        ParamAngleY:(thought?.46:listening?-.38:0)+quiet*(pose[4]*weight+acknowledgment+(breath-.5)*.16+accent*.1),
        ParamBodyLean:quiet*(pose[0]*weight+listenLean+(listening?.18:thought?-.10:0)+.055*settle),
        ParamBreath:quiet*breath,ParamMouthOpenY:level*(.86+.06*Math.max(0,-state.form||0)),
        ParamMouthForm:(activeBeat==='plain'?(warm?.27:care?-.09:0):pose[7]*attack)+(state.form||0)*Math.min(1,level*4)*.73,
        ParamBrow:brow+quiet*(accent*.14+nod*.11),ParamHairSwing:hair,ParamGesture:shoulder,ParamHandFollow:wrist,ParamFreeArm:freeArm};
      for(const [id,value] of Object.entries(target)){
        const rate=id==='ParamMouthOpenY'?(value>(smoothed[id]||0)?42:25):id==='ParamMouthForm'?18:7;
        smoothed[id]=follow(smoothed[id]??0,value,rate);
      }
      const lidTarget=activeBeat!=='plain'?1-(1-pose[6])*attack:thought?.93:care?.95:1;
      smoothed.lid=follow(smoothed.lid??1,lidTarget,3.8);
      smoothed.ParamEyeLOpen=smoothed.lid*(1-quiet*blink(t-blinkAt));
      smoothed.ParamEyeROpen=smoothed.lid*(1-quiet*blink(t-blinkAt-.011));
      draw(smoothed);
      const tags=canvas.dataset;
      if(tags.pose!==modelName)tags.pose=modelName;
      if(tags.phase!==phase)tags.phase=phase;
      if(tags.expression!==expression)tags.expression=expression||'neutral';
      const hand=activeBeat==='plain'?'rest':activeBeat;if(tags.gesture!==hand)tags.gesture=hand;
      frame=requestAnimationFrame(animate);
    }
    canvas.hidden=false;resize();frame=requestAnimationFrame(animate);
    const control={draw,model,stop(){cancelAnimationFrame(frame);},dispose(){observer.disconnect();canvas.removeEventListener('transitionend',resize);cancelAnimationFrame(frame);for(const b of [pos,coords,idx])gl.deleteBuffer(b);gl.deleteTexture(texture);gl.deleteProgram(program);model.release();moc._release();}};
    window.addEventListener('pagehide',event=>{if(!event.persisted)control.dispose();},{once:true});
    return control;
  }
  window.BaixingInkstar={mount};
})();