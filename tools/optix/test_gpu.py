"""Packing and failure tests, plus optional end-to-end GPU checks."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from animation import save_png
from bob_scene import _bob_command, read_scene
from setup_scene import prepare

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parents[1] / "examples"
SCENE = EXAMPLES / "rounded_edges.pipe"


class PackingTests(unittest.TestCase):
    def test_rounded_edges(self):
        data = read_scene(SCENE)
        normals, mats, lights, scene, _ = prepare(data, 640, 360)
        n = len(data["ids"])
        self.assertEqual(normals.shape, (6 * n, 3))
        np.testing.assert_array_equal(normals[: 3 * n], data["normals"])
        neighbors = normals[3 * n :].reshape(-1, 3, 3)
        rounded = mats[data["ids"], 1, 3] > 0
        self.assertTrue(np.any(neighbors[rounded]))
        self.assertFalse(np.any(neighbors[~rounded]))
        self.assertEqual(lights.shape, (2, 4, 4))
        self.assertEqual(scene.shape, (12, 4))
        for array in (normals, mats, lights, scene):
            self.assertTrue(array.flags.c_contiguous)
            self.assertEqual(array.dtype, np.float32)
            self.assertTrue(np.isfinite(array).all())

    def test_invalid_geometry(self):
        data = read_scene(SCENE)
        data["ids"][0] = len(data["materials"])
        with self.assertRaisesRegex(ValueError, "material ID"):
            prepare(data, 64, 32)
        data["vertices"][0, 0] = np.nan
        with self.assertRaisesRegex(ValueError, "finite"):
            prepare(data, 64, 32)

    def test_world_lighting(self):
        data = read_scene(SCENE)
        data["lights"] = []
        data["world"] = {"strength": 0.2}
        self.assertEqual(prepare(data, 32, 32)[2].shape, (0, 4, 4))
        data["world"].update(sun=(0, 0, 1), sun_strength=2, fog=0.1)
        _, _, lights, _, warnings = prepare(data, 32, 32)
        self.assertEqual(lights[0, 0, 3], 3)
        self.assertEqual(lights[0, 1, 3], 1)
        self.assertTrue(any("fog" in w for w in warnings))

    def test_failed_png_write_preserves_original(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "old.png"
            output.write_bytes(b"old")
            with (
                patch.object(Image.Image, "save", side_effect=OSError("write failed")),
                self.assertRaises(OSError),
            ):
                save_png(output, np.zeros((8, 8, 4), np.float32))
            self.assertEqual(output.read_bytes(), b"old")
            self.assertEqual(list(output.parent.iterdir()), [output])


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "test output.png"
        self.out.write_bytes(b"old")

    def invoke(self, *options, script=SCENE, success=False):
        cmd = [
            sys.executable,
            str(HERE / "bob_gpu.py"),
            "--json",
            "--out",
            str(self.out),
            *options,
            str(script),
        ]
        proc = subprocess.run(cmd, capture_output=True, check=False, timeout=120)
        self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr or proc.stdout)
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], success)
        if not success:
            self.assertEqual(self.out.read_bytes(), b"old")
        return report

    def test_input_errors(self):
        for args, message in [
            (["--device", "-1"], "device"),
            (["--device", "4294967296"], "device"),
            (["--spp", "0"], "samples"),
            (["--size", "1x0"], "dimensions"),
            (["--size", "40000x2"], "dimensions"),
            (["--size", "12"], "WIDTHxHEIGHT"),
        ]:
            with self.subTest(args=args):
                self.assertIn(message, self.invoke(*args)["error"])
        error = self.invoke("--frames", "0", script=EXAMPLES / "animation.pipe")["error"]
        self.assertIn("frames", error)

    def test_no_cpu_fallback(self):
        with patch.dict(os.environ, BOB_OPTIX_BUILD_DIR=str(self.out.parent)):
            self.assertIn("Build the OptiX renderer", self.invoke()["error"])

    @unittest.skipUnless(os.environ.get("BOB_TEST_OPTIX") == "1", "requires CUDA and OptiX")
    def test_device_and_denoiser(self):
        bad = self.invoke("--device", "2147483647")
        self.assertIn("Invalid CUDA device ordinal", bad["error"])
        for denoise in (False, True):
            args = ["--size", "160x90", "--spp", "8", "--device", "0"]
            if not denoise:
                args.append("--no-denoise")
            result = self.invoke(*args, success=True)
            self.assertTrue(result["device"])
            self.assertEqual(result["ordinal"], 0)
            self.assertEqual(result["spp"], 8)
            self.assertGreater(result["trace_ms"], 0)
            self.assertEqual(result["denoise_ms"] > 0, denoise)
            with Image.open(self.out) as image:
                self.assertEqual((image.format, image.size), ("PNG", (160, 90)))
                self.assertGreater(np.asarray(image).std(), 10)

    def render_pair(self, script):
        self.invoke(script=script, success=True)
        ref = self.out.with_name("reference.png")
        cwd = ref.parent.parent
        subprocess.run(
            [*_bob_command(), "render", "--out", ref.relative_to(cwd).as_posix(), "-"],
            cwd=cwd,
            input=script.read_bytes(),
            check=True,
            capture_output=True,
            timeout=120,
        )
        with Image.open(self.out) as gpu, Image.open(ref) as cpu:
            self.assertEqual(gpu.size, cpu.size)
            rgb = np.asarray(gpu.convert("RGB"), dtype=float)
            expected = np.asarray(cpu.convert("RGB"), dtype=float)
        return rgb, expected

    @unittest.skipUnless(os.environ.get("BOB_TEST_OPTIX") == "1", "requires CUDA and OptiX")
    def test_furnace_against_bob(self):
        # The uniform world makes differences in exposure and light transport easy to see.
        rgb, expected = self.render_pair(EXAMPLES / "furnace_test.pipe")
        self.assertLess(np.abs(rgb - expected).mean(), 2)
        self.assertAlmostEqual(
            rgb[40:80, 60:100].mean(), expected[40:80, 60:100].mean(), delta=1
        )

    @unittest.skipUnless(os.environ.get("BOB_TEST_OPTIX") == "1", "requires CUDA and OptiX")
    def test_refraction_against_bob(self):
        # Put either the panel or the camera inside the glass. Crossing both
        # faces would cancel the two radiance factors and hide the error.
        script = self.out.with_suffix(".pipe")
        for eye, panel in ((4, 0), (0, -2)):
            with self.subTest(eye=eye):
                script.write_text(
                    "glass=box(6,6,2) | mat(color=(1,1,1),transmission=1,roughness=0,ior=1.5)\n"
                    f"panel=box(5,5,0.1,at=(0,0,{panel})) | mat(emissive=(1,1,1),emission=0.125)\n"
                    "world(color=(0,0,0))\n"
                    f"camera((0,0,{eye}),(0,0,-3),fov=12)\n"
                    "render(ground=false,denoise=false,bounces=1,bloom=0,size=(48,32),spp=512,seed=41)",
                    encoding="utf-8",
                )
                rgb, expected = self.render_pair(script)
                self.assertGreater(expected.mean(), 0)
                self.assertLess(np.abs(rgb - expected).mean(), 2)

    @unittest.skipUnless(os.environ.get("BOB_TEST_OPTIX") == "1", "requires CUDA and OptiX")
    def test_no_lights_and_extreme_exposure(self):
        script = self.out.with_suffix(".pipe")
        script.write_text(
            "part=box(1,1,1)\nworld(color=(1,1,1))\n"
            "render(size=32,ground=false,spp=1,bounces=0,exposure=100,denoise=false)",
            encoding="utf-8",
        )
        result = self.invoke(script=script, success=True)
        self.assertFalse(result["denoise"])
        self.assertEqual(result["lights"], 0)
        with Image.open(self.out) as image:
            self.assertEqual(image.size, (32, 32))
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
