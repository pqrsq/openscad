#!/usr/bin/env python3
"""Deterministic BOSL2 assembler — PROTOTYPE (task A2).

Natural language -> JSON spec -> OpenSCAD, with no model in the loop.  Three families only:
spur gear, metric screw, hex nut.  The point is not the three families; it is the *shape* of the
guarantee:

    a spec that validates emits code that compiles and is physically sensible, and a spec that does
    not validate is refused with a named reason -- never approximated.

What "deterministic" means here
-------------------------------
* one spec produces byte-identical OpenSCAD on every platform: numbers are quantised (`EMIT_DECIMALS`)
  and formatted without trailing zeros or exponent notation, argument order is fixed, and the file
  is written as LF bytes;
* computed *expectations* (pitch diameter, tip circle, root clearance, across-flats, length band) are
  quantised to `EXPECT_DECIMALS` so that a comparison against them cannot differ between glibc and
  MSVCRT by one ULP — the class of difference documented in `docs/EVALUATION.md §2.1`;
* no randomness, no timestamps, no environment reads beyond the pinned BOSL2 source.

Where the numbers come from
---------------------------
Standard tables are parsed out of the **pinned vendored BOSL2** (`third_party/BOSL2/screws.scad`,
ISO 4032 nut widths + ISO metric thread pitches), not from memory.  `tests/test_assembler.py` pins
several known rows so a re-pin that moves the tables fails loudly.

Verdicts
--------
`EMITTED`   the spec is inside the schema and satisfies every engineering constraint
`INVALID`   inside the schema, but physically wrong (shaft leaves no rim, nutwidth contradicts
            ISO 4032, a thread class BOSL2 has no pitch for, ...)
`UNSUPPORTED` outside the schema: another family, a helical gear, an unknown head, a field the
            schema does not define.  Never guessed, never approximated.

Usage
    python prototypes/assembler/assembler.py validate spec.json
    python prototypes/assembler/assembler.py emit spec.json [-o out.scad]
    python prototypes/assembler/assembler.py tables
"""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOSL2_DIR = REPO / "third_party" / "BOSL2"
SCHEMA_PATH = Path(__file__).with_name("spec_schema.json")

SPEC_VERSION = "assembler/2"
EMIT_DECIMALS = 6        # emitted numbers: stable text, no 1e-17 noise
EXPECT_DECIMALS = 3      # computed expectations: 0.001 mm, far above any ULP difference

EMITTED, INVALID, UNSUPPORTED = "EMITTED", "INVALID", "UNSUPPORTED"

# Two refusals are *policy*, not physics: a hex nut whose across-flats disagrees with ISO 4032 is a
# buildable non-standard nut, and a gear whose bore leaves less than half a module of rim is a
# buildable (badly designed) gear.  `policy="strict"` is the default because the corpus claims
# standard fasteners; `policy="permissive"` emits them anyway and reports the violation in `notes`,
# which is how the ceiling test can say whether such a row would otherwise match its gold geometry.
POLICY_STRICT, POLICY_PERMISSIVE = "strict", "permissive"
POLICY_CHECKS = {"NUTWIDTH_CONTRADICTS_ISO4032", "SHAFT_LEAVES_NO_RIM"}

# root radius for a standard 20-degree full-depth spur gear: r - 1.25*m (dedendum = 1.25*m)
DEDENDUM_MODULES = 1.25

# the one list of fields each family owns; `validate` and `emit` both read it, so a field can never
# be accepted by one and refused by the other
FAMILY_FIELDS = {
    "gear": {"module", "teeth", "thickness", "shaft_diam", "helical", "herringbone",
             "pressure_angle", "slices"},
    "screw": {"spec", "length", "head", "drive", "thread", "thread_len"},
    "nut": {"spec", "shape", "thread", "tolerance", "nutwidth", "thickness"},
}


