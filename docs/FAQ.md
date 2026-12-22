# FAQ

Short answers about Bob. The language is `bob spec` (`bob spec all` for every topic). Setup
lives in the [README](../README.md) and the [MCP notes](../tools/mcp/README.md).

## How do I install Bob and connect it to Claude, Codex, Cursor, or an MCP client?

Paste this to a coding agent with a shell (Claude Code, Codex, Cursor, or similar):

```
Install Bob from github.com/bndrwe/bob by running its installer: tools/install.sh on Linux or
macOS, tools/install.ps1 in PowerShell on Windows. Then run `bob spec` to learn the language.
```

Or install it yourself:

```sh
# Linux or macOS
curl -fsSL https://raw.githubusercontent.com/bndrwe/bob/main/tools/install.sh | sh
```

```powershell
# Windows
irm https://raw.githubusercontent.com/bndrwe/bob/main/tools/install.ps1 | iex
```

The installers put `bob` in `~/.local/bin` (`%USERPROFILE%\.local\bin` on Windows), save
`skills/bob/SKILL.md` as a Claude Code skill, and drop `bob-mcp.py` next to `bob`. They print
the Claude Code MCP line; they do not edit any client's config.

Claude Code:

```sh
claude mcp add -s user bob -- python3 ~/.local/bin/bob-mcp.py
```

On Windows: `claude mcp add -s user bob -- py -3 %USERPROFILE%\.local\bin\bob-mcp.py`.

Claude Desktop, Cursor, and other MCP apps use the same `mcpServers` block. Full paths are
required. Details: [tools/mcp/README.md](../tools/mcp/README.md).

Codex and other shell agents can run `bob` directly. After install, `bob spec` is the language
and `bob eval --json scene.pipe` is the check.

## Can Bob make video and animation?

Yes. `render(frames=48, fps=24)` reruns the script for every frame with `t` (seconds), `frame`,
`frames` and `fps` set, so `| rot(0, 0, 90 * t)` spins a part and
`camera((5*sin(radians(a)), -5*cos(radians(a)), 2), (0,0,1))` can orbit.

- `--render f.png` with more than one frame writes `f_0000.png`, `f_0001.png`, …
- `--render clip.gif` writes a looping GIF
- `--render clip.y4m` writes a Y4M video (`ffmpeg -i clip.y4m clip.mp4`)

`--out` still exports frame 0. Each frame is a full render; try `--preview --frames 4` first.
`bob spec anim` is the short reference. [examples/animation.pipe](../examples/animation.pipe)
swings a pendulum while the camera circles.

## Does Bob have rigging and joints?

`group("arm/hand", ["hand"], pivot=(x,y,z))` names a hierarchy and puts each group's origin on a
joint. A `--scene` GLB then has parent nodes (`hero` > `spine` > `shoulder_l` > `elbow_l`) so an
arm turns at the shoulder in Blender or three.js. [examples/character.pipe](../examples/character.pipe)
is built that way: one part per bone, groups nested on the joints.

Bob has named hierarchies and joint pivots. It has no skeletons, armatures, skin weights or
skinned deformation. Turning a node moves that node's parts as rigid pieces.

## Can Bob make organic shapes, characters, and faces?

Yes, as polygon meshes. Useful tools:

- `spline`, `bezier` and `resample` for smooth paths
- `loft` through cross-sections, `sweep` of a 2D profile along a 3D path, `tube` with a radius list
- `revolve` of an `(r, z)` outline, `sheet` for cloth or leaves
- `deform(bend|twist|taper|curve|lattice)` and `subsurf` to smooth a coarse cage
- `join` to keep overlapping pieces as one part without a boolean

Characters in the examples are built from those parts: tubes and spheres for limbs, a revolved
or lofted torso, an icosphere or assembled skull for the head, spheres for eyes.
[examples/character.pipe](../examples/character.pipe) is low-poly;
[examples/character_real.pipe](../examples/character_real.pipe) is a lofted vinyl-toy figure with
skin subsurface scattering. There is no sculpt brush, no blend-shape face rig, and no dedicated
face topology.

## Does Bob run on Windows and macOS?

The release program is a 64-bit Linux binary. Its compiler targets x86-64 Linux.

- **Linux x86-64:** runs natively.
- **Windows:** the PowerShell installer puts Bob in WSL, so `bob` works from PowerShell, cmd and
  Git Bash.
