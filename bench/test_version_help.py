"""bob version names the project URL and eval/render accept --help."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest


BOB = os.environ.get("BOB", Path(__file__).resolve().parents[1] / "bazel-bin" / "bob")
URL = "https://github.com/Bndrwe/bob"


class VersionAndHelp(unittest.TestCase):
    def run_bob(self, *args, source=None):
        return subprocess.run([BOB, *args], input=source, text=True,
                              capture_output=True, timeout=10)

    def test_version_commands_print_version_and_project_url(self):
        for flag in ("version", "--version", "-V"):
            with self.subTest(flag=flag):
                result = self.run_bob(flag)
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stdout.splitlines()
                self.assertEqual(len(lines), 2)
                self.assertTrue(lines[0].startswith("bob "))
                self.assertEqual(lines[1], URL)

    def test_eval_and_render_help_print_usage_and_exit_zero(self):
        usage = self.run_bob("--help")
        self.assertEqual(usage.returncode, 0, usage.stderr)
        self.assertIn("bob eval [--json|--full]", usage.stdout)
        for args in (("eval", "--help"), ("eval", "-h"),
                     ("render", "--help"), ("render", "-h")):
            with self.subTest(args=args):
                result = self.run_bob(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, usage.stdout)

    def test_spec_is_the_text_it_was_packed_from(self):
        root = Path(__file__).resolve().parents[1]
        subprocess.run([sys.executable, root / "tools/text/pack.py", "--check"], check=True)
        self.assertEqual(self.run_bob("spec", "all").stdout, (root / "src/spec.txt").read_text())

    def test_help_does_not_evaluate_the_script(self):
        usage = self.run_bob("eval", "--help")
        for source in ("not valid (((", "p = box(1)\n"):
            with self.subTest(source=source):
                result = self.run_bob("eval", "--json", "--help", "-", source=source)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, usage.stdout)

    def test_json_eval_still_works(self):
        result = self.run_bob("eval", "--json", "-", source="p = box(1)\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        doc = json.loads(result.stdout)
        self.assertTrue(doc["ok"])
        self.assertIn("p", doc["parts"])


if __name__ == "__main__":
    unittest.main()
