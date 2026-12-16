/**
 * Never let a shader output NaN: bloom spreads one bad pixel over the whole picture, which flashes black.
 * pow() of a negative number is NaN, and the dot product of two unit vectors can round to just above 1.
 */

/** Jaw and ear movement shared by the solid head and its point cloud. */
const pose = `uniform float uTime, uMouth, uWide, uEars, uSmile;
// The lip line: a gentle cat "w" under the nose that rises at the corners.
float lipY(float x){ x=abs(x); float k=max(x-.12,0.); return -.437-.022*sin(min(x,.16)*19.6)+(.75+(uSmile>0.?2.6:3.4)*uSmile)*k*k; }
vec3 jawTurn(vec3 p,float amount){ float a=amount*uMouth*.4; vec2 q=p.yz-vec2(-.2,.12); float c=cos(a),s=sin(a); p.yz=vec2(q.x*c-q.y*s,q.x*s+q.y*c)+vec2(-.2,.12); return p; }
vec3 pose(vec3 p){
  float ax=abs(p.x), front=smoothstep(.2,.55,p.z);
  float muzzle=front*(1.-smoothstep(.08,.3,abs(p.y+.42)))*(1.-smoothstep(.25,.5,ax));
  float jaw=front*smoothstep(.0,.035,lipY(p.x)-p.y)*(1.-smoothstep(.16,.36,ax));
  p=jawTurn(p,jaw);
  p.x*=1.+muzzle*uWide*(.1+.1*uMouth); p.z+=muzzle*(max(-uWide,0.)*.07*uMouth); p.y+=muzzle*smoothstep(.1,.28,ax)*max(uWide,0.)*uMouth*.03;
  // Smiling pushes the cheeks up and out; a frown lets them hang.
  float cheek=front*smoothstep(.2,.42,ax)*(1.-smoothstep(.62,.85,ax))*(1.-smoothstep(.1,.34,abs(p.y+.27))); p.y+=cheek*uSmile*.05; p.z+=cheek*max(uSmile,0.)*.06; p.x*=1.+cheek*max(uSmile,0.)*.05;
  float ear=smoothstep(.72,1.4,p.y); float s=sign(p.x); p.x+=s*ear*uEars*.16; p.z+=ear*abs(uEars)*.12;
  return p; }`

export const head = {
  vertex: `${pose} varying vec3 vP,vN,vV,vO;
void main(){ vec3 p=pose(position); vP=p; vO=position; vN=normalize(normalMatrix*normal); vec4 mv=modelViewMatrix*vec4(p,1.); vV=normalize(-mv.xyz); gl_Position=projectionMatrix*mv; }`,
  fragment: `uniform vec3 uColor; uniform float uTime,uEnergy,uPower,uMouth,uSmile,uBlush; varying vec3 vP,vN,vV,vO;
float lipY(float x){ x=abs(x); float k=max(x-.12,0.); return -.437-.022*sin(min(x,.16)*19.6)+(.75+(uSmile>0.?2.6:3.4)*uSmile)*k*k; }
float line(float v,float w){ float f=abs(fract(v)-.5); float a=fwidth(v); return 1.-smoothstep(w,w+a*1.4,f); }
void main(){
  float ax=abs(vO.x), below=lipY(vO.x)-vO.y, front=step(.45,vO.z);
  // The strip between the lips is cut away as the jaw drops, which opens a real hole into the mouth.
  if(front>.5 && below>0. && below<.035 && ax<.33 && uMouth>.03) discard;
  vec3 n=normalize(vN); float f=1.-clamp(dot(n,normalize(vV)),0.,1.); float rim=pow(f,2.4);
  float key=max(dot(n,normalize(vec3(-.5,.75,.6))),0.); float side=pow(max(dot(n,normalize(vec3(.95,.05,.2))),0.),3.);
  float rows=line(vP.y*15.,.045)*.5+line(atan(vP.x,vP.z+.15)*9.,.03)*.3;
  vec3 base=uColor*(.035+key*.17)+vec3(.35,.2,1.)*side*.22;
  vec3 c=base+uColor*(rim*1.35+rows*(.16+rim*.5+uEnergy*.22));
  float ear=smoothstep(.85,1.3,vP.y)*smoothstep(.0,.16,vP.z+.05); c+=uColor*ear*.25;
  float crease=front*(1.-smoothstep(.27+.07*abs(uSmile),.33+.08*abs(uSmile),ax))*(1.-smoothstep(.009+.007*abs(uSmile),.02+.008*abs(uSmile),abs(below)));
  float philtrum=front*(1.-smoothstep(.003,.01,ax))*step(-.437,vO.y)*step(vO.y,-.2);
  c*=1.-max(.96*crease,.85*philtrum);
  float lips=front*(1.-smoothstep(.24,.33,ax))*(1.-smoothstep(.012,.04,abs(below-.0175))); c+=uColor*lips*.22*(.4+uMouth);
  float cheeks=front*(1.-smoothstep(.0,.2,length((vec2(ax,vO.y)-vec2(.56,-.16))*vec2(1.,1.35)))); c+=vec3(1.,.22,.42)*cheeks*cheeks*uBlush*.5;
  // The chin stays solid so the lower jaw can be seen; the dissolve starts below it.
  float chin=front*(1.-smoothstep(.2,.42,ax)); float edge=smoothstep(mix(-.82,-.8,chin),mix(-.42,-.6,chin),vO.y+sin(vO.x*14.+uTime)*.03*(1.-chin));
  if(edge<.5+.5*sin(gl_FragCoord.x*1.7)*sin(gl_FragCoord.y*1.7)-.02) discard;
  gl_FragColor=vec4(c*uPower,1.); }`,
}

