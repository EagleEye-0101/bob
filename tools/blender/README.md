# Bob scene importer for Blender

`bob_import.py` opens a Bob scene in Blender with node materials that rebuild Bob's procedural
shaders, so wood, marble, brick, windows, metals and glass look the same as in Bob's own render
and stay editable. Tested with Blender 4.0 and 5.1.

## Install

Edit > Preferences > Add-ons > Install..., pick `tools/blender/bob_import.py`, then tick
"Import-Export: Bob scene importer". To open `.pipe` scripts directly, set "Bob binary" in the
add-on's preferences to your `bob` executable.

## Use

File > Import > Bob scene (.glb/.pipe), then pick either:

- a GLB written with `bob eval --scene --out scene.glb scene.pipe` (without `--scene` the GLB
  holds only the last part). Photo-texture paths are stored in the material extras, so a bare
  GLB still finds maps next to the file, or
- a `.pipe` script: the add-on runs `bob eval --scene --out` on it for you.

From a shell, without the UI:

```sh
blender --python tools/blender/bob_import.py -- scene.glb
blender --python tools/blender/bob_import.py -- scene.pipe --bob ~/.local/bin/bob
```

Add `-b` to run headless, and `--no-materials`, `--no-camera`, `--no-lights`, `--no-world` or
`--no-ground` to turn an option off. `--bake` writes colour, roughness and normal maps from the
rebuilt materials, which is what a glTF viewer needs when it cannot run Bob's shaders.
`--bake-size` sets the map resolution (default 1024).

## Save an editable file

Run a fresh background process with `--save` and a new path to import, pack
resources and save without including the default scene.

```sh
blender -b --factory-startup --python-exit-code 1 --python tools/blender/bob_import.py -- \
  scene.pipe --bob ~/.local/bin/bob --pivot base --save scene.blend
```

A Python interpreter with Blender's `bpy` module can also run
`python tools/blender/bob_import.py -- scene.glb --save scene.blend`.
Use an existing directory on a filesystem that supports hard links. The importer
saves to a temporary file there, then links the finished file to the requested
name. An existing file is never replaced, even if two conversions race.

## Part origins

Select **Part origins** in the import dialog or pass `--pivot` on the command line.

- **As exported** (`origin`, the default) keeps the original pivots.
- **Center** (`center`) lets each part rotate around the centre of its local bounding box.
- **Base** (`base`) places the origin at the centre of the box's lowest local Z face.
  For an upright part, setting its Z location to zero then rests it on the floor.

Moving an origin preserves world-space geometry and the mapping of rebuilt Bob materials.
Instances stay linked. Meshes with animation, shape keys, modifiers, constraints,
child objects or users outside the import keep their original origins.

## Options

- **Rebuild Bob materials** (on): rebuilds every material that has Bob's `extras` as a Principled
  BSDF tree (noise, Voronoi and white noise textures, math nodes, bump). Patterns are in the part's
  own space, centred on its bounding box, as in Bob, so they need no UVs and move with the object.
  The two colours sit in a node labelled "Bob colors"; the scale is in the "q = p * scale" node.
- **Use Bob camera** (on): makes Bob's camera the scene camera with the same vertical field of view
  and image size.
- **Import lights** (on) keeps Bob's power for point, spot and area lights in watts and sun
  strength in W/m². With the `.pipe`, a scalar `size` makes a square area light and
  `size=(width, height)` makes a rectangle. A list of positions in `at` gives each light
  the same dimensions.
- **Bob world** and **Bob ground** (on, need the `.pipe`): sets up Bob's gradient sky, HDRI or
  physical sky, and adds the ground plane Bob draws under the scene (500 m square).
- With the `.pipe` known, the add-on also copies Bob's render settings: image size, tonemap and
  exposure, bounces, the indirect clamp, and depth of field from `camera(aperture=, focus=)`.
- **Read a .pipe next to the .glb** (on): `scene.pipe` beside `scene.glb` fills in what the GLB
  leaves out.

