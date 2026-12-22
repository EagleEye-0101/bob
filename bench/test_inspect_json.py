"""Check machine-readable inspection of STL and OBJ files actually exported by Bob."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BOB = Path(os.environ.get("BOB", "bazel-bin/bob")).resolve()


def bob(*args, script=None):
    return subprocess.run([BOB, *args], text=True, input=script, capture_output=True, timeout=10)


class InspectJson(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.stl = root / 'bracket "é".stl'
        self.obj = root / "bracket.OBJ"
        self.glb = root / "bracket.glb"
        proc = bob("eval", "--full", "--out", self.stl, "--out", self.obj, "--out", self.glb, "-",
                   script="bracket = box(3, 2, 1, at=(10, 20, 30))\n")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.report = json.loads(proc.stdout)["parts"]["bracket"]

    def test_native_stl_obj_json_matches_source_geometry(self):
        for path in (self.stl, self.obj):
            with self.subTest(path=path):
                proc = bob("inspect", "--json", path)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(proc.stderr, "")
                result = json.loads(proc.stdout)
                self.assertTrue(result["ok"])
                self.assertEqual(set(result["parts"]), {str(path)})
                info = result["parts"][str(path)]
                for k in ("watertight", "volume", "bbox_min", "bbox_max", "boundary_edges",
                          "non_manifold_edges", "components", "surface_area"):
                    self.assertEqual(info[k], self.report[k], k)
                self.assertEqual(info["tris"], 12)

    def test_default_text_is_unchanged(self):
        proc = bob("inspect", self.stl)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(proc.stdout, f"- {self.stl}: V=8 F=12 WT=ok NM=0 B=0 g=0 vol=6 "
                                      "bbox=[8.50,19.00,29.50]..[11.50,21.00,30.50]\n")

    def test_json_errors_keep_one_reply_and_exit_nonzero(self):
        cases = [((self.glb,), "STL or OBJ"), ((self.stl.with_suffix(".missing.stl"),), "reading"),
                 ((), "needs one STL or OBJ file"), ((self.stl, self.obj), "needs one STL or OBJ file")]
        for paths, error in cases:
            with self.subTest(paths=paths):
                proc = bob("inspect", "--json", *paths)
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertEqual(proc.stderr, "")
                self.assertEqual(len(proc.stdout.splitlines()), 1)
                result = json.loads(proc.stdout)
                self.assertIs(result["ok"], False)
                self.assertIn(error, result["error"])

    def test_files_cut_short_and_empty_files(self):
        data = self.stl.read_bytes()
        text = "solid a\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\n"
        for cut in (data[:-1], data[:300], data[:84], data[:50], b"", b"solid x" + data[7:200], text.encode()):
            self.stl.write_bytes(cut)
            proc = bob("inspect", "--json", self.stl)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("cut short", json.loads(proc.stdout)["error"])
        self.stl.write_bytes((text + "endsolid a\n").encode())
        self.assertEqual(json.loads(bob("inspect", "--json", self.stl).stdout)["parts"][str(self.stl)]["faces"], 1)
        # A file of no faces is not a solid.
        self.obj.write_text("v 0 0 0\n")
        info = json.loads(bob("inspect", "--json", self.obj).stdout)["parts"][str(self.obj)]
        self.assertEqual((info["faces"], info["watertight"]), (0, False))
        self.assertIn("WT=NO", bob("inspect", self.obj).stdout)

    def test_json_is_discoverable_in_help(self):
        for args in (("--help",), ("spec", "cli")):
            proc = bob(*args)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("bob inspect [--json] f.stl|f.obj", proc.stdout)


if __name__ == "__main__":
    unittest.main()
