"""Skeletons, poses, weights and animated GLB. Run with BOB=/path/to/bob python3 bench/test_rig.py."""
import json
import math
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

from check_glb import check

BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")
COUNT = {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}
KIND = {5121: "B", 5123: "H", 5125: "I", 5126: "f"}

ARM = '''
rig = skeleton([("upper",(0,0,0),(0,0,1)), ("lower",(0,0,1),(0,0,2),"upper")])
_arm = cyl(0.15, 2, z0=0, segs=16) | remesh(0.06)
'''
# Legs 2 cm apart, arms close to the sides: weights that go through the air mix them.
BODY = '''
rig = skeleton("biped", 1.75, thigh_l=(0.085,0,0.9), shin_l=(0.085,-0.01,0.5), foot_l=(0.085,0.01,0.08), arm_l=(0.17,0,1.4), forearm_l=(0.22,0.01,1.15), hand_l=(0.25,-0.01,0.9))
def limb(p, r) = tube(p, r, segs=12)
_b = join(cyl(0.15, 0.55, z0=0.88, segs=24) | scale(1, 0.7, 1), limb([(0,0,1.4),(0,0,1.55)], 0.055), sphere(0.12, segs=20, rings=12, at=(0,0,1.65)),
  [limb([(s*0.13,0,1.4),(s*0.17,0,1.4),(s*0.22,0.01,1.15),(s*0.25,-0.01,0.9),(s*0.27,-0.02,0.75)], [0.05,0.05,0.045,0.035,0.03]) for s in (-1,1)],
  [limb([(s*0.085,0,0.95),(s*0.085,-0.01,0.5),(s*0.085,0.01,0.03)], [0.075,0.055,0.045]) for s in (-1,1)],
  [limb([(s*0.085,0.05,0.04),(s*0.085,-0.17,0.03)], [0.04,0.03]) for s in (-1,1)]) | remesh(0.025)
'''


def run(source, *flags, ok=True):
    r = subprocess.run([BOB, "eval", *flags, "-"], input=source, text=True, capture_output=True, timeout=60)
    if ok and r.returncode:
        raise AssertionError(r.stderr + r.stdout)
    return r


def obj(source, *flags):
    """The last part's vertices and faces."""
    with TemporaryDirectory() as d:
        p = Path(d) / "m.obj"
        run(source, "--out", p, *flags)
        text = p.read_text()
    v, f = [], []
    for line in text.splitlines():
        w = line.split()
        if w and w[0] == "v":
            v.append(tuple(map(float, w[1:4])))
        elif w and w[0] == "f":
            f.append(line)
    return v, f


def logs(source):
    return json.loads(run(source, "--json").stdout)["log"]


