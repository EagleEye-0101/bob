"""Read Bob's core 3MF exports without Bob's implementation."""
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

BOB = Path(os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin/bob")).resolve()
CORE = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
CUBE = 'units("mm"); cube = box(2)'
MODEL = "3D/3dmodel.model"


def evaluate(script, path, *opts):
    return subprocess.run([BOB, "eval", "--out", path, *opts, "-"],
                          text=True, input=script, capture_output=True, timeout=10)


class Core3MF(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "result.3mf"

    def export(self, script, *opts):
        run = evaluate(script, self.path, *opts)
        self.assertEqual(run.returncode, 0, run.stderr)
        first = self.path.read_bytes()
        with ZipFile(self.path) as archive:
            self.assertEqual(set(archive.namelist()), {MODEL, "[Content_Types].xml", "_rels/.rels"})
            self.assertIsNone(archive.testzip())
            self.assertTrue(all(entry.compress_type == ZIP_DEFLATED for entry in archive.infolist()))
            model = ET.fromstring(archive.read(MODEL))
        run = evaluate(script, self.path, *opts)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.path.read_bytes(), first)
        return model

    def test_3mf_retains_named_geometry_and_colors(self):
        model = self.export('units("mm"); red=box(10)|color(1,0,0); '
                            'blue=box(2,4,6,at=(15,2,3))|color(0,0,1)', "--scene")
        self.assertEqual(model.get("unit"), "millimeter")
        resources = model.find(CORE + "resources")
        base = resources.find(CORE + "basematerials")
        build = model.find(CORE + "build")
        objects = {o.get("name"): o for o in resources.findall(CORE + "object")}
        self.assertEqual(set(objects), {"red", "blue"})
        self.assertEqual({b.get("objectid") for b in build}, {o.get("id") for o in objects.values()})
        for name, rgb, extent, center in (("red", "#FF0000", (10, 10, 10), (0, 0, 0)),
                                           ("blue", "#0000FF", (2, 4, 6), (15, 2, 3))):
            obj = objects[name]
            self.assertEqual(obj.get("pid"), base.get("id"))
            self.assertEqual(base[int(obj.get("pindex"))].get("displaycolor"), rgb)
            vertices = obj.findall(".//" + CORE + "vertex")
            triangles = obj.findall(".//" + CORE + "triangle")
            self.assertEqual((len(vertices), len(triangles)), (8, 12))
            for i, axis in enumerate("xyz"):
                coords = [float(v.get(axis)) for v in vertices]
                self.assertAlmostEqual(max(coords) - min(coords), extent[i])
                self.assertAlmostEqual((max(coords) + min(coords)) / 2, center[i])
            edges = {}
            for t in triangles:
                a, b, c = (int(t.get(k)) for k in ("v1", "v2", "v3"))
                for edge in ((a, b), (b, c), (c, a)):
                    self.assertNotIn(edge, edges)
                    edges[edge] = True
            self.assertTrue(all((b, a) in edges for a, b in edges), name)

    def test_default_units_and_last_part(self):
        model = self.export("ignored=box(1); cube=box(0.02)")
        objects = model.findall(".//" + CORE + "object")
        self.assertEqual([o.get("name") for o in objects], ["cube"])
        x = [float(v.get("x")) for v in model.findall(".//" + CORE + "vertex")]
        self.assertAlmostEqual(max(x) - min(x), 20)

    def test_uses_the_script_unit_aliases(self):
        for unit, scale in ((" Metres ", 1000), ("CENTIMETRES", 10),
                            ("millimeters", 1), ("Microns", .001),
                            ("inches", 25.4), ("feet", 304.8)):
            with self.subTest(unit=unit):
                model = self.export(f'units("{unit}"); block=box(2)')
                x = [float(v.get("x")) for v in model.findall(".//" + CORE + "vertex")]
                self.assertAlmostEqual(max(x) - min(x), 2 * scale)

    def extent(self, obj):
        """Lowest and highest corner of an object, in millimetres."""
        pts = [[float(v.get(k)) for k in "xyz"] for v in obj.findall(".//" + CORE + "vertex")]
        return [min(c) for c in zip(*pts)], [max(c) for c in zip(*pts)]

    def test_metres_and_millimetres_give_the_same_file(self):
        self.export("p = box(0.03, 0.02, 0.004) | cut(cyl(0.002, 0.01)) | color(1, 0, 0)")
        metres = self.path.read_bytes()
        self.export('units("mm"); p = box(30, 20, 4) | cut(cyl(2, 10)) | color(1, 0, 0)')
        self.assertEqual(self.path.read_bytes(), metres)

    def test_instances_are_named_solids_in_place(self):
        script = ('units("mm"); peg = cyl(1, 4, z0=0) | color(0, 1, 0)\n'
                  'inst(peg, at=[(0, 0, 0), (10, 0, 0), (0, 20, 5)], rot=[(0, 0, 0), (0, 90, 0), (0, 0, 0)], scale=2)\n'
                  'del("peg")')
        model = self.export(script, "--scene")
        objects = {o.get("name"): o for o in model.findall(".//" + CORE + "object")}
        self.assertEqual(sorted(objects), ["peg_0", "peg_1", "peg_2"])
        self.assertEqual(len(model.findall(CORE + "build/" + CORE + "item")), 3)
        for name, want in (("peg_0", ([-2, -2, 0], [2, 2, 8])), ("peg_1", ([10, -2, -2], [18, 2, 2])),
                           ("peg_2", ([-2, 18, 5], [2, 22, 13]))):
            for got, exp in zip(self.extent(objects[name]), want):
                for g, e in zip(got, exp):
                    self.assertAlmostEqual(g, e, places=5)

    def test_names_are_escaped(self):
        name = 'a<b & "c"'
        model = self.export("p = box(1) | mat(name='" + name + "', color=(1, 1, 1))\n"
                            "inst(p, at=[(0, 0, 0), (3, 0, 0)], name='" + name + "')", "--scene")
        self.assertIn(name + "_1", [o.get("name") for o in model.findall(".//" + CORE + "object")])
        self.assertIn(name, [b.get("name") for b in model.findall(".//" + CORE + "base")])

    def test_open_part_in_a_scene_is_named(self):
        mesh = self.path.with_suffix(".obj")
        mesh.write_text("v 0 0 0\nv 0 1 0\nv 1 0 0\nf 1 2 3\n", encoding="utf-8")
        run = evaluate(f'good = box(1); sheet = load("{mesh.as_posix()}")', self.path, "--scene")
        self.assertEqual(run.returncode, 1)
        self.assertIn("3MF: part 'sheet' is not watertight", run.stderr)
        self.assertFalse(self.path.exists())

    def test_an_empty_part_is_an_error(self):
        run = evaluate("a = box(1); b = a | intersect(box(1, at=(5, 0, 0)))", self.path)
        self.assertEqual(run.returncode, 1)
        self.assertIn("3MF: part 'b' is empty, flat or inside out", run.stderr)

    def test_format_overrides_the_suffix(self):
        self.export(CUBE)
        other = self.path.with_name("model.3mf.tmp")
        run = evaluate(CUBE, other, "--format", "3mf")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(other.read_bytes(), self.path.read_bytes())
        run = evaluate(CUBE, self.path, "--format", "stl")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.path.read_bytes()[:14], b"bob binary stl")

    def test_rejects_unknown_units_without_truncating_destination(self):
        self.path.write_text("previous")
        run = evaluate('units("invalid"); cube=box(1)', self.path)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("units: unknown unit", run.stderr)
        self.assertEqual(self.path.read_text(), "previous")

    def test_empty_scene_does_not_create_a_file(self):
        run = evaluate("a=1", self.path, "--scene")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("3MF: no parts to write", run.stderr)
        self.assertFalse(self.path.exists())

    def test_rejects_an_open_mesh_without_truncating_destination(self):
        triangle = self.path.with_suffix(".obj")
        triangle.write_text("v 0 0 0\nv 0 1 0\nv 1 0 0\nf 1 2 3\n", encoding="utf-8")
        self.path.write_bytes(b"previous")
        run = evaluate(f'units("mm"); sheet=load("{triangle.as_posix()}")', self.path)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("3MF: part 'sheet' is not watertight (3 open and 0 non-manifold edges)", run.stderr)
        self.assertEqual(self.path.read_bytes(), b"previous")

    def test_rejects_inside_out_and_flat_closed_meshes(self):
        mesh = self.path.with_suffix(".obj")
        for fourth in ("0 0 10", "2 2 0"):
            with self.subTest(fourth=fourth):
                mesh.write_text(f"v 0 0 0\nv 10 0 0\nv 0 10 0\nv {fourth}\n"
                                "f 1 2 3\nf 1 4 2\nf 1 3 4\nf 2 4 3\n",
                                encoding="utf-8")
                run = evaluate(f'units("mm"); solid=load("{mesh.as_posix()}")', self.path)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("3MF: part 'solid' is empty, flat or inside out", run.stderr)
                self.assertFalse(self.path.exists())

    def test_rejects_inconsistent_winding(self):
        mesh = self.path.with_suffix(".obj")
        mesh.write_text("v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 10\n"
                        "f 1 2 3\nf 1 2 4\nf 1 4 3\nf 2 3 4\n", encoding="utf-8")
        run = evaluate(f'units("mm"); solid=load("{mesh.as_posix()}")', self.path)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("3MF: part 'solid' is not watertight", run.stderr)
        self.assertFalse(self.path.exists())

    def test_retains_a_cavity_and_a_disjoint_positive_shell(self):
        mesh = self.path.with_suffix(".obj")
        source = ""
        for i, origin, size, inward in ((0, (0, 0, 0), 10, False),
                                        (4, (1, 1, 1), 1, True),
                                        (8, (15, 0, 0), 3, False)):
            for dx, dy, dz in ((0, 0, 0), (size, 0, 0), (0, size, 0), (0, 0, size)):
                source += f"v {origin[0] + dx} {origin[1] + dy} {origin[2] + dz}\n"
            for a, b, c in ((1, 3, 2), (1, 2, 4), (1, 4, 3), (2, 3, 4)):
                if inward:
                    b, c = c, b
                source += f"f {i+a} {i+b} {i+c}\n"
        mesh.write_text(source, encoding="utf-8")
        model = self.export(f'units("mm"); solids=load("{mesh.as_posix()}")')
        vertices = [tuple(float(v.get(k)) for k in "xyz")
                    for v in model.findall(".//" + CORE + "vertex")]
        triangles = [tuple(int(t.get(k)) for k in ("v1", "v2", "v3"))
                     for t in model.findall(".//" + CORE + "triangle")]
        self.assertEqual((len(vertices), len(triangles)), (12, 12))
        volume6 = 0
        for i, j, k in triangles:
            a, b, c = vertices[i], vertices[j], vertices[k]
            volume6 += sum(a[q] * (b[(q+1)%3] * c[(q+2)%3] - b[(q+2)%3] * c[(q+1)%3])
                           for q in range(3))
        self.assertEqual(volume6, 10**3 - 1**3 + 3**3)

    def test_batch_matches_single_export(self):
        src = self.path.parent / "block.pipe"
        src.write_text('units("mm"); block=box(4,5,6)', encoding="utf-8")
        self.export(src.read_text(encoding="utf-8"))
        run = subprocess.run([BOB, "eval", "--out-dir", src.parent, "--ext", "3mf", src],
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual((src.parent / "block.3mf").read_bytes(), self.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
