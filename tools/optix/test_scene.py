"""Scene reader tests. Requires Python, NumPy and Bob, no GPU or OptiX SDK."""

import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import bob_command
import bob_scene


class SceneTests(unittest.TestCase):
    def sample(self, script):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene test.pipe"
            original = script.encode("utf-8")
            path.write_bytes(original)
            try:
                return bob_scene.read_scene(path)
            finally:
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_z_up_geometry(self):
        scene = self.sample("""
_cut = cyl(.2, 5)
plate = box(3, 2, .5) | cut(_cut) | mat("aluminum", round=.01)
pin = cyl(.1, 1, at=(2,3,4)) | mat("steel")
""")
        self.assertEqual(set(scene["parts"]), {"plate", "pin"})
        self.assertFalse(scene["warnings"])
        ids = scene["ids"]
        self.assertEqual(ids.dtype, np.uint32)
        self.assertEqual(set(ids), {0, 1})
        for key in ("vertices", "normals"):
            array = scene[key]
            self.assertEqual(array.shape, (3 * len(ids), 3))
            self.assertEqual(array.dtype, np.float32)
            self.assertTrue(array.flags.c_contiguous)
        np.testing.assert_allclose(np.linalg.norm(scene["normals"], axis=1), 1, atol=1e-6)
        for i, mat in enumerate(scene["materials"]):
            name = {"aluminum": "plate", "steel": "pin"}[mat["name"]]
            part = scene["parts"][name]
            vertices = scene["vertices"].reshape(-1, 3, 3)[ids == i].astype(float)
            self.assertEqual(len(vertices), part["tris"])
            np.testing.assert_allclose(vertices.min(axis=(0, 1)), part["bbox_min"], atol=1e-6)
            np.testing.assert_allclose(vertices.max(axis=(0, 1)), part["bbox_max"], atol=1e-6)
            a, b, c = vertices.transpose(1, 0, 2)
            volume = (a * np.cross(b - a, c - a)).sum() / 6
            self.assertAlmostEqual(volume / part["volume"], 1, places=5)

    def test_instance_geometry(self):
        scene = self.sample("""
_part = box(1,2,3,at=(1,0,0)) | mat("steel")
inst(_part, at=[(2,3,4),(-2,6,1)], rot=[(0,0,0),(25,30,45)], scale=[(1,1,1),(2,1,3)])
""")
        self.assertEqual(scene["mesh_names"], ["part_0", "part_1"])
        self.assertEqual([m["name"] for m in scene["materials"]], ["steel", "steel"])
        for mid, name in enumerate(scene["mesh_names"]):
            mask = scene["ids"] == mid
            pts = scene["vertices"].reshape(-1, 3, 3)[mask]
            normals = scene["normals"].reshape(-1, 3, 3)[mask]
            part = scene["parts"][name]
            self.assertEqual(len(pts), part["tris"])
            np.testing.assert_allclose(pts.min(axis=(0, 1)), part["bbox_min"], atol=2e-6)
            np.testing.assert_allclose(pts.max(axis=(0, 1)), part["bbox_max"], atol=2e-6)
            a, b, c = pts.transpose(1, 0, 2)
            face = np.cross(b - a, c - a)
            face /= np.linalg.norm(face, axis=1, keepdims=True)
            np.testing.assert_allclose(normals[:, 0], face, atol=2e-6)

    def test_shared_triangle(self):
        # A sloped face distinguishes the normal matrix from the position matrix.
        binary = struct.pack("<18f", 0,0,0, 1,0,0, 0,1,1, *([0,-0.70710678,0.70710678] * 3))
        # Two padding bytes align the 32-bit view but are outside the 16-bit one.
        binary += struct.pack("<3H2x3I", 0,1,2, 2,0,1)
        matrix = [2,0,0,0, 0,3,0,0, 0,0,4,0, 1,2,3,1]
        doc = {
            "nodes": [{"mesh": 0, "name": "one"}, {"mesh": 0, "name": "two", "matrix": matrix},
                      {"mesh": 1, "name": "wide"}],
            "meshes": [{"name": name, "primitives": [
                {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": index, "material": 0}
            ]} for name, index in [("one", 2), ("wide", 3)]],
            "materials": [{}],
            "buffers": [{"byteLength": len(binary)}],
            "scenes": [{"nodes": [0, 1, 2]}], "scene": 0, "asset": {"version": "2.0"},
            "bufferViews": [{"buffer": 0, "byteOffset": offset, "byteLength": size}
                            for offset, size in [(0, 36), (36, 36), (72, 6), (80, 12)]],
            "accessors": [{"count": 3, "bufferView": i, "componentType": component,
                           "type": "VEC3" if i < 2 else "SCALAR"}
                          for i, component in enumerate((5126, 5126, 5123, 5125))],
        }
        data = json.dumps(doc).encode()
        data += b" " * (-len(data) % 4)
        header = struct.pack("<4s3I4s", b"glTF", 2, 28 + len(data) + len(binary), len(data), b"JSON")
        raw = header + data + struct.pack("<I4s", len(binary), b"BIN\0") + binary
        scene = {}
        bob_scene._geometry(raw, scene, {"two": 0.125}, [])
        self.assertEqual(scene["mesh_names"], ["one", "two", "wide"])
        self.assertEqual([m["round"] for m in scene["materials"]], [0, 0.125, 0])
        np.testing.assert_array_equal(scene["ids"], [0, 1, 2])
        np.testing.assert_allclose(scene["vertices"][3:6], [[1,-3,2], [3,-3,2], [1,-7,5]])
        np.testing.assert_allclose(scene["normals"][3:6], [[0,-0.6,-0.8]] * 3)
        np.testing.assert_array_equal(scene["vertices"][6:], [[0,-1,1], [0,0,0], [1,0,0]])

    def test_group_pivots_preserve_world_geometry(self):
        script = """
_crate = box(4,2,6,at=(1,0,0)) | mat("steel", round=.02)
inst(_crate, at=[(-10,0,3),(10,20,3)], rot=[(0,0,0),(25,30,45)], scale=[(1,1,1),(2,1,3)])
plate = box(40,30,2,at=(1,4,1)) | mat("aluminum")
tag = box(1,1,2,at=(50,4,1))
"""
        plain = self.sample(script)
        grouped = self.sample(script + """
group("assembly", ["plate"], pivot=(7,13,19))
group("assembly/rack/parts", ["crate"], pivot=(-11,17,23))
""")
        # The scene roots start with tag, but material IDs follow mesh node order.
        self.assertEqual(grouped["mesh_names"], ["crate_0", "crate_1", "plate", "tag"])
        self.assertEqual(grouped["materials"], plain["materials"])
        np.testing.assert_array_equal(grouped["ids"], plain["ids"])
        np.testing.assert_array_equal(grouped["normals"], plain["normals"])
        np.testing.assert_allclose(grouped["vertices"], plain["vertices"], atol=2e-6)

    def test_scene_without_meshes(self):
        # Bob 1.0.1 can omit both the nodes array and the BIN chunk.
        doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{}]}
        for camera in (False, True):
            if camera:
                doc["cameras"] = [{"type": "perspective", "perspective": {"yfov": 1, "znear": 0.1}}]
                doc["nodes"] = [{"camera": 0, "translation": [4, 2, -3]}]
                doc["scenes"][0]["nodes"] = [0]
            data = json.dumps(doc).encode()
            data += b" " * (-len(data) % 4)
            raw = struct.pack("<4s3I4s", b"glTF", 2, 20 + len(data), len(data), b"JSON") + data
            with self.subTest(camera=camera), self.assertRaisesRegex(ValueError, "No triangles to render"):
                bob_scene._geometry(raw, {}, {}, [])

    def test_invalid_group_hierarchy(self):
        root = {"children": [1], "translation": [1, 2, 3]}
        doc = {"scene": 0, "scenes": [{"nodes": [0]}], "nodes": [root, {"children": [0]}]}
        with self.assertRaisesRegex(ValueError, "hierarchy"):
            bob_scene._group_offsets(doc)
        root["translation"] = [1, 2]
        with self.assertRaisesRegex(ValueError, "translation"):
            bob_scene._group_offsets(doc)

    def test_dynamic_settings(self):
        scene = self.sample("""
# camera((99,99,99), (0,0,0))
def rig(d) = light("area", # expressions and trailing commas
    at=(d, 0, 3), power=10*d, size=sqrt(4)/10,
    look=(0,0,0),
)
x = 3; y = 4
shape = box(x,y,1)
    | mat("brass", round=sqrt(x*x+y*y)/100)
rig(1); rig(3)
sun((0,0,-1), strength=6)
camera((x,-y,2), (0,0,0), fov=20+y)
render(size=(100*x, floor(30*y)), ground=true, spp=24*3, tonemap=agx)
world(color=(0.2,0.3,0.4)); sky(top=(1,1,1))
print("not a probe # lamp()")
""")
        self.assertFalse(scene["warnings"])
        self.assertEqual([item["power"] for item in scene["lights"]], [10, 30, 6])
        self.assertEqual(scene["lights"][2]["kind"], "sun")
        self.assertEqual(scene["camera"], {"at": [3, -4, 2], "look": [0, 0, 0], "fov": 24})
        self.assertEqual(scene["materials"][0]["round"], 0.05)
        self.assertEqual(
            scene["render"], {"size": [300, 120], "ground": True, "spp": 72, "tonemap": "agx"}
        )
        self.assertEqual(scene["world"]["top"], [1, 1, 1])
        # Script colours are sRGB; the scene holds them in linear light.
        for got, srgb in zip(scene["world"]["bottom"], (0.2, 0.3, 0.4)):
            self.assertAlmostEqual(got, ((srgb + 0.055) / 1.055) ** 2.4)

    def test_fallback(self):
        # Simulate a script without the extensible log probes.
        with patch.object(bob_scene, "_instrument", lambda s: (s, "ignored", [])):
            scene = self.sample("""
c = cyl(1,1)
camera((1,-2,3),(1,-2,0),fov=37)
light("area",at=(2,3,4),look=(2,3,1),power=50,size=.2)
""")
        self.assertTrue(scene["warnings"])
        self.assertEqual(scene["camera"]["at"], [1, -2, 3])
        np.testing.assert_allclose(scene["camera"]["look"], [1, -2, 2], atol=1e-7)
        self.assertAlmostEqual(scene["camera"]["fov"], 37)
        self.assertAlmostEqual(scene["lights"][0]["power"], 50)
        np.testing.assert_allclose(scene["lights"][0]["dir"], [0, 0, -1], atol=1e-7)

    def test_shader_warning_and_errors(self):
        scene = self.sample('a=box(1,2,3) | mat("walnut")\nrender(size=100)')
        self.assertEqual(scene["render"]["size"], [100, 100])
        self.assertTrue(any("procedural" in w for w in scene["warnings"]))
        with self.assertRaisesRegex(ValueError, "No triangles"):
            self.sample("_hidden = box(1,2,3)")
        with self.assertRaisesRegex(ValueError, "unknown function"):
            self.sample("a = missing()\nrender(size=128)")

    def test_clearcoat_mask_warns_about_gpu_approximation(self):
        scene = self.sample('a=box(1,2,3) | mat(clearcoat_tex="coat.hdr")')
        self.assertIn("GPU material approximation for clearcoat_tex", scene["warnings"])

    def test_no_probe_name_collision(self):
        with self.assertRaisesRegex(ValueError, "built-in print"):
            self.sample("def print(a)=a\nc=box(1,2,3)\nrender(frames=3)")

    def test_probes_use_only_original_options(self):
        script = """
def rig(x)=light(power=2*x, at=(x,0,3), "area")
shape=box(1,1,1) | mat("brass", round=.03)
rig(2); rig(3)
sun(); ground()
camera((2,-3,4),(0,0,0),fov=32)
render(size=123, spp=5, # trailing comma
)
print("external:count",3*2); print("external:dir",(1,-2,3))
print("external:axis",x)
"""
        instrumented, _, _ = bob_scene._instrument(script)
        self.assertNotRegex(instrumented, r"\b_gpu\w*\s*=")
        log = []
        data = bob_scene.read_scene(None, source=script, log=log)
        self.assertEqual(data["render"], {"size": [123, 123], "spp": 5, "ground": True})
        self.assertEqual(data["materials"][0]["round"], 0.03)
        self.assertEqual([light["kind"] for light in data["lights"]], ["area", "area", "sun"])
        self.assertEqual([light["power"] for light in data["lights"]], [4, 6, 3])
        self.assertEqual(len(log), 3)
        self.assertEqual(
            bob_scene.probe_values(log, "external"), {"count": 6, "dir": [1, -2, 3], "axis": "x"}
        )
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            bob_scene.probe_values(log + log, "external")

    def test_explicit_executable_is_one_argument(self):
        binary = "/opt/Bob tools/a; b"
        with patch.dict(os.environ, BOB=binary), patch.object(bob_command, "_WINDOWS", True):
            self.assertEqual(bob_scene._bob_command(), ["wsl.exe", "--exec", binary])
            os.environ["BOB"] = "relative/path"
            with self.assertRaisesRegex(ValueError, "absolute"):
                bob_scene._bob_command()
        with (
            patch.dict(os.environ, BOB=binary),
            patch.object(bob_command, "_WINDOWS", False),
            patch("shutil.which", return_value=binary) as which,
        ):
            self.assertEqual(bob_scene._bob_command(), [os.path.abspath(binary)])
            which.assert_called_once_with(binary)

    def test_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("bob", 120)) as run:
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                self.sample("a=box(1,1,1)")
            self.assertGreater(run.call_args.kwargs["timeout"], 0)

    def test_bad_glb(self):
        with self.assertRaisesRegex(ValueError, "GLB header"):
            bob_scene._geometry(b"", {}, {}, [])
