// Lunaria / night 17. All geometry is in CSS pixels, including the reflection axis.
const {sqrt, exp, sin, cos, floor, ceil, min, max, abs, imul} = Math;
const sat = x => min(1, max(0, x));
const ease = x => x*x*(3-2*x);
const smooth = (a,b,x) => ease(sat((x-a)/(b-a)));
const sq = x => x*x;
function hash(x,y) {
  let n = imul(x, 0x1f123bb5) ^ imul(y, 0x5f356495);
  n = imul(n ^ (n >>> 16), 0x7feb352d);
  n = imul(n ^ (n >>> 15), 0x846ca68b);
  return ((n ^ (n >>> 16)) >>> 0) / 2147483648 - 1;
}
function noise(x,y) {
  const i=floor(x), j=floor(y), a=ease(x-i), b=ease(y-j);
  return (1-b)*((1-a)*hash(i,j)+a*hash(i+1,j)) + b*((1-a)*hash(i,j+1)+a*hash(i+1,j+1));
}
function stream(seed) {
  return () => {
    seed = (1664525 * seed + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}

// Static sky: interpolate the diffuse light, then resolve stars and lunar relief.
async function drawSky({ w, h, mx, my, r, dpr }, local) {
  // Yield between strips if module workers are unavailable.
  const pause = () => new Promise(resolve => setTimeout(resolve, 0));
  const dx = dpr, dy = dpr;
  const W = max(1, Math.round(w * dx)), H = max(1, Math.round(h * dy));
  const image = new ImageData(W, H), pixels = image.data;
  const mobile=w<620, scale=mobile ? .94 : 1, area=min(6000000, w*h), rand=stream(171203);
  const normal=()=>rand()+rand()+rand()+rand()-2;
  const ax=cos(.47), ay=sin(.47);
  const band=t=>.335-.34*t+.055*sin(t*4.8+.5);
  const quiet=(u,v)=>1-.965*(1-smooth(.07,mobile ? .23 : .18,abs(u-.515)))*smooth(.09,.26,v);

  // Interpolate low frequency radiance, then dither at native resolution.
  const step=max(3,Math.round(min(w,h)/145*dx)), nx=ceil(W/step)+1, ny=ceil(H/step)+1;
  const field=new Float32Array(nx*ny*3);
  for (let j = 0; j < ny; j++) {
    if (local && j % 32 === 0) await pause();
    for(let i=0;i<nx;i++) {
      const x=i*step/dx, y=j*step/dy, u=x/w, v=min(1,y/h);
      const a=(x-mx)/r, b=(y-my)/r, d2=a*a+b*b;
      const q=noise(4*u+9,4*v)+.45*noise(10*u,10*v+6)+.18*noise(22*u,21*v);
      const drift=(u-band(v)+.026*q)/(mobile ? .105 : .074);
      const knot=noise(u*28,v*14)+.48*noise(u*74,v*39)+.22*noise(u*147,v*77);
      const filament=exp(-4.6*sq(drift-.22*knot+.18*sin(v*19)));
      const dust=(.76*exp(-.63*sq(drift))+.51*filament)*max(.12,.86+.46*q+.42*knot)
        * (1-smooth(.325,.43,u)) * smooth(.005,.15,v);
      const silver=exp(-d2/22)*(.94+.09*q)+.45*exp(-d2/90);
      const veil=exp(-sq(a/5.4)-sq((v-.88)/.24))*(.82+.18*noise(x/67,y/17));
      const glow=exp(-.5*sq((a-.68*ax)/1.29)-.5*sq((b-.68*ay)/1.29));
      const wash=.67*q + 5.25*dust + 6.9*silver + 2.65*veil;
      const low=smooth(.48,1,v), top=smooth(0,.67,v), k=3*(j*nx+i);
      field[k]   = 7.4+4.2*top+7.4*low+.87*wash+9.3*glow;
      field[k+1] = 10.7+6*top+15.3*low+1.08*wash+10.1*glow;
      field[k+2] = 20.7+9.6*top+24.7*low+1.58*wash+11.7*glow;
    }
  }
  let grain=0x497cb03;
  for(let j=0;j<H;j++) {
    if (local && j % 160 === 0) await pause();
    const y=floor(j/step), t=j/step-y, fade=1-smooth(.84,1,j/max(1,H-1));
    let p=j*W*4;
    for(let i=0;i<W;i+=step) {
      const a=3*(y*nx+i/step), b=a+nx*3;
      let R=field[a]*(1-t)+field[b]*t, G=field[a+1]*(1-t)+field[b+1]*t, B=field[a+2]*(1-t)+field[b+2]*t;
      const dr=((field[a+3]*(1-t)+field[b+3]*t)-R)/step;
      const dg=((field[a+4]*(1-t)+field[b+4]*t)-G)/step;
      const db=((field[a+5]*(1-t)+field[b+5]*t)-B)/step;
      for(let n=min(W-i,step);n>0;n--,R+=dr,G+=dg,B+=db) {
        grain=(imul(grain,1664525)+1013904223)>>>0;
        const g=((grain>>>16)+(grain&65535)-65535)*.000019;
        pixels[p++]=19+(R-19+g)*fade;
        pixels[p++]=32+(G-32+g)*fade;
        pixels[p++]=55+(B-55+g)*fade;
        pixels[p++]=255;
      }
    }
  }

  if (local) await pause();
  // A point-spread core and faint wings. Only a few stars carry diffraction spikes.
  function star(x,y,s,power,color,spike=0) {
    const radius=spike||s*5.5, x0=max(0,floor((x-radius)*dx)), x1=min(W,ceil((x+radius)*dx));
    const y0=max(0,floor((y-radius)*dy)), y1=min(H,ceil((y+radius)*dy));
    const variance=s*s+.075/(dx*dy), inv=.5/variance;
    const energy=power*s*s/variance;
    for(let j=y0;j<y1;j++) for(let i=x0;i<x1;i++) {
      const X=(i+.5)/dx-x, Y=(j+.5)/dy-y, d=(X*X+Y*Y)*inv;
      let f=energy*(exp(-d)+.065*exp(-d*.145));
      if(spike) {
        const a=abs(X+.055*Y), b=abs(Y-.055*X);
        const taper=sat(1-max(a*1.28,b)/spike);
        const ray=exp(-sq(min(a,b)/.475))*taper*sqrt(taper);
        f+=power*(.049*exp(-d*.039)+(1-exp(-d))*.51*ray);
      }
      const k=4*(j*W+i);
      pixels[k]+=f*color[0]; pixels[k+1]+=f*color[1]; pixels[k+2]+=f*color[2];
    }
  }
  const colors=[[.78,.87,1],[1,.90,.74],[.91,.94,1],[.87,.92,1],[1,.98,.91]];
  const heroes=mobile?[[.165,.275,208,6.5],[.89,.678,157,5],[.284,.433,125,6],[.067,.622,140,5.4]]:
    [[.191,.34,219,8.8],[.078,.713,149,5.8],[.879,.579,187,7.5],[.326,.157,157,5.7],[.721,.804,139,5.1],
     [.252,.495,141,7.2],[.105,.222,121,6.1],[.927,.277,132,6.5]];
  function place(u,v,s,f,c,spike) {
    const x=u*w,y=v*h, d=sqrt(sq(x-mx)+sq(y-my));
    if(d<r+max(spike,6*s) || v<0 || v>.94 || u<0 || u>1) return;
    f*=smooth(1,2.5,d/r)*(1-smooth(.72,.94,v))*quiet(u,v);
    if(f>3) star(x,y,s,f,c,spike);
  }
  // Keep the diffraction core resolved even at small CSS widths and fractional DPR.
  const compact=1-smooth(760,1260,w);
  heroes.forEach(([u,v,f,l],i)=>{
    const small=i>=(mobile?2:5);
    const size=((small ? .64 : .88)+.07*compact)*scale;
    const x=(floor(u*W)+.5)/W, y=(floor(v*H)+.5)/H;
    place(x,y,size,f*(1+.05*compact),colors[(i+2)%5],l);
  });
  const count=area/(mobile?2450:4300);
  for(let i=0;i<count;i++) {
    const u=rand(),v=rand(), f=rand()**3.8;
    if(rand()>.82+.32*noise(6*u,5*v)) continue;
    place(u,v,(.34+.37*f+.12*rand())*scale,25+95*f,colors[floor(rand()*5)],0);
  }
  // Small associations along the curved dust lane, with gaps between knots.
  for(let i=0;i<area/(mobile?4250:5450);i++) {
    const v=.02+.78*rand(), u=band(v)+.083*normal(), size=5+rand()*min(39,w*.053);
    const n=2+floor(6*rand());
    for(let j=0;j<n;j++) {
      const t=normal(), f=rand()**3;
      place(u+(normal()-.47*t)*size/w,v+t*size/h,(.30+.24*f)*scale,20+59*f,colors[floor(rand()*5)],0);
    }
  }

  // A finer, narrower layer recedes behind the brighter associations.
  for(let i=0;i<area/(mobile?1620:2050);i++) {
    const v=.055+.715*rand(), u=band(v)+.039*normal()+.013*sin(24*v);
    const f=rand()**2, strength=.73+.34*noise(u*26,v*12);
    place(u,v,.24+.135*f,(15+31*f)*strength,colors[floor(rand()*5)],0);
  }

  // Projected crater rims are foreshortened along the radial direction.
  // Bin the relief so each sample touches only its immediate neighbours.
  const N=24, bins=Array.from({length:N*N},()=>[]), rng=stream(7317);
  const cell=x=>max(0,min(N-1,floor((x+1)*N*.5)));
  function crater(x,y,a) {
    const z2=1-x*x-y*y;
    if(z2<=.002) return;
    const c={x,y,inv:1/a,depth:1/sqrt(z2)};
    for(let j=cell(y-1.4*a);j<=cell(y+1.4*a);j++)
      for(let i=cell(x-1.4*a);i<=cell(x+1.4*a);i++) bins[j*N+i].push(c);
  }
  [[.74,.293,.075],[.457,.709,.061],[.843,-.14,.047],[.17,.853,.051],
   [-.13,.697,.057],[-.29,.14,.069],[.58,.56,.027],[.66,-.395,.048]].forEach(c=>crater(...c));
  for(let i=0;i<510;i++) crater(rng()*2-1,rng()*2-1,.007+.033*rng()**3);
  const maria=[[-.53,-.17,.33,.42],[-.19,-.39,.32,.28],[.18,-.34,.19,.21],
    [.39,-.09,.27,.19],[.67,-.27,.14,.115],[.56,.15,.14,.20],[.27,.21,.12,.10],[-.42,.29,.17,.14]];
  const ss=max(1,ceil(3/dx)), samples=ss*ss;
  for(let j=max(0,floor((my-1.65*r)*dy));j<min(H,ceil((my+1.65*r)*dy));j++) {
    if (local && j % 12 === 0) await pause();
    for(let i=max(0,floor((mx-1.65*r)*dx));i<min(W,ceil((mx+1.65*r)*dx));i++) {
      const X=((i+.5)/dx-mx)/r,Y=((j+.5)/dy-my)/r;
      const rho=sqrt(X*X+Y*Y), k=4*(j*W+i);
      if(rho>1.65) continue;
      // Soft local scatter follows the lit arc instead of outlining the dark hemisphere.
      const facing=sat((ax*X+ay*Y)/max(.001,rho));
      const arc=sq(rho-1+.135*facing*facing);
      const mist=facing*(12*exp(-arc/.089)+16*exp(-arc/.019));
      if(rho>1+1.5/(min(dx,dy)*r)) {
        pixels[k]+=mist; pixels[k+1]+=mist; pixels[k+2]+=mist*.97; continue;
      }
      const aa=abs(rho-1)*dx*r<1.1 ? max(ss,3) : ss, weight=aa===ss?samples:aa*aa;
      let R=0,G=0,B=0;
      for(let sy=0;sy<aa;sy++) for(let sx=0;sx<aa;sx++) {
        const x=X+((sx+.5)/aa-.5)/(dx*r), y=Y+((sy+.5)/aa-.5)/(dy*r);
        const z2=1-x*x-y*y;
        if(z2<=0) {R+=pixels[k]+mist;G+=pixels[k+1]+mist;B+=pixels[k+2]+mist*.97;continue;}
        const z=sqrt(z2), sun=.694*(ax*x+ay*y)-.72*z;
        const a=x+.33*z,b=y-.24*z;
        const rock=.49*noise(8*a+11,8*b)+.29*noise(19*a,19*b)+.19*noise(43*a,43*b)+.15*noise(91*a,91*b);
        let sea=0, relief=0;
        for(let n=0;n<maria.length;n++) {
          const m=maria[n];
          sea=max(sea,1-smooth(.46,1.34,sq((x-m[0])/m[2])+sq((y-m[1])/m[3])+.65*rock));
        }
        const group=bins[cell(y)*N+cell(x)];
        for(let n=0;n<group.length;n++) {
          const c=group[n], A=(x-c.x)*c.inv, D=(y-c.y)*c.inv, Z=-(A*c.x+D*c.y)*c.depth;
          const dist=sqrt(A*A+D*D+Z*Z);
          if(dist>1.4) continue;
          const slope=.694*(A*ax+D*ay)-.72*Z;
          relief+=.16*exp(-sq((dist-1)/.19))-.10*exp(-dist*dist*2)-.39*slope*exp(-sq((dist-.72)/.31));
        }
        const stone=.145*rock+.055*noise(a*64,b*64)+relief;
        const earth=(5.8*z+13*stone-4.3*sea+1.6*(1-z)) * .67;
        const edge=smooth(-.014,.016,sun+stone*.076)*smooth(0,.054,ax*x+ay*y);
        const mu=max(0,sun), scatter=mu/(mu+z+.001);
        const luma=min(249, (128+109*sqrt(scatter)+24*mu)*(1-.172*sea+stone*(1.12-.65*mu)));
        const f=mist*(1-edge)*.8;
        R+=(19+earth)*(1-edge)+edge*luma+f;
        G+=(25+earth)*(1-edge)+edge*(luma*.979)+f;
        B+=(39+earth)*(1-edge)+edge*(luma*.92)+f*.97;
      }
      pixels[k]=R/weight; pixels[k+1]=G/weight; pixels[k+2]=B/weight;
    }
  }
  return image;
}

// Keep the fixed wave spectrum and scratch arrays across frames.
function createLake(local) {
  const TAU = Math.PI * 2, N = 4096;
  const sine = Float32Array.from({ length: N }, (_, i) => Math.sin(i * TAU / N));
  const smooth = x => x <= 0 ? 0 : x >= 1 ? 1 : x*x*(3-2*x);
  let seed = 72347;
  function rand() {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  }

  // Oblique gravity waves. Each mode has a fixed direction and a dispersion
  // speed dependent on wavelength. Both normals derive from the same phase.
  const waves = [];
  for (const [count, span, energy] of [[14, 245, .46], [19, 108, .66], [18, 45, .50], [12, 20, .30]]) {
    for (let i = 0; i < count; i++) {
      const k = Math.pow(2, (i + rand()) / count - .5) / span;
      const angle = (rand() - .5) * 2.55 + .12;
      const amp = energy * Math.sqrt(2 / count) * (.78 + rand() * .44);
      waves.push({
        x: N * k * Math.sin(angle), y: N * k * Math.cos(angle),
        dx: amp * Math.sin(angle) * 1.52, dy: amp * Math.cos(angle) * 1.23,
        phase: rand() * N, speed: N * .245 * Math.sqrt(100*k) * (rand() < .29 ? -1 : 1)
      });
    }
  }

  let sx, sy, grain, width, height;
  function allocate(cols, rows) {
    sx = new Float32Array(cols + 1); sy = new Float32Array(cols + 1);
    let n = 981211;
    grain = Float32Array.from({ length: cols * rows }, () => {
      n = (Math.imul(n, 1664525) + 1013904223) >>> 0;
      return (n / 4294967296 - .5) * 1.65;
    });
    width = cols; height = rows;
  }

  return function drawLake({ w, water: h, mx }, seconds, buffer) {
    // Use the wave grid directly as the canvas backing store. CSS scales it once.
    const W = Math.ceil(Math.min(local ? 640 : 1024, w * (w < 700 ? 1 : .70)));
    const H = Math.ceil(Math.min(local ? 180 : 344, h * 1.26));
    if (W !== width || H !== height) allocate(W, H);
    const image = buffer?.width === W && buffer.height === H ? buffer : new ImageData(W, H);
    const { data } = image;
    const t = Math.floor(seconds * 24 + 1e-6) / 24;
    const unit = Math.max(.68, Math.min(1.4, h / 216)) * (w < 650 ? .78 : 1);
    const step = w / W, stretch = 14.6, path = Math.min(w * .128, 95 * unit);
    let p = 0;
    for (let j = 0; j < H; j++) {
      const z = j / H, scale = .295 + z * .86;
      // Interpolate normals between samples before evaluating the narrow specular lobe.
      const stride = Math.min(5, Math.max(2, Math.floor(6.2 * scale * unit / step)));
      const samples = Math.floor((W-1) / stride) + 2;
      const inc = step / (Math.pow(scale, .56) * unit), range = -h * stretch / (scale * unit);
      const footprint = h * stretch * .86 / (H * scale * scale * unit);
      const mist = smooth(z * 24), focus = smooth(z * 6), fade = smooth((z - .53) * 2.1);
      const radius = path * (.097 + z * (.53 + .22 * z));
      const softness = .13 + .095 * (1-focus);
      sx.fill(0); sy.fill(0);
      let variance = .001;
      for (let n = 0; n < waves.length; n++) {
        const a = waves[n];
        // Band-limit subpixel waves at the far shore before sampling.
        const visible = smooth((.54 - Math.abs(a.y) * footprint / N) * 3.4);
        if (!visible) continue;
        const ax = a.dx * visible, ay = a.dy * visible, du = a.x * inc;
        let u = a.phase + range * a.y + a.speed * t - (W*.68 - .5) * du;
        const phaseStep = du * stride;
        variance += .5 * ay * ay;
        for (let i = 0; i < samples; i++, u += phaseStep) {
          const s = sine[(u | 0) & (N-1)];
          sx[i] += s * ax;
          sy[i] += s * ay;
        }
      }
      const gain = 1 / Math.sqrt(.17 + variance);

      for (let i = 0; i < W; i++, p++) {
        const x = (i + .5) * step, d = (x - mx) / radius;
        const k = (i / stride) | 0, f = (i - k * stride) / stride;
        const a = (sx[k] + f * (sx[k+1] - sx[k])) * gain;
        const b = (sy[k] + f * (sy[k+1] - sy[k])) * gain;
        const q = (i + .5) / W - .5;
        const quiet = 1 - .78 * fade / (1 + 6400*q*q*q*q);
        const side = d - .73 * a, tilt = b - (.26 + .75*z);
        const r = side*side + tilt*tilt*1.8;
        const beam = 1 / (1 + .27*d*d);
        const lobe = softness / (softness + r);
        const crest = 1 / (1 + 5.4 * (b - 1.28) * (b - 1.28));
        const sky = 1 / (1 + 6 * (x - mx) * (x - mx) / (w*w*.21));
        const ripple = (2.15 * b + .58 * a + 7.5 * crest - 1.16) * quiet;
        const silver = (181*lobe*lobe + 63*lobe + 19*beam/(1+r)) * (1 - .42*fade) * quiet;
        const haze = sky * (2.2 + 2.2*focus - z * 3.7) + beam * 4.1 * mist;
        const light = (ripple + silver) * mist;
        const dim = 1.8 * mist + 6.4 * z + fade * 2.0;
        const grainValue = grain[p] * (.42 + .58*mist);
        const o = p * 4;
        data[o]   = 19 - .86*dim + .82*haze + .88*light + grainValue;
        data[o+1] = 32 - 1.29*dim + 1.15*haze + light + grainValue;
        data[o+2] = 55 - 1.90*dim + 1.54*haze + 1.13*light + grainValue;
        data[o+3] = 255;
      }
    }
    return image;
  };
}

// Reuse this static module as a dedicated worker. Only the water buffer makes
// the round trip on animation frames. There is never a queue of stale frames.
const local = typeof document !== 'undefined';
let renderLake;
async function render({ layout, full, seconds, buffer }) {
  const sky = full ? await drawSky(layout, local) : null;
  renderLake ??= createLake(local);
  const lake = renderLake(layout, seconds, buffer);
  return { sky, lake };
}

function measure(sky, lake, header, poem) {
  const box = sky.getBoundingClientRect();
  const { width: w, height: h } = box;
  const water = lake.getBoundingClientRect().height;
  if (!w || !h || !water) return null;

  const height = h + water;
  const phone = w <= 540;
  const top = max(0, (header?.getBoundingClientRect().bottom ?? box.top) - box.top);
  const right = (poem?.getBoundingClientRect().right ?? box.left) - box.left;
  // Keep the 390 and 1440 compositions. On a short screen leave room
  // below the navigation, and on ultrawide screens size by height as well.
  const gap = min(18, .03 * height);
  const r = min(phone ? w / 15 : max(21, w * 42 / 1440), height * .057, 64,
    max(1, (h - top - 2 * gap) / 2));
  const my = max(height * (phone ? .225 : .246), top + gap + r);
  const mx = min(w - gap - r, max(w * (phone ? .834 : .735), right + gap + r));
  const dpr = min(window.devicePixelRatio || 1, 2, sqrt(3200000 / (w * h)), 8192 / max(w, h));
  const layout = { w, h, water, mx, my, r, dpr };
  if (document.body.classList.contains('watch') && w < 2 * height) {
    // 跨域 iframe 无法读取电视边界，按 Piik 嵌入样式估算右侧留白。
    const roomHeight = height - top;
    const tvWidth = w >= 641 && roomHeight >= 501 ? min(1200, roomHeight * .6 * 16 / 9 + 30) : 960;
    const side = (w - tvWidth) / 2;
    if (side >= 2 * (r + gap) + 16) {
      layout.mx = w - side / 2 - 8; // 给 iframe 滚动条留出余量。
      layout.my = max(my, top + 64 + gap + r);
    } else {
      // Piik 顶栏 64px，电视上边距 8px。月亮与倒影共用 mx。
      layout.mx = w / 2;
      layout.my = top + 36;
      layout.r = min(r, 24);
    }
  }
  return layout;
}

function paint(context, image) {
  const { canvas } = context;
  if (canvas.width !== image.width) canvas.width = image.width;
  if (canvas.height !== image.height) canvas.height = image.height;
  context.putImageData(image, 0, 0);
}

function mount(view) {
  const sky = view.querySelector('.night-scene #night-sky');
  const lake = view.querySelector('.night-scene #night-lake');
  const header = view.querySelector('header');
  const poem = view.querySelector('.poem');
  const ready = () => view.classList.add('scene-ready');
  const skyContext = sky?.getContext('2d');
  const lakeContext = lake?.getContext('2d');
  if (!skyContext || !lakeContext) return ready();

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const light = () => document.documentElement.dataset.theme === 'light';
  let visible = true, fontsReady = !poem, failed = false;
  const active = () => visible && !document.hidden && !light() && !failed;
  let layout, painted, worker, buffer, pending;
  let timer, resizeTimer, watchdog, last = 0, seconds = 0;

  function fallback() {
    clearTimeout(watchdog);
    worker?.terminate();
    worker = null;
    buffer = pending = null;
    last = 0;
    if (active()) request();
  }

  function fail() {
    failed = true;
    worker?.terminate();
    ready(); // Never let a missing canvas API hide navigation or the poem.
  }

  function request() {
    if (!active() || pending || !layout) return;
    const full = layout !== painted;
    if (!full && (reduced.matches || !fontsReady)) return;
    const now = performance.now();
    if (last && !full) seconds += min(250, now - last) / 1000;
    last = now;
    pending = { layout, started: now };
    const job = { layout, full, seconds, buffer };
    if (worker === null) {
      render(job).then(receive).catch(fail);
      return;
    }
    try {
      if (!worker) {
        worker = new Worker(import.meta.url, { type: 'module' });
        worker.onmessage = event => event.data ? receive(event.data) : fallback();
        worker.onerror = worker.onmessageerror = fallback;
      }
      watchdog = setTimeout(fallback, 2200);
      worker.postMessage(job, buffer ? [buffer.data.buffer] : []);
    } catch {
      fallback();
    }
  }

  function receive({ sky: stars, lake: water }) {
    clearTimeout(watchdog);
    const { layout: target, started } = pending;
    pending = null;
    buffer = water;
    if (!active()) return;
    if (target !== layout) return request();
    if (!stars && reduced.matches) return;
    try {
      // Commit both layers together, leaving the previous scene intact on resize.
      if (stars) paint(skyContext, stars);
      paint(lakeContext, water);
      painted = target;
    } catch {
      return fail();
    }
    if (!fontsReady) return;
    if (stars) ready();
    if (reduced.matches) return;
    // At most 20 fps. Give slower CPUs at least two render times off per frame.
    const cost = min(100, performance.now() - started);
    const wait = stars ? 50 : max(50 - cost, cost * (worker ? 2 : 5));
    timer = setTimeout(request, ceil(wait));
  }

  function sync() {
    clearTimeout(timer);
    last = 0;
    if (light()) {
      if (fontsReady) ready();
      return;
    }
    if (!active()) return;
    const next = measure(sky, lake, header, poem);
    if (!next) {
      layout = null;
      if (fontsReady) ready();
      return;
    }
    if (!layout || Object.keys(next).some(key => next[key] !== layout[key])) layout = next;
    if (!painted) view.classList.remove('scene-ready');
    if (painted === layout && fontsReady) {
      ready();
      if (!pending && !reduced.matches) {
        last = performance.now();
        timer = setTimeout(request, 50);
      }
    } else {
      request();
    }
  }

  function resize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(sync, 100);
  }
  if (typeof ResizeObserver === 'function') {
    const observer = new ResizeObserver(resize);
    for (const element of [sky, lake, header, poem]) if (element) observer.observe(element);
  }
  if (typeof IntersectionObserver === 'function') {
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      sync();
    });
    observer.observe(view);
  }
  new MutationObserver(sync).observe(document.documentElement, {
    attributes: true, attributeFilter: ['data-theme']
  });
  window.addEventListener('resize', resize);
  document.addEventListener('visibilitychange', sync);
  reduced.addEventListener('change', sync);

  // Only the home poem needs its final font metrics before reveal. The header
  // on inner pages is already tracked by ResizeObserver.
  sync();
  if (fontsReady) return;
  const fontTimer = setTimeout(finishFonts, 1800);
  function finishFonts() {
    clearTimeout(fontTimer);
    fontsReady = true;
    sync();
  }
  Promise.resolve(document.fonts?.ready).then(finishFonts, finishFonts);
}

if (local) {
  const view = document.querySelector('.first-view');
  if (view) {
    try { mount(view); }
    catch { view.classList.add('scene-ready'); }
  }
} else {
  self.addEventListener('message', async ({ data }) => {
    try {
      const frame = await render(data);
      const transfer = [frame.lake.data.buffer];
      if (frame.sky) transfer.push(frame.sky.data.buffer);
      self.postMessage(frame, transfer);
    } catch {
      self.postMessage(null);
    }
  });
}
