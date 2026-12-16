import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Bloom, EffectComposer, Vignette } from '@react-three/postprocessing'
import { Component, type ReactNode, useEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { COLORS, FACES, type Face, feeling, feltNow, type Mood } from '../mood'
import { type CoreState, coreState, type Mode, MODES, mouthNow, useStore } from '../store'
import { catHead } from './catGeometry'
import * as glsl from './shaders'

/** How the cat looks and behaves in each state. */
export const LOOK: Record<CoreState, { color: string; energy: number; spin: number; ears: number; pupil: number; power: number }> = {
  idle: { color: '#1d9bff', energy: 0.08, spin: 0.15, ears: 0, pupil: 0.24, power: 1 },
  listening: { color: '#1fe0ff', energy: 0.3, spin: 0.3, ears: -0.6, pupil: 0.85, power: 1.1 },
  thinking: { color: '#7a6bff', energy: 0.75, spin: 1.7, ears: 0.15, pupil: 0.2, power: 1.05 },
  speaking: { color: '#35c8ff', energy: 0.4, spin: 0.5, ears: 0, pupil: 0.32, power: 1.15 },
  working: { color: '#19d3c5', energy: 0.65, spin: 1.1, ears: 0.1, pupil: 0.3, power: 1.1 },
  approval: { color: '#ffab2e', energy: 0.35, spin: 0.25, ears: -0.4, pupil: 0.7, power: 1.1 },
  error: { color: '#1d9bff', energy: 0, spin: 0, ears: 0.35, pupil: 0.24, power: 0.5 }, // asleep
  offline: { color: '#57708a', energy: 0, spin: 0.02, ears: 0.7, pupil: 0.3, power: 0.45 },
}

/** Only states that need attention recolour the scene. Recolouring on every step of a reply looked like flashing. */
const steady = (state: CoreState): CoreState => (['approval', 'error', 'offline'].includes(state) ? state : 'idle')

/** Chief's chosen mode restyles the calm state; warnings always keep their own colour. */
const CHARACTER: Record<Mode, { spin: number; ears: number; pupil: number }> = {
  normal: { spin: 0.15, ears: 0, pupil: 0.24 }, hacker: { spin: 0.55, ears: -0.3, pupil: 0.12 }, monster: { spin: 0.9, ears: 0.8, pupil: 0.06 },
}
const styled = (state: CoreState) => {
  const mode = (useStore.getState().settings.mode ?? 'normal') as Mode
  return state === 'idle' ? { ...LOOK.idle, ...CHARACTER[mode], color: MODES[mode] } : LOOK[state]
}

/** What the cat does shows on its face; what it feels comes first. */
const DOING: Record<CoreState, Mood> = { idle: 'neutral', listening: 'curious', thinking: 'thinking', speaking: 'neutral', working: 'focused', approval: 'worried', error: 'neutral', offline: 'neutral' }
const CALM: Partial<Record<CoreState, Partial<Face>>> = { listening: { tilt: 0.07, lift: 0.35, wide: 0.12, pupil: 0.42, ears: -0.45 } } // always on, so only a hint of curiosity
function faceNow(): Face {
  const state = coreState(useStore.getState())
  if (state === 'error' || state === 'offline') return { ...FACES.neutral, smile: 0.3, ears: LOOK[state].ears }
  const felt = feltNow()
  return felt ? FACES[felt] : { ...FACES[DOING[state]], ...CALM[state] }
}

const pointer = { x: 0, y: 0 }
const damp = THREE.MathUtils.damp

type Uniforms = Record<'uTime' | 'uFlow' | 'uWide' | 'uMouth' | 'uEars' | 'uEnergy' | 'uPower' | 'uOpen' | 'uPupil' | 'uSmile' | 'uBrow' | 'uLift' | 'uSquint' | 'uStare' | 'uBlush', { value: number }> & { uColor: { value: THREE.Color }; uLook: { value: THREE.Vector2 } }

const glow = { transparent: true, depthWrite: false, blending: THREE.AdditiveBlending } as const

/** Built directly because R3F copies a `uniforms` prop, which would cut the materials off from live updates. */
function useShader(source: { vertex: string; fragment: string }, u: Uniforms, options: THREE.ShaderMaterialParameters = {}) {
  const material = useMemo(() => new THREE.ShaderMaterial({ vertexShader: source.vertex, fragmentShader: source.fragment, uniforms: u, ...options }), [source, u])
  useEffect(() => () => material.dispose(), [material])
  return material
}

function Cat({ u, animate }: { u: Uniforms; animate: boolean }) {
  const group = useRef<THREE.Group>(null)
  const solid = useMemo(() => catHead(56), [])
  const cloud = useMemo(() => {
    const geometry = catHead(22)
    const count = geometry.getAttribute('position').count
    geometry.setAttribute('aSeed', new THREE.BufferAttribute(Float32Array.from({ length: count }, Math.random), 1))
    return geometry
  }, [])
  const whiskers = useMemo(() => {
    const points: number[] = []
    for (const side of [-1, 1]) for (const [y, rise] of [[-0.24, 0.16], [-0.31, 0.0], [-0.38, -0.16]]) {
      const curve = new THREE.QuadraticBezierCurve3(new THREE.Vector3(side * 0.3, y, 0.93), new THREE.Vector3(side * 0.85, y + rise * 0.8, 1.05), new THREE.Vector3(side * 1.42, y + rise - 0.07, 0.72))
      const line = curve.getPoints(14)
      for (let i = 1; i < line.length; i++) points.push(...line[i - 1].toArray(), ...line[i].toArray())
    }
    return new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute(points, 3))
  }, [])
  useEffect(() => () => [solid, cloud, whiskers].forEach((g) => g.dispose()), [solid, cloud, whiskers])
  const whisker = useRef<THREE.LineBasicMaterial>(null)
  const skin = useShader(glsl.head, u)
  const sparks = useShader(glsl.dots, u, glow)
  const iris = useShader(glsl.eye, u, { transparent: true, depthWrite: false, side: THREE.DoubleSide })
  const nose = useShader(glsl.nose, u)
  const brow = useShader(glsl.brow, u, { ...glow, side: THREE.DoubleSide })
  const [eyes, brows] = useMemo(() => [[0.56, 0.56], [0.6, 0.26]].map(([w, h]) => [-1, 1].map((side) => {
    const plane = new THREE.PlaneGeometry(w, h, 12, 1)
    return plane.setAttribute('aSide', new THREE.Float32BufferAttribute(new Array(plane.getAttribute('position').count).fill(side), 1))
  })), [])
  useEffect(() => () => [...eyes, ...brows].forEach((g) => g.dispose()), [eyes, brows])

  useFrame((_, delta) => {
    const g = group.current!
    const t = u.uTime.value
    const asleep = useStore.getState().stopped
    const pose = faceNow()
    if (!animate) return void whisker.current?.color.copy(u.uColor.value)
    const look = asleep ? 0 : 1 // a sleeping cat ignores the mouse and lets its head hang
    g.rotation.y = damp(g.rotation.y, pointer.x * 0.5 * look + Math.sin(t * 0.35) * 0.07, 4, delta)
    g.rotation.x = damp(g.rotation.x, (asleep ? 0.2 : -pointer.y * 0.22 + pose.nod), 4, delta)
    g.rotation.z = damp(g.rotation.z, (asleep ? 0 : pose.tilt) + Math.sin(t * 0.5) * 0.025, 3, delta)
    g.position.y = Math.sin(t * 0.9) * 0.05
    whisker.current?.color.copy(u.uColor.value)
  })

  return (
    <group ref={group}>
      <mesh geometry={solid} material={skin} />
      {MOUTH.map((part, i) => <MouthPart key={i} part={part} u={u} />)}
      <points geometry={cloud} material={sparks} />
      {[-1, 1].map((side, i) => (
        <group key={side}>
          <mesh position={[side * 0.385, 0.1, 0.83]} rotation={[-0.06, side * 0.36, side * 0.2]} geometry={eyes[i]} material={iris} />
          <mesh position={[side * 0.385, 0.43, 0.8]} rotation={[-0.3, side * 0.36, side * 0.1]} geometry={brows[i]} material={brow} />
        </group>
      ))}
      <mesh position={[0, -0.16, 1.07]} rotation={[Math.PI * 0.9, 0, 0]} scale={[1.25, 0.8, 0.6]} material={nose}>
        <coneGeometry args={[0.07, 0.1, 3, 1]} />
      </mesh>
      <lineSegments geometry={whiskers}><lineBasicMaterial ref={whisker} transparent opacity={0.55} depthWrite={false} /></lineSegments>
    </group>
  )
}