# ---------------------------------------------------------------------------------------------
# formatting and quantisation
# ---------------------------------------------------------------------------------------------
def fmt_num(value: float, places: int = EMIT_DECIMALS) -> str:
    """Quantise and format without exponent notation or trailing zeros ('2', '2.5', '16.6')."""
    q = round(float(value), places)
    if q == int(q):
        return str(int(q))
    return f"{q:.{places}f}".rstrip("0").rstrip(".")


def quantise(value: float, places: int = EXPECT_DECIMALS) -> float:
    return round(float(value), places)


# ---------------------------------------------------------------------------------------------
# standard tables, parsed from the pinned BOSL2 source
# ---------------------------------------------------------------------------------------------
def _balanced_block(text: str, start: int) -> str:
    """The [...] block that starts at or after `start`, bracket-balanced, comments stripped."""
    i = text.index("[", start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "[":
            depth += 1
        elif text[j] == "]":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    raise ValueError("unbalanced table in the BOSL2 source")


def _strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


_ROW = re.compile(r"\[\s*([0-9]+(?:\.[0-9]+)?)\s*,\s*\[\s*([^\[\]]*?)\s*\]\s*\]")


def _rows(block: str) -> dict[float, list[float | None]]:
    out: dict[float, list[float | None]] = {}
    for diameter, inner in _ROW.findall(_strip_comments(block)):
        vals: list[float | None] = []
        for cell in inner.split(","):
            cell = cell.strip()
            vals.append(None if cell in ("undef", "") else float(cell))
        out[float(diameter)] = vals
    return out


class Tables:
    """ISO metric diameters, thread pitches and ISO 4032 nut dimensions, from pinned BOSL2."""

    def __init__(self, source: Path | None = None):
        text = (source or (BOSL2_DIR / "screws.scad")).read_text(encoding="utf-8", errors="replace")
        self.source = str((source or (BOSL2_DIR / "screws.scad")).relative_to(REPO)).replace("\\", "/")
        self.threads = _rows(_balanced_block(text, text.index("ISO_thread =")))
        self.nuts = _rows(_balanced_block(text, text.index("ISO_table =")))
        if not self.threads or not self.nuts:
            raise ValueError("could not parse the pinned BOSL2 metric tables")

    # -- thread ------------------------------------------------------------------------------
    THREAD_COL = {"coarse": 0, "fine": 1, "extra fine": 2, "super fine": 3}

    def diameters(self) -> list[float]:
        return sorted(self.threads)

    def pitch(self, spec: str, thread: str = "coarse") -> float | None:
        d = parse_spec(spec)
        row = self.threads.get(d)
        if row is None:
            return None
        col = self.THREAD_COL[thread]
        return row[col] if col < len(row) else None

    # -- nut ---------------------------------------------------------------------------------
    # ISO 4032 columns: [width, normal(midpt), normal(max), thin(max), thick(max)]; BOSL2 also
    # documents DIN 439 (thin) and DIN 934 (normal) as nameable classes.
    THICKNESS_COL = {"normal": 1, "thin": 3, "thick": 4}

    def nut_thickness_class(self, spec: str, name: str) -> float | None:
        col = self.THICKNESS_COL.get(str(name).lower())
        row = self.nuts.get(parse_spec(spec))
        if col is None or row is None or col >= len(row):
            return None
        return row[col]
    def nut(self, spec: str) -> dict | None:
        """ISO 4032 width across flats and normal thickness (BOSL2's 'midpt' column)."""
        row = self.nuts.get(parse_spec(spec))
        if row is None:
            return None
        width = row[0]
        thickness = row[1] if len(row) > 1 else None
        return {"width": width, "thickness": thickness}


_TABLES: Tables | None = None


def tables() -> Tables:
    global _TABLES
    if _TABLES is None:
        _TABLES = Tables()
    return _TABLES


def parse_spec(spec: str) -> float:
    """'M6' -> 6.0, 'M2.5' -> 2.5.  Raises on anything else (the schema already rejected it)."""
    return float(str(spec).lstrip("Mm"))


# ---------------------------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------------------------
def _problem(code: str, detail: str) -> dict:
    return {"code": code, "detail": detail}


def validate(spec: dict, policy: str = POLICY_STRICT) -> dict:
    """Schema first, then engineering.  Returns {'verdict', 'problems', 'notes'}.

    `UNSUPPORTED` is reserved for things outside the schema's language (another family, a helical
    gear, a head type v1 does not define).  `INVALID` means expressible but wrong.
    """
    problems: list[dict] = []

    try:
        import jsonschema
    except ImportError:                                   # pragma: no cover - deployment guard
        raise SystemExit("jsonschema is required (pip install -r requirements.txt)")

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(spec, schema)
    except jsonschema.ValidationError as exc:
        path = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        offender = path.split("/")[-1]
        # a wrong *value* for a known field is INVALID; anything the schema does not model is
        # UNSUPPORTED -- the difference decides whether a caller may fix the spec or must stop
        code = "OUTSIDE_SCHEMA" if exc.validator in ("additionalProperties", "const", "enum") \
            or offender in ("family", "spec_version") else "SCHEMA_VIOLATION"
        verdict = UNSUPPORTED if code == "OUTSIDE_SCHEMA" else INVALID
        return {"verdict": verdict, "problems": [_problem(code, f"{path}: {exc.message}")]}

    fam = spec["family"]
    stray = sorted(set(spec) - FAMILY_FIELDS[fam] - {"spec_version", "family", "comment"})
    if stray:
        return {"verdict": UNSUPPORTED,
                "problems": [_problem("FIELD_NOT_IN_FAMILY_SCHEMA",
                                      f"{fam}: {stray} are not part of the {fam} schema")]}

    if fam == "gear":
        m, z = float(spec["module"]), int(spec["teeth"])
        root_r = m * (z / 2 - DEDENDUM_MODULES)
        if root_r <= 0:
            problems.append(_problem("GEAR_NO_ROOT", f"m={m}, z={z}: root radius {root_r:.3f} <= 0"))
        shaft = spec.get("shaft_diam")
        if shaft is not None and root_r > 0:
            # a bore that leaves less than half a module of rim is a toothless gear, not a gear
            min_rim = max(0.5, 0.5 * m)
            if shaft / 2 > root_r - min_rim:
                problems.append(_problem(
                    "SHAFT_LEAVES_NO_RIM",
                    f"shaft_diam={shaft} -> r={shaft / 2:.3f} mm; root radius {root_r:.3f} mm "
                    f"leaves {root_r - shaft / 2:.3f} mm of rim, minimum "
                    f"{min_rim:.3f} mm (half a module)"))
        if not isinstance(spec["thickness"], (int, float)) or isinstance(spec["thickness"], bool):
            # a gear's face width is a number of millimetres; the nut-style named classes are not
            # gear language, and a face width is a design choice the schema bounds (<=200 mm), not
            # a physical impossibility -- so it is not "fixed" here
            problems.append(_problem("GEAR_THICKNESS_NOT_NUMERIC",
                                     f"thickness={spec['thickness']!r} is not a number of mm"))
    elif fam == "screw":
        t = tables()
        spec_name = spec["spec"]
        if t.pitch(spec_name) is None:
            problems.append(_problem("SPEC_NOT_IN_BOSL2",
                                     f"{spec_name} has no ISO coarse pitch in the pinned BOSL2 table"))
        d = parse_spec(spec_name)
        if float(spec["length"]) > 20 * d:
            problems.append(_problem("LENGTH_OUT_OF_SCALE",
                                     f"length={spec['length']} > 20*d={20 * d}"))
        if spec.get("head", "none") == "none" and spec.get("drive", "none") != "none":
            problems.append(_problem("DRIVE_WITHOUT_HEAD", "drive= needs a head to drive"))
        thread_len = spec.get("thread_len")
        if thread_len is not None:
            # BOSL2: shank_len = length - thread_len - flat_height, asserted >= 0.  flat_height is 0
            # for every head in this schema except `flat`, where the library derives it from the
            # head geometry; the check here is the part that holds for every head, and a flat head
            # that leaves too little shaft is left for BOSL2 to refuse rather than guessed at.
            if float(thread_len) > float(spec["length"]):
                problems.append(_problem(
                    "THREAD_LEN_EXCEEDS_SHAFT",
                    f"thread_len={thread_len} > length={spec['length']}: no shaft is left"))
    elif fam == "nut":
        t = tables()
        row = t.nut(spec["spec"])
        if row is None:
            problems.append(_problem("SPEC_NOT_IN_ISO4032",
                                     f"{spec['spec']} is not in the pinned BOSL2 ISO 4032 table"))
        thread = spec.get("thread")
        if thread not in (None, "none", False):
            if not isinstance(thread, str) or thread not in Tables.THREAD_COL \
                    or t.pitch(spec["spec"], thread) is None:
                problems.append(_problem("THREAD_CLASS_UNKNOWN",
                                         f"BOSL2 has no {thread!r} internal thread class for "
                                         f"{spec['spec']}"))
        if row and spec.get("shape", "hex") == "hex" and "nutwidth" in spec:
            if abs(float(spec["nutwidth"]) - row["width"]) > 0.05:
                problems.append(_problem(
                    "NUTWIDTH_CONTRADICTS_ISO4032",
                    f"nutwidth={spec['nutwidth']} vs ISO 4032 {row['width']} for {spec['spec']} "
                    f"(tolerance 0.05 mm): a hex nut's across-flats is not a free parameter"))
    else:                                                  # pragma: no cover - schema catches it
        problems.append(_problem("FAMILY_UNSUPPORTED", f"family {fam!r}"))

    notes: list[dict] = []
    if policy == POLICY_PERMISSIVE:
        keep = [p for p in problems if p["code"] not in POLICY_CHECKS]
        notes = [p for p in problems if p["code"] in POLICY_CHECKS]
        problems = keep
    return {"verdict": INVALID if problems else EMITTED, "problems": problems, "notes": notes}


# ---------------------------------------------------------------------------------------------
# standards conflicts -- what the request asks for that the standard does not allow
# ---------------------------------------------------------------------------------------------
def standards_conflicts(spec: dict) -> list[dict]:
    """Every place where a *valid, prompt-faithful* request contradicts its cited standard.

    This is deliberately separate from `problems`.  The corpus contains 30 hex nuts whose
    across-flats is not ISO 4032 and 6 gears whose bore leaves almost no rim; the code asks for
    exactly what the prompt says, so refusing the row and saying nothing else loses information the
    user needs.  Each item names the clause, the standard value, the requested value and the
    consequence, so a caller can follow the user *and* warn.  It is computed for every spec, and it
    is always reported -- the policy decides only whether the refusal stands.
    """
    out: list[dict] = []
    fam = spec.get("family")
    if fam == "nut" and spec.get("shape", "hex") == "hex" and "nutwidth" in spec:
        row = tables().nut(spec["spec"]) or {}
        iso = row.get("width")
        try:
            requested = float(spec["nutwidth"])
        except (TypeError, ValueError):
            requested = None
        if iso is not None and requested is not None and abs(requested - iso) > 0.05:
            out.append({
                "clause": "ISO 4032 — width across flats for metric hex nuts",
                "expected": iso, "requested": requested, "unit": "mm",
                "deviation": round(requested - iso, 4),
                "source": "third_party/BOSL2/screws.scad ISO_table (pinned)",
                "consequence": "the nut is buildable and prompt-faithful, but it is not the standard "
                               "part the family claims; a 60 % wider across-flats changes what tool fits",
            })
    if fam == "gear" and "shaft_diam" in spec:
        m, z = float(spec["module"]), int(spec["teeth"])
        root_r = m * (z / 2 - DEDENDUM_MODULES)
        rim = root_r - float(spec["shaft_diam"]) / 2
        min_rim = max(0.5, 0.5 * m)
        if rim < min_rim - 1e-9:
            out.append({
                "clause": "BOSL2 spur-gear geometry — a rim must remain between the bore and the "
                          "root circle (root radius = m·(z/2 − 1.25))",
                "expected": round(min_rim, 4), "requested": round(rim, 4), "unit": "mm",
                "deviation": round(rim - min_rim, 4),
                "source": "third_party/BOSL2/gears.scad spur_gear() (pinned)",
                "consequence": "the bore removes the teeth the program asked for: the part renders, "
                               "but what it renders is a ring with stubs, not the gear described",
            })
    return out


# ---------------------------------------------------------------------------------------------
# emission
# ---------------------------------------------------------------------------------------------
def emit(spec: dict, policy: str = POLICY_STRICT) -> str:
    """Deterministic OpenSCAD for a spec that validated.  Raises on an unvalidated spec."""
    verdict = validate(spec, policy=policy)
    if verdict["verdict"] != EMITTED:
        raise ValueError(f"refusing to emit: {verdict['verdict']} {verdict['problems']}")

    fam = spec["family"]
    stray = sorted(set(spec) - FAMILY_FIELDS[fam] - {"spec_version", "family", "comment"})
    if stray:
        return {"verdict": UNSUPPORTED,
                "problems": [_problem("FIELD_NOT_IN_FAMILY_SCHEMA",
                                      f"{fam}: {stray} are not part of the {fam} schema")]}

    if fam == "gear":
        args = [f"mod={fmt_num(spec['module'])}", f"teeth={int(spec['teeth'])}",
                f"thickness={fmt_num(spec['thickness'])}"]
        if "shaft_diam" in spec:
            args.append(f"shaft_diam={fmt_num(spec['shaft_diam'])}")
        if "helical" in spec:
            args.append(f"helical={fmt_num(spec['helical'])}")
        if spec.get("herringbone"):
            args.append("herringbone=true")
        if "pressure_angle" in spec:
            args.append(f"pressure_angle={fmt_num(spec['pressure_angle'])}")
        if "slices" in spec:
            args.append(f"slices={int(spec['slices'])}")
        body = f"spur_gear({', '.join(args)});"
        includes = ["<BOSL2/std.scad>", "<BOSL2/gears.scad>"]
    elif fam == "screw":
        args = [f'spec="{spec["spec"]}"', f"length={fmt_num(spec['length'])}"]
        if spec.get("head", "none") != "none":
            args.append(f'head="{spec["head"]}"')
        if spec.get("drive", "none") != "none":
            args.append(f'drive="{spec["drive"]}"')
        if "thread" in spec:
            thread = spec["thread"]
            if isinstance(thread, bool):
                args.append(f"thread={'true' if thread else 'false'}")
            elif isinstance(thread, (int, float)):
                args.append(f"thread={fmt_num(thread)}")
            else:
                args.append(f'thread="{thread}"')
        if "thread_len" in spec:
            args.append(f"thread_len={fmt_num(spec['thread_len'])}")
        body = f"screw({', '.join(args)});"
        includes = ["<BOSL2/std.scad>", "<BOSL2/screws.scad>"]
    else:
        args = [f'spec="{spec["spec"]}"']
        if "shape" in spec:
            args.append(f'shape="{spec["shape"]}"')
        if "thread" in spec:
            args.append(f'thread="{spec["thread"]}"')
        if "tolerance" in spec:
            args.append(f'tolerance="{spec["tolerance"]}"')
        if "nutwidth" in spec:
            args.append(f"nutwidth={fmt_num(spec['nutwidth'])}")
        if "thickness" in spec:
            th = spec["thickness"]
            args.append(f'thickness="{th}"' if isinstance(th, str) else f"thickness={fmt_num(th)}")
        body = f"nut({', '.join(args)});"
        includes = ["<BOSL2/std.scad>", "<BOSL2/screws.scad>"]

    head = "".join(f"include {inc}\n" for inc in includes)
    return f"// assembler {SPEC_VERSION}: {fam}\n{head}{body}\n"


# ---------------------------------------------------------------------------------------------
# expectations -- quantised, so a comparison cannot differ by one ULP between platforms
# ---------------------------------------------------------------------------------------------
def expectations(spec: dict) -> dict:
    fam = spec["family"]
    t = tables()
    if fam == "gear":
        m, z = float(spec["module"]), int(spec["teeth"])
        return {
            "pitch_diameter": quantise(m * z),
            "tip_diameter": quantise((z + 2) * m),
            "root_diameter": quantise(m * (z - 2 * DEDENDUM_MODULES)),
            "thickness": quantise(spec["thickness"]),
            "shaft_diam": quantise(spec["shaft_diam"]) if "shaft_diam" in spec else None,
            # a helix twists the profile but does not change the transverse extents: the tip
            # diameter above stays the comparison; the twist is reported so a mismatch is readable
            "helical_deg": quantise(spec.get("helical") or 0),
            "twist_deg": quantise(360 * float(spec["thickness"]) * math.tan(math.radians(
                float(spec.get("helical") or 0))) / (math.pi * m * z)) if (spec.get("helical")) else 0,
            "herringbone": bool(spec.get("herringbone") or False),
            "precision_mm": 10 ** -EXPECT_DECIMALS,
        }
    if fam == "screw":
        d = parse_spec(spec["spec"])
        thread = spec.get("thread", "coarse")
        if isinstance(thread, bool):
            thread = "coarse" if thread else "none"
        if isinstance(thread, (int, float)) and not isinstance(thread, bool):
            pitch = quantise(float(thread))          # a pitch in mm, as BOSL2 documents
        else:
            pitch = t.pitch(spec["spec"], thread) if thread in Tables.THREAD_COL else None
        return {
            "major_diameter": quantise(d),
            "pitch": quantise(pitch) if pitch else None,
            "length": quantise(spec["length"]),
            "thread_len": quantise(spec["thread_len"]) if "thread_len" in spec else None,
            "bbox_z_band": [quantise(0.95 * float(spec["length"])),
                            quantise(2.0 * float(spec["length"]))],
            "precision_mm": 10 ** -EXPECT_DECIMALS,
        }
    row = t.nut(spec["spec"]) or {}
    th = spec.get("thickness")
    if isinstance(th, str):
        th = t.nut_thickness_class(spec["spec"], th)
    return {
        "across_flats": quantise(spec.get("nutwidth", row.get("width") or 0)),
        "thickness": quantise(th or row.get("thickness") or 0),
        "hole_diameter": quantise(parse_spec(spec["spec"])),
        "precision_mm": 10 ** -EXPECT_DECIMALS,
    }


def assemble(spec: dict, policy: str = POLICY_STRICT) -> dict:
    """spec -> {'verdict', 'code'|None, 'expectations'|None, 'problems', 'notes'}"""
    check = validate(spec, policy=policy)
    if check["verdict"] != EMITTED:
        return {"verdict": check["verdict"], "code": None, "expectations": None,
                "problems": check["problems"], "notes": check.get("notes", []),
                "standards_conflicts": standards_conflicts(spec),
                "spec_version": SPEC_VERSION, "policy": policy}
    return {"verdict": EMITTED, "code": emit(spec, policy=policy),
            "expectations": expectations(spec), "problems": [], "notes": check.get("notes", []),
            "standards_conflicts": standards_conflicts(spec),
            "spec_version": SPEC_VERSION, "policy": policy}


# ---------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "emit", "assemble"):
        p = sub.add_parser(name)
        p.add_argument("spec", help="spec JSON file")
        p.add_argument("-o", "--out", help="write the emitted code here")
    sub.add_parser("tables")
    args = ap.parse_args(argv)

    if args.cmd == "tables":
        t = tables()
        print(json.dumps({"diameters": t.diameters(),
                          "nuts": {f"M{d:g}": t.nut(f"M{d:g}") for d in t.diameters()},
                          "threads": {f"M{d:g}": {k: t.pitch(f"M{d:g}", k) for k in t.THREAD_COL}
                                      for d in t.diameters()},
                          "source": t.source}, indent=1))
        return 0

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    result = assemble(spec)
    if args.out and result["code"]:
        Path(args.out).write_bytes(result["code"].encode("utf-8"))
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if result["verdict"] == EMITTED else 2


if __name__ == "__main__":
    raise SystemExit(main())
