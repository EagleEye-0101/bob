# Trees, characters, water and game assets

- Game-ready GLB: one part per material or moving piece, named as the engine should see it. Model
  a repeated piece once at the origin, bottom on z=0, and place it with `inst` (copies `name_0`,
  `name_1`, ...). `group("level/walls", ["wall", "door"])` builds the node tree (a name takes its
  inst copies); `pivot=(x,y,z)` puts the group's origin on a hinge or joint. Low poly: `segs=6..10`,
  `icosphere(r, 1)`, `flat()`.
- Trees: limbs are `tube(path, [r0, r1], segs=8)` on `resample(spline([a, mid, b], 4), 6)`. A
  recursive `def limbs(p, ..., d) = [tube(...)] + [m for c in kids(...) for m in limbs(..., d - 1)]
  if d > 0 else []` grows them; `join(limbs(...))` keeps them as one part without booleans (fast,
  overlaps fine). A twin `def tips(...)` gives the branch ends for `inst(_leaf, at=...)`; vary
  angles and sizes with `rand(i, seed=)`. Stylised: stacked `cone`s (pine), `icosphere` blobs.
- Characters: `def` joint points with a side `s` (1 or -1), limbs `tube([a, b], [r0, r1])` plus a
  sphere at the joint, torso `revolve` scaled flat, head an `icosphere`. About 7.5 heads tall,
  hips at half height. Nest groups on the joints: hero > spine > shoulder_l > elbow_l.
- Water: `sheet(rows=[[(x, y, wave(x, y)) for x in xs] for y in ys], t=0.02) | smooth() |
  mat("water")`, `wave` a sum of 2 or 3 sines in different directions; rings with `wrap_u=true`
  make a round pond. Put a dark bed below and let the bank overlap the edge.
- No slices or dicts: `[xs[i] for i in range(0, len(xs), 2)]`, lists join with `+`.
  See `examples/tree.pipe`, `character.pipe`, `pond.pipe` and `game_kit.pipe`.
- Realistic renders: texture every large surface (`def bark(m) = mat(m, texture=, rough_tex=,
  bump_tex=, tscale=)`; generate the maps in examples/textures first: bark, plaster, flagstone,
  rock, pebbles with `python3 examples/textures/make_textures.py`, grass, wood and brick with
  `bash examples/textures/fetch.sh`), give
  smooth height maps a big `bump=` (10 to 30), split leaves and grass into 2 or 3 parts in
  slightly different colours, light with `world(physical=)` and a low sun, and keep the camera low.
  Water: sink `mat("water", depth=, shader="ripple")` a little into its bed. A cut box must clear
  the solid on every side, or a thin lid is left over.
- Motion (`render(frames=)` reruns the script with `t`): waves as travelling sines with
  `omega = sqrt(9.81 * k)`; wind as sway that grows and lags toward the twigs, a phase offset
  per limb from `rand(id)`, plus fast leaf flutter. See the `*_real.pipe` examples.
