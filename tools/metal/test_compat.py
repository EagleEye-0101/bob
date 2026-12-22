"""The Metal compatibility conversion and patches apply to the current sources."""
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from compat import convert  # noqa: E402
from build import prepare  # noqa: E402


class Compat(unittest.TestCase):
    def test_real_and_text_convert(self):
        for name in ("real", "text"):
            with self.subTest(name=name):
                source = (ROOT / "src" / (name + ".rt")).read_text(encoding="utf-8")
                code = convert(name, source)
                self.assertIn("pub ", code)
                self.assertNotIn("#[unconfined]", code)

    @unittest.skipUnless(shutil.which("patch"), "patch is not installed")
    def test_prepare_applies_to_current_sources(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            prepare(work)
            for name in ("main.rs", "cli.rs", "render.rs", "real.rs", "text.rs"):
                self.assertTrue((work / name).is_file(), name)
            self.assertTrue((work / "main.rs").stat().st_size > 0)


if __name__ == "__main__":
    unittest.main()
