import type { Vec3 } from "./ir.js";

export type Quat = [number, number, number, number];
type Mat3 = [
  number, number, number,
  number, number, number,
  number, number, number,
];

/** Converts Sculta Z-up vector [x, y, z] into glTF/Three.js Y-up [x, z, -y]. */
export function zUpToYUp(v: Vec3): Vec3 {
  return [v[0], v[2], -v[1]];
}

/** Inverse of zUpToYUp: converts Y-up [X, Y, Z] back to Z-up [X, -Z, Y]. */
export function yUpToZUp(v: Vec3): Vec3 {
  return [v[0], -v[2], v[1]];
}

/** Builds extrinsic XYZ rotation matrix (degrees) in Z-up space. */
export function eulerDegToMat3(deg: Vec3): Mat3 {
  const rad = Math.PI / 180;
  const rx = deg[0] * rad;
  const ry = deg[1] * rad;
  const rz = deg[2] * rad;

  const cx = Math.cos(rx), sx = Math.sin(rx);
  const cy = Math.cos(ry), sy = Math.sin(ry);
  const cz = Math.cos(rz), sz = Math.sin(rz);

  return [
    cy * cz, cz * sx * sy - cx * sz, cx * cz * sy + sx * sz,
    cy * sz, cx * cz + sx * sy * sz, cx * sy * sz - cz * sx,
    -sy,     cy * sx,                cx * cy,
  ];
}

function mulMat3(a: Mat3, b: Mat3): Mat3 {
  const out = new Array<number>(9) as Mat3;
  for (let r = 0; r < 3; r++) {
    for (let c = 0; c < 3; c++) {
      out[r * 3 + c] =
        a[r * 3 + 0] * b[0 * 3 + c] +
        a[r * 3 + 1] * b[1 * 3 + c] +
        a[r * 3 + 2] * b[2 * 3 + c];
    }
  }
  return out;
}

export function applyMat3(m: Mat3, v: Vec3): Vec3 {
  return [
    m[0] * v[0] + m[1] * v[1] + m[2] * v[2],
    m[3] * v[0] + m[4] * v[1] + m[5] * v[2],
    m[6] * v[0] + m[7] * v[1] + m[8] * v[2],
  ];
}

const M_ZUP_TO_YUP: Mat3 = [
  1, 0, 0,
  0, 0, 1,
  0, -1, 0,
];

const M_ZUP_TO_YUP_INV: Mat3 = [
  1, 0, 0,
  0, 0, -1,
  0, 1, 0,
];

/** Converts Z-up XYZ Euler degrees into a Y-up unit quaternion [x, y, z, w]. */
export function zUpEulerToYUpQuat(deg: Vec3): Quat {
  const rZ = eulerDegToMat3(deg);
  const rY = mulMat3(M_ZUP_TO_YUP, mulMat3(rZ, M_ZUP_TO_YUP_INV));
  return mat3ToQuat(rY);
}

/** Transforms a part-local Z-up point into assembly-world Y-up coordinates. */
export function transformLocalZUpToWorldYUp(
  local: Vec3,
  positionZUp: Vec3,
  rotationDegZUp: Vec3,
): Vec3 {
  const rotated = applyMat3(eulerDegToMat3(rotationDegZUp), local);
  return zUpToYUp([
    positionZUp[0] + rotated[0],
    positionZUp[1] + rotated[1],
    positionZUp[2] + rotated[2],
  ]);
}

function mat3ToQuat(m: Mat3): Quat {
  const trace = m[0] + m[4] + m[8];
  let x = 0, y = 0, z = 0, w = 1;
  if (trace > 0) {
    const s = Math.sqrt(trace + 1.0) * 2;
    w = 0.25 * s;
    x = (m[7] - m[5]) / s;
    y = (m[2] - m[6]) / s;
    z = (m[3] - m[1]) / s;
  } else if (m[0] > m[4] && m[0] > m[8]) {
    const s = Math.sqrt(1.0 + m[0] - m[4] - m[8]) * 2;
    w = (m[7] - m[5]) / s;
    x = 0.25 * s;
    y = (m[1] + m[3]) / s;
    z = (m[2] + m[6]) / s;
  } else if (m[4] > m[8]) {
    const s = Math.sqrt(1.0 + m[4] - m[0] - m[8]) * 2;
    w = (m[2] - m[6]) / s;
    x = (m[1] + m[3]) / s;
    y = 0.25 * s;
    z = (m[5] + m[7]) / s;
  } else {
    const s = Math.sqrt(1.0 + m[8] - m[0] - m[4]) * 2;
    w = (m[3] - m[1]) / s;
    x = (m[2] + m[6]) / s;
    y = (m[5] + m[7]) / s;
    z = 0.25 * s;
  }
  const len = Math.hypot(x, y, z, w) || 1;
  return [x / len, y / len, z / len, w / len];
}

/** Converts sRGB hex color (#rrggbb) to linear RGBA for glTF baseColorFactor. */
export function hexToLinearRgba(hex: string): [number, number, number, number] {
  const clean = hex.replace("#", "");
  const r = parseInt(clean.slice(0, 2), 16) / 255;
  const g = parseInt(clean.slice(2, 4), 16) / 255;
  const b = parseInt(clean.slice(4, 6), 16) / 255;
  const toLinear = (c: number) =>
    c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  return [toLinear(r), toLinear(g), toLinear(b), 1];
}
