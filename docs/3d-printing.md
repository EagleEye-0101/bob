# From Bob to a slicer

Bob can build and check mesh geometry, then export STL for a slicer. This guide
shows a small, reproducible handoff. It does not choose printer settings or
certify that a part will print successfully.

## Build and export

Save this as `coupon.pipe`:

```text
units("mm")
width = 30
depth = 20
thickness = 4
hole_diameter = 4
hole_spacing = 18

coupon = box(width, depth, thickness, z0=0)
  | cut(cyl(hole_diameter / 2, thickness, at=(-hole_spacing / 2, 0, 0)))
  | cut(cyl(hole_diameter / 2, thickness, at=(hole_spacing / 2, 0, 0)))
```

Check Bob's model report, then export the part as STL:

```sh
bob eval --json coupon.pipe
bob eval --out coupon.stl coupon.pipe
bob inspect coupon.stl
```

The intended envelope is 30 × 20 × 4 mm. The holes are 4 mm in diameter,
centred 18 mm apart. `units("mm")` is important: Bob defaults to metres.
Confirm that `--json` reports the expected dimensions (its compact report is
rounded, so use `--full` when checking exact bounds), that the mesh is
watertight, and that it has one component. Then confirm `bob inspect` reports
one connected shell.

When exporting through the batch form, first create the output directory:

```sh
mkdir -p out
bob eval --out-dir out --ext stl coupon.pipe
```

## Check it in your slicer

Open `coupon.stl` in the slicer you plan to use and confirm:

1. The imported size is 30 × 20 × 4 mm. STL does not store a unit, so the
   dimensions in Bob's report and the slicer's imported size must agree.
2. The coupon is flat on the build plate, both holes are open, and the slicer
   shows one connected object.
3. The preview shows the expected perimeters and solid top and bottom layers.
   Review thin features, overhangs, and supports in the slicer for the selected
   process.

This example has no printer profile, filament choice, support prescription, or
dispatch step. Choose those in the slicer for the actual printer and material.
A watertight mesh and a successful slice do not prove first-layer adhesion or
physical print quality.
