#!/usr/bin/env bash
# Temporary debugging (CI only): where does unwrap crash?
cd "$(dirname "$0")/.." || exit 1
mkdir -p dbg/out
run() {
    printf '%s\n' "$2" > dbg/out/t.pipe
    bob eval dbg/out/t.pipe --out dbg/out/t.glb > dbg/out/t.log 2>&1
    local code=$?
    echo "== $1 exit=$code $(tail -c 300 dbg/out/t.log)"
}
run box0 'p = box(1, 1, 1) | unwrap(angle=0)'
run box45 'p = box(1, 1, 1) | unwrap()'
run box180 'p = box(1, 1, 1) | unwrap(angle=180)'
run plane 'p = plane(1, 1) | unwrap()'
run sphere 'p = sphere(1) | unwrap()'
run torus 'p = torus(0.5, 0.2) | unwrap()'
printf '%s\n' 'p = box(1, 1, 1) | unwrap()' > dbg/out/t.pipe
if command -v gdb >/dev/null; then
    echo '== gdb box45'
    gdb -batch -ex run -ex 'bt 12' --args bazel-bin/bob eval dbg/out/t.pipe 2>&1 | tail -40
fi
true
