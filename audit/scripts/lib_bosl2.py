"""Index of every module/function declared in the PINNED BOSL2 source.

All API verdicts in this audit are made against this index -- never against the
wiki.  The pin lives in audit/workspace/BOSL2 (commit in audit/workspace/PIN.json).

The index lets us answer three questions per record:
  1. is this call a BOSL2 switch at all?
  2. does every named argument exist in the pinned signature?
  3. is the file that defines it reachable from the record's include block?

Usage: python audit/scripts/lib_bosl2.py      # prints a summary
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOSL2 = REPO / "audit/workspace/BOSL2"

_DECL = re.compile(r"^[ \t]*(module|function)\s+([A-Za-z_]\w*)\s*\(", re.M)
_INC = re.compile(r"^[ \t]*(include|use)\s*<([^>]+)>", re.M)

# OpenSCAD builtins that matter for this corpus (2021.01 + 2025.01 language).
BUILTIN_MODULES = {
    "cube", "sphere", "cylinder", "polyhedron", "circle", "square", "polygon", "text", "import",
    "linear_extrude", "rotate_extrude", "projection", "surface",
    "translate", "rotate", "scale", "resize", "mirror", "multmatrix", "color", "offset", "hull", "minkowski",
    "union", "difference", "intersection", "render", "children", "group", "echo", "assert",
    "for", "if", "intersection_for", "let", "assign", "each", "is_undef",
    "square", "import", "dxf_linear_extrude", "dxf_rotate_extrude",
}
BUILTIN_FUNCTIONS = {
    "abs", "sign", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "floor", "round", "ceil", "ln",
    "log", "pow", "sqrt", "exp", "min", "max", "norm", "cross", "len", "str", "chr", "ord", "concat",
    "lookup", "search", "version", "is_undef", "is_bool", "is_num", "is_string", "is_list", "is_function",
    "rands", "parent_module", "let", "assert", "echo", "textmetrics", "fontmetrics",
}


@dataclass
class Signature:
    name: str
    kind: str
    file: str
    line: int
    params: list[str] = field(default_factory=list)
    raw: str = ""


_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def _split_params(raw: str) -> list[str]:
    raw = _COMMENT.sub(" ", raw)   # BOSL2 annotates signatures with // comments
    parts, depth, cur = [], 0, []
    for ch in raw:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur))
    names = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        name = p.split("=")[0].strip()
        if name and re.match(r"^[A-Za-z_]\w*$", name):
            names.append(name)
    return names


def build_index(root: Path = BOSL2) -> dict:
    sigs: dict[str, list[Signature]] = {}
    includes: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.scad")):
        if ".git" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(root).as_posix()
        includes[rel] = [m.group(2) for m in _INC.finditer(text)]
        for m in _DECL.finditer(text):
            kind, name = m.group(1), m.group(2)
            # capture the balanced paren list starting at m.end()-1
            i = m.end() - 1
            depth = 0
            for j in range(i, min(len(text), i + 4000)):
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
            raw = text[i + 1:j]
            line = text.count("\n", 0, m.start()) + 1
            sig = Signature(name, kind, rel, line, _split_params(raw), raw.replace("\n", " ")[:400])
            sigs.setdefault(name, []).append(sig)
    return {"signatures": sigs, "includes": includes}


_CACHE: dict | None = None


def index() -> dict:
    global _CACHE
    if _CACHE is None:
        _CACHE = build_index()
    return _CACHE


def defining_files(name: str) -> list[str]:
    return sorted({s.file for s in index()["signatures"].get(name, [])})


def reachable_files(includes: list[str], root: Path = BOSL2) -> set[str]:
    """Files reachable from the record's include list, following BOSL2 includes."""
    inc = index()["includes"]
    seen: set[str] = set()
    stack = []
    for i in includes:
        if i.startswith("BOSL2/"):
            stack.append(i[len("BOSL2/"):])
        else:
            seen.add(i)  # external / unknown
    while stack:
        f = stack.pop()
        if f in seen:
            continue
        seen.add(f)
        for sub in inc.get(f, []):
            stack.append(sub)
    return seen


def module_names() -> set[str]:
    return {n for n, ss in index()["signatures"].items() if any(s.kind == "module" for s in ss)}


if __name__ == "__main__":
    idx = index()
    mods = {n for n, ss in idx["signatures"].items() if any(s.kind == "module" for s in ss)}
    funs = {n for n, ss in idx["signatures"].items() if any(s.kind == "function" for s in ss)}
    print(json.dumps({
        "bosl2_root": str(BOSL2),
        "files": len(idx["includes"]),
        "modules": len(mods),
        "functions": len(funs),
        "names": len(idx["signatures"]),
        "has_screw": "screw" in mods,
        "has_nut": "nut" in mods,
        "has_spur_gear": "spur_gear" in mods,
        "screw_params": [s.params for s in idx["signatures"]["screw"]][:1],
        "nut_params": [s.params for s in idx["signatures"]["nut"]][:1],
        "spur_gear_params": [s.params for s in idx["signatures"]["spur_gear"]][:1],
    }, indent=2))