- **macOS:** the installer runs the Linux binary in Docker (Docker Desktop, OrbStack or Colima).
  On Apple Silicon it uses QEMU inside Docker, because Docker's default Rosetta emulation gives
  wrong bevels and hangs on cuts ([#34](https://github.com/bndrwe/bob/issues/34)). If you set up
  Docker yourself, turn off "Use Rosetta".
- **Apple Silicon without Docker, or with `BOB_NATIVE=1`:** the installer builds the experimental
  [Metal](../tools/metal/README.md) version from source. That build needs Rust and Xcode's
  Command Line Tools and is unproved. A separate experimental
  [native CPU build](../tools/macos/README.md) also exists; the installer does not use it.

## What are the system requirements?

- One static Linux x86-64 binary, 1,105,600 bytes, no shared libraries and no extra data files.
- Modeling is light. On Bob's published benchmark set (4-core machine) peak memory
  was 1.88 MB on average, and 1.1–4.7 MB per part.
- The release renderer is a CPU path tracer. It uses every core by default (`render(threads=)`
  overrides that, up to 256). A 1280×720 still takes from a few seconds to a couple of minutes,
  depending on the scene and the machine. Image size is at most 8,192×4,096 pixels in all.
- The repo does not publish a minimum RAM or OS version. Modeling fits on a small Linux machine;
  a large render needs RAM for the image, the BVH and the mesh.
- macOS and Windows need Docker or WSL as above. The MCP server needs Python 3.8 or newer
  (standard library only).

## How do triangle count and level of detail work?

`segs` is the tessellation of round shapes. Cylinders, cones, spheres, tori and `revolve` default
to `segs=32`; `tube` defaults to 12; `loft` to 24. Spheres and tori also take `rings=`. Higher
`segs` means more faces. Low-poly work often uses `segs=6..10` and `icosphere(r, 1)`.

`smooth(angle=35)` changes shading: edges sharper than `angle` stay creased. It does not add
triangles. `flat()` turns smoothing off. `subsurf(levels)` is the operation that densifies a
mesh; each level quadruples the faces. `icosphere(r, subdiv)` does the same for a sphere.

`bob eval --json` reports `faces` (polygon count) for every part. `--full` adds `verts`, `tris`
and `surface_area`. The text report prints `V=` (vertices) and `F=` (faces). `bob inspect` on an
STL counts triangles, because STL stores triangles.

## Can Bob import `.blend` files? What about OBJ and STL?

`load("file.obj")` and `load("file.stl")` read those meshes. `import()` is the same call.
`yup=true` rotates a Y-up file into Bob's Z-up space.

`.blend` is not a mesh format Bob reads. `load("file.blend")` stops with
`unsupported mesh format`. The same applies to GLB, 3MF and STEP. An optional
[STEP inspector](STEP_INSPECTION.md) can list solids in a STEP file; it does not import the
file into Bob.

To bring a Blender scene into Bob, export OBJ or STL from Blender and `load()` that. To open
Bob's work in Blender, export GLB (File > Import > glTF) or use
[Bob's add-on](../tools/blender/README.md).

## Which export formats does Bob write? What is missing?

`--out file.glb`, `--out file.stl` and `--out file.obj`. GLB carries PBR materials; a `--scene`
GLB also carries lights and the camera. STL is for 3D printing. OBJ is the plain mesh.

`--out` writes the last part. `--scene` writes every part.

Bob does not write FBX, STEP or 3MF, and it does not write UV maps. Photo textures are
projected in world space, so Bob's own renders need no UVs; other tools get the base colour
unless you rebuild the shaders with the Blender add-on.

## How do I check manifold or watertight meshes and geometry quality?

Every `bob eval` already checks each part. The text line looks like:

```
- plate: V=136 F=196 WT=ok NM=0 B=0 g=1 vol=2.886 bbox=[-2.00,-1.00,-0.20]..[2.00,1.00,0.20]
```

- `WT=ok` means watertight (closed). `WT=NO` means a leak.
- `NM` is non-manifold edges, `B` is boundary (open) edges.
- `g` is genus: holes through the solid (a mug handle is 1).
- `vol` and `bbox` are volume and size.

`--json` always includes `watertight`, `volume` and the bounding box. A leaky part also gets
`boundary_edges`, `non_manifold_edges` and `open_at` (a point on the first bad edge). Warnings
name likely mistakes: a cut that misses, pieces left apart, parts that almost touch, a dropped
material.

`bob inspect part.stl` (or `.obj`) runs the same checks on an existing mesh. Bob has no
wireframe viewport; the numbers above are the geometry report. `--preview --render` is the
quick picture.

## Can one part have more than one material?

A part has one material. `a | add(b)` keeps `a`'s material and warns that `b`'s was lost.
`mat(faces=)` is not supported; the material covers the whole part.

Keep differently coloured pieces as separate parts:

```
body = box(1, 1, 1) | mat("steel")
cap  = cyl(0.4, 0.2, z0=1) | mat("gold")
```

Then `--scene --out scene.glb` writes both. `join()` also keeps the first mesh's material.

## What is missing compared with Blender?

Bob models, lights, path-traces and exports from a script. It is not a replacement for
Blender's editor. From the README Limits, and from the language:

- The release binary renders on the CPU. Experimental GPU builds cover a subset of scenes:
  [Metal on Apple Silicon](../tools/metal/README.md) and
  [CUDA/OptiX](../tools/optix/README.md).
- Linux binary; macOS and Windows use Docker or WSL. Apple Silicon Rosetta is wrong for Bob.
- Not all of Sculta: no `nurbs`, `unwrap`, `remesh`, `decimate`, `bisect` or a separate `pivot`
  operation (`group()` takes `pivot=`).
- Import is OBJ and STL. GLB, 3MF and STEP import are not implemented.
- One material per part.
- The denoiser is simple and can blotch fine surface variation; OIDN in Blender is likely
  better for final frames.
- No UV unwrap, no FBX/STEP/3MF export, no skeleton or skin weights, no interactive viewport.

Open Bob's GLB in Blender when you need those tools. The add-on rebuilds Bob's procedural
shaders, camera, lights, sky and ground.
