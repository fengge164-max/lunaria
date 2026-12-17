// React Bits Splash Cursor (David Haz), DOM adaptation of the supplied shaders.
// Rainbow, size/force/trail/momentum/shading 1, swirl 3, clickSplash on, glow off.
import { vertex, fragments } from './splash-shaders.js';

function mount(canvas) {
  const gl = canvas.getContext('webgl2', {alpha:true, premultipliedAlpha:true, antialias:false, depth:false, stencil:false});
  if (!gl || !gl.getExtension('EXT_color_buffer_float')) return;
  const programs = {}, shaders = [];
  function shader(type, text) {
    const s = gl.createShader(type); shaders.push(s); gl.shaderSource(s,text); gl.compileShader(s);
    return s;
  }
  const vs = shader(gl.VERTEX_SHADER,vertex);
  for (const [name,source] of Object.entries(fragments)) {
    const p = gl.createProgram(); gl.attachShader(p,vs); gl.attachShader(p,shader(gl.FRAGMENT_SHADER,source));
    gl.bindAttribLocation(p,0,'aPosition'); gl.linkProgram(p);
    programs[name]={p,u:{}};
  }
  shaders.forEach(s=>gl.deleteShader(s));
  // Submit the whole batch before querying the driver. Keep input and layout
  // responsive while the GPU process finishes linking the programs.
  const parallel = gl.getExtension('KHR_parallel_shader_compile');
  let linked = false;
  function ready() {
    if (linked) return true;
    const batch = Object.values(programs);
    if (parallel && batch.some(({p}) => !gl.getProgramParameter(p, parallel.COMPLETION_STATUS_KHR))) return false;
    for (const {p,u} of batch) {
      if (!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
      const count = gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);
      for (let i=0; i<count; i++) {
        const key = gl.getActiveUniform(p,i).name;
        u[key] = gl.getUniformLocation(p,key);
      }
    }
    linked = true;
    return true;
  }
  const vao=gl.createVertexArray(), buffer=gl.createBuffer(); gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),gl.STATIC_DRAW); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0);
  const textures=[];
  function target(w,h,linear) {
    const tex=gl.createTexture(), fb=gl.createFramebuffer(); gl.bindTexture(gl.TEXTURE_2D,tex);
    for(const param of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D,param,linear?gl.LINEAR:gl.NEAREST);
    for(const param of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D,param,gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA16F,w,h,0,gl.RGBA,gl.HALF_FLOAT,null); gl.bindFramebuffer(gl.FRAMEBUFFER,fb); gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex,0);
    const t={tex,fb,w,h}; textures.push(t); return t;
  }
  function pair(w,h,linear) {return {r:target(w,h,linear),w:target(w,h,linear),swap(){[this.r,this.w]=[this.w,this.r];}};}
  function freeTargets(){for(const t of textures){gl.deleteFramebuffer(t.fb);gl.deleteTexture(t.tex);}textures.length=0;}
  let velocity,ink,pressure,curl,div,aspect;
  function resize(){
    // The soft ink layer and its two floating-point dye textures share a
    // pixel budget. Leave the underlying sea, text and hit targets at full DPI.
    const width=Math.max(1,canvas.clientWidth), height=Math.max(1,canvas.clientHeight);
    const d=Math.min(devicePixelRatio||1,2,Math.sqrt(1200000/(width*height)));
    const w=Math.max(1,Math.round(width*d)),h=Math.max(1,Math.round(height*d));
    if(velocity && canvas.width===w && canvas.height===h)return;
    freeTargets(); canvas.width=w;canvas.height=h;aspect=w/h;
    const size=n=>[Math.max(1,Math.round(n*Math.max(1,aspect))),Math.max(1,Math.round(n*Math.max(1,1/aspect)))];
    const sim=size(128), dye=size(Math.min(1440,Math.max(128,Math.min(w,h))));
    velocity=pair(...sim,true);ink=pair(...dye,true);pressure=pair(...sim,false);curl=target(...sim,false);div=target(...sim,false);
  }
  function pass(name,dest,samplers,values={}){
    const {p,u}=programs[name];gl.useProgram(p);gl.bindVertexArray(vao);
    Object.entries(samplers).forEach(([key,t],i)=>{gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,t.tex);gl.uniform1i(u[key],i);});
    for(const [key,v] of Object.entries(values)){
      if(typeof v==='number') gl.uniform1f(u[key],v);else if(v.length===2) gl.uniform2fv(u[key],v);else gl.uniform3fv(u[key],v);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER,dest?.fb??null);gl.viewport(0,0,dest?.w??canvas.width,dest?.h??canvas.height);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
  }
  const hsv=h=>[0,4,2].map(k=>{const n=(k+h*6)%6;return 1-Math.max(0,Math.min(n,4-n,1));});
  const color=(offset,now,a)=>hsv((offset+now*.0006)%1).map(c=>c*a);
  const radius=n=>.002*n*Math.max(1,aspect);
  function paint(pair,name,params){pass(name,pair.w,{uTarget:pair.r},{aspectRatio:aspect,...params});pair.swap();}
  function line(p,now,dt){
    const dx=p.x-p.px,dy=p.y-p.py,length=Math.hypot(dx*aspect,dy),r=radius(1);
    if(length>0 && length<=.35){const spread=Math.sqrt(1+length/(1.77*Math.sqrt(r))),push=6000/spread;
      const args={pointA:[p.px,p.py],pointB:[p.x,p.y],radius:r};
      paint(velocity,'splat',{...args,color:[dx*Math.min(1,aspect)*push,dy/Math.max(1,aspect)*push,0]});
      paint(ink,'splat',{...args,color:color(p.h,now,.15*Math.min(dt*60,1)/spread)});
    }
    p.px=p.x;p.py=p.y;
  }
  function burst(point,now){const seed=Math.random()*Math.PI*2,h=Math.random();
    paint(velocity,'burst',{point,seed,radius:radius(3),strength:1100});
    paint(ink,'crown',{point,seed,radius:radius(1.6),colorA:color(h,now,1.6),colorB:color(h+.3,now,1.6)});
  }
  function simulate(dt){const texelSize=[1/velocity.r.w,1/velocity.r.h];
    pass('curl',curl,{uVelocity:velocity.r},{texelSize});
    pass('vorticity',velocity.w,{uVelocity:velocity.r,uCurl:curl},{texelSize,curl:3,dt});velocity.swap();
    pass('divergence',div,{uVelocity:velocity.r},{texelSize});
    pass('clear',pressure.w,{uTexture:pressure.r},{value:.1});pressure.swap();
    for(let i=0;i<20;i++){pass('pressure',pressure.w,{uPressure:pressure.r,uDivergence:div},{texelSize});pressure.swap();}
    pass('gradient',velocity.w,{uPressure:pressure.r,uVelocity:velocity.r},{texelSize});velocity.swap();
    pass('advection',velocity.w,{uVelocity:velocity.r,uSource:velocity.r},{texelSize,dt,dissipation:2});velocity.swap();
    pass('advection',ink.w,{uVelocity:velocity.r,uSource:ink.r},{texelSize,dt,dissipation:3.5});ink.swap();
    pass('display',null,{uTexture:ink.r},{texelSize:[1/canvas.width,1/canvas.height]});
  }
  const points=new Map(), bursts=[], listeners=new AbortController();let raf=0,last=0,activity=0;
  // The portal owns the one-shot ink and fade. Embedded pointer trails stay
  // interactive without running another automatic sweep across the player.
  const embedded = window.self !== window.top;
  let intro=embedded || matchMedia('(prefers-reduced-motion: reduce)').matches?-1:0;
  function move(id,x,y){const p=points.get(id);if(p){p.x=x;p.y=y;}else points.set(id,{x,y,px:x,py:y,h:Math.random()});}
  function frame(now){raf=0;if(gl.isContextLost()||document.hidden||!isDark())return;
    if(!ready()){raf=requestAnimationFrame(frame);return;}
    resize();
    if(embedded && !activity)return; // Warm the targets, do not redraw an empty player overlay.
    const dt=Math.min(1/60,Math.max(0,(now-last)/1000));last=now;
    if(intro===0)intro=now+150;
    if(intro>=0 && now>=intro){const t=Math.min(1,(now-intro)/1100),e=t*t*(3-2*t);move('intro',.2+.6*e,.5+.12*Math.sin(e*2*Math.PI));activity=now;if(t===1)intro=-1;}
    for(const p of points.values())line(p,now,dt);for(const point of bursts.splice(0))burst(point,now);
    simulate(dt);if(intro>=0||now-activity<2600)raf=requestAnimationFrame(frame);else gl.clear(gl.COLOR_BUFFER_BIT);
  }
  function wake(){activity=performance.now();if(!raf&&!document.hidden&&isDark()&&canvas.clientWidth){last=activity;raf=requestAnimationFrame(frame);}}
  const on=(name,fn)=>window.addEventListener(name,fn,{passive:true,signal:listeners.signal});
  const coords=e=>[e.clientX/Math.max(canvas.clientWidth,1),1-e.clientY/Math.max(canvas.clientHeight,1)];
  on('pointermove',e=>{if(isDark()){move(e.pointerId,...coords(e));wake();}});
  on('pointerdown',e=>{if(isDark()){const pos=coords(e);move(e.pointerId,...pos);bursts.push(pos);wake();}});
  on('pointerup',e=>{if(e.pointerType!=='mouse')points.delete(e.pointerId);});on('pointercancel',e=>points.delete(e.pointerId));on('blur',()=>points.clear());
  document.documentElement.addEventListener('pointerleave',()=>points.clear(),{signal:listeners.signal});
  const theme = new MutationObserver(() => {
    if (isDark()) { if (!embedded || activity) wake(); return; }
    cancelAnimationFrame(raf);raf=0;points.clear();bursts.length=0;intro=-1;
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);gl.clear(gl.COLOR_BUFFER_BIT);
  });
  theme.observe(document.documentElement, {attributes:true,attributeFilter:['data-theme']});
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();cancelAnimationFrame(raf);listeners.abort();theme.disconnect();},{once:true});
  canvas.addEventListener('webglcontextrestored',()=>mount(canvas),{once:true});
  document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelAnimationFrame(raf);raf=0;points.clear();}else wake();},{signal:listeners.signal});
  if (embedded) raf=requestAnimationFrame(frame);
  else wake();
}
const isDark = () => document.documentElement.dataset.theme === 'dark';
const canvas = document.querySelector('#splash');
if (canvas) {
  const start = new MutationObserver(() => {
    if (!isDark()) return;
    start.disconnect();
    mount(canvas);
  });
  if (isDark()) mount(canvas);
  else start.observe(document.documentElement, {attributes:true,attributeFilter:['data-theme']});
}
