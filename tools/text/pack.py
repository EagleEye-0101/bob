#!/usr/bin/env python3
"""Pack src/anim.txt and src/spec.txt into src/packed.rt, which Bob unpacks when it needs them.

Run it after each change to a text. With --check it only says whether src/packed.rt is up to date.
"""
import pathlib, sys, zlib

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def packed():
    anim, spec = ((SRC / (n + ".txt")).read_text().removesuffix("\n") for n in ("anim", "spec"))
    c = zlib.compressobj(9, zlib.DEFLATED, 15, 9)
    data = c.compress((anim + spec).encode()) + c.flush()
    lit = "".join("\\x%02x" % b for b in data[2:-4])
    return f'''// Made by tools/text/pack.py from anim.txt and spec.txt. Change those, not this.

/// How long the texts are: the motions, and both.
pub const ANIM: usize = {len(anim)};
pub const ALL: usize = {len(anim + spec)};

/// Both, as deflate (RFC 1951) data after two bytes.
pub const DATA: &[u8] = b"\\0\\0{lit}";
'''


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        ok = (SRC / "packed.rt").read_text() == packed()
        print("ok" if ok else "src/packed.rt is out of date: run tools/text/pack.py")
        sys.exit(not ok)
    (SRC / "packed.rt").write_text(packed())
