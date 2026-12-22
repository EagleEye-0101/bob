"""Exercise the importer in fresh Blender processes using the bpy Python package."""
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bob_import  # noqa: E402
import bpy
from mathutils import Vector

IMPORTER = Path(__file__).resolve().with_name("bob_import.py")
SCRIPT = """panel = box(4, 2, 6, at=(5, -3, 7)) | mat("wood", color=(0.4,0.2,0.1), texture="grain.png")
pin = cyl(0.25, 2, at=(-2,0,0))
light("point", at=(0,-2,5), power=80)
camera((9,-12,10),(1,0,5), fov=45)
render(size=(720,480), ground=false)
"""


class BlenderOrigins(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_shared_mesh_keeps_world_vertices(self):
        mesh = bpy.data.meshes.new("triangle")
        mesh.from_pydata([(1, 2, 3), (5, 2, 3), (1, 4, 5)], [], [(0, 1, 2)])
        parts = [bpy.data.objects.new(name, mesh) for name in ("first", "second")]
        for part in parts:
            bpy.context.scene.collection.objects.link(part)
        parts[1].location = (7, 8, 9)
        parts[1].rotation_euler = (0.3, 0.5, 1)
        parts[1].scale = (2, 1, 0.5)
        bpy.context.view_layer.update()

        def positions():
            return [part.matrix_world @ v.co for part in parts for v in part.data.vertices]

        before = positions()
        # An instance outside the import must prevent edits to the shared mesh.
        self.assertFalse(bob_import.place_origins(parts[:1], "base"))
        bob_import.place_origins(parts, "base")
        self.assertEqual(tuple(parts[0].location), (3, 3, 3))
        self.assertEqual(parts[0].data, parts[1].data)
        for old, new in zip(before, positions()):
            self.assertLess((old - new).length, 1e-5)

    def test_skip_animated_parts_and_parents(self):
        bpy.ops.mesh.primitive_cube_add()
        part = bpy.context.object
        child = bpy.data.objects.new("child", None)
        bpy.context.scene.collection.objects.link(child)
        child.parent = part
        self.assertFalse(bob_import.place_origins([part, child], "base"))
        child.parent = None
        part.keyframe_insert(data_path="location", frame=1)
        self.assertFalse(bob_import.place_origins([part], "base"))
        self.assertEqual(tuple(part.location), (0, 0, 0))


class MaterialExtras(unittest.TestCase):
    def test_photo_maps_from_glb_extras(self):
        info = bob_import.material_info({
            "name": "oak",
            "extras": {
                "bob_texture": "oak.hdr",
                "bob_rough_tex": "oak_rough.hdr",
                "bob_bump_tex": "oak_bump.hdr",
                "bob_tscale": 2.4,
            },
        })
        self.assertEqual(info["texture"], "oak.hdr")
        self.assertEqual(info["rough_tex"], "oak_rough.hdr")
        self.assertEqual(info["bump_tex"], "oak_bump.hdr")
        self.assertEqual(info["tscale"], 2.4)


class PipeComments(unittest.TestCase):
    def read(self, text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "scene.pipe"
        path.write_text(text, encoding="utf-8")
        return bob_import.read_pipe(path)

    def test_inline_comment_after_string_keeps_hints(self):
        hints = self.read('panel = box(1, 1, 1) | mat("wood", bump=0.2) # rounded\n')
        self.assertEqual(hints["mats"]["panel"], {"bump": 0.2, "_preset": "wood"})

    def test_hash_inside_string_is_not_a_comment(self):
        hints = self.read('panel = box(1, 1, 1) | mat("wood", texture="a#b.png") # note\n')
        self.assertEqual(hints["mats"]["panel"]["texture"], "a#b.png")

    def test_unclosed_quote_does_not_hide_later_hints(self):
        hints = self.read("""
light("area", at=(0, 0, 4),
      size=(3, 1))
bad = mat("unfinished)
light("point", radius=0.3); render(ground=false)
""")
        self.assertEqual(len(hints["lights"]), 2)
        self.assertEqual(hints["lights"][0]["size"], (3, 1))
        self.assertEqual(hints["lights"][1]["radius"], 0.3)
        self.assertFalse(hints["render"]["ground"])


class BlenderExport(unittest.TestCase):
    def setUp(self):
        bob = shutil.which(os.environ.get("BOB", "bob"))
        self.assertIsNotNone(bob, "Set BOB to a Bob executable")
        self.bob = Path(bob).resolve()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / "test scene.pipe"
        self.source.write_text(SCRIPT, encoding="utf-8")
        self.output = self.folder / "saved scene.blend"

    def convert(self, source, *options, error=None):
        # Inside the Blender app sys.executable lacks bpy, so run the importer through Blender itself.
        run = [bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1", "--python"] \
            if bpy.app.binary_path else [sys.executable]
        cmd = [*run, IMPORTER, "--", source, "--save", self.output, *options]
        result = subprocess.run(cmd, cwd=self.folder, capture_output=True, text=True, timeout=150, check=False)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr + result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def reopen(self):
        self.assertIn("FINISHED", bpy.ops.wm.open_mainfile(filepath=str(self.output), load_ui=False))
        scene = bpy.context.scene
        self.assertEqual({o.name for o in scene.objects if o.type == "MESH"}, {"panel", "pin"})
        panel = scene.objects["panel"]
        points = [panel.matrix_world @ v.co for v in panel.data.vertices]
        self.assertEqual(len({tuple(round(x, 5) for x in v) for v in points}), 8)
        for axis, (low, high) in enumerate(((3, 7), (-4, -2), (4, 10))):
            self.assertAlmostEqual(min(v[axis] for v in points), low, places=5)
            self.assertAlmostEqual(max(v[axis] for v in points), high, places=5)
        return scene, panel

    def test_import_operator(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bob_import.register()
        self.addCleanup(bob_import.unregister)
        status = bpy.ops.import_scene.bob(filepath=str(self.source), bob_binary=str(self.bob),
                                         pivot="center", import_lights=False)
        self.assertIn("FINISHED", status)
        scene = bpy.context.scene
        self.assertLess((scene.objects["panel"].location - Vector((5, -3, 7))).length, 1e-5)
        self.assertIsNotNone(scene.camera)
        self.assertFalse(any(o.type == "LIGHT" for o in scene.objects))

    def test_pipe_with_packed_texture(self):
        image = bpy.data.images.new("grain", width=4, height=4)
        image.filepath_raw = str(self.folder / "grain.png")
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        self.convert(self.source, "--bob", self.bob, "--pivot", "base")
        self.source.unlink()
        (self.folder / "grain.png").unlink()
        scene, panel = self.reopen()
        self.assertLess((panel.location - Vector((5, -3, 4))).length, 1e-5)
        self.assertIsNotNone(scene.camera)
        self.assertEqual((scene.render.resolution_x, scene.render.resolution_y), (720, 480))
        self.assertEqual(len([o for o in scene.objects if o.type == "LIGHT"]), 1)
        nodes = panel.data.materials[0].node_tree.nodes
        self.assertTrue(any(n.label == "Bob material" for n in nodes))
        projection = next(n for n in nodes if n.label == "world / tscale")
        offset = projection.inputs[0].links[0].from_node
        self.assertEqual(offset.operation, "ADD")
        self.assertLess((Vector(offset.inputs[1].default_value) - panel.location).length, 1e-5)
        photo, = [n.image for n in nodes if n.type == "TEX_IMAGE"]
        self.assertTrue(photo.packed_file)
        self.assertEqual(tuple(photo.size), (4, 4))

    def test_brush_direction_and_roughness_variation(self):
        self.source.write_text("""
panel = box(4,2,6,at=(5,-3,7)) | mat("steel", aniso=0.9, brush="spun")
pin = cyl(0.25,2,at=(-2,0,0)) | mat("brass", aniso=0.8, brush="sunburst", rough_var=0.5)
render(ground=false)
""", encoding="utf-8")
        self.convert(self.source, "--bob", self.bob)
        scene, panel = self.reopen()
        for ob, rotation in ((panel, 0.25), (scene.objects["pin"], 0.0)):
            nodes = ob.active_material.node_tree.nodes
            bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
            self.assertTrue(bsdf.inputs["Tangent"].is_linked)
            self.assertEqual(bsdf.inputs["Anisotropic Rotation"].default_value, rotation)
            if ob != panel:
                rough = bsdf.inputs["Roughness"].links[0].from_node
                self.assertEqual(rough.operation, "MULTIPLY_ADD")
                self.assertAlmostEqual(rough.inputs[1].default_value, 0.15)

    def test_rectangular_lights(self):
        self.source.write_text(SCRIPT + """
w = 3; lamp(kind="area", at=[(0,-2,5), (1,-2,5)],
            size=(w, w/4), power=120, color=(1,0,0))
light("area", size=2)
light("area", size=(4,0))
""", encoding="utf-8")
        self.convert(self.source, "--bob", self.bob)
        scene, _ = self.reopen()
        for i in (1, 2):
            light = scene.objects[f"light_{i}"].data
            self.assertEqual((light.type, light.shape), ("AREA", "RECTANGLE"))
            self.assertEqual((light.size, light.size_y), (3, 0.75))
            self.assertAlmostEqual(light.energy, 120, places=3)
            self.assertEqual(tuple(light.color), (1, 0, 0))
        for i, size in ((3, 2), (4, 4)):
            light = scene.objects[f"light_{i}"].data
            self.assertEqual((light.shape, light.size), ("SQUARE", size))

    def test_computed_light_settings(self):
        self.source.write_text(SCRIPT + """
def side() = 7
w = side()
light("area", at=[(i,0,3) for i in range(3)], size=2)
key = light("area", size=5)
light("area", size=w)
""", encoding="utf-8")
        self.convert(self.source, "--bob", self.bob)
        scene, _ = self.reopen()
        # The GLB gives the placement count. A user function's result is unknown to the reader.
        sizes = [scene.objects[f"light_{i}"].data.size for i in range(1, 6)]
        self.assertEqual(sizes, [2, 2, 2, 5, 1])

    def test_light_order(self):
        # Blender sorts light_10 before light_2. Settings follow Bob's export order.
        self.source.write_text(SCRIPT + "".join(
            f'light("area", size={i})\n' for i in range(1, 12)) + """
light(at=[(0,1,2), (2,1,2)], radius=0.25)
light("spot", radius=0.75)
sun(angle=3)
light("sun", radius=5)
light("directional", radius=7)
world(sun=(1,1,1), sun_size=8)
""", encoding="utf-8")
        glb = self.source.with_suffix(".glb")
        subprocess.run([self.bob, "eval", "--scene", "--out", glb, self.source],
                       check=True, capture_output=True, timeout=30)
        self.convert(glb)
        scene, _ = self.reopen()
        lights = [scene.objects[f"light_{i}"].data for i in range(19)]
        self.assertAlmostEqual(lights[0].shadow_soft_size, 0.1)
        self.assertEqual([light.size for light in lights[1:12]], list(range(1, 12)))
        self.assertEqual([light.shadow_soft_size for light in lights[12:15]], [0.25, 0.25, 0.75])
        for light, angle in zip(lights[15:], (3, 5, 7, 8)):
            self.assertAlmostEqual(light.angle, math.radians(angle))

    def test_lights_from_function_do_not_add_studio_rig(self):
        self.source.write_text("panel = box(1)\ndef rig() = light('point')\nrig()\n", encoding="utf-8")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bob_import.import_bob(bpy.context, str(self.source), bob_binary=str(self.bob))
        lights = [o.data.type for o in bpy.context.scene.objects if o.type == "LIGHT"]
        self.assertEqual(lights, ["POINT"])

    def test_bare_glb_light_defaults(self):
        self.source.write_text(SCRIPT + 'light("area", size=(3, 1))\n', encoding="utf-8")
        glb = self.folder / "direct.glb"
        subprocess.run([self.bob, "eval", "--scene", "--out", glb, self.source],
                       check=True, capture_output=True, timeout=30)
        self.convert(glb)
        scene, _ = self.reopen()
        light = scene.objects["light_1"].data
        self.assertEqual((light.type, light.shape, light.size), ("AREA", "SQUARE", 1))

    def test_glb_origins_and_import_options(self):
        glb = self.folder / "direct.glb"
        subprocess.run([self.bob, "eval", "--scene", "--out", glb, self.source],
                       check=True, capture_output=True, timeout=30)
        for pivot, position in (([], (0, 0, 0)), (["--pivot", "center"], (5, -3, 7))):
            with self.subTest(pivot=pivot):
                self.output = self.folder / ("center.blend" if pivot else "origin.blend")
                self.convert(glb, *pivot, "--no-camera", "--no-lights", "--no-ground")
                scene, panel = self.reopen()
                self.assertLess((panel.location - Vector(position)).length, 1e-5)
                self.assertFalse(any(o.type in {"CAMERA", "LIGHT"} for o in scene.objects))

    def test_refuse_overwrite_and_invalid_input(self):
        self.output.write_bytes(b"existing file")
        self.convert(self.source, "--bob", self.bob, error="Choose a new")
        self.assertEqual(self.output.read_bytes(), b"existing file")
        # Simulate a destination created after argument validation.
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with self.assertRaisesRegex(RuntimeError, "Output already exists"):
            bob_import.save_scene(str(self.output))
        self.assertEqual(self.output.read_bytes(), b"existing file")
        self.assertEqual(set(self.folder.iterdir()), {self.source, self.output})
        self.output = self.folder / "invalid.blend"
        self.convert(self.source, "--pivot", "corner", error="invalid choice")
        self.assertFalse(self.output.exists())
        self.source.write_text("broken = box(", encoding="utf-8")
        self.convert(self.source, "--bob", self.bob, error="bob eval failed")
        self.assertFalse(self.output.exists())
        self.output = self.folder / "wrong.extension"
        self.convert(self.source, "--bob", self.bob, error="Choose a new")
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    # Under `blender -b --python test_import.py -- -v` only the arguments after "--" are ours.
    unittest.main(argv=[sys.argv[0], *(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])])
