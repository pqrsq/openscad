"""Gate G9(i): prove that the committed version rebuilds byte-for-byte.

Compares build/v<ver>-repro/ (written by `V2_SCRATCH=1 make v2`) against data/v<ver>/, file by file,
using the published manifest as the authority.  Read-only with respect to data/.

Usage: python scripts/v2/compare.py [--version 2.0.0]
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def diff_kind(a: Path, b: Path) -> str:
    """Name the *kind* of difference, because nine opaque hashes cost the owner a round trip.

    A file that differs only by CRLF is a platform bug in a writer, not a content change; saying so
    is the difference between a five-minute fix and a hunt through the build.
    """
    if not b.exists():
        return "missing"
    x, y = a.read_bytes(), b.read_bytes()
    if x == y:
        return ""
    if x.replace(b"\r\n", b"\n") == y.replace(b"\r\n", b"\n"):
        return "LINE ENDINGS ONLY (CRLF vs LF): a writer used text mode"
    xl, yl = x.splitlines(), y.splitlines()
    if len(xl) != len(yl):
        return f"line count {len(xl)} vs {len(yl)}"
    for i, (p, q) in enumerate(zip(xl, yl)):
        if p != q:
            return f"first difference at line {i + 1}"
    return "content differs"


def main() -> None:
    published = V.PUBLISHED
    scratch = V.REPO / "build" / f"v{V.VERSION}-repro"
    man = published / "manifest.sha256"
    if not man.exists():
        sys.exit(f"no published manifest at {man}")
    if not scratch.exists():
        sys.exit(f"no reproduction build at {scratch} -- run `make v2-reproduce`")

    rows = []
    ok = True
    for line in man.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        want, name = line.split("  ", 1)
        a, b = published / name, scratch / name
        if not b.exists() and name.startswith("cache/"):
            # cache artefacts are inputs to the build, not outputs of it: a reproduction reuses
            # the published copy, so compare against the same bytes the build read
            b = V.cache_file(name.split("/")[-1])
        got = sha(b) if b.exists() else None
        match = got == want
        ok &= match
        rows.append((name, want, got, match, diff_kind(a, b) if not match else ""))

    print(f"{'file':34} {'status':6} sha256               diagnosis")
    for name, want, got, match, why in rows:
        print(f"{name:34} {'SAME' if match else 'DIFF':6} {want[:16]}"
              f"{'' if match else '  -> ' + str(got)[:16] + ('  ' + why if why else '')}")

    extra = sorted({p.relative_to(scratch).as_posix() for p in scratch.rglob('*')
                    if p.is_file()}) if scratch.exists() else []
    known = {r[0] for r in rows}
    leftovers = [e for e in extra if e not in known and not e.startswith("cache/")]
    if leftovers:
        print(f"\nfiles produced but not in the manifest: {leftovers[:10]}")
    print(f"\nG9(i) reproduction: {'PASS' if ok else 'FAIL'} ({len(rows)} files)")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