export const dots = {
  vertex: `${pose} uniform float uEnergy,uFlow; attribute float aSeed; varying float vA;
void main(){ vec3 p=pose(position); float gap=step(.45,position.z)*step(abs(position.x),.42)*(1.-smoothstep(.045,.075,abs(position.y-lipY(position.x)+.012))); float fall=smoothstep(-.3,-.9,p.y); float t=fract(aSeed+uFlow*.1);
p+=normal*(.015+uEnergy*.1*fract(aSeed*7.)*t); p.y-=fall*t*1.3; p.xz*=1.+fall*t*.5;
vec4 mv=modelViewMatrix*vec4(p,1.); vA=mix(.45,1.-t,fall)*(.4+.6*fract(aSeed*13.))*(1.-gap); gl_PointSize=(1.2+fract(aSeed*3.)*1.8)*(9./-mv.z); gl_Position=projectionMatrix*mv; }`,
  fragment: `uniform vec3 uColor; uniform float uPower; varying float vA; void main(){ float d=length(gl_PointCoord-.5); gl_FragColor=vec4(uColor*1.4,smoothstep(.5,.1,d)*vA*.75*uPower); }`,
}

export const eye = {
  vertex: `attribute float aSide; varying vec2 vUv; varying float vSide; void main(){ vUv=uv*2.-1.; vSide=aSide; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
  fragment: `uniform vec3 uColor; uniform float uOpen,uPupil,uPower,uBrow,uSquint,uStare; uniform vec2 uLook; varying vec2 vUv; varying float vSide;
void main(){ vec2 p=vUv; float bow=1.-p.x*p.x; float base=bow*.62*uOpen;
  // The lids carry the feeling: the inner corner drops in anger, the outer one in sadness, and the lower lid rises in a smile.
  float inner=.5-.5*p.x*vSide;
  float top=base*(1.+.32*uStare)-bow*uOpen*(max(uBrow,0.)*.52*inner+max(-uBrow,0.)*.46*(1.-inner));
  float bottom=base*(1.+.22*uStare)*(1.-1.42*uSquint);
  float lid=min(top-p.y,p.y+bottom); float a=smoothstep(0.,.09,lid);
  // Asleep: a soft curved line where the lids meet.
  float shut=smoothstep(.35,.1,uOpen)*smoothstep(.075,.02,abs(p.y+.2*bow-.06))*smoothstep(.95,.7,abs(p.x));
  if(shut>.01 && uOpen<.35){ gl_FragColor=vec4(uColor*2.2*uPower,shut); return; }
  if(a<.01 || uOpen<.12) discard;
  vec2 q=p-uLook*vec2(.2,.12)-vec2(0.,.2*uSquint); float r=length(q*vec2(1.,1.15));
  float pupil=smoothstep(.0,.05,length(q*vec2(1./max(uPupil,.05),1.7))-.62);
  float iris=smoothstep(.75,.1,r); float spokes=.75+.25*sin(atan(q.y,q.x)*26.);
  vec3 c=uColor*(.35+iris*spokes*1.9)*mix(.03,1.,pupil)+vec3(1.)*smoothstep(.1,.02,length(q-vec2(-.2,.2)))*1.4;
  c+=uColor*smoothstep(.14,.0,lid)*1.3; c+=uColor*smoothstep(.55,1.,uSquint)*.9;
  gl_FragColor=vec4(c*uPower,a); }`,
}

/** Eyebrows of light. People read a face from these first. */
export const brow = {
  vertex: `attribute float aSide; uniform float uBrow,uLift; varying vec2 vUv;
void main(){ vUv=uv*2.-1.; vec3 p=position; float inner=-p.x*aSide/.3; p.y+=uLift*.09-uBrow*inner*.15-max(uBrow,0.)*.05; p.x-=aSide*max(uBrow,0.)*.04;
  gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.); }`,
  fragment: `uniform vec3 uColor; uniform float uPower,uOpen,uLift; varying vec2 vUv;
