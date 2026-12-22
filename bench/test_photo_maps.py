#!/usr/bin/env python3
"""Exercise native photo maps in Bob's path tracer using generated Radiance RGBE tiles.

Run with BOB=/path/to/bob python3 bench/test_photo_maps.py.
"""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BOB = Path(os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin/bob")).resolve()
WIDTH, HEIGHT = 48, 40


def write_tile(path, rgb, exponent=128):
    # Eight columns use the standard Radiance scanline marker and literal packets.
    # With exponent 128, each mantissa decodes to its byte value divided by 256.
    size = 8
    data = bytearray(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 8 +X 8\n")
    for _ in range(size):
        data.extend((2, 2, 0, size))
        for channel in zip(*[(*rgb(x), exponent) for x in range(size)]):
            data.extend((size, *channel))
    path.write_bytes(data)


class PhotoMaps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def render(self, material, preset="sample", error=None, ground=False, y=0):
        script = self.dir / "tile.pipe"
        obj = f'panel = box(2, 2, 0.15, at=(0,{y},0)) | mat("{preset}", {material})'
        if ground:
            obj = f'panel = box(0.1,0.1,0.1)\nground({material})'
        script.write_text(f"""\
{obj}
world(color=(0.6,0.6,0.6),strength=0.2)
light("area",at=(-1,{y-1},3),look=(0,{y},0),size=1.2,power=35)
camera((0,{y-2},3),(0,{y},0),fov=36)
render(size=({WIDTH},{HEIGHT}),spp=12,bounces=2,seed=17,threads=1,denoise=false,ground={str(ground).lower()})
""", encoding="utf-8")
        frame = self.dir / "tile.y4m"
        frame.unlink(missing_ok=True)
        run = subprocess.run([str(BOB), "render", "-q", "--out", frame.name, script.name],
                             cwd=self.dir, capture_output=True, text=True, timeout=30)
        if error:
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(error, run.stderr)
            self.assertFalse(frame.exists())
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        header, marker, pixels = frame.read_bytes().split(b"\n", 2)
        self.assertTrue(header.startswith(f"YUV4MPEG2 W{WIDTH} H{HEIGHT} ".encode()))
        self.assertEqual(marker, b"FRAME")
        self.assertIn(b"C420jpeg", header.split())
        self.assertEqual(len(pixels), WIDTH * HEIGHT * 3 // 2)
        return pixels

    def assert_maps_differ(self, a, b):
        self.assertGreater(sum(x != y for x, y in zip(a, b)), 100)

    def test_uniform_color_map_matches_linear_color_and_reads_changed_bytes(self):
        tile = self.dir / "albedo.hdr"
        write_tile(tile, lambda x: (128, 16, 8))
        mapped = self.render('texture="albedo.hdr"')
        # Photo maps are linear; colour numbers are sRGB, here linear 0.5, 0.0625, 0.03125.
        self.assertEqual(mapped, self.render("color=(0.735356983,0.277304177,0.193946850)"))
        # Reuse the same material and path, changing only the image content.
        write_tile(tile, lambda x: (8, 16, 128))
        self.assert_maps_differ(mapped, self.render('texture="albedo.hdr"'))

    def test_uniform_roughness_map_matches_numeric_roughness(self):
        write_tile(self.dir / "roughness.hdr", lambda x: (32, 32, 32))
        base = "color=(0.7,0.7,0.7),metallic=1,"
        mapped = self.render(base + 'rough_tex="roughness.hdr"')
        self.assertEqual(mapped, self.render(base + "roughness=0.125"))
        self.assert_maps_differ(mapped, self.render(base + "roughness=0.75"))

    def test_clearcoat_mask_overrides_weight_without_resetting_base(self):
        tile = self.dir / "coat.hdr"
        write_tile(tile, lambda x: (128,) * 3)
        base = "color=(0.12,0.18,0.3),roughness=0.65,"
        mask = base + 'clearcoat=0.25,clearcoat_tex="coat.hdr"'
        self.assertEqual(self.render(mask), self.render(base + "clearcoat=0.5"))
        write_tile(tile, lambda x: (0,) * 3)
        bare = self.render(base + "clearcoat=0")
        self.assertEqual(self.render(mask), bare)
        checker = 'shader="checker",color2=(0.2,0.3,0.4),'
        self.assertEqual(self.render(checker + mask), self.render(checker + base + "clearcoat=0"))
        write_tile(tile, lambda x: (0 if x < 4 else 255,) * 3)
        self.assert_maps_differ(self.render(mask), bare)

    def test_clearcoat_clamps_hdr_and_preserves_preset_color(self):
        write_tile(self.dir / "coat.hdr", lambda x: (192,) * 3, exponent=129)
        mapped = self.render('clearcoat_tex="coat.hdr"', preset="rubber")
        self.assertEqual(mapped, self.render("clearcoat=1", preset="rubber"))

    def test_clearcoat_with_other_maps(self):
        write_tile(self.dir / "base.hdr", lambda x: (48, 32, 16))
        write_tile(self.dir / "rough.hdr", lambda x: (192,) * 3)
        write_tile(self.dir / "bump.hdr", lambda x: (32 if x < 4 else 128,) * 3)
        write_tile(self.dir / "coat.hdr", lambda x: (128,) * 3)
        base = 'texture="base.hdr",rough_tex="rough.hdr",bump_tex="bump.hdr",bump=0.2,'
        mask = base + 'clearcoat_tex="coat.hdr"'
        self.assertEqual(self.render(mask), self.render(base + "clearcoat=0.5"))

    def test_clearcoat_tile_scale(self):
        mask = 'color=(0.12,0.18,0.3),clearcoat_tex="coat.hdr"'
        write_tile(self.dir / "coat.hdr", lambda x: (0 if x < 4 else 255,) * 3)
        self.assert_maps_differ(self.render(mask + ",tscale=1"), self.render(mask + ",tscale=2"))

    def test_clearcoat_paths(self):
        for name in ("rough_tex", "clearcoat_tex"):
            for path in ("", "   "):
                self.render(f'{name}="{path}"', error="non-empty texture path")
        write_tile(self.dir / "coat mask.hdr", lambda x: (128,) * 3)
        self.assertEqual(self.render('clearcoat_tex="coat mask.hdr"'), self.render("clearcoat=0.5"))

    def test_ground_clearcoat_uses_linear_luminance(self):
        write_tile(self.dir / "red.hdr", lambda x: (128, 0, 0))
        mapped = self.render('clearcoat_tex="red.hdr"', ground=True)
        self.assertEqual(mapped, self.render("clearcoat=0.1063", ground=True))
        self.assert_maps_differ(mapped, self.render("clearcoat=0.5", ground=True))

    def test_clearcoat_projection_precedes_height_map(self):
        # The visible top and front sample x near zero, where the coat is black.
        # Tilting the projection normal first would mix in white at y near four.
        write_tile(self.dir / "stripe.hdr", lambda x: (255 if 2 <= x < 6 else 0,) * 3)
        write_tile(self.dir / "ridge.hdr", lambda x: (255 if x % 2 else 0,) * 3)
        base = 'roughness=0.6,bump_tex="ridge.hdr",bump=1,tscale=8,round=0,'
        mapped = self.render(base + 'clearcoat_tex="stripe.hdr"', y=4)
        self.assertEqual(mapped, self.render(base + "clearcoat=0", y=4))
        self.assert_maps_differ(mapped, self.render(base + "clearcoat=1", y=4))

    def test_glb_warns_about_mask_loss(self):
        for material in ('a=box(1,1,1)|mat', 'a=box(1,1,1)\nground'):
            run = subprocess.run([str(BOB), "eval", "--full", "--out", "tile.glb", "-"],
                                 input=material + '(clearcoat_tex="coat.hdr")\n',
                                 cwd=self.dir, capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(any("clearcoat_tex" in w for w in json.loads(run.stdout)["warnings"]))

    def test_missing_clearcoat_map(self):
        self.render('clearcoat_tex="missing.hdr"', error="can't read the picture missing.hdr")

    def test_spatial_bump_map_changes_shading_only_when_enabled(self):
        write_tile(self.dir / "height.hdr", lambda x: (128 if x < 4 else 32,) * 3)
        base = "color=(0.7,0.7,0.7),roughness=0.35"
        mapped = base + ',bump_tex="height.hdr",tscale=1'
        disabled = self.render(mapped + ",bump=0")
        self.assertEqual(disabled, self.render(base))
        self.assert_maps_differ(disabled, self.render(mapped + ",bump=2"))

    def test_flat_hdr_reads_like_run_length(self):
        rgb = lambda x: (128 + 8 * x, 32, 200 - 8 * x)
        write_tile(self.dir / "tile.hdr", rgb)
        want = self.render('texture="tile.hdr",tscale=1')
        head = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 8 +X 8\n"
        flat = b"".join(bytes((*rgb(x), 128)) for x in range(8)) * 8
        (self.dir / "tile.hdr").write_bytes(head + flat)
        self.assertEqual(want, self.render('texture="tile.hdr",tscale=1'))
        (self.dir / "tile.hdr").write_bytes(head + flat[:-1])
        self.render('texture="tile.hdr",tscale=1', error="can't read the picture")

    def test_black_without_a_surface_is_black(self):
        black = "color=(0,0,0),roughness=1,ior="
        self.assert_maps_differ(self.render(black + "1"), self.render(black + "1.45"))
        self.assertEqual(self.render(black + "1.45"), self.render(black + "1.5"))


if __name__ == "__main__":
    unittest.main()
