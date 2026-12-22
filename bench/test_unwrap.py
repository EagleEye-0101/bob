#!/usr/bin/env python3
"""Check unwrap(): UVs that cover [0, 1], keep every triangle's orientation,
split at seams, and do not depend on where the part is.

Run with BOB=/path/to/bob python3 bench/test_unwrap.py.
"""
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

BOB = Path(os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin/bob")).resolve()

EPS = 1e-6


def read_glb(path):
    data = Path(path).read_bytes()
    magic, _, length = struct.unpack_from("<III", data, 0)
    assert magic == 0x46546C67, "not a GLB"
    off, js, binary = 12, None, None
    while off < length:
        clen, ctype = struct.unpack_from("<II", data, off)
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk)
        elif ctype == 0x004E4942:
            binary = chunk
        off += 8 + clen
    return js, binary


def accessor(js, binary, idx):
    acc = js["accessors"][idx]
    bv = js["bufferViews"][acc["bufferView"]]
    ncomp = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
    fmt = {5126: "f", 5125: "I", 5123: "H", 5121: "B"}[acc["componentType"]]
    size = struct.calcsize(fmt)
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride", ncomp * size)
    out = []
    for i in range(acc["count"]):
        vals = struct.unpack_from("<" + fmt * ncomp, binary, off + i * stride)
        out.append(vals if ncomp > 1 else vals[0])
    return out


class Unwrap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def export(self, expr, name="part"):
        pipe = self.dir / "t.pipe"
        glb = self.dir / "t.glb"
        pipe.write_text(f"{name} = {expr}\n")
        r = subprocess.run([str(BOB), "eval", str(pipe), "--out", str(glb)],
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return read_glb(glb)

    def check(self, expr):
        """Exports `expr` and checks its UV triangle mesh; returns the UVs."""
        js, binary = self.export(expr)
        prim = js["meshes"][0]["primitives"][0]
        self.assertIn("TEXCOORD_0", prim["attributes"], "no UVs exported")
        uv = accessor(js, binary, prim["attributes"]["TEXCOORD_0"])
        idx = accessor(js, binary, prim["indices"])
        self.assertEqual(len(idx) % 3, 0)
        self.assertGreater(len(idx), 0)
        for (u, v) in uv:
            self.assertGreaterEqual(u, -EPS, f"u {u} out of [0, 1]")
            self.assertLessEqual(u, 1 + EPS, f"u {u} out of [0, 1]")
            self.assertGreaterEqual(v, -EPS, f"v {v} out of [0, 1]")
            self.assertLessEqual(v, 1 + EPS, f"v {v} out of [0, 1]")
        pos = neg = flat = 0
        for t in range(0, len(idx), 3):
            a, b, c = uv[idx[t]], uv[idx[t + 1]], uv[idx[t + 2]]
            area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
            if area > 1e-12:
                pos += 1
            elif area < -1e-12:
                neg += 1
            else:
                flat += 1
        self.assertEqual(flat, 0, f"{flat} triangles are flat in UV")
        self.assertTrue(pos == 0 or neg == 0, f"mixed UV orientation: {pos} one way, {neg} the other")
        return uv

    def test_box(self):
        # A box's six faces are six pieces: every corner is its own UV vertex.
        uv = self.check("box(1, 1, 1) | unwrap()")
        self.assertEqual(len(uv), 24)

    def test_box_wide_angle(self):
        # At 100 degrees no edge of a box is sharp: one piece, cut at a vertex.
        self.check("box(1, 1, 1) | unwrap(angle=100)")

    def test_sphere(self):
        self.check("sphere(1) | unwrap()")

    def test_cylinder(self):
        self.check("cyl(0.5, 1) | unwrap()")

    def test_torus(self):
        # A handle: it must be cut until the piece is a disk.
        self.check("torus(0.5, 0.2) | unwrap()")

    def test_torus_more_seams(self):
        self.check("torus(0.5, 0.2, segs=24) | unwrap(angle=10)")

    def test_icosphere(self):
        self.check("icosphere(1, 2) | unwrap()")

    def test_margin(self):
        self.check("box(1, 1, 1) | unwrap(margin=0.05)")

    def test_deterministic(self):
        a = self.check("torus(0.5, 0.2) | unwrap()")
        b = self.check("torus(0.5, 0.2) | unwrap()")
        self.assertEqual(a, b)

    def test_where_the_part_is(self):
        # The same shape elsewhere gives the same UVs: the cuts are chosen by
        # lengths and angles, which a move does not change (sums round, so not
        # exactly).
        a = self.check("torus(0.5, 0.2) | unwrap()")
        b = self.check("torus(0.5, 0.2) | move(3, -2, 5) | unwrap()")
        ra = sorted((u, v) for (u, v) in a)
        rb = sorted((u, v) for (u, v) in b)
        self.assertEqual(len(ra), len(rb))
        worst = max(max(abs(p[0] - q[0]), abs(p[1] - q[1])) for p, q in zip(ra, rb))
        self.assertLess(worst, 1e-6, f"UVs differ by {worst} after a move")

    def test_bad_margin(self):
        pipe = self.dir / "t.pipe"
        pipe.write_text("p = sphere(1) | unwrap(margin=-1)\n")
        r = subprocess.run([str(BOB), "eval", str(pipe)], capture_output=True, text=True, timeout=300)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unwrap", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
