"""Closed sweeps need three distinct path points after cleaning."""
from collections import Counter
import json
import math
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")


def eval_sweep(out, path, closed, radius):
    profile = [(-radius, -radius), (radius, -radius), (radius, radius), (-radius, radius)]
    return subprocess.run(
        [BOB, "eval", "--full", "--json", "--out", out, "-"],
        input=f"part=sweep({profile},{path},closed={'true' if closed else 'false'})\n",
        text=True, capture_output=True, timeout=10,
    )


class ClosedSweep(unittest.TestCase):
    def test_rejects_degenerate_closed_paths_before_writing(self):
        a, b = (0, 0, 0), (0, 0, 5)
        for path in ([a, b], [a, b, a], [a, a, b, b, a], [a, b, a, b], [a, b, (0, 0, 5 + 5e-13)]):
            with self.subTest(path=path), TemporaryDirectory() as directory:
                target = Path(directory) / "part.stl"
                # Preserve an existing file, even when the command was explicitly asked to write it.
                target.write_bytes(b"previous output")
                result = eval_sweep(target, path, True, 1)
                self.assertNotEqual(result.returncode, 0)
                report = json.loads(result.stdout)
                self.assertFalse(report["ok"])
                self.assertIn("closed path of 3 or more distinct points", report["error"])
                self.assertEqual(target.read_bytes(), b"previous output")

    def test_rejects_closed_path_reversals_before_writing(self):
        reviewer_path = [(0, 0, 0), (4, 0, 0), (8, 0, 0)]
        # An off-axis direction with unequal edge lengths exercises scale/normalization.
        tilted_path = [(7, -3, 11), (9, 0, 17), (17, 12, 41)]
        for original in (reviewer_path, tilted_path):
            for factor in (0.001, 1, 1000):
                positions = [tuple(value * factor for value in pt) for pt in original]
                for path in (positions, list(reversed(positions)), positions[1:] + positions[:1]):
                    with self.subTest(path=path), TemporaryDirectory() as directory:
                        target = Path(directory) / "part.stl"
                        # Exercise a missing output and a pre-existing output on the same input.
                        for present in (False, True):
                            if present:
                                target.write_bytes(b"previous output")
                            result = eval_sweep(target, path, True, 0.1 * factor)
                            self.assertNotEqual(result.returncode, 0)
                            report = json.loads(result.stdout)
                            self.assertFalse(report["ok"])
                            self.assertIn("does not double back", report["error"])
                            if present:
                                self.assertEqual(target.read_bytes(), b"previous output")
                            else:
                                self.assertFalse(target.exists())

    def test_accepts_a_straight_run_and_resolvable_near_reversal(self):
        # The fourth point makes a valid loop. A straight middle ring is not a reversal.
        straight = [(0, 0, 0), (4, 0, 0), (8, 0, 0), (0, 3, 0)]
        # At this almost doubled-back point the unit-direction sum is ~1e-5,
        # still above the existing 1e-9 threshold for selecting a tangent.
        near = [(0, 0, 0), (4, 0, 0), (0, 0.00004, 0), (-1, 3, 0)]
        for path, radius in ((straight, 0.1), (near, 1e-7)):
            with self.subTest(path=path), TemporaryDirectory() as directory:
                target = Path(directory) / "part.stl"
                result = eval_sweep(target, path, True, radius)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(json.loads(result.stdout)["ok"])
                self.assertGreater(target.stat().st_size, 84)

    def assert_export(self, path, closed, radius, volume, genus):
        with TemporaryDirectory() as directory:
            target = Path(directory) / "part.stl"
            result = eval_sweep(target, path, closed, radius)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            part = json.loads(result.stdout)["parts"]["part"]
            self.assertEqual((part["watertight"], part["components"], part["genus"]), (True, 1, genus))
            self.assertAlmostEqual(part["volume"], volume, delta=volume * 1e-8)
            raw = target.read_bytes()
            count, = struct.unpack_from("<I", raw, 80)
            self.assertGreater(count, 0)
            self.assertEqual(len(raw), 84 + 50 * count)
            edges, triples = Counter(), []
            for offset in range(96, len(raw), 50):
                xyz = struct.unpack_from("<9f", raw, offset)
                a, b, c = (xyz[i:i + 3] for i in (0, 3, 6))
                edges.update(((a, b), (b, c), (c, a)))
                triples.append(a[0] * (b[1] * c[2] - b[2] * c[1])
                               + a[1] * (b[2] * c[0] - b[0] * c[2])
                               + a[2] * (b[0] * c[1] - b[1] * c[0]))
            self.assertTrue(all(a != b and n == edges[b, a] == 1 for (a, b), n in edges.items()))
            self.assertAlmostEqual(math.fsum(triples) / 6, volume, delta=volume * 2e-6)
            return raw

    def test_open_two_point_sweep_remains_valid(self):
        self.assert_export([(0, 0, 0), (0, 0, 5)], False, 1, 20, 0)

    def test_three_distinct_points_form_a_valid_closed_sweep(self):
        a, b, c = (0, 0, 0), (4, 0, 0), (0, 3, 0)
        normal = self.assert_export([a, b, c], True, 0.1, 0.48, 1)
        repeated = self.assert_export([a, a, b, c, c, a], True, 0.1, 0.48, 1)
        self.assertEqual(repeated, normal)


if __name__ == "__main__":
    unittest.main()
