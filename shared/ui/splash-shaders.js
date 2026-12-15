// Splash Cursor by David Haz / React Bits. GLSL adapted for the supplied dark, non-bloom preset.
export const vertex=`#version 300 es
precision highp float;
in vec2 aPosition;uniform vec2 texelSize;out vec2 vUv,vL,vR,vT,vB;
void main(){vUv=aPosition*.5+.5;vL=vUv-vec2(texelSize.x,0);vR=vUv+vec2(texelSize.x,0);vT=vUv+vec2(0,texelSize.y);vB=vUv-vec2(0,texelSize.y);gl_Position=vec4(aPosition,0,1);}`;
const header=`#version 300 es
precision highp float;precision highp sampler2D;
in vec2 vUv,vL,vR,vT,vB;out vec4 outColor;
`;
const bodies={
clear:`uniform sampler2D uTexture;uniform float value;void main(){outColor=value*texture(uTexture,vUv);}`,
splat:`uniform sampler2D uTarget;uniform float aspectRatio,radius;uniform vec3 color;uniform vec2 pointA,pointB;
void main(){vec2 s=vec2(aspectRatio,1),pa=(vUv-pointA)*s,ba=(pointB-pointA)*s;float h=clamp(dot(pa,ba)/max(dot(ba,ba),1e-9),0.,1.);vec2 d=pa-ba*h;outColor=vec4(texture(uTarget,vUv).xyz+exp(-dot(d,d)/radius)*color,1);}`,
burst:`uniform sampler2D uTarget;uniform vec2 point;uniform float aspectRatio,radius,strength,seed;
void main(){vec2 d=(vUv-point)*vec2(aspectRatio,1);float dist=length(d);vec2 dir=d/max(dist,.00001);float a=atan(d.y,d.x);float petals=.78+.22*sin(a*5.+seed)*sin(a*3.-seed*1.7);vec2 twist=vec2(-dir.y,dir.x)*.3*sin(a*4.+seed*2.3);float falloff=exp(-dot(d,d)/radius)*dist/sqrt(radius);outColor=vec4(texture(uTarget,vUv).xy+(dir*petals+twist)*falloff*strength,0,1);}`,
crown:`uniform sampler2D uTarget;uniform float aspectRatio,radius,seed;uniform vec2 point;uniform vec3 colorA,colorB;
void main(){vec2 d=(vUv-point)*vec2(aspectRatio,1);vec3 ink=exp(-dot(d,d)/(radius*.45))*colorA;for(int i=0;i<7;i++){float k=float(i);float a=seed+k*.8975979+sin(seed*3.+k*1.9)*.35;float reach=sqrt(radius)*(.75+.45*fract(sin(seed*7.1+k*3.7)*43.7));float drop=radius*(.08+.12*fract(sin(seed*2.9+k*5.3)*31.9));vec2 q=d-vec2(cos(a),sin(a))*reach;ink+=exp(-dot(q,q)/drop)*mix(colorA,colorB,fract(k*.37+.2));}outColor=vec4(texture(uTarget,vUv).xyz+ink,1);}`,
advection:`uniform sampler2D uVelocity,uSource;uniform vec2 texelSize;uniform float dt,dissipation;void main(){vec2 coord=vUv-dt*texture(uVelocity,vUv).xy*texelSize;outColor=texture(uSource,coord)/(1.+dissipation*dt);}`,
divergence:`uniform sampler2D uVelocity;void main(){float L=texture(uVelocity,vL).x,R=texture(uVelocity,vR).x,T=texture(uVelocity,vT).y,B=texture(uVelocity,vB).y;vec2 C=texture(uVelocity,vUv).xy;if(vL.x<0.)L=-C.x;if(vR.x>1.)R=-C.x;if(vT.y>1.)T=-C.y;if(vB.y<0.)B=-C.y;outColor=vec4(.5*(R-L+T-B),0,0,1);}`,
curl:`uniform sampler2D uVelocity;void main(){float L=texture(uVelocity,vL).y,R=texture(uVelocity,vR).y,T=texture(uVelocity,vT).x,B=texture(uVelocity,vB).x;outColor=vec4(.5*(R-L-T+B),0,0,1);}`,
vorticity:`uniform sampler2D uVelocity,uCurl;uniform float curl,dt;void main(){float L=texture(uCurl,vL).x,R=texture(uCurl,vR).x,T=texture(uCurl,vT).x,B=texture(uCurl,vB).x,C=texture(uCurl,vUv).x;vec2 f=.5*vec2(abs(T)-abs(B),abs(R)-abs(L));f/=length(f)+.0001;f*=curl*C;f.y*=-1.;outColor=vec4(clamp(texture(uVelocity,vUv).xy+f*dt,-1000.,1000.),0,1);}`,
pressure:`uniform sampler2D uPressure,uDivergence;void main(){float L=texture(uPressure,vL).x,R=texture(uPressure,vR).x,T=texture(uPressure,vT).x,B=texture(uPressure,vB).x;outColor=vec4((L+R+B+T-texture(uDivergence,vUv).x)*.25,0,0,1);}`,
gradient:`uniform sampler2D uPressure,uVelocity;void main(){float L=texture(uPressure,vL).x,R=texture(uPressure,vR).x,T=texture(uPressure,vT).x,B=texture(uPressure,vB).x;outColor=vec4(texture(uVelocity,vUv).xy-vec2(R-L,T-B),0,1);}`,
display:`uniform sampler2D uTexture;uniform vec2 texelSize;
float hash(vec2 p){vec3 q=fract(vec3(p.xyx)*.1031);q+=dot(q,q.yzx+33.33);return fract((q.x+q.y)*q.z);}
void main(){vec3 c=texture(uTexture,vUv).rgb;float dx=length(texture(uTexture,vR).rgb)-length(texture(uTexture,vL).rgb);float dy=length(texture(uTexture,vT).rgb)-length(texture(uTexture,vB).rgb);vec3 n=normalize(vec3(dx,dy,length(texelSize)));c=max(c*clamp(n.z+.7,.7,1.),0.);float peak=max(c.r,max(c.g,c.b));float grain=(hash(gl_FragCoord.xy)-.5)/255.*smoothstep(0.,.03,peak);c=max(c+grain,0.);float alpha=clamp(max(c.r,max(c.g,c.b)),0.,1.);outColor=vec4(min(c,vec3(alpha)),alpha);}`
};
export const fragments=Object.fromEntries(Object.entries(bodies).map(([k,v])=>[k,header+v]));
