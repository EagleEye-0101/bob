"""Mistakes that used to come back as OK: each now gives the right part, a warning or an error."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")
TWO = "a = box(1)\nb = box(1, at=(3,0,0))\n"
MOVES = "render(frames=4, fps=4, size=(16,16), spp=1)\na = box(1) | move(4*t,0,0)\n"


class FirstTry(unittest.TestCase):
    def run_bob(self, source, *flags, cwd=None):
        r = subprocess.run([BOB, "eval", "--json", *flags, "-"], input=source, text=True,
                           capture_output=True, timeout=60, cwd=cwd)
        return json.loads(r.stdout)

    def ok(self, source, *flags, cwd=None):
        d = self.run_bob(source, *flags, cwd=cwd)
        self.assertTrue(d["ok"], d)
        return d

    def warned(self, source, *words, flags=(), cwd=None):
        w = self.ok(source, *flags, cwd=cwd).get("warnings", [])
        self.assertEqual(len(w), 1, w)
        for x in words:
            self.assertIn(x, w[0])
        return w[0]

    def quiet(self, source, *flags, cwd=None):
        d = self.ok(source, *flags, cwd=cwd)
        self.assertNotIn("warnings", d)
        return d["parts"]

    def error(self, source, *words):
        d = self.run_bob(source)
        self.assertFalse(d["ok"], d)
        for x in words:
            self.assertIn(x, d["error"])
        return d["error"]

    def test_out_names_the_parts_it_leaves_out(self):
        with tempfile.TemporaryDirectory() as t:
            for f in ("x.stl", "x.3mf", "x.glb", "x.obj"):
                self.warned(TWO, "left out a:", "--scene", flags=("--out", f), cwd=t)
            self.quiet(TWO, "--scene", "--out", "x.stl", cwd=t)
            self.quiet(TWO, cwd=t)
            self.quiet("a = box(1)\nb = a | add(box(1, at=(1,0,0)))\n_c = box(9)\n", "--out", "x.stl", cwd=t)
            many = "".join(f"p{i} = box(1, at=({3*i},0,0))\n" for i in range(7))
            w = self.warned(many, "left out p0 p1 p2 ...:", flags=("--out", "x.stl"), cwd=t)
            self.assertNotIn("p3", w)
            # With a skeleton the bound parts go out; the rest is named.
            rig = 'r = skeleton("biped")\nhat = box(0.1) | bind(r, "head")\nroof = box(1)\n'
            self.warned(rig, "left out roof:", flags=("--out", "x.glb"), cwd=t)

    def test_measured_parts_are_still_shown(self):
        with tempfile.TemporaryDirectory() as t:
            self.warned(TWO + "print(clearance(a, b), volume(a))\nh = bbox(a)[1][2]\n", "left out a:",
                        flags=("--out", "x.stl"), cwd=t)
            # A part that feeds another is not, measured or not.
            self.quiet(TWO + "c = a + b\nprint(volume(a))\n", "--out", "x.stl", cwd=t)

    def test_still_glb(self):
        with tempfile.TemporaryDirectory() as t:
            d = self.ok(MOVES, "--out", "x.glb", cwd=t)
            glb = (Path(t) / "x.glb").read_bytes()
            self.assertTrue(b'"animations"' in glb or "still" in d["warnings"][0])

    def test_animation_report_is_of_the_exported_frame(self):
        with tempfile.TemporaryDirectory() as t:
            p = self.ok(MOVES, "--render", "f.png", cwd=t)["parts"]["a"]
            self.assertEqual(p["bbox_min"], [-0.5, -0.5, -0.5])
            self.assertEqual(p, self.ok(MOVES)["parts"]["a"])

    def test_walls_with_no_room(self):
        for op in ("shell(1.2)", "solidify(1.2)"):
            self.warned(f"a = box(2,2,1,z0=0) | {op}", "left solid")
        self.quiet("a = box(2,2,1,z0=0) | shell(0.2)")

    def test_offset_inside_out(self):
        for part in ("cyl(1,1) | offset(-2)", "box(1,1,3) | offset(-0.7)", "box(1) | offset(-0.6)"):
            self.warned("a = " + part, "offset", "inside out")
        self.quiet("a = box(1) | offset(-0.4)")
        self.quiet("a = cyl(20, 12) | add(thread(20, 21.5, 3, 3, segs=96)) | offset(0.4)")

    def test_closed_tube_needs_three_points(self):
        self.error("a = tube([(0,0,0),(0,0,1)], 0.1, closed=true)", "3 if closed")
        self.quiet("a = tube([(0,0,0),(1,0,0),(0,1,0)], 0.1, closed=true)")

    def test_a_number_is_no_step(self):
        self.error("a = box(1) | array(3, 2)", "(dx, dy, dz)")

    def test_useless_arguments(self):
        self.error("a = box(1)\nground(false)", "render(ground=false)")
        self.error("a = box(1) | mat((1,0,0))", "color=")
        self.assertEqual(self.quiet("a = box(1) | mat(steel)")["a"]["material"], "steel")

    def test_bevel_that_changes_nothing(self):
        for op in ("bevel(concave, 0.1)", "bevel(all, 0)", "fillet(concave, 0.1)"):
            self.warned("a = box(1) | " + op, "changed nothing")
        self.quiet("a = box(1) | bevel(all, 0.1)")
        self.warned("a = cyl(1, 4, axis=x) | bevel(rim, 0.1)", "changed nothing", "rims face z")
        self.error("a = box(1) | align(z, bottom, 0)", "min, center, max")

    def test_extrude_height(self):
        p = "[(0,0),(1,0),(0,1)]"
        for args, z in (("2", (0, 2)), ("1,3", (1, 3)), ("h=2", (0, 2)), ("1,h=2", (1, 3)), ("", (0, 1)), ("z0=0.5", (0.5, 1))):
            b = self.quiet(f"a = extrude2d({p},{args})")["a"]
            self.assertEqual((b["bbox_min"][2], b["bbox_max"][2]), z, args)

    def test_diameters(self):
        for a, b in (("cyl(d=3,h=2)", "cyl(1.5,2)"), ("sphere(diameter=3)", "sphere(1.5)"),
                     ("cone(d=2,r1=0.5,h=1)", "cone(1,0.5,1)"), ("pipe(d=2,ri=0.5,h=1)", "pipe(1,0.5,1)"),
                     ("tube([(0,0,0),(0,0,1)],d=[1,2])", "tube([(0,0,0),(0,0,1)],[0.5,1])")):
            self.assertEqual(self.quiet("a = " + a), self.quiet("a = " + b))
        self.error("a = cyl(1, d=2)", "both")
        # A parameter of the script's own stays as it is.
        self.assertEqual(self.quiet("def f(d) = box(d)\na = f(d=2)")["a"]["volume"], 8)

    def test_near_pairs_share_a_line(self):
        row = "".join(f"p{i} = box(1, at=({i*1.001},0,0))\n" for i in range(6))
        self.warned(row, 'parts "p0" and "p1" almost touch (gap 0.0010), "p1" and "p2"', "and more pairs")
        self.warned("a = box(1)\nb = box(1, at=(1.001,0,0))\n",
                    'parts "a" and "b" almost touch (gap 0.0010); join them with add() or move one')

    def test_a_piece_held_twice(self):
        half = "_h = box(1, at=(3,0,0))\n"
        self.warned(half + "a = join(_h, _h | mirror(x))", "doubled", "mirror()")
        self.quiet(half + "a = join(_h | mirror(x), box(1))")

    def test_several_cutters(self):
        a = self.quiet("a = box(4,1,1) | cut(box(0.5,2,2), box(0.5,2,2,at=(1,0,0)))")
        self.assertEqual(a, self.quiet("a = box(4,1,1) | cut([box(0.5,2,2), box(0.5,2,2,at=(1,0,0))])"))

    def test_python_blocks(self):
        for s in ("for i in range(3):\n  a = box(1)", "a = 2\nif a > 1:\n  b = box(1)", "import math", "def f(x):\n  return x"):
            self.error(s, "a if c else b")

    def test_hints(self):
        self.error("a = hole(1)", "cut(cyl(r, h))")
        self.error("a = rounded_box(1)", "fillet")
        self.assertNotIn("did you mean", self.error("a = steel(1)"))
        self.error("body = box(1)\na = bdoy", "did you mean 'body'")
        self.assertLess(len(self.error('a = box(1) | mat("steel", metalic=1)', "'metallic'")), 90)
        self.assertEqual(self.quiet('a = box(1) | mat("steel", rough=0.1)'), self.quiet('a = box(1) | mat("steel", roughness=0.1)'))
        self.ok('a = box(1)\nlight("area", position=(1,1,2), target=(0,0,0), energy=50)')


if __name__ == "__main__":
    unittest.main()
