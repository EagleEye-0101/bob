"""GLB export pivots: pivot(...) sets node origins without moving world geometry."""
import json
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

from check_glb import check


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")


class PivotExport(unittest.TestCase):
    def export(self, source, *flags):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "scene.glb"
            result = subprocess.run([BOB, "eval", *flags, "--out", path, "-"], input=source,
                                    text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(check(str(path))[0], [])
            raw = path.read_bytes()
        magic, version, length, json_length, kind = struct.unpack_from("<4sIII4s", raw)
        self.assertEqual((magic, version, length, kind), (b"glTF", 2, len(raw), b"JSON"))
        return json.loads(raw[20:20 + json_length])

    @staticmethod
    def node(doc, name):
        return next(n for n in doc["nodes"] if n.get("name") == name)

    @staticmethod
    def translation(node):
        return node.get("translation", [0.0, 0.0, 0.0])

    @staticmethod
    def local_bounds(doc, node):
        mesh = doc["meshes"][node["mesh"]]
        acc = doc["accessors"][mesh["primitives"][0]["attributes"]["POSITION"]]
        return acc["min"], acc["max"]

    def world_bounds(self, doc, name):
        node = self.node(doc, name)
        t = self.translation(node)
        lo, hi = self.local_bounds(doc, node)
        return [lo[i] + t[i] for i in range(3)], [hi[i] + t[i] for i in range(3)]

    def test_default_export_keeps_world_space_vertices_and_no_translation(self):
        doc = self.export("crate = box(2,1,0.5) | move(3,4,5)\n", "--scene")
        node = self.node(doc, "crate")
        self.assertNotIn("translation", node)
        self.assertEqual(self.local_bounds(doc, node),
                         ([2.0, 4.75, -4.5], [4.0, 5.25, -3.5]))

    def test_scene_pivot_base_sets_bottom_center_origin_without_moving_part(self):
        doc = self.export('pivot("base")\ncrate = box(2,1,0.5) | move(3,4,5)\n', "--scene")
        node = self.node(doc, "crate")
        self.assertEqual(self.translation(node), [3.0, 4.75, -4.0])
        lo, hi = self.local_bounds(doc, node)
        self.assertAlmostEqual(lo[1], 0.0, places=5)
        self.assertEqual(self.world_bounds(doc, "crate"),
                         ([2.0, 4.75, -4.5], [4.0, 5.25, -3.5]))

    def test_part_pivot_overrides_scene_default_and_point_is_a_hinge(self):
        doc = self.export("""
pivot("center")
door = box(1,0.05,2) | move(0.5,0,1) | pivot((0,0,0))
lamp = sphere(0.2) | move(0,0,3) | pivot("base")
crate = box(1,1,1) | move(5,0,0)
""", "--scene")
        self.assertEqual(self.translation(self.node(doc, "door")), [0.0, 0.0, 0.0])
        self.assertEqual(self.translation(self.node(doc, "lamp")), [0.0, 2.8, 0.0])
        self.assertEqual(self.translation(self.node(doc, "crate")), [5.0, 0.0, 0.0])
        door_lo, door_hi = self.world_bounds(doc, "door")
        for got, want in zip(door_lo + door_hi, [0.0, 0.0, -0.025, 1.0, 2.0, 0.025]):
            self.assertAlmostEqual(got, want, places=5)
        lamp_lo, lamp_hi = self.world_bounds(doc, "lamp")
        for got, want in zip(lamp_lo + lamp_hi, [-0.2, 2.8, -0.2, 0.2, 3.2, 0.2]):
            self.assertAlmostEqual(got, want, places=5)
        crate_lo, crate_hi = self.world_bounds(doc, "crate")
        for got, want in zip(crate_lo + crate_hi, [4.5, -0.5, -0.5, 5.5, 0.5, 0.5]):
            self.assertAlmostEqual(got, want, places=5)

    def test_single_part_export_honours_pivot(self):
        doc = self.export('pivot("base")\nbolt = cyl(5,40) | move(100,0,20)\n')
        node = doc["nodes"][0]
        self.assertEqual(node["name"], "bolt")
        self.assertEqual(self.translation(node), [100.0, 0.0, 0.0])
        self.assertEqual(self.world_bounds(doc, "bolt")[0], [95.0, 0.0, -5.0])

    def test_part_pivot_and_group_hierarchy_keep_world_bounds(self):
        doc = self.export("""
p = box(1,1,1) | move(2,3,4) | pivot("base")
group("rig", ["p"], pivot=(1,2,3))
""", "--scene")
        part = self.node(doc, "p")
        rig = self.node(doc, "rig")
        # The part origin is its own base in world space, expressed under the group pivot.
        self.assertEqual(self.translation(rig), [1.0, 3.0, -2.0])
        self.assertEqual(self.translation(part), [1.0, 0.5, -1.0])
        lo, hi = self.local_bounds(doc, part)
        total = [rig["translation"][i] + part["translation"][i] for i in range(3)]
        world_lo = [lo[i] + total[i] for i in range(3)]
        world_hi = [hi[i] + total[i] for i in range(3)]
        for got, want in zip(world_lo + world_hi, [1.5, 3.5, -3.5, 2.5, 4.5, -2.5]):
            self.assertAlmostEqual(got, want, places=5)

    def test_inst_copies_keep_their_pivot(self):
        doc = self.export("""
_p = box(1,1,1) | pivot("base")
inst(_p, at=[(2,0,0),(5,0,0)])
""", "--scene")
        for name, x in (("p_0", 2.0), ("p_1", 5.0)):
            node = self.node(doc, name)
            self.assertEqual(node["matrix"], [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, -0.5, 0, 1])
            lo, hi = self.local_bounds(doc, node)
            self.assertEqual(lo, [-0.5, 0.0, -0.5])
            self.assertEqual(hi, [0.5, 1.0, 0.5])

    def test_inst_copies_with_a_pivot_share_their_mesh(self):
        # The copies stay where they are, under a group and turned too.
        plain = """
_p = box(1,1,1) | move(3,0,0)%s
inst(_p, at=[(2,0,0),(5,1,0)], rot=[(0,0,0),(0,0,90)], scale=[(1,1,1),(2,2,2)])
group("rig", ["p_0", "p_1"], pivot=(1,2,3))
"""
        def world(doc):
            rig = self.node(doc, "rig")["translation"]
            out = []
            for name in ("p_0", "p_1"):
                node = self.node(doc, name)
                m = node["matrix"]
                for p in self.local_bounds(doc, node):
                    out += [sum(m[4 * j + i] * p[j] for j in range(3)) + m[12 + i] + rig[i] for i in range(3)]
            return out

        want = world(self.export(plain % "", "--scene"))
        for pivot in (' | pivot("base")', " | pivot((3,1,0))"):
            doc = self.export(plain % pivot, "--scene")
            self.assertEqual(len(doc["meshes"]), 1)
            for got, w in zip(world(doc), want):
                self.assertAlmostEqual(got, w, places=5)
        # A scene pivot, with only one of the copies in the group.
        one = plain.replace(', "p_1"]', "]") % ""
        doc = self.export('pivot("base")\n' + one, "--scene")
        self.assertEqual(len(doc["meshes"]), 1)
        self.assertEqual(self.node(doc, "p_1")["matrix"][12:15], [5, -1, -7])
        self.assertEqual(self.node(doc, "p_0")["matrix"][12:15], [4, -3.5, 2])

    def test_bisect_keeps_the_pivot(self):
        doc = self.export('p = box(1,1,1) | pivot((1,2,3)) | bisect((0,0,1), 0)\n', "--scene")
        self.assertEqual(self.translation(self.node(doc, "p")), [1.0, 3.0, -2.0])

    def test_pivot_point_follows_a_later_move(self):
        doc = self.export('p = box(1,1,1) | pivot((1,2,3)) | move(2,0,0)\n', "--scene")
        self.assertEqual(self.translation(self.node(doc, "p")), [3.0, 3.0, -2.0])

    def test_pivot_errors_are_clear(self):
        cases = [
            ('pivot("sideways")\n', "unknown pivot 'sideways'"),
            ("pivot((1,2,3))\n", "applies to one part"),
            ('p = box(1,1,1) | pivot("sideways")\n', "unknown pivot 'sideways'"),
        ]
        for source, message in cases:
            with self.subTest(source=source):
                result = subprocess.run([BOB, "eval", "-"], input=source,
                                        text=True, capture_output=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