class Glb:
    @staticmethod
    def bad(word):
        raise ValueError("not JSON: " + word)

    def __init__(self, source, *flags):
        with TemporaryDirectory() as d:
            p = Path(d) / "m.glb"
            self.out = run(source, "--out", p, *flags)
            self.errors = check(str(p))[0]
            raw = p.read_bytes()
        n = struct.unpack_from("<I", raw, 12)[0]
        self.raw, self.doc, self.bin = raw, json.loads(raw[20:20 + n], parse_constant=self.bad), raw[28 + n:]

    def data(self, i):
        a = self.doc["accessors"][i]
        v = self.doc["bufferViews"][a["bufferView"]]
        k = COUNT[a["type"]]
        flat = struct.unpack_from("<%d%s" % (k * a["count"], KIND[a["componentType"]]), self.bin, v.get("byteOffset", 0) + a.get("byteOffset", 0))
        return [flat[j:j + k] for j in range(0, len(flat), k)]

    def node(self, name):
        return next(n for n in self.doc["nodes"] if n.get("name") == name)

    def nodes(self, time, clip=0):
        """The nodes as clip number `clip` has them at `time`."""
        nodes = [dict(n) for n in self.doc["nodes"]]
        for a in self.doc.get("animations", [])[clip:clip + 1]:
            for c in a["channels"]:
                s = a["samplers"][c["sampler"]]
                ts, vs = [x[0] for x in self.data(s["input"])], self.data(s["output"])
                k = max(i for i, x in enumerate(ts) if x <= time + 1e-6)
                j = min(k + 1, len(ts) - 1)
                u = (time - ts[k]) / (ts[j] - ts[k]) if j > k else 0.0
                v = [x + (y - x) * u for x, y in zip(vs[k], vs[j])]
                if c["target"]["path"] == "rotation":
                    m = math.sqrt(sum(x * x for x in v))
                    v = [x / m for x in v]
                nodes[c["target"]["node"]][c["target"]["path"]] = v
        return nodes

    def skin(self, name, time=0.0, clip=0):
        """World positions (Bob's axes) of the vertices of part `name` at `time`, as glTF defines them."""
        nodes = self.nodes(time, clip)
        world = {}

        def walk(i, up):
            n = nodes[i]
            world[i] = mul(up, local(n))
            for k in n.get("children", []):
                walk(k, world[i])
        for i in self.doc["scenes"][0]["nodes"]:
            walk(i, IDENT)
        n = self.node(name)
        skin = self.doc["skins"][n["skin"]]
        inv = [[m[c * 4 + r] for r in range(4) for c in range(4)] for m in self.data(skin["inverseBindMatrices"])]
        mats = [mul(world[j], inv[k]) for k, j in enumerate(skin["joints"])]
        at = self.doc["meshes"][n["mesh"]]["primitives"][0]["attributes"]
        out = []
        for p, js, ws in zip(self.data(at["POSITION"]), self.data(at["JOINTS_0"]), self.data(at["WEIGHTS_0"])):
            q = [0.0, 0.0, 0.0]
            for j, w in zip(js, ws):
                if w:
                    m = mats[j]
                    for r in range(3):
                        q[r] += w * (m[r * 4] * p[0] + m[r * 4 + 1] * p[1] + m[r * 4 + 2] * p[2] + m[r * 4 + 3])
            out.append((q[0], -q[2], q[1]))
        return out


IDENT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def mul(a, b):
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4)]


def local(n):
    t, (x, y, z, w) = n.get("translation", [0, 0, 0]), n.get("rotation", [0, 0, 0, 1])
    s = list(n.get("scale", [1, 1, 1])) + [1]
    return [v * s[i % 4] for i, v in enumerate(turned(t, x, y, z, w))]


def turned(t, x, y, z, w):
    return [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), t[0],
            2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), t[1],
            2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), t[2], 0, 0, 0, 1]


