"""Run with python tools/reel/test_reel.py. reel runs on POSIX; on Windows the symlink
test needs a privilege, so it is skipped there."""
import os
import tempfile
import unittest

import reel


class BinLinkTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "creating a symlink needs a privilege on Windows")
    def test_a_later_binary_replaces_the_earlier_link(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.path.join(d, "old", "bob-linux-x86_64")
            new = os.path.join(d, "new", "bob-linux-x86_64")
            for p in (old, new):
                os.makedirs(os.path.dirname(p))
                open(p, "w").close()
            a = reel.bin_link(os.path.join(d, "envbin"), old)
            b = reel.bin_link(os.path.join(d, "envbin"), new)
            # Same file name, so the same PATH folder, but `bob` must now be the new one.
            self.assertEqual(a, b)
            self.assertEqual(os.readlink(os.path.join(b, "bob")), os.path.abspath(new))


if __name__ == "__main__":
    unittest.main()
