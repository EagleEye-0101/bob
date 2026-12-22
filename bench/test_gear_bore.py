"""A bored spur gear must stay one gear, not split into tooth fragments."""
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")


class GearBore(unittest.TestCase):
    def eval(self, teeth, radius, *flags):
        with TemporaryDirectory() as directory:
            out = Path(directory) / "gear.stl"
            r = subprocess.run([BOB, "eval", "--full", "--json", *flags, "--out", out, "-"],
                               input=f"gear_part=gear({teeth},h=2,bore={radius})\n",
                               text=True, capture_output=True, timeout=10)
            return r.returncode, json.loads(r.stdout), out.exists()

    def test_crossing_the_profile_is_rejected_before_export(self):
        for teeth, radius in ((4, 0.7425), (4, 0.73595), (5, 1.2375), (12, 4.74166)):
            for flags in ((), ("--no-strict",)):
                with self.subTest(teeth=teeth, radius=radius, flags=flags):
                    status, report, written = self.eval(teeth, radius, *flags)
                    self.assertNotEqual(status, 0)
                    self.assertFalse(report["ok"])
                    self.assertIn("bore touches or crosses the tooth-root outline", report["error"])
                    self.assertFalse(written)

    def test_valid_32_sided_bore_keeps_one_closed_gear(self):
        # The two tight controls fit the actual polygon but exceed the smallest
        # root-chord distance, so testing against a round hole would reject them.
        for teeth, radius in ((4, 0.675), (4, 0.735946), (5, 1.23), (12, 4.7416), (20, 8.73)):
            with self.subTest(teeth=teeth, radius=radius):
                status, report, written = self.eval(teeth, radius)
                base_status, base, _ = self.eval(teeth, 0)
                self.assertEqual((status, base_status), (0, 0), report)
                self.assertTrue(written)
                part = report["parts"]["gear_part"]
                self.assertTrue(part["watertight"])
                self.assertEqual((part["components"], part["genus"]), (1, 1))
                hole_volume = 2 * 16 * radius * radius * math.sin(math.tau / 32)
                self.assertAlmostEqual(base["parts"]["gear_part"]["volume"] - part["volume"], hole_volume,
                                       places=7)


if __name__ == "__main__":
    unittest.main()
