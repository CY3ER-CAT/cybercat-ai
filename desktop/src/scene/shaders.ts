/**
 * Never let a shader output NaN: bloom spreads one bad pixel over the whole picture, which flashes black.
 * pow() of a negative number is NaN, and the dot product of two unit vectors can round to just above 1.
 */

/** Jaw and ear movement shared by the solid head and its point cloud. */
const pose = `uniform float uTime, uMouth, uEars;
vec3 pose(vec3 p){
  float jaw=smoothstep(-.36,-.5,p.y)*smoothstep(.2,.6,p.z); p.y-=jaw*uMouth*.2; p.z-=jaw*uMouth*.06;
  float ear=smoothstep(.72,1.4,p.y); float s=sign(p.x); p.x+=s*ear*uEars*.16; p.z+=ear*abs(uEars)*.12;
  return p; }`

export const head = {
  vertex: `${pose} varying vec3 vP,vN,vV;
void main(){ vec3 p=pose(position); vP=p; vN=normalize(normalMatrix*normal); vec4 mv=modelViewMatrix*vec4(p,1.); vV=normalize(-mv.xyz); gl_Position=projectionMatrix*mv; }`,
  fragment: `uniform vec3 uColor; uniform float uTime,uEnergy,uPower; varying vec3 vP,vN,vV;
float line(float v,float w){ float f=abs(fract(v)-.5); float a=fwidth(v); return 1.-smoothstep(w,w+a*1.4,f); }
void main(){
  vec3 n=normalize(vN); float f=1.-clamp(dot(n,normalize(vV)),0.,1.); float rim=pow(f,2.4);
  float key=max(dot(n,normalize(vec3(-.5,.75,.6))),0.); float side=pow(max(dot(n,normalize(vec3(.95,.05,.2))),0.),3.);
  float rows=line(vP.y*15.,.045)*.5+line(atan(vP.x,vP.z+.15)*9.,.03)*.3;
  vec3 base=uColor*(.035+key*.17)+vec3(.35,.2,1.)*side*.22;
  vec3 c=base+uColor*(rim*1.35+rows*(.16+rim*.5+uEnergy*.22));
  float ear=smoothstep(.85,1.3,vP.y)*smoothstep(.0,.16,vP.z+.05); c+=uColor*ear*.25;
  float edge=smoothstep(-.82,-.42,vP.y+sin(vP.x*14.+uTime)*.03);
  if(edge<.5+.5*sin(gl_FragCoord.x*1.7)*sin(gl_FragCoord.y*1.7)-.02) discard;
  gl_FragColor=vec4(c*uPower,1.); }`,
}

export const dots = {
  vertex: `${pose} uniform float uEnergy,uFlow; attribute float aSeed; varying float vA;
void main(){ vec3 p=pose(position); float fall=smoothstep(-.3,-.9,p.y); float t=fract(aSeed+uFlow*.1);
p+=normal*(.015+uEnergy*.1*fract(aSeed*7.)*t); p.y-=fall*t*1.3; p.xz*=1.+fall*t*.5;
vec4 mv=modelViewMatrix*vec4(p,1.); vA=mix(.45,1.-t,fall)*(.4+.6*fract(aSeed*13.)); gl_PointSize=(1.2+fract(aSeed*3.)*1.8)*(9./-mv.z); gl_Position=projectionMatrix*mv; }`,
  fragment: `uniform vec3 uColor; uniform float uPower; varying float vA; void main(){ float d=length(gl_PointCoord-.5); gl_FragColor=vec4(uColor*1.4,smoothstep(.5,.1,d)*vA*.75*uPower); }`,
}

export const eye = {
  vertex: `varying vec2 vUv; void main(){ vUv=uv*2.-1.; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
  fragment: `uniform vec3 uColor; uniform float uOpen,uPupil,uPower; uniform vec2 uLook; varying vec2 vUv;
void main(){ vec2 p=vUv; float lid=(1.-p.x*p.x)*.62*uOpen; float a=smoothstep(0.,.09,lid-abs(p.y)); if(a<.01) discard;
  vec2 q=p-uLook*vec2(.2,.12); float r=length(q*vec2(1.,1.15));
  float pupil=smoothstep(.0,.05,length(q*vec2(1./max(uPupil,.05),1.7))-.62);
  float iris=smoothstep(.75,.1,r); float spokes=.75+.25*sin(atan(q.y,q.x)*26.);
  vec3 c=uColor*(.35+iris*spokes*1.9)*mix(.03,1.,pupil)+vec3(1.)*smoothstep(.1,.02,length(q-vec2(-.2,.2)))*1.4;
  c+=uColor*smoothstep(.14,.0,lid-abs(p.y))*1.3; gl_FragColor=vec4(c*uPower,a); }`,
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

export const nose = { vertex: eye.vertex, fragment: `uniform vec3 uColor; uniform float uPower; void main(){ gl_FragColor=vec4(uColor*.95*uPower,1.); }` }
