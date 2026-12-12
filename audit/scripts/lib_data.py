"""Shared dataset parsing / normalisation / classification for the v2 audit.

Every number produced by the audit pipeline flows through this module, so the
method is defined in exactly one place.  See audit/METHODS.md for the prose
description; this file is the executable definition.

Design rules enforced here (because the repository already burned itself once on
a key-based parser):

  * Records are ChatML: {"messages": [{"role": "user"}, {"role": "assistant"}]}.
    There is NO "instruction"/"output" key.  `parse_record` raises on anything
    else instead of silently returning empty strings.
  * Code normalisation strips comments *respecting string literals* and then
    collapses whitespace.  Digit runs (Latin, Persian, Arabic-Indic) are masked
    for prompt skeletons.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------- sources ----

MAIN = "main"
HELICAL = "helical"
NEWNUT = "newnut"
HOSPITAL_SICK = "hospital_sick"
HOSPITAL_CURED0 = "hospital_cured0"

SOURCES = {
    MAIN: REPO / "versions/Current/V.1.5.0/data/dataset-shuffled.json",
    HELICAL: REPO / "versions/Current/V.1.5.0/data/helical-dataset.json",
    NEWNUT: REPO / "versions/Current/V.1.5.0/data/new-nut-dataset.json",
    # lineage only -- never counted in the audited corpus
    HOSPITAL_SICK: REPO / "versions/hospital/sick-version/V.1.2.0/sick-data/final-dataset.json",
    HOSPITAL_CURED0: REPO / "versions/hospital/sick-version/V.1.2.0/cured-data/final-dataset-0.json",
}

AUDITED_SOURCES = (MAIN, HELICAL, NEWNUT)

# Byte-identical twins of the main corpus (VERIFIED in fact_check.json); used to
# prove that "Current" carries v1.4 data.
BYTE_IDENTICAL_CANDIDATES = {
    "v1.4_shuffled": REPO / "versions/last-versions/V.1.4.0/data/final-dataset-shuffled.json",
    "v1.4_cured": REPO / "versions/last-versions/V.1.4.0/data/final-dataset-cured.json",
    "hospital_shuffled": REPO / "versions/hospital/sick-version/V.1.2.0/final-dataset-shuffled.json",
    "hospital_cured": REPO / "versions/hospital/sick-version/V.1.2.0/cured-data/final-dataset-cured.json",
}

# ---------------------------------------------------------------- parsing ----


class SchemaError(ValueError):
    pass


@dataclass
class Record:
    record_id: str
    source: str
    index: int
    prompt: str
    code: str
    language: str = ""
    family: str = ""
    includes: list = field(default_factory=list)
    external_deps: list = field(default_factory=list)
    schema_ok: bool = True
    schema_problem: str = ""

    @property
    def code_sha(self) -> str:
        return sha256(self.code)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_record(obj, source: str, index: int) -> Record:
    """Strict ChatML parser.  Fail loud, never fabricate empty fields."""
    rid = f"{source}:{index:04d}"
    if not isinstance(obj, dict):
        return Record(rid, source, index, "", "", schema_ok=False, schema_problem="record is not an object")
    msgs = obj.get("messages")
    if not isinstance(msgs, list):
        return Record(rid, source, index, "", "", schema_ok=False, schema_problem="missing 'messages' list")
    if len(msgs) != 2:
        return Record(rid, source, index, "", "", schema_ok=False, schema_problem=f"{len(msgs)} messages, expected 2")
    roles = [m.get("role") for m in msgs if isinstance(m, dict)]
    contents = [m.get("content") for m in msgs if isinstance(m, dict)]
    if roles != ["user", "assistant"]:
        return Record(rid, source, index, "", "", schema_ok=False, schema_problem=f"roles={roles}")
    prompt, code = contents
    if not isinstance(prompt, str) or not isinstance(code, str):
        return Record(rid, source, index, "", "", schema_ok=False, schema_problem="non-string content")
    if not prompt.strip() or not code.strip():
        return Record(rid, source, index, prompt, code, schema_ok=False, schema_problem="empty prompt or code")
    rec = Record(rid, source, index, prompt, code)
    rec.language = detect_language(prompt)
    rec.family = classify_family(code, rec.language, prompt)
    rec.includes, rec.external_deps = extract_includes(code)
    return rec


def load_source(source: str, limit: int | None = None) -> list[Record]:
    raw = json.loads(SOURCES[source].read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise SchemaError(f"{source}: top-level JSON is {type(raw).__name__}, expected list")
    if limit:
        raw = raw[:limit]
    return [parse_record(o, source, i) for i, o in enumerate(raw)]


def load_all(sources=AUDITED_SOURCES) -> list[Record]:
    out: list[Record] = []
    for s in sources:
        out.extend(load_source(s))
    return out


# ------------------------------------------------------------- normalising ---


def strip_comments(code: str) -> str:
    """Remove // and /* */ comments without touching string literals."""
    out = []
    i, n = 0, len(code)
    in_str = False
    while i < n:
        ch = code[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(code[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and code[i + 1] == "/":
            j = code.find("\n", i)
            i = n if j < 0 else j
            continue
        if ch == "/" and i + 1 < n and code[i + 1] == "*":
            j = code.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def normalize_code(code: str) -> str:
    """Comment-stripped, whitespace-collapsed code -- the unit of dedup."""
    return re.sub(r"\s+", " ", strip_comments(code)).strip()


# Numeric token = digit run with an optional decimal separator and trailing run.
# This is what reproduces the documented 918 skeletons / top-230 claim; masking
# integer and decimal runs separately inflates the count to 999.
_DIGITS = re.compile(r"[0-9\u06F0-\u06F9\u0660-\u0669]+(?:[.,][0-9\u06F0-\u06F9\u0660-\u0669]+)?")
_SPACES = re.compile(r"\s+")


def prompt_skeleton(prompt: str) -> str:
    """Prompt with every numeric token masked.  One skeleton == one 'ask'."""
    s = _DIGITS.sub("#", prompt)
    s = _SPACES.sub(" ", s).strip().lower()
    return s


def skeleton_id(prompt: str) -> str:
    return "sk_" + sha256(prompt_skeleton(prompt))[:12]


# ------------------------------------------------------------- language ------

_FA = re.compile(r"[\u0600-\u06FF\u200c]")  # Arabic block + ZWNJ (Persian)


def detect_language(prompt: str) -> str:
    return "FA" if _FA.search(prompt) else "EN"


# ------------------------------------------------------------- includes ------


def extract_includes(code: str):
    """Return (includes, external_deps) from include/use lines."""
    inc = []
    for m in re.finditer(r"^\s*(include|use)\s*<([^>]+)>", strip_comments(code), re.M):
        if m.group(2) not in inc:
            inc.append(m.group(2))
    ext = [i for i in inc if not i.startswith("BOSL2/")]
    return inc, ext


# ------------------------------------------------------------- families ------

# Precedence reconstructed so that it reproduces the CURE_REPORT family table
# exactly (see audit/fact_check.json -> family_table).  Highest priority first.
FAMILY_ORDER = [
    "Screw+Nut",
    "Screw",
    "Nut",
    "Gear",
    "Pulley",
    "Boolean/Hole",
    "Extrude",
    "Prim-Cylinder",
    "Prim-Cube",
    "Prim-Sphere",
    "Other",
]

_R = {
    "screw": re.compile(r"(?<![\w.])screw\s*\("),
    "nut": re.compile(r"(?<![\w.])nut\s*\("),
    "gear": re.compile(r"(?<![\w.])spur_gear\s*\("),
    "pulley": re.compile(r"(?<![\w.])(pulley3DP|pulley|pulleyTeeth)\s*\("),
    "bool": re.compile(r"(?<![\w.])difference\s*\("),
    "extrude": re.compile(r"(?<![\w.])(linear_extrude|rotate_extrude)\s*\("),
    "cyl": re.compile(r"(?<![\w.])cylinder\s*\("),
    "cube": re.compile(r"(?<![\w.])cube\s*\("),
    "sphere": re.compile(r"(?<![\w.])sphere\s*\("),
}


def classify_family(code: str, language: str = "", prompt: str = "") -> str:
    body = strip_comments(code)
    has_screw = bool(_R["screw"].search(body))
    has_nut = bool(_R["nut"].search(body))
    if has_screw and has_nut:
        return "Screw+Nut"
    if has_screw:
        return "Screw"
    if has_nut:
        return "Nut"
    if _R["gear"].search(body):
        return "Gear"
    if _R["pulley"].search(body):
        return "Pulley"
    if _R["bool"].search(body):
        return "Boolean/Hole"
    if _R["extrude"].search(body):
        return "Extrude"
    if _R["cyl"].search(body):
        return "Prim-Cylinder"
    if _R["cube"].search(body):
        return "Prim-Cube"
    if _R["sphere"].search(body):
        return "Prim-Sphere"
    return "Other"


# ------------------------------------------------------------- helpers -------


def numbers_in(text: str) -> list[float]:
    return [float(m) for m in re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?", text)]


def load_jsonl(path: Path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def dump_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


if __name__ == "__main__":  # tiny smoke test
    recs = load_all()
    print(len(recs), "records")
    from collections import Counter

    print(Counter(r.family for r in recs))
    print(Counter(r.language for r in recs))
