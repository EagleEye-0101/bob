"""GLB export shares one material between parts with equal material values."""
import json
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")


class MaterialDedupe(unittest.TestCase):
    def export(self, source, *flags):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "scene.glb"
            result = subprocess.run([BOB, "eval", "--scene", *flags, "--out", path, "-"],
                                    input=source, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            raw = path.read_bytes()
        magic, version, length, json_length, kind = struct.unpack_from("<4sIII4s", raw)
        self.assertEqual((magic, version, length, kind), (b"glTF", 2, len(raw), b"JSON"))
        return json.loads(raw[20:20 + json_length])

    def primitive_materials(self, doc):
        return [[p["material"] for p in m["primitives"]] for m in doc["meshes"]]

    def test_identical_materials_share_one_gltf_material(self):
        doc = self.export("""
p1 = box(1,1,1) | mat("steel")
p2 = box(1,1,1, at=(2,0,0)) | mat("steel")
p3 = box(1,1,1, at=(4,0,0)) | mat("steel")
""")
        self.assertEqual(len(doc["materials"]), 1)
        self.assertEqual(doc["materials"][0]["name"], "steel")
        self.assertEqual(len(doc["meshes"]), 3)
        self.assertEqual(self.primitive_materials(doc), [[0], [0], [0]])

    def test_only_equal_materials_share(self):
        doc = self.export("""
p1 = box(1,1,1) | mat("steel")
p2 = box(1,1,1, at=(2,0,0)) | mat("steel")
p3 = box(1,1,1, at=(4,0,0)) | mat("steel", roughness=0.5)
p4 = box(1,1,1, at=(6,0,0)) | mat("aluminum")
""")
        self.assertEqual([m["name"] for m in doc["materials"]],
                         ["steel", "steel", "aluminum"])
        mats = [m[0] for m in self.primitive_materials(doc)]
        self.assertEqual(mats[0], mats[1])
        self.assertEqual(len(set(mats)), 3)
        self.assertNotEqual(mats[1], mats[2])
        self.assertNotEqual(mats[2], mats[3])

    def test_names_given_by_the_user_are_kept(self):
        doc = self.export("""
a = cube(1) | mat("red", color=(1,0,0))
b = cube(1, at=(2,0,0)) | mat("team_colour", color=(1,0,0))
c = cube(1, at=(4,0,0)) | mat("red", color=(1,0,0))
d = cube(1, at=(6,0,0)) | mat(color=(1,0,0))
e = cube(1, at=(8,0,0)) | mat(color=(1,0,0))
""")
        self.assertEqual([m["name"] for m in doc["materials"]], ["red", "team_colour", "default"])
        self.assertEqual(self.primitive_materials(doc), [[0], [1], [0], [2], [2]])

    def test_default_materials_share_and_honor_extensions(self):
        doc = self.export("""
p1 = box(1,1,1)
p2 = box(1,1,1, at=(2,0,0))
p3 = box(1,1,1, at=(4,0,0)) | mat("clear", clearcoat=0.5)
p4 = box(1,1,1, at=(6,0,0)) | mat("clear", clearcoat=0.5)
""")
        self.assertEqual(len(doc["materials"]), 2)
        mats = [m[0] for m in self.primitive_materials(doc)]
        self.assertEqual(mats[0], mats[1])
        self.assertEqual(mats[2], mats[3])
        self.assertNotEqual(mats[1], mats[2])
        clear = doc["materials"][mats[2]]
        self.assertIn("KHR_materials_clearcoat", clear["extensions"])
        self.assertIn("KHR_materials_clearcoat", doc["extensionsUsed"])


if __name__ == "__main__":
    unittest.main()
