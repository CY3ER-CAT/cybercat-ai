import { Canvas, useFrame } from '@react-three/fiber'
import { useMemo, useRef } from 'react'
import * as THREE from 'three'
import { type CoreState, coreState, useStore } from '../store'

const LOOK: Record<CoreState, { color: string; speed: number; pulse: number }> = {
  idle: { color: '#1fa8ff', speed: 0.25, pulse: 0.03 },
  listening: { color: '#27e0ff', speed: 0.4, pulse: 0.04 },
  thinking: { color: '#7d7bff', speed: 1.8, pulse: 0.05 },
  speaking: { color: '#52d9ff', speed: 0.7, pulse: 0.14 },
  working: { color: '#1fc4ff', speed: 1.2, pulse: 0.05 },
  approval: { color: '#ffb020', speed: 0.3, pulse: 0.1 },
  error: { color: '#ff3d57', speed: 0.1, pulse: 0.02 },
  offline: { color: '#4a5a68', speed: 0.03, pulse: 0 },
}

const vertex = `varying vec3 vN; varying vec3 vP; uniform float uTime; uniform float uAmp;
void main(){ vec3 p=position; float w=sin(p.x*4.+uTime*1.7)*sin(p.y*5.+uTime*1.3)*sin(p.z*4.5+uTime);
p+=normal*w*uAmp; vec4 mv=modelViewMatrix*vec4(p,1.); vN=normalize(normalMatrix*normal); vP=-mv.xyz; gl_Position=projectionMatrix*mv; }`
const fragment = `varying vec3 vN; varying vec3 vP; uniform vec3 uColor;
void main(){ float f=1.-max(dot(normalize(vN),normalize(vP)),0.); float rim=pow(f,2.2);
gl_FragColor=vec4(uColor*(.12+rim*1.5)+vec3(pow(1.-f,7.)*.75),.2+rim*.8+pow(1.-f,7.)*.6); }`

/** Segmented arcs, like machined reactor plates. */
function Ring({ radius, tube, parts, gap, material }: { radius: number; tube: number; parts: number; gap: number; material: THREE.Material }) {
  const arc = (Math.PI * 2) / parts
  return (
    <>
      {Array.from({ length: parts }, (_, i) => (
        <mesh key={i} rotation={[0, 0, i * arc]} material={material}>
          <torusGeometry args={[radius, tube, 6, Math.ceil(96 / parts), arc * (1 - gap)]} />
        </mesh>
      ))}
    </>
  )
}

function Core() {
  const rings = useRef<(THREE.Group | null)[]>([])
  const cloud = useRef<THREE.Points>(null)
  const core = useRef<THREE.Mesh>(null)
  const uniforms = useMemo(() => ({ uTime: { value: 0 }, uAmp: { value: 0.03 }, uColor: { value: new THREE.Color('#1fa8ff') } }), [])
  const line = useMemo(() => new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.85 }), [])
  const faint = useMemo(() => new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.28 }), [])
  const points = useMemo(() => {
    const data = new Float32Array(900 * 3)
    for (let i = 0; i < 900; i++) {
      const r = 2 + Math.pow(Math.random(), 2) * 2.2
      const a = Math.random() * Math.PI * 2
      const b = Math.acos(2 * Math.random() - 1)
      data.set([r * Math.sin(b) * Math.cos(a), r * Math.sin(b) * Math.sin(a) * 0.7, r * Math.cos(b)], i * 3)
    }
    return data
  }, [])
  const target = useMemo(() => new THREE.Color(), [])

  useFrame(({ clock }, delta) => {
    const state = useStore.getState()
    const look = LOOK[coreState(state)]
    const step = Math.min(delta, 0.05)
    const level = state.voice.microphone_active ? Math.min(state.level * 6, 0.5) : 0
    const blend = 1 - Math.exp(-step * 4)
    uniforms.uColor.value.lerp(target.set(look.color), blend)
    line.color.copy(uniforms.uColor.value)
    faint.color.copy(uniforms.uColor.value)
    uniforms.uTime.value += step * (1 + look.speed * 2)
    uniforms.uAmp.value += (0.02 + look.pulse + level - uniforms.uAmp.value) * blend
    core.current?.scale.setScalar(1 + Math.sin(clock.elapsedTime * 1.6) * look.pulse * 0.6 + level * 0.3)
    const turns = [0.5, -0.35, 0.9, -0.2]
    rings.current.forEach((ring, i) => ring && (ring.rotation.z += step * look.speed * turns[i]))
    if (cloud.current) cloud.current.rotation.y += step * (0.04 + look.speed * 0.08)
  })

  const set = (i: number) => (group: THREE.Group | null) => void (rings.current[i] = group)
  return (
    <group rotation={[-0.35, 0.25, 0]}>
      <mesh ref={core}>
        <icosahedronGeometry args={[0.85, 24]} />
        <shaderMaterial vertexShader={vertex} fragmentShader={fragment} uniforms={uniforms} transparent depthWrite={false} />
      </mesh>
      <group ref={set(0)}><Ring radius={1.22} tube={0.035} parts={3} gap={0.12} material={line} /></group>
      <group ref={set(1)}><Ring radius={1.42} tube={0.012} parts={36} gap={0.45} material={line} /></group>
      <group rotation={[1.15, 0.3, 0]}><group ref={set(2)}><Ring radius={1.7} tube={0.012} parts={2} gap={0.3} material={line} /></group></group>
      <group ref={set(3)}><Ring radius={1.95} tube={0.05} parts={10} gap={0.25} material={faint} /></group>
      <points ref={cloud}>
        <bufferGeometry><bufferAttribute attach="attributes-position" args={[points, 3]} /></bufferGeometry>
        <pointsMaterial size={0.018} color="#58b8ff" transparent opacity={0.6} depthWrite={false} blending={THREE.AdditiveBlending} />
      </points>
    </group>
  )
}

const LABEL: Record<CoreState, string> = {
  idle: 'Ready', listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking', working: 'Working',
  approval: 'Needs your approval', error: 'Stopped', offline: 'Offline',
}

export function Reactor({ className = '' }: { className?: string }) {
  const state = useStore(coreState)
  const motion = useStore((s) => s.settings.motion ?? 'full')
  const activity = useStore((s) => s.activity)
  const still = motion !== 'full' || matchMedia('(prefers-reduced-motion: reduce)').matches
  return (
    <div className={`relative ${className}`}>
      {still ? (
        <div className="absolute inset-0 grid place-items-center" aria-hidden>
          <div className="aspect-square h-3/5 rounded-full border-2" style={{ borderColor: LOOK[state].color, background: `radial-gradient(circle, ${LOOK[state].color}66, transparent 65%)` }} />
        </div>
      ) : (
        <Canvas aria-hidden style={{ position: 'absolute', inset: '0 0 28px 0', height: 'auto' }} camera={{ position: [0, 0, 5.6], fov: 45 }} dpr={[1, 1.75]} gl={{ antialias: true, alpha: true }}><Core /></Canvas>
      )}
      <p role="status" className="absolute inset-x-0 bottom-1 truncate px-4 text-center text-sm" style={{ color: LOOK[state].color }}>
        {state === 'working' && activity ? activity.action : LABEL[state]}
      </p>
    </div>
  )
}
