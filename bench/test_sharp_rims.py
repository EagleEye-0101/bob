"""Check the exported triangles as well as the in-memory mesh for #31."""
import json
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

BENCH = Path(__file__).resolve().parent
BOB = os.environ.get("BOB", BENCH.parent / "bazel-bin" / "bob")


class SharpRims(unittest.TestCase):
    def evaluate(self, script, *flags, exe=BOB):
        r = subprocess.run([exe, "eval", "--json", *flags, "-"], input=script,
                           text=True, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)["parts"]["p"]

    def test_wavy_outline(self):
        src = next((BENCH / "cases").glob("*_sharp_prism_rims.pipe")).read_text()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "wave.stl"
            p = self.evaluate(src, "--full", "--out", path)
            if os.environ.get("SCULTA"):
                loaded = self.evaluate(f'p = load("{path.as_posix()}")\n', "--strict",
                                       exe=os.environ["SCULTA"])
                self.assertEqual((loaded["components"], loaded["genus"]), (1, 0))
            # Sculta 0.4.7. Using the full 0.01 inset removes too much material.
            self.assertAlmostEqual(p["volume"], 0.6352848692, delta=1e-7)
            self.assertEqual(p["faces"], 400 * 5 + 2)

    def test_stl_cap_winding(self):
        # The first ear is convex in double precision and concave in float.
        src = ("p = extrude2d([(1.9,2.19999999),(3.2,2.8),(2.2,3.8),"
               "(1.5,2.6),(-0.4,2.6),(0.6,1.6)],0,0.3)\n")
        self.check_caps(src, 8)

    def test_flattened_fan(self):
        # The middle point rounds to y=1 in STL. Fanning the bottom cap
        # from (0,1) then closes it with a zero-area triangle.
        src = "p = extrude2d([(0.5,0.99999999),(1,1),(1,2),(0,2),(0,1)],0,0.3)\n"
        self.check_caps(src, 6)

    def check_caps(self, src, expected):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ear.stl"
            self.evaluate(src, "--full", "--out", path)
            caps = 0
            for ax, ay, az, bx, by, bz, cx, cy, cz in struct.iter_unpack("<12x9f2x", path.read_bytes()[84:]):
                if az == bz == cz:
                    area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
                    self.assertGreater(area if az > 0 else -area, 0)
                    caps += 1
            self.assertEqual(caps, expected)

    @unittest.skipUnless(os.environ.get("SCULTA"), "needs strict STL reimport")
    def test_thin_ring_export(self):
        # slow_5_ring_with_hole from #31. On 1.0.1, clipping a second time at
        # float precision can introduce a crossing on a narrow cutter face.
        src = (BENCH / "fixtures" / "sharp_rim_ring.pipe").read_text()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ring.stl"
            part = self.evaluate(src, "--full", "--out", path)
            loaded = self.evaluate(f'p = load("{path.as_posix()}")\n', "--strict",
                                   exe=os.environ["SCULTA"])
            for mesh in (part, loaded):
                self.assertTrue(mesh["watertight"])
                self.assertEqual((mesh["components"], mesh["genus"]), (1, 1))
            self.assertAlmostEqual(loaded["volume"] / part["volume"], 1, delta=1e-5)

    def test_sharp_walls_still_cut(self):
        src = "p = extrude2d([(0,0),(2,0),(2,1),(1,1),(1,2),(0,2)],0,0.5) | bevel(sharp,0.05)\n"
        sharp = self.evaluate(src, "--full")
        rim = self.evaluate(src.replace("sharp", "outer_rim"), "--full")
        self.assertLess(sharp["volume"], rim["volume"])


if __name__ == "__main__":
    unittest.main()