def gap(points, cloud):
    """The furthest any of `points` is from its nearest in `cloud`."""
    cell, grid = 0.02, {}
    for q in cloud:
        grid.setdefault(tuple(int(c // cell) for c in q), []).append(q)
    worst = 0.0
    for p in points:
        k = [int(c // cell) for c in p]
        near = [q for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1) for q in grid.get((k[0] + dx, k[1] + dy, k[2] + dz), [])]
        worst = max(worst, min((math.dist(p, q) for q in near), default=cell))
    return worst


class Poses(unittest.TestCase):
    def test_rest_pose_is_the_same_mesh(self):
        a = obj(BODY + "body = _b\n")
        self.assertEqual(a, obj(BODY + "body = _b | bind(rig)\n"))
        self.assertEqual(a, obj(BODY + "body = _b | bind(pose(rig, arm_l=0, spine=(0,0,0)))\n"))

    def test_known_turn(self):
        # The lower half turns 90 degrees to the front: its far end is a disc at y = -1 round z = 1.
        rest, _ = obj(ARM + "arm = _arm\n")
        for turn in ("lower=90", "lower=(90,0,0)", '[("lower", 90)]'):
            v, _ = obj(ARM + "arm = _arm | bind(pose(rig, %s))\n" % turn)
            for p, q in zip(rest, v):
                if p[2] < 0.5:
                    self.assertLess(math.dist(p, q), 1e-6)
                elif p[2] > 1.5:
                    self.assertLess(math.dist((p[0], 1 - p[2], 1 + p[1]), q), 1e-6)

    def test_children_follow_and_points_are_known(self):
        out = logs('''
rig = skeleton([("a",(0,0,0),(0,0,1)), ("b","-",(0,0,2),"a"), ("c","-",(0,0,3),"b")])
p = pose(rig, a=90, b=(0,0,90), move=(5,0,0))
print(bone(p, "c")) print(bone(p, "c", 1)) print(bone(rig, "b", 0.5))
q = pose(p, a=-90)
print(bone(q, "c"))
'''.replace(") print", ")\nprint"))
        got = [json.loads(x) for x in out]
        for g, w in zip(got, [(5, -2, 0), (5, -3, 0), (0, 0, 1.5), (5, 0, 2)]):
            self.assertLess(math.dist(g, w), 1e-9)

    def test_bent_joints_keep_volume_and_stay_closed(self):
        def report(s):
            return json.loads(run(s, "--json", "--full").stdout)["parts"]
        a = report(ARM + "arm = _arm\nbent = _arm | bind(pose(rig, lower=90))\ntwist = _arm | bind(pose(rig, lower=(0,0,90)))\n")
        for k, keep in (("bent", 0.96), ("twist", 0.97)):
            self.assertTrue(a[k]["watertight"])
            self.assertGreater(a[k]["volume"], keep * a["arm"]["volume"])
        b = report(BODY + "rest = _b\nbody = _b | bind(pose(rig, arm_l=(0,-80,0), forearm_l=90, arm_r=90, forearm_r=60, thigh_l=90, shin_l=-90, thigh_r=-20, shin_r=-60, spine=(0,0,30), head=(0,0,40)))\n")
        self.assertTrue(b["body"]["watertight"])
        self.assertGreater(b["body"]["volume"], 0.96 * b["rest"]["volume"])

    def test_left_and_right_do_not_mix(self):
        rest, _ = obj(BODY + "body = _b\n")
        v, _ = obj(BODY + "body = _b | bind(pose(rig, thigh_l=60, arm_l=(0,-60,0)))\n")
        moved = 0
        for p, q in zip(rest, v):
            d = math.dist(p, q)
            if p[0] < -0.01 and p[2] < 0.75 or p[0] < -0.17:
                self.assertLess(d, 1e-4, p)          # the right leg and arm stay
            if p[0] > 0.01 and p[2] < 0.45 and p[0] < 0.17:
                moved += 1
                self.assertGreater(d, 0.35, p)       # all of the left shin and foot goes
            if p[0] < 0.12 and 1.0 < p[2] < 1.1 and p[0] > 0:
                self.assertLess(d, 0.04, p)          # the arm does not drag the side of the chest
        self.assertGreater(moved, 50)

    def test_bind_to_bones(self):
        src = BODY + '''_eye = sphere(0.02, segs=8, rings=6, at=(0.04,-0.11,1.68))
p = pose(rig, head=(0,0,90), arm_l=70)
'''
        rest, _ = obj(src + "eye = _eye\n")
        v, _ = obj(src + 'eye = _eye | bind(p, "head")\n')
        for p, q in zip(rest, v):
            self.assertLess(math.dist((-p[1], p[0], p[2]), q), 1e-6)
        v, _ = obj(src + 'body = _b | bind(p, ["chest", "head"])\n')
        a, _ = obj(src + "body = _b\n")
        self.assertLess(max(math.dist(p, q) for p, q in zip(a, v) if p[2] < 0.8), 0.02)

    def test_reach(self):
        for s in (1, -1):
            for to in ((0.1 * s, -0.3, 0.3), (0.05 * s, 0.35, 0.25), (0.3 * s, 0, 0.4)):
                k = "l" if s > 0 else "r"
                out = logs(BODY + '''p = reach(pose(rig, hips=(5,0,20), move=(0,0.02,-0.03)), "foot_%s", %r, bend=(0,-1,0), turn=(0,0,0))
print(bone(p, "foot_%s"))
print(bone(p, "foot_%s", 1))
print(bone(rig, "foot_%s", 1), bone(rig, "foot_%s"))
print(bone(p, "shin_%s"), bone(p, "thigh_%s"))
''' % (k, to, k, k, k, k, k, k))
                got, tip = json.loads(out[0]), json.loads(out[1])
                self.assertLess(math.dist(got, to), 1e-9)
                t0, h0 = [json.loads(x) for x in out[2].replace("] [", "]\n[").splitlines()]
                for i in range(3):                                      # turn= sets the foot flat
                    self.assertAlmostEqual(tip[i] - got[i], t0[i] - h0[i], places=9)
                knee, hip = [json.loads(x) for x in out[3].replace("] [", "]\n[").splitlines()]
                u = [b - a for a, b in zip(hip, got)]
                f = sum((k - h) * x for k, h, x in zip(knee, hip, u)) / sum(x * x for x in u)
                self.assertLess(knee[1] - hip[1] - f * u[1], 0)         # the knee points forward
        r = json.loads(run(BODY + 'p = reach(rig, "foot_l", (0.1,0,-3))\nbody = _b | bind(p)\n', "--json").stdout)
        self.assertTrue(any("short of its target" in w for w in r["warnings"]), r)

    def test_presets_and_fitting(self):
        for name in ("biped", "bird", "quadruped"):
            text = logs('print(skeleton("%s", 2))\n' % name)[0]
            self.assertIn("_l ", text)
            self.assertEqual(text.count("_l ("), text.count("_r ("))
        out = logs('''rig = skeleton("biped", 1.8, forearm_l=(0.3,0.02,1.2), add=[("thumb_l",(0.6,-0.05,0.9),(0.6,-0.1,0.88),"hand_l")])
print(bone(rig, "forearm_r"), bone(rig, "arm_r", 1), bone(rig, "head", 1), bone(rig, "thumb_r", 1))
''')
        self.assertEqual(out[0].split("] ")[0], "[-0.3, 0.02, 1.2")
        self.assertIn("[-0.3, 0.02, 1.2] [-0.3, 0.02, 1.2]", out[0])

        # Added points are where they are, whatever the size.
        self.assertIn("[0.6, -0.1, 0.88]", logs('print(bone(skeleton("biped", 1.8, add=[("thumb_l",(0.6,-0.05,0.9),(0.6,-0.1,0.88),"hand_l")]), "thumb_l", 1))\n')[0])

    def test_the_inside_of_a_mouth_goes_with_the_face(self):
        head = '''rig = skeleton("biped", 1.7, forearm_l=(0.3,-0.12,1.2), hand_l=(0.12,-0.32,1.45))
_face = join(sphere(0.12, at=(0,-0.02,1.6)), cyl(0.06,0.25,z0=1.33)) | remesh(0.012)
_mouth = _face | cut(box(0.08,0.05,0.05, at=(0,-0.085,1.56))) | cut(box(0.05,0.1,0.016, at=(0,-0.13,1.56)))
_b = join(tube([(0,0,1.1),(0,0,1.36)], 0.13), limb([(0,0,1.36),(0.18,0,1.37),(0.3,-0.12,1.2), (0.12,-0.32,1.45)], 0.05) | mirror(x), _mouth) | remesh(0.007)
b = _b | bind(%s)
'''
        rest, faces = obj(BODY + head % "rig")
        # The hands are before the lips, whose inner side faces the head: the bones there are far off.
        inside = [i for i, p in enumerate(rest) if abs(p[0]) < 0.045 and -0.115 < p[1] < -0.055 and 1.53 < p[2] < 1.59]
        self.assertGreater(len(inside), 50)
        inside = set(inside)
        edges = {(a, b) for f in faces for w in [[int(x.split('/')[0]) - 1 for x in f.split()[1:]]] for a, b in zip(w, w[1:] + w[:1]) if a in inside}
        for turn, limit in (("arm_l=(0,60,0), arm_r=(0,60,0), forearm_l=90", 1e-3), ("head=(20,0,40)", 0.7)):
            now, _ = obj(BODY + head % ("pose(rig, %s)" % turn))
            jump = max(math.dist([x - y for x, y in zip(now[i], rest[i])], [x - y for x, y in zip(now[j], rest[j])]) / (math.dist(rest[i], rest[j]) + 0.002) for i, j in edges)
            self.assertLess(jump, limit, turn)

    def test_errors(self):
        two = '[("a",(0,0,0),(0,0,1)), ("b",(0,0,1),(0,0,2),"a")]'
        for src, want in [
            ("r = skeleton(%s)\np = pose(r, c=3)\n" % two, "no bone 'c'"),
            ('r = skeleton("biped")\np = pose(r, thig_l=3)\n', "did you mean 'thigh_l'"),
            ("r = skeleton(%s)\np = pose(r, a=\"x\")\n" % two, "degrees"),
            ('r = skeleton([("a",(0,0,0),(0,0,1),"b"), ("b",(0,0,1),(0,0,2),"a")])\n', "parent listed before it"),
            ('r = skeleton([("a",(0,0,0),(0,0,1),"zz")])\n', "parent listed before it"),
            ('r = skeleton([("a",(0,0,1),(0,0,1))])\n', "no length"),
            ('r = skeleton([("a",(0,0,1),(0,0,1/0))])\n', "zero"),
            ('r = skeleton([("a",(0,0,0),(0,0,1)), ("a",(0,0,1),(0,0,2))])\n', "name of its own"),
            ('r = skeleton([("a b",(0,0,0),(0,0,1))])\n', "name of its own"),
            ("r = skeleton([])\n", "1 to 120 bones"),
            ('r = skeleton("dragon")\n', "biped, bird, quadruped"),
            ("r = skeleton([3])\n", "is not (name, head, tail, parent)"),
            ("r = skeleton(%s, size=0)\n" % two, "no length"),
            ('r = skeleton("biped", size=-1)\n', "no length"),
            ('r = skeleton("biped", add="wing")\n', "biped, bird, quadruped"),
            ('r = skeleton("biped", add=5)\n', "biped, bird, quadruped"),
            ('r = skeleton([("a",(0,0,0),(0,0,1)),("b",(0,0,1),(0,0,2),1)])\n', "a parent listed before it"),
            ("r = skeleton([(\"b\" + str(i), (0,0,i), (0,0,i+1)) for i in range(200)])\n", "1 to 120 bones"),
            ("b = box(1,1,1) | bind(3)\n", "skeleton"),
            ("b = box(1,1,1) | pose(a=3)\n", "a skeleton"),
            ('r = skeleton(%s)\nb = box(1,1,1) | bind(r, "z")\n' % two, "no bone 'z'"),
            ('r = skeleton(%s)\nb = join(box(1,1,1)) | cut(box(3,3,3)) | bind(r)\n' % two, "empty"),
            ('r = skeleton(%s)\np = reach(r, "b", (0,0,1))\n' % two, "two above it"),
            ('r = skeleton("biped")\np = reach(r, "foot_l")\n', "reach"),
        ]:
            with self.subTest(src=src):
                r = run(src, ok=False)
                self.assertEqual(r.returncode, 1, (r.returncode, r.stdout))
                self.assertIn(want, r.stderr)
                self.assertNotIn("panic", r.stderr)

    def test_odd_input_does_not_panic(self):
        for src in ('b = box(1,1,1) | bind(skeleton([("a",(5,5,5),(5,5,6))]))\n',
                    'b = plane(1) | bind(skeleton("bird"))\n',
                    'b = sphere(1e-9) | bind(pose(skeleton("biped"), hips=(1e9,3,4)))\n',
                    'r = skeleton("biped")\nb = box(1,1,1) | bind(reach(r, "foot_l", bone(r, "thigh_l"), bend=(0,0,0)))\n',
                    'b = sheet(rows=[[(x,y,0) for x in range(4)] for y in range(4)]) | bind(pose(skeleton("quadruped"), hips=(0,0,1e-300)))\n'):
            with self.subTest(src=src):
                r = run(src, "--json", ok=False)
                self.assertIn(r.returncode, (0, 1), r.stderr)
                self.assertNotIn("nan", r.stdout.lower())


WALK = BODY + '''
render(frames=8, fps=8)
a = 25 * sin(2*pi*t)
p = pose(rig, thigh_l=a, thigh_r=-a, shin_l=-20, arm_l=-a, forearm_l=30+a, chest=(0,0,a/2), move=(0,0,0.02*cos(4*pi*t)))
_eye = sphere(0.02, segs=8, rings=6, at=(0.04,-0.11,1.68)) | mat(color=(0,0,0))
eye = _eye | bind(p, "head")
body = _b | bind(p) | smooth(60)
'''


class Gltf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = Glb(WALK)

    def test_structure(self):
        g, d = self.g, self.g.doc
        self.assertEqual(g.errors, [])
        self.assertEqual(len(d["skins"]), 1)                    # the eye and the body move alike
        self.assertEqual(sum("skin" in n for n in d["nodes"]), 2)
        joints = [d["nodes"][j]["name"] for j in d["skins"][0]["joints"]]
        self.assertEqual(len(joints), 46)
        self.assertIn("forearm_l", joints)
        self.assertIn("forearm_l_half", joints)
        for n in d["nodes"]:
            if "skin" in n:
                at = d["meshes"][n["mesh"]]["primitives"][0]["attributes"]
                for js, ws in zip(g.data(at["JOINTS_0"]), g.data(at["WEIGHTS_0"])):
                    self.assertAlmostEqual(sum(ws), 1.0, places=6)
                    self.assertTrue(all(w >= 0 for w in ws))
                    used = [j for j, w in zip(js, ws) if w > 0]
                    self.assertEqual(len(used), len(set(used)))
                    self.assertTrue(all(j < 46 for j in js))

    def test_clip_loops(self):
        g = self.g
        a = g.doc["animations"][0]
        for s in a["samplers"]:
            ts, vs = [x[0] for x in g.data(s["input"])], g.data(s["output"])
            self.assertTrue(ts[0] == 0 and ts[-1] == 1 and all(x < y and x * 8 % 1 == 0 for x, y in zip(ts, ts[1:])))
            self.assertLess(math.dist(vs[0], vs[-1]), 1e-6)
            if len(vs[0]) == 4:
                for q, r in zip(vs, vs[1:]):
                    self.assertAlmostEqual(sum(x * x for x in q), 1.0, places=6)
                    self.assertGreater(sum(x * y for x, y in zip(q, r)), 0)

    def test_viewer_shape_is_bobs_shape(self):
        for k in (0, 1, 3, 6):
            v, _ = obj(WALK.replace("sin(2*pi*t)", "sin(2*pi*%d/8)" % k).replace("cos(4*pi*t)", "cos(4*pi*%d/8)" % k))
            self.assertLess(gap(self.g.skin("body", k / 8), v), 2e-6)

    def test_still_pose(self):
        g = Glb(BODY + "body = _b | bind(pose(rig, arm_l=60))\n")
        self.assertEqual(g.errors, [])
        self.assertNotIn("animations", g.doc)
        self.assertLess(gap(g.skin("body"), obj(BODY + "body = _b | bind(pose(rig, arm_l=60))\n")[0]), 2e-6)

    def test_faces_that_get_a_middle_point(self):
        for shape in ("_b | bisect(normal=(0,0,-1), offset=-0.02)", "_b + box(0.3,0.3,0.3,at=(0,0,1.2)) - box(0.1,1,0.1,at=(0,0,1.2))",
                      "box(0.4,0.4,1.7,z0=0) + cyl(0.3,0.2,at=(0,0,1.7))", 'text3d("BOB 8", 0.3) | rot(90,0,0)'):
            with self.subTest(shape=shape):
                src = BODY + "body = %s | bind(pose(rig, arm_l=60, chest=(0,20,40), thigh_r=50))\n" % shape
                g = Glb(src)
                self.assertEqual(g.errors, [])
                self.assertLess(gap(g.skin("body"), obj(src)[0]), 2e-6)

    def test_examples(self):
        path = "warning: --out left out path: add --scene to write all parts\n"
        for name, parts, said in (("bird_flight", 6, ""), ("walk_cycle", 12, path)):
            with self.subTest(name=name):
                src = (Path(__file__).parent.parent / "examples" / (name + ".pipe")).read_text()
                g = Glb(src)
                self.assertEqual((g.errors, g.out.stderr), ([], said))
                self.assertEqual(sum("skin" in n for n in g.doc["nodes"]), parts)
                self.assertEqual((len(g.doc["nodes"]) > parts, len(g.doc["skins"]), len(g.doc["animations"])), (True, 1, 1))

    def test_two_characters_and_plain_parts(self):
        g = Glb(ARM + '''
render(frames=4, fps=4)
one = _arm | bind(pose(rig, lower=30*sin(2*pi*t)))
two = _arm | bind(pose(rig, lower=60*sin(2*pi*t), move=(1,0,0)))
floor = box(3,3,0.1,z0=-0.1)
group("set", ["floor", "one"], pivot=(0,0,1))
''', "--scene")
        self.assertEqual(g.errors, [])
        self.assertEqual(len(g.doc["skins"]), 2)
        self.assertNotIn("skin", g.node("floor"))

    def test_changed_after_bind_is_a_still(self):
        g = Glb(ARM + "arm = _arm | bind(pose(rig, lower=90)) | move(0,0,3)\n")
        self.assertNotIn("skins", g.doc)
        self.assertIn("bind last", g.out.stderr)
        with TemporaryDirectory() as d:
            # Once for two files, and also where the frames of a render run the script again.
            src = ARM + "arm = _arm | bind(pose(rig, lower=90)) | move(0,0,3)\n"
            for more in (["--out", f"{d}/b.glb"], ["--render", f"{d}/a.gif", "--frames", "2", "--size", "8", "--spp", "1"]):
                r = subprocess.run([BOB, "eval", "--json", "--out", f"{d}/a.glb", *more, "-"], input=src,
                                   text=True, capture_output=True, timeout=30)
                self.assertEqual((r.returncode, r.stderr), (0, ""))
                self.assertEqual(sum("bind last" in w for w in json.loads(r.stdout)["warnings"]), 1)

    def test_names_with_quotes(self):
        g = Glb("""
rig = skeleton([('a"b', (0,0,0), (0,0,1)), ("c\\d", "-", (0,0,2), 'a"b')])
x = cyl(0.1, 2, z0=0) | bind(rig)
""")
        self.assertEqual(g.errors, [])
        names = [n.get("name") for n in g.doc["nodes"]]
        for n in ('a"b', 'a"b_half', "c\\d", "c\\d_half"):
            self.assertIn(n, names)

    def test_same_bytes_again(self):
        self.assertEqual(self.g.raw, Glb(WALK).raw)


if __name__ == "__main__":
    unittest.main()