type Part = { tint: string; light: number; jaw?: boolean; hollow?: boolean; side?: THREE.Side; build: () => THREE.BufferGeometry }
const ball = (x: number, y: number, z: number, sx: number, sy: number, sz: number) => () => new THREE.SphereGeometry(1, 32, 20).scale(sx, sy, sz).translate(x, y, z)
const fang = (x: number, y: number, z: number, r: number, h: number, up = false) => () => {
  const g = new THREE.ConeGeometry(r, h, 10)
  if (!up) g.rotateX(Math.PI)
  return g.translate(x, y, z)
}
const MOUTH: Part[] = [
  { tint: '#1a0410', light: 0.55, hollow: true, side: THREE.BackSide, build: ball(0, -0.42, 0.46, 0.3, 0.19, 0.38) },
  { tint: '#d8436a', light: 0.7, jaw: true, build: ball(0, -0.5, 0.56, 0.12, 0.022, 0.21) },
  ...[-1, 1].map((s): Part => ({ tint: '#ffffff', light: 1.1, build: fang(s * 0.115, -0.5, 0.79, 0.022, 0.1) })),
  ...[-0.06, -0.02, 0.02, 0.06].map((x): Part => ({ tint: '#ffffff', light: 0.8, build: fang(x, -0.47, 0.83, 0.014, 0.035) })),
  ...[-1, 1].map((s): Part => ({ tint: '#ffffff', light: 0.95, jaw: true, build: fang(s * 0.085, -0.475, 0.75, 0.016, 0.06, true) })),
]

