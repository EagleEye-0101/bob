"""Convex bevel regressions. Run with BOB=/path/to/bob python3 bench/test_convex_bevel.py."""
import json
import os
from pathlib import Path
import subprocess
import unittest


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")


class ConvexBevelTests(unittest.TestCase):
    def check_solid(self, expression, bounds, volume):
        run = subprocess.run(
            [BOB, "eval", "--full", "-"], input=f"piece = {expression}\n",
            text=True, capture_output=True, check=True,
        )
        result = json.loads(run.stdout)
        self.assertTrue(result["ok"])
        part = result["parts"]["piece"]
        self.assertTrue(part["watertight"])
        self.assertEqual(part["components"], 1)
        self.assertEqual(part["genus"], 0)
        self.assertEqual(part["boundary_edges"], 0)
        self.assertEqual(part["non_manifold_edges"], 0)
        self.assertAlmostEqual(part["volume"], volume, delta=volume * 1e-7)
        for i, radius in enumerate(bounds):
            self.assertAlmostEqual(part["bbox_min"][i], -radius, places=7)
            self.assertAlmostEqual(part["bbox_max"][i], radius, places=7)

    def test_many_successive_rim_planes(self):
        self.check_solid("cyl(2,1,segs=96) | bevel(rim,0.1,segs=3)",
                         (2, 2, 0.5), 12.4953160973)

    def test_three_chamfers_meet_at_a_corner(self):
        self.check_solid("box(1,1,1) | bevel(all,0.15,segs=1)",
                         (0.5, 0.5, 0.5), 0.883)

    def test_clip_only_the_top_rim(self):
        self.check_solid("cyl(1,2,segs=40) | bevel(top_rim,0.8,segs=4)",
                         (1, 1, 1), 5.4924974183)


if __name__ == "__main__":
    unittest.main()