## What comes from where

The GLB carries meshes, the base PBR values (colour, metallic, roughness, clearcoat, sheen,
transmission and IOR, emission and its strength), lights, the camera, and per material
`extras`: `bob_shader`, `bob_color`, `bob_color2`, `bob_scale`, and photo maps `bob_texture`,
`bob_rough_tex`, `bob_bump_tex`, `bob_tscale`. A material's name adds Bob's
preset extras (metal edge tint, brushed anisotropy, concrete and alpine bump). Photo maps
are looked up next to the `.glb` or `.pipe`. Bob stores Radiance `.hdr` maps in linear light.

Everything else is read from the `.pipe` source when the add-on knows it: `bump`, `wear`, `dirt`,
`plank`, `aniso`, `brush`, `rough_var`, `edge`, `lit`, `snow`, `round`, `depth`, area light sizes, point and spot radii,
sun angles, `world()`, `ground()` and `render()` (size, tonemap, exposure). Photo maps also come
from the `.pipe` when the GLB is older and has no texture extras. With a bare GLB the add-on
uses 1 m square area lights and omits bump, wear, dirt, world and ground. The hint reader
handles simple expressions without executing the script. If it cannot determine a light's
dimensions, it uses the GLB fallback.

## Bake texture maps

Bob shades procedural patterns and photo maps in world space, with no UVs. Other tools, and
Blender's own bake, expect image maps. Tick **Bake texture maps** in the import dialog, or pass
`--bake` (and optionally `--bake-size 1024`), to unwrap each mesh and bake colour, roughness and
normals to packed images, then replace the node tree with those maps. Baking needs Cycles.

The CPU-only `clearcoat_tex` mask is omitted from GLB and ignored by the importer.

## Run the importer tests

With the `bpy` Python package installed (tested with 4.5.18), run from the repository root
with `bob` on PATH or set `BOB` to the executable path.

```sh
python tools/blender/test_import.py -v
```

Without the package, run them inside Blender itself:

```sh
blender -b --factory-startup --python-exit-code 1 --python tools/blender/test_import.py -- -v
```

The tests run in disposable scenes, save and reopen real Blender files, and check
packed textures, part origins, light dimensions and power, the import operator and failure handling.

## Known limits

- Noise is Blender's Perlin noise, not Bob's value noise, so noise, marble veins, wood grain and
  Voronoi cells have the same scale, colours and character but a different layout.
- `ripple` water: Bob tilts the waves toward the viewer so reflections stretch into streaks; the
  add-on uses a fixed stretched noise bump, which reads as water but not the same streaks.
- `windows`: lit offices are a different random draw, and Bob's smooth glow for far facades is
  left to Blender's pixel filtering.
- `wear` uses the same smudge pattern and a fine grain bump; `dirt` uses Blender's Ambient
  Occlusion node (Cycles only), which is close to Bob's crevice ray but not the same.
- `alpine`: matches well, but the snow line needs `snow=` from the `.pipe`; without it the add-on
  uses Bob's default (35% up the part).
- Physical sky uses Blender's Nishita sky, with brightness scaled by eye; fog, haze and the
  city glow are only approximated, and `lens=` and `bloom=` are not reproduced.
- `brush="spun"` and `brush="sunburst"` use perpendicular anisotropy directions around z.
  Without a brush setting, Blender keeps the radial tangent even on flat faces, where Bob
  brushes along y. Blender's noise approximates the variation in gloss from `rough_var`.
- Glass: Bob tints light once on the way in, Blender on the way in and out, so the add-on uses the
  square root of the colour; water's `depth=` becomes a Volume Absorption node (Beer's law, as in
  Bob). Bob has no caustics through glass, Cycles does.
- Blender 4.0 has no ACES view: scenes with Bob's default `aces` tonemap get Filmic, which is a
  little flatter. `agx` scenes get Blender's AgX.