function MouthPart({ part, u }: { part: Part; u: Uniforms }) {
  const geometry = useMemo(part.build, [part])
  const material = useMemo(() => new THREE.ShaderMaterial({
    vertexShader: glsl.mouth.vertex, fragmentShader: glsl.mouth.fragment, side: part.side ?? THREE.FrontSide,
    uniforms: { ...u, uPart: { value: part.hollow ? 2 : part.jaw ? 1 : 0 }, uTint: { value: new THREE.Color(part.tint) }, uLight: { value: part.light } },
  }), [part, u])
  useEffect(() => () => { geometry.dispose(); material.dispose() }, [geometry, material])
  return <mesh geometry={geometry} material={material} />
}

/** A ring of separate plates, like machined reactor parts. */
function Ring({ radius, width, parts, gap, depth = 0.03, material }: { radius: number; width: number; parts: number; gap: number; depth?: number; material: THREE.Material }) {
  const geometry = useMemo(() => {
    const arc = ((Math.PI * 2) / parts) * (1 - gap)
    const shape = new THREE.Shape()
    shape.absarc(0, 0, radius + width, 0, arc, false)
    shape.absarc(0, 0, radius, arc, 0, true)
    return new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: Math.ceil(90 / parts) + 2 })
  }, [radius, width, parts, gap, depth])
  useEffect(() => () => geometry.dispose(), [geometry])
  return <>{Array.from({ length: parts }, (_, i) => <mesh key={i} geometry={geometry} material={material} rotation={[0, 0, (i / parts) * Math.PI * 2]} />)}</>
}

