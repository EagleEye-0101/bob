#!/usr/bin/env python3
"""Patterns and noise stay on a part that bind() bends or rot() turns."""
from pathlib import Path
import math
import runpy
import unittest

_look = runpy.run_path(str(Path(__file__).with_name("test_default_look.py")))
run, pixels = _look["run"], _look["pixels"]
# An arm along x with its elbow at the origin, bent about z. The camera and the one light, which has no
# place, turn with the forearm.
SCENE = """
turn = %d
rig = skeleton("biped", 1.78, arm_l=(-0.3,0,0), forearm_l=(0,0,0), hand_l=(0.3,0,0), fingers_l=(0.4,0,0))
p = pose(rig, forearm_l=(0,0,turn))
arm = box(0.6,0.1,0.1) | remesh(0.01) | bind(p, ["arm_l","forearm_l"]) | mat(%s)
world(color=(1,1,1), strength=1)
hand = bone(p, "hand_l")
c = hand[0]/0.3
s = hand[1]/0.3
camera(at=(0.2*c+s, 0.2*s-c, 0), look=(0.2*c, 0.2*s, 0), fov=6)
render(size=(80,40), spp=32, ground=false, denoise=false, exposure=0, bloom=0)
"""
# A box seen from a camera that goes round with it.
TURN = """
a = box(0.3,0.1,0.1) | %s | mat(%s)
world(color=(1,1,1), strength=1)
camera(at=(%f, %f, 0), look=(0,0,0), fov=20)
render(size=(80,40), spp=32, ground=false, denoise=false, exposure=0, bloom=0)
"""


class Stick(unittest.TestCase):
    def apart(self, mat):
        """How much the forearm changes between two poses, and how much there is to see on it."""
        a, b = (pixels(run(SCENE % (turn, mat), "a.png")) for turn in (0, 50))
        a, b = ([p[1] for row in x[14:26] for p in row[10:70]] for x in (a, b))
        mean = sum(a) / len(a)
        return sum(abs(x - y) for x, y in zip(a, b)) / len(a), sum(abs(x - mean) for x in a) / len(a)

    def test_patterns_stay(self):
        for mat in ('color=1,color2=0,shader="checker",scale=40', 'color=1,color2=0,shader="noise",scale=30',
                    'color=(.6,.4,.2),color2=(.1,.05,0),shader="wood",scale=20'):
            moved, seen = self.apart(mat + ",roughness=1,wear=0,round=0")
            self.assertGreater(seen, 4, mat)
            self.assertLess(moved, seen / 4, mat)

    def test_patterns_turn_with_the_part(self):
        for mat in ('color=1,color2=0,shader="checker",scale=30', 'color=1,color2=0,shader="noise",scale=30',
                    'color=1,color2=0,shader="stripes",scale=30', '"oak"'):
            a = pixels(run(TURN % ("move(0,0,0)", mat, 0, -1), "a.png"))
            for move in ("rot(0,0,30)", "rot(0,0,50) | rot(0,0,-20)", "rot(0,0,30) | add(box(0.01))"):
                b = pixels(run(TURN % (move, mat, 0.5, -math.cos(math.radians(30))), "a.png"))
                far = sum(abs(p[1] - q[1]) for x, y in zip(a, b) for p, q in zip(x, y)) / 3200
                self.assertLess(far, 0.5, mat + " " + move)
        flat = TURN % ("move(0,0,0)", 'color=1,color2=0,shader="checker",scale=30', 0.5, -math.cos(math.radians(30)))
        copy = flat.replace("a =", "_a =").replace("world", "inst(_a, at=(0,0,0), rot=(0,0,30))\nworld")
        turned = flat.replace("move(0,0,0)", "rot(0,0,30)")
        self.assertEqual(pixels(run(copy, "a.png")), pixels(run(turned, "a.png")))

    def test_faces_with_points_along_an_edge(self):
        # Their triangles fan out from a point in the middle, which the mesh does not have.
        part = "extrude2d([(0,0),(0.1,0),(0.2,0),(0.3,0.1),(0.2,0.2),(0.1,0.2),(0,0.2),(-0.1,0.1)],0.1)"
        a, b = (TURN % (move, 'color=1,color2=0,shader="checker",scale=30', *at) for move, at in
                (("move(0,0,0)", (0, -1)), ("rot(0,0,30)", (0.5, -math.cos(math.radians(30))))))
        a, b = (pixels(run(x.replace("box(0.3,0.1,0.1)", part), "a.png")) for x in (a, b))
        far = sum(abs(p[1] - q[1]) for x, y in zip(a, b) for p, q in zip(x, y)) / 3200
        self.assertLess(far, 1)


if __name__ == "__main__":
    unittest.main()
