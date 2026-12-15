import * as THREE from 'three'

/** Distance helpers for sculpting. Negative means inside the shape. */
type V = [number, number, number]
const ball = (x: number, y: number, z: number, c: V, r: V) => {
  const k = Math.hypot((x - c[0]) / r[0], (y - c[1]) / r[1], (z - c[2]) / r[2])
  return (k - 1) * Math.min(r[0], r[1], r[2])
}
const cone = (x: number, y: number, z: number, a: V, b: V, ra: number, rb: number, flat: number) => {
  const d: V = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
  const t = Math.min(1, Math.max(0, ((x - a[0]) * d[0] + (y - a[1]) * d[1] + (z - a[2]) * d[2]) / (d[0] ** 2 + d[1] ** 2 + d[2] ** 2)))
  return Math.hypot(x - a[0] - d[0] * t, y - a[1] - d[1] * t, (z - a[2] - d[2] * t) * flat) - (ra + (rb - ra) * t)
}
const join = (a: number, b: number, k: number) => {
  const h = Math.max(k - Math.abs(a - b), 0) / k
  return Math.min(a, b) - h * h * k * 0.25
}
const carve = (a: number, b: number, k: number) => -join(-a, b, k)

/** A cat's head: skull, cheeks, brow, muzzle, chin and hollow ears. Symmetric, so only x >= 0 is described. */
export function catDistance(px: number, y: number, z: number): number {
  const x = Math.abs(px)
  let d = ball(x, y, z, [0, 0.05, -0.05], [0.98, 0.84, 0.86])
  d = join(d, ball(x, y, z, [0.5, -0.27, 0.22], [0.46, 0.38, 0.46]), 0.3)
  d = join(d, cone(x, y, z, [0, 0.3, 0.66], [0, -0.14, 0.94], 0.2, 0.13, 1), 0.28)
  d = join(d, ball(x, y, z, [0.15, -0.31, 0.83], [0.23, 0.17, 0.2]), 0.12)
  d = join(d, ball(x, y, z, [0, -0.52, 0.66], [0.22, 0.14, 0.2]), 0.16)
  d = carve(d, ball(x, y, z, [0.39, 0.1, 1.0], [0.25, 0.17, 0.24]), 0.16)
  d = join(d, cone(x, y, z, [0.52, 0.52, -0.08], [0.84, 1.42, -0.1], 0.4, 0.02, 1.7), 0.16)
  d = carve(d, cone(x, y, z, [0.55, 0.62, 0.2], [0.8, 1.26, 0.04], 0.25, 0.01, 1.5), 0.06)
  return d
}

/** Wraps a sphere onto the sculpture by marching inwards along each direction. */
export function catHead(detail: number): THREE.BufferGeometry {
  const geometry = new THREE.IcosahedronGeometry(1, detail)
  const position = geometry.getAttribute('position')
  const normal = geometry.getAttribute('normal')
  const p = new THREE.Vector3()
  for (let i = 0; i < position.count; i++) {
    p.fromBufferAttribute(position, i).normalize()
    // Pull samples toward the ears and face, where the detail is.
    p.y += 0.16 * Math.max(0, p.y) * Math.abs(p.x)
    p.normalize()
    let r = 1.9
    for (let step = 0; step < 60; step++) {
      const d = catDistance(p.x * r, p.y * r, p.z * r)
      if (d < 0.002) break
      r -= d * 0.6
      if (r < 0.3) break
    }
    p.multiplyScalar(r)
    position.setXYZ(i, p.x, p.y, p.z)
    const e = 0.012
    const n = new THREE.Vector3(
      catDistance(p.x + e, p.y, p.z) - catDistance(p.x - e, p.y, p.z),
      catDistance(p.x, p.y + e, p.z) - catDistance(p.x, p.y - e, p.z),
      catDistance(p.x, p.y, p.z + e) - catDistance(p.x, p.y, p.z - e),
    ).normalize()
    normal.setXYZ(i, n.x, n.y, n.z)
  }
  geometry.computeBoundingSphere()
  return geometry
}
