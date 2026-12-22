"""Translate Bob's Rattle modules to Rust 2021 in a disposable build directory.

This is specific to Bob. The Rust build keeps the runtime checks and does
not run Rattle's prover. The original .rt files remain the source of truth.
"""
import re


def float_helpers() -> str:
    """Rust's formatter gives the same text as Rattle's `print_float` for Bob's use."""
    return '''/// `x` as `{}` writes it: shortest round-trip digits, `inf` / `-inf` / `NaN`.
#[inline(never)]
pub fn put_f64(x: f64, out: &mut String) {
    let _ = std::fmt::Write::write_fmt(out, format_args!("{}", x));
}

/// `x` with exactly `prec` digits after the point, as `{:.prec}` writes it.
#[inline(never)]
pub fn put_fixed(x: f64, prec: usize, out: &mut String) {
    let _ = std::fmt::Write::write_fmt(out, format_args!("{:.*}", prec, x));
}
'''


def convert(name: str, source: str) -> str:
    """Adapt one module by stem, using 'kernel' for kernel/src/lib.rt."""
    def edit(old: str, new: str, expected: int = 1) -> None:
        nonlocal source
        count = source.count(old)
        if count != expected:
            raise ValueError(f"{name}: expected {expected} occurrence(s) of {old!r}, found {count}")
        source = source.replace(old, new)

    # These attributes and the Drop derive are specific to Rattle. Restrict
    # substitutions to whole attribute lines, leaving strings/comments alone.
    source = re.sub(r"^#\[(?:total|unconfined|derive\(Drop\))\]$", "", source, flags=re.M)
    source = re.sub(r"^#\[derive\(Drop, (\w+(?:, \w+)*)\)\]$", r"#[derive(\1)]", source, flags=re.M)
    if name in ("main", "kernel"):
        edit('#![targets("x86_64-linux")]', "")
    if name == "kernel":
        edit("ghost { from std.List use Mem, Nodup };", "")
        # Bob's contracts are single-line annotations immediately before a body.
        source = re.sub(r"^    ensures \{ [^{}\n]+ \}$(?=\n\{)", "", source, flags=re.M)
    elif name == "main":
        edit("mod at;", "mod kernel;\nmod at;")
    elif name in ("mesh", "export"):
        edit("kernel::", "crate::kernel::")
    elif name == "cli":
        # Rattle's write-failure handler takes a message and a source location.
        edit("core::panicking::abort_at(", "write_failed(", 2)
        source += '\nfn write_failed(msg: &str, _: &[u8]) -> ! { panic!("{msg}") }\n'
    elif name == "lang":
        edit("asked.span(", "asked.as_str().span(")
    elif name == "render":
        # Bob 1.0 uses portable SIMD, still unstable in rustc. Keep stable Rust installs working.
        edit("use std::simd::cmp::SimdPartialOrd;", "mod lanes;")
        edit("use std::simd::{f64x2, f64x4, mask64x4, Select};", "use lanes::{f64x2, f64x4, mask64x4};")
        edit("use std::simd::num::SimdFloat;", "")
        edit("Fn() -> Real + Unconditional + Drop", "Fn() -> Real")
        edit("Vec<V3> + Sync + Unconditional", "Vec<V3> + Sync")
        edit("hd.join()", 'hd.join().expect("render worker panicked")')
    elif name == "math":
        # Rattle's Drop bound means "owns a destructor"; Rust's Drop trait does not.
        edit("pub fn discard<T: Drop>(x: T)", "pub fn discard<T>(x: T)")
    elif name == "real":
        # Rust f64 already admits NaNs and float-to-integer casts saturate.
        edit("use std::num::MaybeNan;", "")
        edit("fn wide(x: f64) -> MaybeNan<f64>", "fn wide(x: f64) -> f64")
        edit("MaybeNan::new(x)", "x")
        edit("fn narrow(x: MaybeNan<f64>)", "fn narrow(x: f64)")
        edit("std::num::casts::FloatCast::cast(x)", "x as i64")
        edit("pub fn to_usize_in(self) -> usize {\n        std::num::casts::FloatCast::cast(self.0)",
             "pub fn to_usize_in(self) -> usize {\n        self.0 as usize")
        edit("pub fn to_f32(self) -> f32 {\n        std::num::casts::FloatCast::cast(self.0)",
             "pub fn to_f32(self) -> f32 {\n        self.0 as f32")
    elif name == "text":
        # `core::str::print_float` is internal to Rattle's std. The formatter below gives the
        # same `{}` and `{:.prec}` text. `ErrorKind::Uncategorized` is unstable in Rust.
        edit('std::io::ErrorKind::Uncategorized => "uncategorized error",', '_ => "uncategorized error",')
        edit("use core::str::print_float::{f64_digits, Magnitude, MOST_DIGITS, ONES};\n", "")
        start = source.index("/// The `{}` layout of a finite float's shortest digits")
        end = source.index("/// Linux `strerror` text for `code`")
        source = source[:start] + float_helpers() + "\n" + source[end:]

    # Keep rustc style allowances local to translated modules.
    if name != "main":
        source = "#![allow(unused_parens, unused_imports, unused_assignments, unused_comparisons, dead_code)]\n" + source
    return source
