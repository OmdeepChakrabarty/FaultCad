# Sculta-Pipe Extended Reference

Load this file only when you need primitives or selectors beyond the inline primer in `SKILL.md`.

## Primitives (Z-up, `mm` after `units("mm")`)
- `box(sx, sy, sz, at=, z0=)` — rectangular prism centered at origin unless `at`/`z0` given.
- `cyl(r, h, segs=32, axis=z, at=, z0=)` — cylinder of radius `r` and height `h`.
- `cone(r0, r1, h)` — tapered frustum (`r1=0` for cone).
- `pipe(ro, ri, h)` — hollow cylinder (`ro > ri`).
- `sphere(r)`, `torus(R, r)` — spherical / toroidal solids.
- `revolve([(r, z), ...], segs=32)` — lathe profile around Z axis.
- `extrude2d([(x, y), ...], z0, z1, holes=)` — watertight 2D polygon extrusion.
- `gear(teeth, module=1.0, h=1.0, pressure_angle=20, bore=0)` — involute spur gear (tooth 0 on `+X`; meshing pair center distance `module * (z1 + z2) / 2`).
- `loft([(z, [(x, y), ...]), ...])`, `sweep(profile2d, path3d)`.

## Pipe Operators & Selectors
- Booleans: `add(b, at=)`, `cut(b, at=)`, `intersect(b)`.
- Transforms: `move(x, y, z)`, `rot(rx, ry, rz)`, `scale(sx, sy, sz)`, `mirror(x|y|z)`, `align_z0(z)`.
- Patterns: `array(n, step)`, `radial(n, r=, axis=z)`.
- Topology: `bevel(edges, w, segs=1)`, `shell(t, open_top=true)`, `extrude(faces, d)`, `inset(faces, amt, depth=0)`.
- Edge selectors: `vertical`, `horizontal`, `top_rim`, `bottom_rim`, `outer_rim`, `sharp`, `sharp:<deg>`, `all`.
- Face selectors: `top`, `bottom`, `front`, `back`, `left`, `right`, `sides`, `all`.