function Machine({ u }: { u: Uniforms }) {
  const spin = useRef<(THREE.Group | null)[]>([])
  const bright = useMemo(() => new THREE.MeshBasicMaterial({ ...glow, opacity: 0.9, side: THREE.DoubleSide }), [])
  const mid = useMemo(() => new THREE.MeshBasicMaterial({ ...glow, opacity: 0.22, side: THREE.DoubleSide }), [])
  const metal = useMemo(() => new THREE.MeshStandardMaterial({ color: '#0d1a28', metalness: 0.9, roughness: 0.35 }), [])
  const dust = useMemo(() => {
    const data = new Float32Array(700 * 3)
    for (let i = 0; i < data.length; i += 3) data.set([(Math.random() - 0.5) * 15, Math.random() * 7 - 2, Math.random() * -9 + 3.5], i)
    return data
  }, [])
  const specks = useRef<THREE.Points>(null)
  const light = useRef<THREE.PointLight>(null)
  const beam = useShader(glsl.beam, u, { ...glow, side: THREE.DoubleSide })
  const ground = useShader(glsl.floor, u, glow)
  useFrame((_, delta) => {
    const look = styled(steady(coreState(useStore.getState())))
    for (const m of [bright, mid]) m.color.copy(u.uColor.value).multiplyScalar(u.uPower.value)
    light.current?.color.copy(u.uColor.value)
    const turns = [0.5, -0.3, 0.8, -0.55, 0.25]
    spin.current.forEach((g, i) => g && (g.rotation.z += Math.min(delta, 0.05) * look.spin * turns[i]))
    if (specks.current) specks.current.rotation.y = Math.sin(u.uTime.value * 0.04) * 0.2
  })
  const ref = (i: number) => (g: THREE.Group | null) => void (spin.current[i] = g)
  const flat: [number, number, number] = [-Math.PI / 2, 0, 0]
  return (
    <>
      <ambientLight intensity={0.5} /><directionalLight position={[-3, 5, 4]} intensity={1.5} color="#bfe2ff" /><pointLight ref={light} position={[0, -1.2, 0.5]} intensity={14} distance={7} />
      {/* Halo behind the head */}
      <group position={[0, 0.15, -1.1]}>
        <group ref={ref(0)}><Ring radius={1.72} width={0.03} parts={3} gap={0.14} material={bright} /></group>
        <group ref={ref(1)}><Ring radius={1.85} width={0.05} parts={60} gap={0.6} material={mid} /></group>
        <group ref={ref(2)}><Ring radius={2.0} width={0.08} parts={7} gap={0.3} material={mid} /></group>
      </group>
      {/* Projector the hologram stands on */}
      <group position={[0, -1.62, 0]}>
        <mesh position={[0, -0.12, 0]} material={metal}><cylinderGeometry args={[1.32, 1.55, 0.18, 64]} /></mesh>
        <mesh position={[0, 0, 0]} material={metal}><cylinderGeometry args={[0.98, 1.16, 0.1, 64]} /></mesh>
        <group rotation={flat} position={[0, 0.07, 0]}>
          <group ref={ref(3)}><Ring radius={0.78} width={0.04} parts={4} gap={0.16} material={bright} /></group>
          <group ref={ref(4)}><Ring radius={1.2} width={0.05} parts={24} gap={0.4} material={mid} /></group>
        </group>
        <group rotation={flat} position={[0, -0.14, 0]}><Ring radius={1.57} width={0.02} parts={1} gap={0.001} material={bright} /></group>
        <mesh position={[0, 1.0, 0]} material={beam}><cylinderGeometry args={[1.5, 0.75, 1.9, 64, 1, true]} /></mesh>
        <mesh rotation={flat} position={[0, -0.22, 0]} material={ground}><planeGeometry args={[44, 44]} /></mesh>
      </group>
      <points ref={specks}><bufferGeometry><bufferAttribute attach="attributes-position" args={[dust, 3]} /></bufferGeometry><pointsMaterial size={0.022} color="#5ab4ff" opacity={0.5} {...glow} /></points>
    </>
  )
}

