"""CPU scene-selection checks and optional CUDA geometry parity checks."""

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import bob_scene
import terrain

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


class TerrainTests(unittest.TestCase):
    def test_defaults_rounding_and_arguments(self):
        name, script, args, nx, ny, octaves = terrain._plan("tile=terrain()")
        self.assertEqual((name, script), ("tile", "tile=terrain(res=2)"))
        np.testing.assert_array_equal(args, [10, 10, 2, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual((nx, ny, octaves), (128, 128, 6))
        source = """# tile = terrain(12) | move(1)
tile =
  terrain(4, 2, .8,
    seed=-2.5, octaves=20, res=17.9, flat=[0,-1,2], scale=2e-3,
    ridged=true, falloff=.1,)
  | mat("stone#1")
camera((0,-2,2),(0,0,0))"""
        _, script, args, nx, ny, octaves = terrain._plan(source)
        self.assertEqual(script, source.replace("res=17.9", "res=2"))
        self.assertEqual((nx, ny, octaves), (17, 9, 12))
        np.testing.assert_array_equal(args, [4, 2, 0.8, -2.5, 1, 0.1, 0.002, 0, -1, 2])

    def test_unsafe_rewrites_are_declined(self):
        for source in (
            "_hidden=terrain()",
            "tile=terrain() | move(1)",
            "tile=terrain()\n# comment\n | mat('alpine')\n | scale(2)",
            "tile=terrain() | mat(part=box(1))",
            "tile=terrain() | mat('rock') + box(1)",
            "tile=terrain(at=(1,2,3))",
            "tile=terrain(sx=3,4)",
            "tile=terrain(res=10,res=12)",
            "tile=terrain(seed=t)",
            "tile=terrain(res=30+2)",
            "tile=terrain(res=0x20)",
            "def terrain()=box(1)\ntile=terrain()",
            "def mat(x)=x|cut(cyl(1,1))\ntile=terrain()|mat()",
            "tile=terrain(); foo=box(1) | cut(tile)",
            "tile=terrain()\nprint(volume(tile))",
            "tile=terrain();del('tile')",
            "tile=terrain();tile=box(1)",
            "tile=terrain();other=terrain()",
            "true=0; tile=terrain(ridged=true)",
            'print("tile=terrain()")',
        ):
            with self.subTest(source=source):
                self.assertIsNone(terrain.model(source, None, 0))

    def test_invalid_resolution_cannot_be_hidden_by_surrogate(self):
        for res in ("1", "2048.1", "1e999"):
            with self.assertRaisesRegex(ValueError, "terrain"):
                terrain.model(f"hill=terrain(res={res})", None, 0)

    def test_preserve_other_solids_and_settings(self):
        # A small stand-in for the kernel. Bob still evaluates the sample's
        # lake, materials, lighting, camera and render settings.
        vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, -1]], np.float64)
        faces = np.array([[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]], np.uint32)
        for example in ("terrain_mountains.pipe", "terrain_alpine.pipe"):
            path = EXAMPLES / example
            source = path.read_text(encoding="utf-8")
            with patch.object(terrain, "_generate", return_value=(vertices, faces, {})) as gen:
                data, _, _, info = terrain.model(source, path, 2)
            self.assertEqual(gen.call_args.args[1:], (220, 165, 6, 2))
            self.assertEqual((info["name"], info["triangles"]), ("range", 4))
            self.assertEqual(data["render"]["size"], [640, 400])
            self.assertEqual(data["camera"]["fov"], 45)
            self.assertEqual(data["world"]["sun_strength"], 4)
            mid = data["mesh_names"].index("range")
            own = np.repeat(data["ids"] == mid, 3)
            np.testing.assert_array_equal(data["vertices"][own], vertices[faces].reshape(-1, 3))
            expected_normals = np.repeat(np.array([[0, 0, 1], [0, -1, 0]]), 3, axis=0)
            np.testing.assert_array_equal(data["normals"][own][:6], expected_normals)
            self.assertEqual(data["parts"]["range"]["tris"], 4)
            if "lake" in data["mesh_names"]:
                lake = data["vertices"][~own]
                self.assertEqual(len(lake), 36)
                np.testing.assert_allclose(lake.max(axis=0), [-1.5, -1.5, -0.04])

    def test_export_skips_smoothing(self):
        points = np.eye(3)
        indices = np.array([[0, 1, 2]], np.uint32)
        with (
            patch.object(terrain, "_generate", return_value=(points, indices, {})),
            patch.object(terrain, "_shade") as shade,
        ):
            data, v, f, _ = terrain.model("tile=terrain(res=7)", None, 0, export=True)
        shade.assert_not_called()
        self.assertIs(v, points)
        self.assertIs(f, indices)
        self.assertEqual(len(data["ids"]), 0)

    @unittest.skipUnless(os.getenv("BOB_TEST_OPTIX") == "1", "requires a CUDA device")
    def test_cuda_matches_stock_bob(self):
        # Steep relief forces ear clipping. The lake intersects the last cap.
        for args in (
            "res=2",
            # Same grid with a warped cell and a nearly planar one.
            "10,10,2,res=3",
            "10,10,0.00001,res=3",
            "12,7,3,res=17,seed=-3.75,octaves=11,falloff=.15,flat=(1,2,1)",
            "14,8,120,res=19,seed=12,scale=.1,ridged=true,flat=(1,4,2)",
            "res=63,seed=3.2,octaves=12,ridged=true,scale=.8,flat=(0,2.2,1.1)",
        ):
            with self.subTest(args=args):
                source = f"ground_tile=terrain({args})"
                stock = bob_scene.read_scene(None, source=source)
                data, vertices, faces, info = terrain.model(source, None, 0)
                json.dumps(info, allow_nan=False)
                self.assertGreater(info["compute_ms"], 0)
                self.assertEqual(info["ordinal"], 0)
                self.assertTrue(info["device"])
                self.assertEqual(vertices.dtype, np.float64)
                self.assertEqual(faces.dtype, np.uint32)
                self.assertEqual(len(faces), stock["parts"]["ground_tile"]["tris"])
                np.testing.assert_array_equal(
                    data["vertices"], vertices[faces].astype("f4").reshape(-1, 3)
                )
                np.testing.assert_allclose(
                    data["vertices"], stock["vertices"], atol=1e-7, rtol=1e-6
                )
                np.testing.assert_allclose(np.linalg.norm(data["normals"], axis=1), 1, atol=1e-6)
                edges = np.concatenate((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
                _, counts = np.unique(np.sort(edges, axis=1), axis=0, return_counts=True)
                np.testing.assert_array_equal(counts, 2)