void main(){ float curve=(.34+.2*uLift)*(1.-vUv.x*vUv.x)-.2; float taper=(1.-vUv.x*vUv.x); float d=abs(vUv.y-curve);
  float a=smoothstep(.3*taper+.02,.08*taper,d)*smoothstep(0.,.25,taper); if(a<.01) discard;
  gl_FragColor=vec4(uColor*1.5*uPower,a*(.35+.6*uOpen)); }`,
}

export const floor = {
  vertex: `varying vec2 vP; void main(){ vP=position.xy; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
  fragment: `uniform vec3 uColor; uniform float uPower; varying vec2 vP;
float grid(vec2 p){ vec2 g=abs(fract(p-.5)-.5)/max(fwidth(p),1e-5); return 1.-min(min(g.x,g.y),1.); }
void main(){ float r=length(vP); float fade=exp(-r*.2)*smoothstep(1.3,2.4,r);
  float a=(grid(vP*1.1)*.34+grid(vP*.22)*.3)*fade+exp(-r*.85)*.3;
  gl_FragColor=vec4(uColor,a*uPower); }`,
}

export const beam = {
  vertex: `varying vec2 vUv; varying vec3 vN,vV; void main(){ vUv=uv; vN=normalize(normalMatrix*normal); vec4 mv=modelViewMatrix*vec4(position,1.); vV=normalize(-mv.xyz); gl_Position=projectionMatrix*mv; }`,
  fragment: `uniform vec3 uColor; uniform float uTime,uPower; varying vec2 vUv; varying vec3 vN,vV;
void main(){ float soft=pow(clamp(abs(dot(normalize(vN),normalize(vV))),0.,1.),1.6); float rays=.75+.25*sin(vUv.x*70.+uTime)*sin(vUv.x*31.-uTime*.7);
  gl_FragColor=vec4(uColor,(1.-vUv.y)*(1.-vUv.y)*soft*rays*.34*uPower); }`,
}

export const nose = { vertex: `void main(){ gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`, fragment: `uniform vec3 uColor; uniform float uPower; void main(){ gl_FragColor=vec4(uColor*.95*uPower,1.); }` }

/** Inside of the mouth. uPart: 0 fixed, 1 rides on the lower jaw (tongue, lower teeth), 2 the hollow, which deepens as it opens. */
export const mouth = {
  vertex: `${pose} uniform float uPart; varying vec3 vN,vP; void main(){ vec3 p=position; if(uPart>1.5){ float d=p.y+.42; if(d<0.) p.y=-.42+d*mix(.8,2.,uMouth); } else if(uPart>.5) p=jawTurn(p,1.); p.x*=1.+uWide*.1; vP=p; vN=normalize(normalMatrix*normal); gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.); }`,
  fragment: `uniform vec3 uColor,uTint; uniform float uPower,uLight; varying vec3 vN,vP; void main(){ float l=.55+.45*clamp(dot(normalize(vN),normalize(vec3(.1,.7,.7))),0.,1.); gl_FragColor=vec4(mix(uTint,uColor,.18)*l*uLight*uPower,1.); }`,
}