/** Where the camera sits for each layout. */
export type View = 'home' | 'panel' | 'compact'
const SHOT: Record<View, { x: number; y: number; z: number; aim: number }> = {
  home: { x: 0, y: 0.5, z: 8.5, aim: -0.14 },
  panel: { x: 2.35, y: 0.35, z: 8.6, aim: -0.1 },
  compact: { x: 0, y: 0.45, z: 5.4, aim: -0.35 },
}

function Director({ u, view, animate }: { u: Uniforms; view: View; animate: boolean }) {
  const { camera, size, invalidate } = useThree()
  const target = useMemo(() => new THREE.Color(), [])
  const aim = useRef(new THREE.Vector3(SHOT[view].x, SHOT[view].aim, 0))
  const state = useStore((s) => `${steady(coreState(s))} ${s.settings.mode}`)

  useEffect(() => {
    if (!animate) return void invalidate()
    // About 30 pictures a second, fewer while an answer is being worked out, and nothing at all when hidden.
    let frame = 0
    let last = 0
    const loop = (now: number) => {
      const busy = useStore.getState().busy
      if (now - last >= (busy ? 45 : 30)) { last = now; invalidate() }
      frame = requestAnimationFrame(loop)
    }
    frame = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(frame)
  }, [animate, invalidate, state, view, size])

  useFrame((_, raw) => {
    const s = useStore.getState()
    const actual = coreState(s)
    const current = steady(actual)
    const look = styled(current)
    const sleepy = actual === 'error' || actual === 'offline'
    const slit = CHARACTER[(s.settings.mode ?? 'normal') as Mode].pupil / CHARACTER.normal.pupil // each mode keeps its own eyes
    const delta = animate ? Math.min(raw, 0.05) : 100 // still mode jumps straight to the final pose
    if (animate) u.uTime.value += delta
    const tint = current === 'idle' ? (feltNow() === 'angry' ? feeling.color ?? COLORS.red : feeling.color) : null // asleep and warnings keep their own colour
    u.uColor.value.lerp(target.set(tint ?? look.color), 1 - Math.exp(-delta * 2))
    u.uEnergy.value = damp(u.uEnergy.value, look.energy, 2.5, delta)
    if (animate) u.uFlow.value += delta * 0.25
    u.uPower.value = damp(u.uPower.value, look.power, 3, delta)
    const face = faceNow()
    const talking = s.voice.speaking // words shape the mouth; otherwise the feeling may hold it open
    const [open, shape] = animate && talking ? mouthNow() : [face.open, face.round]
    u.uMouth.value = damp(u.uMouth.value, open, open > u.uMouth.value ? 34 : 24, delta) // opens faster than it closes
    u.uWide.value = damp(u.uWide.value, shape * Math.min(1, open * 2), 18, delta)
    u.uEars.value = damp(u.uEars.value, face.ears, 3, delta)
    u.uPupil.value = damp(u.uPupil.value, face.pupil * slit, 5, delta)
    for (const [name, to, speed] of [['uSmile', face.smile, 6], ['uBrow', face.brow, 7], ['uLift', face.lift, 7], ['uSquint', face.squint, 7], ['uStare', face.wide, 9], ['uBlush', face.blush, 3]] as const) u[name].value = damp(u[name].value, to, speed, delta)
    const own = sleepy ? 0 : Math.min(1, Math.hypot(...face.gaze)) // looking away in thought wins over watching the mouse
    u.uLook.value.set(damp(u.uLook.value.x, pointer.x * (1 - own) + face.gaze[0], 8, delta), damp(u.uLook.value.y, pointer.y * (1 - own) + face.gaze[1], 8, delta))
    u.uOpen.value = damp(u.uOpen.value, current === 'offline' ? 0.25 : current === 'error' ? 0.05 : 1, animate ? 5 : 30, delta)

    const shot = SHOT[view]
    // Narrow windows need more distance to fit the head.
    const fit = Math.max(1, 1.25 / (size.width / size.height))
    const z = shot.z * (view === 'panel' ? 1 : fit)
    camera.position.set(damp(camera.position.x, shot.x + pointer.x * 0.35, 3, delta), damp(camera.position.y, shot.y + pointer.y * 0.18, 3, delta), damp(camera.position.z, z, 3, delta))
    aim.current.set(damp(aim.current.x, shot.x, 3, delta), damp(aim.current.y, shot.aim, 3, delta), 0)
    camera.lookAt(aim.current)
  })
  return null
}

