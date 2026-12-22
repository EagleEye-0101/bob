"""Checks that distinguish a remesh from an unchanged, closed input."""
import json
import os
from pathlib import Path
import subprocess
import unittest
from tempfile import TemporaryDirectory

BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")


class Remesh(unittest.TestCase):
    def part(self, expression, *flags):
        r = subprocess.run([BOB, "eval", "--full", "--json", *flags, "-"],
                           input=f"p = {expression}\n", capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        p = json.loads(r.stdout)["parts"]["p"]
        self.assertTrue(p["watertight"])
        self.assertEqual(p["boundary_edges"], 0)
        self.assertEqual(p["non_manifold_edges"], 0)
        return p

    def test_resolution_and_default(self):
        p = self.part("sphere(1) | remesh(0.1)")
        self.assertEqual((p["faces"], p["verts"]), (1848, 1850))
        self.assertLess(abs(p["volume"] / self.part("sphere(1)")["volume"] - 1), 0.01)
        auto = self.part("box(1) | remesh()")
        self.assertEqual(auto, self.part("box(1) | remesh(voxel_size=0)"))
        self.assertEqual(auto["faces"], 6 * 16**2)
        self.assertEqual(self.part("box(1) | remesh(0.25)")["faces"], 6 * 4**2)

    def test_tiny_voxels_are_bounded(self):
        # Exercise the two-slice vertex buffer with each axis longest.
        for dims in ("1,0.25,0.125", "0.125,1,0.25", "0.25,0.125,1"):
            with self.subTest(dims=dims):
                p = self.part(f"box({dims}) | remesh(0.00001)")
                self.assertEqual(p["faces"], 2 * (128 * 32 + 32 * 16 + 16 * 128))
                self.assertAlmostEqual(p["volume"], 1 / 32, delta=1e-6)

    @unittest.skipUnless(os.environ.get("SCULTA"), "set SCULTA for the strict STL check")
    def test_rotated_frame_does_not_fold(self):
        # Edge counts alone miss self-intersections near the inside corners.
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.stl"
            self.part("box(1.5) | cut(box(1.1,1.1,2)) | rot(-168.9,158.6,27.7) | remesh(0.12)",
                      "--out", path)
            r = subprocess.run([os.environ["SCULTA"], "eval", "--strict", "--json", "-"],
                               input=f'p = load("{path.as_posix()}")\n', capture_output=True,
                               text=True, timeout=15)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(json.loads(r.stdout)["parts"]["p"]["genus"], 1)

    def test_joined_shells(self):
        overlap = self.part("join(box(1), box(1, at=(0.5,0,0))) | remesh(0.05)")
        self.assertEqual((overlap["components"], overlap["genus"]), (1, 0))
        self.assertAlmostEqual(overlap["volume"], 1.5, delta=0.02)
        apart = self.part("join(box(1), box(1, at=(2,0,0))) | remesh(0.1)")
        self.assertEqual(apart["components"], 2)
        self.assertAlmostEqual(apart["volume"], 2, delta=0.02)

    def test_open_boundaries(self):
        # A scan from just one end can fill the outside of a tilted opening.
        # All four side walls share vertices, with top and bottom left out.
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "open.obj"
            def walls(r, offset):
                pts = [(x, y, z) for z in (-0.5, 0.5)
                       for x, y in [(-r, -r), (r, -r), (r, r), (-r, r)]]
                faces = [[i, (i + 1) % 4, (i + 1) % 4 + 4, i + 4] for i in range(4)]
                if offset:
                    for f in faces:
                        f.reverse()
                return ("".join(f"v {x} {y} {z}\n" for x, y, z in pts) +
                        "".join("f " + " ".join(str(i + offset + 1) for i in f) + "\n" for f in faces))

            src = f'load("{path.as_posix()}") | rot(30,45,0) | remesh(0.08)'
            outer = walls(0.5, 0)
            path.write_text(outer + "f 4 3 2 1\n")
            p = self.part(src)
            self.assertEqual((p["components"], p["genus"]), (1, 0))
            self.assertAlmostEqual(p["volume"], 1, delta=0.001)

            # The inner loop must keep the through-hole when the ends close.
            path.write_text(outer + walls(0.25, 8))
            p = self.part(src)
            self.assertEqual((p["components"], p["genus"]), (1, 1))
            self.assertAlmostEqual(p["volume"], 0.75, delta=0.001)

    def test_single_face_cannot_enclose_volume(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "face.obj"
            path.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n")
            src = f'p = load("{path.as_posix()}") | rot(30,45,0) | remesh(0.1)\n'
            r = subprocess.run([BOB, "eval", "--json", "-"], input=src, capture_output=True,
                               text=True, timeout=15)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("no closed surface", json.loads(r.stdout)["error"])

    def test_cavity_and_handle(self):
        cavity = self.part("box(1) | cut(box(0.5)) | remesh(0.1)")
        self.assertEqual(cavity["components"], 2)
        self.assertAlmostEqual(cavity["volume"], 0.875, delta=0.01)
        ring = self.part("torus(1,0.25) | remesh()")
        self.assertEqual((ring["components"], ring["genus"]), (1, 1))

    def test_thin_parts_and_a_capped_voxel_size_are_warned_of(self):
        def warnings(shape):
            r = subprocess.run([BOB, "eval", "--json", "-"], input=f"p = {shape}\n", capture_output=True,
                               text=True, timeout=15)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return " ".join(json.loads(r.stdout).get("warnings", []))

        self.assertIn("remesh: what is thinner than a voxel", warnings("box(2,2,0.01) | remesh(0.1)"))
        self.assertIn("thinner", warnings("(sphere(5) + cyl(0.05,20)) | remesh(0.5)"))
        w = warnings("sphere(1) | remesh(0.001)")
        self.assertIn("voxel_size is too fine, 1/128 of the part is used", w)
        self.assertNotIn("thinner", w)
        for shape in ("box(1) | rot(30,40,50) | remesh()", "torus(1,0.2) | remesh()", "sphere(1) | remesh(0.1)"):
            self.assertEqual(warnings(shape), "", shape)


if __name__ == "__main__":
    unittest.main()
