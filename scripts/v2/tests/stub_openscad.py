#!/usr/bin/env python3
"""A fake `openscad` binary, good enough to test scripts/native_retest.py without OpenSCAD.

It speaks the same CLI subset the runner uses (`--version`, `--backend`, `-o <stl> <scad>`) and
prints the same census text the real CLI prints, because the runner's whole job is to interpret
that text.  The model is chosen by markers in the .scad source:

    CRASH_ME     -> die with a segmentation fault, the way the WASM build does on torx
    TIMEOUT_ME   -> hang (the runner must call that a TIMEOUT, not a crash)
    ERROR_ME     -> rc=1 with an ERROR: line (a genuine compile error)
    POLYSET_ME   -> a PolySet census: a valid solid but *no topology verdict*
    HOLE_ME      -> a census of a valid manifold, but the STL it writes has a missing face
    (anything)   -> manifold / NoError census and a watertight box

`pulley-generator.scad` is never resolvable unless STUB_LEAK=1, which is how the test drives the
user-library isolation canary (the real OpenSCAD always searches its user library directory).
"""
import os
import re
import sys
from pathlib import Path

MANIFOLD_CENSUS = """Geometries in cache: 14
Geometry cache size in bytes: 385528
CGAL Polyhedrons in cache: 8
CGAL cache size in bytes: 0
Total rendering time: 0:00:00.143
Top level object is a 3D object (manifold):
   Status:     NoError
   Genus:      0
   Vertices:   1085
   Facets:     2166
"""

POLYSET_CENSUS = """Geometries in cache: 0
Total rendering time: 0:00:00.002
Top level object is a 3D object (PolySet):
   Convex:       no
   Triangles:    4120
"""

# a unit box: 8 vertices, 12 triangles, closed and watertight
BOX_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0),
         (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
BOX_F = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]

# two boxes sharing an edge: welded on export this gives open_edges=0, nonmanifold_edges=1 --
# the signature the owner measured on main:0009 (there: 24 non-manifold edges)
TWO_V = BOX_V + [(10 + x, 10 + y, z) for (x, y, z) in BOX_V]
TWO_F = BOX_F + [tuple(i + 8 for i in f) for f in BOX_F]


def write_stl(path: Path, verts, faces) -> None:
    lines = ["solid stub"]
    for f in faces:
        pts = [verts[i] for i in f]
        lines.append("facet normal 0 0 0")
        lines.append("  outer loop")
        for p in pts:
            lines.append(f"    vertex {p[0]} {p[1]} {p[2]}")
        lines.append("  endloop")
        lines.append("endfacet")
    lines.append("endsolid stub")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    argv = sys.argv[1:]
    if "--version" in argv:
        print("OpenSCAD version 2026.12.12 (stub)")
        return 0
    out = src = None
    for i, a in enumerate(argv):
        if a == "-o":
            out = Path(argv[i + 1])
        elif a.endswith(".scad"):
            src = Path(a)
    if out is None or src is None:
        print("ERROR: stub needs -o <file.stl> and a .scad input", file=sys.stderr)
        return 2

    code = src.read_text(encoding="utf-8", errors="replace")
    # real OpenSCAD says this and writes nothing; the eval harness must see EMPTY_OBJECT, not a pass
    if not re.sub(r"//[^\n]*|/\*.*?\*/", "", code, flags=re.S).strip():
        sys.stderr.write("Current top level object is empty.\n")
        return 0
    if "pulley-generator" in code:
        if os.environ.get("STUB_LEAK") == "1":
            write_stl(out, BOX_V, BOX_F)
            sys.stderr.write(MANIFOLD_CENSUS)
            return 0
        print("WARNING: Can't open library 'pulley-generator.scad'.", file=sys.stderr)
        return 1
    if "CRASH_ME" in code:
        sys.stderr.write("Segmentation fault\n")
        sys.stderr.flush()
        return 139 if os.name != "nt" else -1073741819
    if "TIMEOUT_ME" in code:
        import time

        time.sleep(3600)
        return 0
    if "ERROR_ME" in code:
        print("ERROR: Parser error: syntax error in file stub, line 1", file=sys.stderr)
        return 1
    if "POLYSET_ME" in code:
        write_stl(out, TWO_V, TWO_F)
        sys.stderr.write(POLYSET_CENSUS)
        return 0
    if "HOLE_ME" in code:
        write_stl(out, BOX_V, BOX_F[:-1])          # one face missing -> open edges
        sys.stderr.write(MANIFOLD_CENSUS)
        return 0
    write_stl(out, BOX_V, BOX_F)
    sys.stderr.write(MANIFOLD_CENSUS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