class Safe extends Component<{ children: ReactNode; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError = () => ({ failed: true })
  render = () => (this.state.failed ? this.props.fallback : this.props.children)
}

function FlatCat() {
  const state = useStore(coreState)
  return (
    <svg viewBox="0 0 1024 1024" className="absolute top-[10%] left-1/2 h-[42%] -translate-x-1/2" fill="none" stroke={styled(state).color} strokeLinejoin="round" strokeLinecap="round" aria-hidden>
      <path strokeWidth="26" d="M300 250l110 110h204l110-110v300c0 130-95 220-212 220S300 680 300 550z" /><path strokeWidth="22" d="M405 520h70M549 520h70" /><path strokeWidth="20" d="M478 630l34 28 34-28" />
    </svg>
  )
}

export function Scene({ view }: { view: View }) {
  const motion = useStore((s) => s.settings.motion ?? 'full')
  const animate = motion === 'full' && !matchMedia('(prefers-reduced-motion: reduce)').matches
  const u = useMemo<Uniforms>(() => ({
    uTime: { value: 1 }, uFlow: { value: 1 }, uMouth: { value: 0 }, uWide: { value: 0 }, uEars: { value: 0 }, uEnergy: { value: 0 }, uPower: { value: 0 }, uOpen: { value: 0 }, uPupil: { value: 0.4 }, uSmile: { value: 0.2 }, uBrow: { value: 0 }, uLift: { value: 0 }, uSquint: { value: 0 }, uStare: { value: 0 }, uBlush: { value: 0 },
    uColor: { value: new THREE.Color('#1d9bff') }, uLook: { value: new THREE.Vector2() },
  }), [])
  useEffect(() => {
    if (!animate) return
    const move = (e: PointerEvent) => { pointer.x = (e.clientX / innerWidth) * 2 - 1; pointer.y = 1 - (e.clientY / innerHeight) * 2 }
    addEventListener('pointermove', move)
    return () => { removeEventListener('pointermove', move); pointer.x = pointer.y = 0 }
  }, [animate])
  return (
    <div className="pointer-events-none absolute inset-0" aria-hidden>
      {motion === 'low' ? <FlatCat /> : (
        <Safe fallback={<FlatCat />}>
          <Canvas frameloop="demand" dpr={[1, 1.5]} camera={{ position: [0, 0.4, 11], fov: 38 }} gl={{ antialias: false, powerPreference: 'high-performance' }}>
            <color attach="background" args={['#02050b']} /><fog attach="fog" args={['#02050b', 9, 20]} />
            <Director u={u} view={view} animate={animate} /><Cat u={u} animate={animate} /><Machine u={u} />
            <EffectComposer multisampling={4}><Bloom intensity={0.75} luminanceThreshold={0.28} luminanceSmoothing={0.4} mipmapBlur radius={0.7} /><Vignette offset={0.25} darkness={0.75} /></EffectComposer>
          </Canvas>
        </Safe>
      )}
    </div>
  )
}
