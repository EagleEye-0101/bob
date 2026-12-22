"""Patterns on flat faces. Run with BOB=/path/to/bob python3 bench/test_shaders.py."""
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
import zlib


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")
LOOK = 'color=(0.9,0.8,0.7), color2=(0.02,0.02,0.02)'


def dark(source, w=160, h=160):
    """The share of dark pixels in a render from straight above or ahead."""
    with TemporaryDirectory() as d:
        path = Path(d) / "a.png"
        r = subprocess.run([BOB, "render", "--size", f"{w}x{h}", "--spp", "4", "--out", path, "-"], input=source,
                           text=True, capture_output=True, timeout=60)
        assert r.returncode == 0, r.stderr
        data = path.read_bytes()
    at, raw = 8, b""
    while at < len(data):
        n, kind = struct.unpack_from(">I4s", data, at)
        if kind == b"IHDR":
            step = {2: 3, 6: 4}[data[at + 17]]
        if kind == b"IDAT":
            raw += data[at + 8:at + 8 + n]
        at += 12 + n
    raw, line, count = zlib.decompress(raw), bytes(w * step), 0
    for y in range(h):
        kind, row = raw[y * (w * step + 1)], bytearray(raw[y * (w * step + 1) + 1:(y + 1) * (w * step + 1)])
        for i in range(len(row)):
            a, b, c = row[i - step] if i >= step else 0, line[i], line[i - step] if i >= step else 0
            p = a + b - c
            paeth = min((a, b, c), key=lambda v: abs(p - v))
            row[i] = (row[i] + (0, a, b, (a + b) // 2, paeth)[kind]) & 255
        line = bytes(row)
        count += sum(max(row[i:i + 3]) < 100 for i in range(0, len(row), step))
    return count / (w * h)


class Shaders(unittest.TestCase):
    def test_bricks_on_faces_that_lie_on_a_joint(self):
        # The ground at z = 0, the top of a box and its walls: joints, but not only those.
        light = 'light("sun", at=(1,-2,4), look=(0,0,0))\n'
        ground = f'ground(shader="brick", {LOOK}, scale=1)\nx = box(0.1,0.1,0.1,z0=0)\n{light}camera((1,1,9), look=(1,1.001,0))\n'
        box = f'x = box(1,1,1,z0=0) | mat(shader="brick", {LOOK}, scale=4)\n{light}camera(%s, look=(0,0,0.5), fov=25)\n'
        for name, source in [("ground", ground), ("top", box % "(0,-0.001,3)"), ("front", box % "(0,-2.5,0.5)")]:
            with self.subTest(name):
                share = dark(source)
                self.assertGreater(share, 0.01)
                self.assertLess(share, 0.4)

    def test_checker_on_the_ground(self):
        share = dark(f'ground(shader="checker", {LOOK}, scale=1)\nx = box(0.1,0.1,0.1,z0=0)\n'
                     'light("sun", at=(1,-2,4), look=(0,0,0))\ncamera((0,0,9), look=(0,0.001,0))\n')
        self.assertTrue(0.25 < share < 0.65, share)


if __name__ == "__main__":
    unittest.main()
