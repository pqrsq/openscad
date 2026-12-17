#!/usr/bin/env python3
"""B3 EXTRACTION — the decisive test: NL prompt -> JSON spec -> assembler -> render -> geometry.

Why this exists
---------------
B0/B1 measured *code generation*: the model writes OpenSCAD, and the corpus's own gates judge it.
That is expensive (the model must know BOSL2) and it conflates two questions.  B3 splits them:

    NL prompt  ---model--->  JSON spec (schema v2)  ---deterministic--->  OpenSCAD  --->  geometry

Only the first arrow needs a model, and its output is ~50-100 tokens of JSON instead of a whole
program, with no BOSL2 documentation retrieval.  The second arrow is the A2 assembler, which is
already measured: if it can build the gold geometry from the gold spec (the *ceiling*), then
end-to-end success = extraction accuracy x assembler coverage, and the two are measurable apart.

    end_to_end  =  coverage  x  accuracy  x  chain

* coverage -- is the row's gold program expressible as a spec at all, and does the assembler
  reproduce the gold geometry from that spec (`oracle` arm: perfect extraction, assembler only)?
* accuracy -- does the model's spec equal the gold spec, field for field (`--client ollama`)?
* chain    -- given the *correct* spec, does the emitted program render to matching geometry?
  In the oracle arm this is measured directly, so a coverage number is never a promise.

What this module will not do
----------------------------
* **No training, no fine-tuning.**  Nothing here updates a weight.
* **No verdict without a model.**  `--client stub` and `--client oracle` exist so the pipeline,
  the guards and the scoring can run on a machine with no model (this sandbox).  Every row they
  produce carries `stub: true` or `oracle: true`, and `summarise()` refuses to report an
  `accuracy` for an arm that had no model -- a coverage number is not extraction accuracy.
* **No timing claimed that was not measured.**  Ollama's `prompt_eval_duration` and `eval_duration`
  are recorded separately; when no model answered, both are `null` (with the reason), never a
  wall-clock stand-in.
* **No leakage.**  Few-shot examples come only from `split_train`; every prompt is checked against
  every test row for (a) the same program uid, (b) the same twin group, (c) the same skeleton *and*
  the same numbers, (d) a verbatim test prompt, (e) a test program quoted as code.  A hit aborts.
* **No test set in motion.**  The four split files are hashed against the version's manifest *and*
  against `gates.json -> G7.test_set_hashes` before a case is chosen.

Reporting rules (pre-registered, from the task text)
----------------------------------------------------
Stratified by split (in-domain vs OOD) **and language (FA/EN)** **and family**, never averaged into
one number; two geometry tracks (**kernel-verified** vs **mesh-only**); Wilson 95 % intervals; and
**n beside every percentage**.

Usage
  python prototypes/assembler/extraction.py preflight
  python prototypes/assembler/extraction.py smoke --client oracle            # coverage, no model
  python prototypes/assembler/extraction.py smoke --client stub              # plumbing, no model
  python prototypes/assembler/extraction.py smoke --client ollama --model qwen2.5:7b-instruct-q4_K_M
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "scripts" / "v2"))
sys.path.insert(0, str(REPO / "scripts" / "eval"))
sys.path.insert(0, str(REPO / "audit" / "scripts"))

os.environ.setdefault("BOSL2_DIR", str(REPO / "third_party/BOSL2"))
os.environ.setdefault("OSCAD_WASM_DIR", "/tmp/oscadwb/package")
os.environ.setdefault("RENDER_WORK", str(REPO / "build/assembler_render"))

import assembler as A                       # noqa: E402
import baseline as BL                       # noqa: E402  (manifest, leakage guard, runtime lock, clients)
import ceiling as C                         # noqa: E402  (derive_spec, render, compare -- the A2 ceiling)
import v2_lib as V                          # noqa: E402

DATA = REPO / "data" / "v2.0.2"             # the published, frozen corpus
OUT = REPO / "reports" / "extraction"
FAMILIES = ("Gear", "Nut", "Screw")
SPEC_FAMILY = {"Gear": "gear", "Nut": "nut", "Screw": "screw"}
SCHEMA_PATH = HERE / "spec_schema.json"

FEWSHOT_K = 3                               # from split_train only
SMOKE_QUOTA = {"Gear": 2, "Nut": 2, "Screw": 1}     # per split -> 10 cases
TASK_MARK = "--- task ---"
ANSWER_RULE = ("Reply with ONE JSON object that validates against the schema above and nothing "
               "else: no prose, no comments, no code fence.")

# the runtime lock is B0/B1's, imported rather than copied: two baselines that differ in lock are
# not comparable, and a second copy is how they start to differ.
RUNTIME_LOCK = BL.RUNTIME_LOCK
LOCK_SHA256 = BL.LOCK_SHA256


# ==============================================================================================
# 1. preflight -- the splits on disk are the frozen ones, or nothing runs
# ==============================================================================================
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def preflight(data: Path = DATA) -> dict:
    ev = BL.verify_manifest(data)
    gates_path = data / "gates.json"
    g7 = {}
    if gates_path.exists():
        g7 = (json.loads(gates_path.read_text(encoding="utf-8")).get("gates", {})
              .get("G7_test_frozen", {}) or {}).get("test_set_hashes", {})
    manifest = BL.read_manifest(data / "manifest.sha256")
    test_files = [n for n in BL.SPLIT_FILES.values() if "test_" in n]
    test_hashes = {n: manifest.get(n) for n in test_files}
    problems = []
    for name, digest in test_hashes.items():
        if not digest:
            problems.append(f"{name}: no manifest entry")
        elif g7.get(name) and g7[name] != digest:
            problems.append(f"{name}: gates.json G7 says {g7[name][:16]}, manifest says {digest[:16]}")
        elif (data / name).exists() and sha256_file(data / name) != digest:
            problems.append(f"{name}: bytes on disk do not match the manifest")
    out = {"ok": bool(ev["ok"] and not problems), "data_dir": str(data.relative_to(REPO)),
           "entries": ev["entries"], "manifest_ok": ev["ok"],
           "mismatched": ev["mismatched"], "missing": ev["missing"],
           "test_hashes": test_hashes, "test_hash_problems": problems,
           "gates_g7_present": bool(g7)}
    if not out["ok"]:
        raise SystemExit("PREFLIGHT FAILED: " + json.dumps(
            {k: out[k] for k in ("mismatched", "missing", "test_hash_problems")}, indent=1)[:1200])
    return out


def load_split(name: str, data: Path = DATA) -> list[dict]:
    path = data / BL.SPLIT_FILES[name]
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


# ==============================================================================================
# 2. the prompt -- NL prompt + schema v2 + few-shot from split_train, nothing else
# ==============================================================================================
def schema_text() -> str:
    return json.dumps(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")), ensure_ascii=False)


def pick_examples(row: dict, train: list[dict], test_rows: list[dict], k: int = FEWSHOT_K,
                  seed: int = 0) -> tuple[list[dict], dict]:
    """Deterministic few-shot picks from `split_train` that pass the leakage guard.

    Same family first (a legal use of train: the schema is per family), same language preferred.
    A candidate that would collide with *any* test row (uid / twin / skeleton+numbers / verbatim
    prompt) is skipped and the skip is counted -- re-picking to satisfy a guard is a constraint on
    selection, and it is logged, not hidden.
    """
    pool = [r for r in train if r.get("splits", {}).get("split") == "train"
            and r["family"] == row["family"]]
    rnd = random.Random((seed, row["id"], "examples").__str__())
    rnd.shuffle(pool)
    pool.sort(key=lambda r: (r["language"] != row["language"]))     # stable: language first
    chosen, rejected = [], []
    for cand in pool:
        if len(chosen) == k:
            break
        spec = C.derive_spec(cand)
        if spec["verdict"] != C.DERIVABLE:          # an example must itself be expressible
            rejected.append({"id": cand["id"], "why": spec["verdict"]})
            continue
        try:
            BL.assert_no_leakage(chosen + [cand], test_rows, [cand["prompt"]], [cand["code"]],
                                 exclude_ids=(row["id"],))
        except BL.LeakageError as exc:
            rejected.append({"id": cand["id"], "why": str(exc)[:120]})
            continue
        chosen.append(cand)
    return chosen, {"family": row["family"], "n": len(chosen), "wanted": k,
                    "rejected": rejected[:10], "rejected_n": len(rejected)}


def build_prompt(row: dict, examples: list[dict]) -> dict:
    """One user message: schema, few-shot (prompt -> spec), task.  System message stays empty."""
    parts = ["You translate a natural-language description of a mechanical part into one JSON "
             "object described by this JSON Schema (version 2). Anything the schema cannot express "
             "must be reported, not approximated.", "", "--- schema ---", schema_text(), ""]
    if examples:
        parts.append("--- examples (from the training split) ---")
        for ex in examples:
            parts.append("prompt: " + ex["prompt"])
            parts.append("spec: " + json.dumps(C.derive_spec(ex)["spec"], ensure_ascii=False,
                                               sort_keys=True))
            parts.append("")
    parts += [TASK_MARK, row["prompt"], "", ANSWER_RULE]
    return {"messages": [{"role": "user", "content": "\n".join(parts)}]}


# ==============================================================================================
# 3. parse and score a spec against the gold spec the ceiling derives
# ==============================================================================================
_FENCE_JSON = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse_spec(text: str) -> tuple[dict | None, str]:
    """The first balanced {...} in the answer.  Returns (spec, reason_if_none)."""
    raw = (text or "").strip()
    fence = _FENCE_JSON.findall(raw)
    if fence:
        raw = max(fence, key=len).strip()
    start = raw.find("{")
    if start < 0:
        return None, "NO_JSON"
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(raw[start:], start):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(raw[start:i + 1])
                except ValueError as exc:
                    return None, f"BAD_JSON: {exc}"
                return (obj, "") if isinstance(obj, dict) else (None, "JSON_NOT_OBJECT")
    return None, "UNBALANCED_JSON"


def _canon(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 6)
    if isinstance(value, str):
        s = value.strip()
        try:
            return round(float(s), 6)
        except ValueError:
            return s.lower()
    return value


SCORED_KEYS = ("spec_version", "family", "module", "teeth", "thickness", "shaft_diam", "helical",
               "herringbone", "pressure_angle", "slices", "spec", "length", "head", "drive",
               "thread", "thread_len", "shape", "tolerance", "nutwidth")


def score_spec(extracted: dict | None, gold: dict | None) -> dict:
    """Exact match over the union of fields + per-field accuracy.  `comment` is never scored."""
    if extracted is None or gold is None:
        return {"exact": False, "fields": {}, "missing": [], "extra": [],
                "field_accuracy": None, "why": "no spec on one side"}
    keys = [k for k in SCORED_KEYS if k in extracted or k in gold]
    fields = {}
    for k in keys:
        e, g = _canon(extracted.get(k)), _canon(gold.get(k))
        fields[k] = {"extracted": extracted.get(k), "gold": gold.get(k), "match": e == g}
    missing = [k for k in gold if k not in extracted and k != "comment"]
    extra = [k for k in extracted if k not in gold and k != "comment"]
    n_ok = sum(1 for f in fields.values() if f["match"])
    return {"exact": all(f["match"] for f in fields.values()) if fields else False,
            "fields": fields, "n_fields": len(keys), "n_match": n_ok,
            "field_accuracy": round(n_ok / len(keys), 4) if keys else None,
            "missing": sorted(missing), "extra": sorted(extra), "why": ""}


# ==============================================================================================
# 4. clients -- oracle (no model), stub (no model), ollama (a model)
# ==============================================================================================
class OracleClient:
    """Perfect extraction: hands back the spec the ceiling derives from the gold program.

    This is *not* a model and never a score.  It measures the second arrow only -- coverage and
    chain -- so that a later model run has a denominator to be divided by."""

    name = "oracle"

    def __init__(self, rows_by_id: dict[str, dict] | None = None):
        self.rows_by_id = rows_by_id or {}
        self.current: str | None = None

    def info(self) -> dict:
        return {"client": "oracle", "tag": "derive_spec(gold code)", "digest": "none",
                "stub": True, "oracle": True, "model": None}

    def chat(self, messages: list[dict], options: dict) -> dict:
        row = self.rows_by_id[self.current]
        spec = C.derive_spec(row)
        text = json.dumps(spec["spec"] or {}, ensure_ascii=False)
        return {"text": text, "prompt_tokens": None, "completion_tokens": None,
                "prompt_eval_ms": None, "eval_ms": None, "wall_ms": 0, "done_reason": "oracle"}


class StubSpecClient:
    """Deterministic, deliberately minimal answer: exercises the pipeline, wins nothing.

    It reads nothing from the gold row, so `field_accuracy` here is a *plumbing* number and is
    reported with `stub: true`, never as a model result."""

    name = "stub"

    def __init__(self, **_kw):
        self.calls = 0

    def info(self) -> dict:
        return {"client": "stub", "tag": "stub", "digest": "stub", "stub": True, "model": None}

    def chat(self, messages: list[dict], options: dict) -> dict:
        self.calls += 1
        text = messages[-1]["content"]
        body = text.split(TASK_MARK)[-1]
        fam = "gear" if re.search(r"gear|دنده", body, re.I) else (
            "nut" if re.search(r"nut|مهره", body, re.I) else "screw")
        answer = json.dumps({"spec_version": A.SPEC_VERSION, "family": fam})
        return {"text": answer, "prompt_tokens": len(text) // 4,
                "completion_tokens": len(answer) // 4, "prompt_eval_ms": None, "eval_ms": None,
                "wall_ms": 1, "done_reason": "stub"}


def make_client(kind: str, model: str | None, host: str | None, rows_by_id: dict | None = None):
    if kind == "oracle":
        return OracleClient(rows_by_id)
    if kind == "stub":
        return StubSpecClient()
    return BL.OllamaClient(model or os.environ.get("BASELINE_MODEL", "qwen2.5:7b-instruct-q4_K_M"),
                           host)


def runtime_lock_selftest(client, requests: list[dict]) -> dict:
    """The lock is verified on every request, not once per run (see RecordingProxy)."""
    base = BL.runtime_lock_selftest(client)
    problems = list(base["problems"])
    for r in requests:
        if r["lock_violations"]:
            problems.append(f"request {r['n']}: {r['lock_violations']}")
        if r["roles"] != ["user"]:
            problems.append(f"request {r['n']}: roles {r['roles']} (single user turn, empty system)")
    return {"ok": not problems, "sha256_16": LOCK_SHA256, "lock": RUNTIME_LOCK,
            "requests_checked": len(requests), "problems": problems}


def request_options() -> dict:
    """The knobs sent on every call: the lock minus the two that are properties of the request."""
    return {k: v for k, v in RUNTIME_LOCK.items() if k not in ("turns", "system")}


def ask(client, messages: list[dict], requests: list[dict]) -> dict:
    """One chat call with the lock asserted *before* the request leaves (as RecordingProxy does)."""
    options = request_options()
    diff = {k: {"sent": options.get(k), "locked": v} for k, v in RUNTIME_LOCK.items()
            if k not in ("turns", "system") and options.get(k) != v}
    requests.append({"n": len(requests) + 1, "roles": [m["role"] for m in messages],
                     "options": dict(options), "lock_violations": diff})
    if diff:
        raise SystemExit(f"runtime lock violated on request {len(requests)}: {diff}")
    return client.chat(messages, options)


# ==============================================================================================
# 5. geometry -- two tracks, the corpus's own warrant decides which
# ==============================================================================================
def track_of(row: dict) -> str:
    """kernel / kernel_native / mesh_only, exactly as the build's G3 counts them."""
    warrant = (row.get("validation") or {}).get("geometry_warrant")
    if warrant in ("kernel", "kernel_native", "mesh_only"):
        return warrant
    backend = (row.get("validation") or {}).get("backend")
    if backend == "native":
        return "kernel_native"
    if backend == "manifold":
        return "kernel"
    return "mesh_only"


def gold_geometry(row: dict) -> dict:
    v = row.get("validation") or {}
    return {"bbox": v.get("bbox"), "volume": v.get("volume")}


# ==============================================================================================
# 6. one case
# ==============================================================================================
def run_case(row: dict, client, requests: list[dict], test_rows: list[dict],
             examples_seed: int = 0) -> dict:
    t0 = time.monotonic()
    tm = Counter()
    gold = C.derive_spec(row)
    train = load_split("train")
    t = time.monotonic()
    examples, ex_info = pick_examples(row, train, test_rows, FEWSHOT_K, examples_seed)
    tm["example_pick_ms"] += int((time.monotonic() - t) * 1000)
    built = build_prompt(row, examples)
    prompt = built["messages"][0]["content"]

    t = time.monotonic()
    guard = BL.assert_no_leakage(examples, test_rows, [prompt], [e["code"] for e in examples],
                                 exclude_ids=(row["id"],))
    tm["guard_ms"] += int((time.monotonic() - t) * 1000)

    if isinstance(client, OracleClient):
        client.current = row["id"]
    t = time.monotonic()
    answer = ask(client, built["messages"], requests)
    tm["request_ms"] += int((time.monotonic() - t) * 1000)
    prompt_eval_ms = answer.get("prompt_eval_ms")
    eval_ms = answer.get("eval_ms")

    spec, parse_reason = parse_spec(answer["text"])
    t = time.monotonic()
    if spec is None:
        verdict, asm = "PARSE_FAIL", {"verdict": "PARSE_FAIL", "code": None}
    else:
        asm = A.assemble(spec, policy=A.POLICY_STRICT)
        verdict = asm["verdict"]
    tm["assemble_ms"] += int((time.monotonic() - t) * 1000)

    comparison, rendered = None, None
    if verdict == A.EMITTED:
        uid = "b3-" + hashlib.sha256(f"{row['id']}|{asm['code']}".encode()).hexdigest()[:12]
        t = time.monotonic()
        rendered = C.render_code(uid, asm["code"])
        tm["render_ms"] += int((time.monotonic() - t) * 1000)
        if rendered.get("rendered"):
            comparison = C.compare(rendered["geometry"], gold_geometry(row))

    score = score_spec(spec, gold["spec"])
    return {
        "prompt_text": prompt,
        "id": row["id"], "family": row["family"], "split": row["splits"]["split"],
        "language": row["language"], "track": track_of(row), "prompt": row["prompt"],
        "stub": bool(client.info().get("stub")),
        "oracle": bool(client.info().get("oracle")),
        "gold_expressible": gold["verdict"], "gold_expressible_reason": gold["reason"],
        "gold_spec": gold["spec"], "extracted_spec": spec, "parse_reason": parse_reason,
        "assembler_verdict": verdict,
        "assembler_problems": [p["code"] for p in (asm.get("problems") or [])],
        "standards_conflicts": asm.get("standards_conflicts") or [],
        "emitted_code": asm.get("code"),
        "render": None if rendered is None else {
            "rendered": rendered.get("rendered"), "error_class": rendered.get("error_class")},
        "geometry": comparison,
        "extraction": score,
        "examples": ex_info, "leakage": guard,
        "tokens": {"prompt": answer.get("prompt_tokens"),
                   "completion": answer.get("completion_tokens")},
        "timings_ms": {**dict(tm), "prompt_eval": prompt_eval_ms, "eval": eval_ms,
                       "total": int((time.monotonic() - t0) * 1000)},
    }


# ==============================================================================================
# 7. summary -- stratified, never averaged; n beside every percentage
# ==============================================================================================
def wilson(k: int, n: int, z: float = 1.96) -> dict | None:
    return C.wilson(k, n, z)


def _rate(k: int, n: int) -> dict:
    return {"k": k, "n": n, "p": round(k / n, 4) if n else None, "wilson95": wilson(k, n)}


def _strata(rows: list[dict]) -> dict:
    """Every cell is (k, n) with its own Wilson interval.  No cell is merged into another."""
    cells: dict[str, dict] = {}
    for r in rows:
        cells.setdefault(f"split={r['split']}", []).append(r)
        cells.setdefault(f"language={r['language']}", []).append(r)
        cells.setdefault(f"family={r['family']}", []).append(r)
        cells.setdefault(f"track={r['track']}", []).append(r)
        cells.setdefault(f"split={r['split']}|language={r['language']}", []).append(r)
        cells.setdefault(f"split={r['split']}|family={r['family']}", []).append(r)
    out = {}
    for name, rs in sorted(cells.items()):
        n = len(rs)
        out[name] = {
            "n": n,
            "expressible": _rate(sum(1 for r in rs if r["gold_expressible"] == C.DERIVABLE), n),
            "spec_exact": _rate(sum(1 for r in rs if r["extraction"]["exact"]), n),
            "emitted": _rate(sum(1 for r in rs if r["assembler_verdict"] == A.EMITTED), n),
            "unsupported": _rate(sum(1 for r in rs if r["assembler_verdict"] == A.UNSUPPORTED), n),
            "rendered": _rate(sum(1 for r in rs if (r["render"] or {}).get("rendered")), n),
            "geometry_match": _rate(sum(1 for r in rs if (r["geometry"] or {}).get("match")), n),
        }
    return out


def summarise(rows: list[dict], meta: dict) -> dict:
    n = len(rows)
    model_answered = not any(r["stub"] for r in rows)
    exact = sum(1 for r in rows if r["extraction"]["exact"])
    expressible = sum(1 for r in rows if r["gold_expressible"] == C.DERIVABLE)
    emitted = sum(1 for r in rows if r["assembler_verdict"] == A.EMITTED)
    matched = sum(1 for r in rows if (r["geometry"] or {}).get("match"))
    field_ok = sum(r["extraction"].get("n_match") or 0 for r in rows)
    field_n = sum(r["extraction"].get("n_fields") or 0 for r in rows)
    outcomes = Counter(r["assembler_verdict"] for r in rows)

    timings: dict[str, list] = {}
    for r in rows:
        for k, v in r["timings_ms"].items():
            if v is not None:
                timings.setdefault(k, []).append(v)

    summary = {
        "what": "B3 extraction smoke",
        "data": meta["preflight"]["data_dir"],
        "cases": n, "client": meta["client"], "model_answered": model_answered,
        "stub_or_oracle": None if model_answered else ("oracle" if rows[0]["oracle"] else "stub"),
        "extraction": {
            "model_measurement": model_answered,
            "spec_exact": _rate(exact, n),
            "field_accuracy": ({"k": field_ok, "n": field_n,
                                "p": round(field_ok / field_n, 4) if field_n else None}
                               if model_answered else None),
            "accuracy_by_construction": (1.0 if rows and rows[0]["oracle"] else None),
            "note": ("NOT A MODEL MEASUREMENT: no model answered this run "
                     f"({summary_client_note(rows)}); `accuracy` is undefined.  In the oracle arm "
                     "the spec handed to the assembler *is* the gold spec, so spec_exact = 1.0 by "
                     "construction and every number here measures the assembler side only."
                     if not model_answered else ""),
        },
        "assembler": {
            "verdicts": dict(sorted(outcomes.items())),
            "emitted": _rate(emitted, n),
            "unsupported": _rate(sum(1 for r in rows if r["assembler_verdict"] == A.UNSUPPORTED), n),
            "render_success": _rate(sum(1 for r in rows if (r["render"] or {}).get("rendered")), n),
            "geometry_match": _rate(matched, n),
        },
        # the pre-registered decomposition: end_to_end = coverage x accuracy (x chain, stated)
        "decomposition": {
            "coverage": _rate(expressible, n),
            "accuracy": ({"k": exact, "n": expressible,
                          "p": round(exact / expressible, 4) if expressible else None}
                         if model_answered else None),
            # measured whenever a correct spec exists -- the oracle arm measures it directly
            "chain_given_correct_spec": ({"k": matched, "n": exact,
                                          "p": round(matched / exact, 4) if exact else None}
                                         if exact else None),
            "end_to_end": _rate(matched, n) if model_answered else None,
            "identity": ("end_to_end = coverage x accuracy x chain; every factor carries its own "
                         "n.  Without a model only coverage and (in the oracle arm) chain exist, so "
                         "end_to_end is left null rather than filled with coverage."),
        },
        "strata": _strata(rows),
        "timings_ms": {k: {"n": len(v), "mean": round(sum(v) / len(v), 1), "max": max(v)}
                       for k, v in sorted(timings.items())},
        "timings_note": ("prompt_eval and eval are the model's own phase timings as Ollama reports "
                         "them, recorded separately; both are null when no model answered.  "
                         "request_ms is wall clock around the call and is not a substitute."),
        "runtime_lock": meta["lock"],
        "leakage": {"guard": "scripts/eval/baseline.py::assert_no_leakage",
                    "cases_checked": sum(1 for r in rows if (r.get("leakage") or {}).get("ok")),
                    "problems": [r["id"] for r in rows if not (r.get("leakage") or {}).get("ok")],
                    "examples_rejected": {r["id"]: r["examples"]["rejected_n"] for r in rows
                                          if (r.get("examples") or {}).get("rejected_n")}},
        "preflight": meta["preflight"],
        "scope": ("SMOKE ONLY.  n = 10; stratified cells hold 1-3 cases, so their intervals are "
                  "wide by construction.  This is a decision input for a run size, not a result."),
    }
    return summary


def summary_client_note(rows: list[dict]) -> str:
    return "oracle" if rows and rows[0]["oracle"] else "stub"


def select_cases(data: Path = DATA, seed: int = 0, quota: dict | None = None,
                 per_family: int | None = None) -> list[dict]:
    """Gear/Nut/Screw per split, FA and EN where both exist.  Deterministic.

    Default is the smoke's 2/2/1 = 5 per split (10 cases).  `per_family` widens it for a scoped run
    (25 per family per split = 150 cases) without changing the selection rule.
    """
    if per_family:
        quota = {fam: per_family for fam in FAMILIES}
    quota = quota or SMOKE_QUOTA
    picks: list[dict] = []
    for split in ("test_in_domain", "test_ood"):
        rows = [r for r in load_split(split, data) if r["family"] in FAMILIES]
        rnd = random.Random(f"{seed}|{split}")
        for fam in FAMILIES:
            want = quota[fam]
            cand = sorted([r for r in rows if r["family"] == fam], key=lambda r: r["id"])
            rnd.shuffle(cand)
            chosen: list[dict] = []
            for lang in ("EN", "FA"):
                for r in cand:
                    if len(chosen) == want:
                        break
                    if r in chosen or r["language"] != lang:
                        continue
                    if chosen and chosen[-1]["language"] == lang and len(cand) > want:
                        continue        # alternate languages while both are available
                    chosen.append(r)
            for r in cand:              # fill any shortfall from whatever is left
                if len(chosen) == want:
                    break
                if r not in chosen:
                    chosen.append(r)
            picks.extend(chosen[:want])
    return picks


# ==============================================================================================
# 8. driver
# ==============================================================================================
def smoke(client_kind: str, model: str | None, host: str | None, outdir: Path,
          seed: int = 0, limit: int = 0, per_family: int | None = None) -> dict:
    t_start = time.monotonic()
    pre = preflight()
    train = load_split("train")
    test_rows = load_split("test_in_domain") + load_split("test_ood")
    cases = select_cases(seed=seed, per_family=per_family)
    if limit:
        cases = cases[:limit]
    by_id = {r["id"]: r for r in cases}
    client = make_client(client_kind, model, host, rows_by_id=by_id)
    info = client.info()

    requests: list[dict] = []

    outdir.mkdir(parents=True, exist_ok=True)
    prompts_dir = outdir / "prompts"
    rows: list[dict] = []
    for i, row in enumerate(cases, 1):
        rec = run_case(row, client, requests, test_rows, seed)
        if rec.get("prompt_text"):
            V.write_text_exact(prompts_dir / f"{row['id'].replace(':', '-')}.txt",
                               rec.pop("prompt_text"))
        rows.append(rec)
        print(f"[{i}/{len(cases)}] {row['id']:<11} {rec['split']:<15} {row['language']} "
              f"{row['family']:<6} {rec['track']:<13} expr={rec['gold_expressible']:<13} "
              f"spec={'exact' if rec['extraction']['exact'] else 'diff':<5} "
              f"asm={rec['assembler_verdict']:<11} "
              f"geo={(rec['geometry'] or {}).get('kind', '-'):<12} "
              f"{rec['timings_ms']['total']:>6} ms", flush=True)

    lock = runtime_lock_selftest(client, requests)
    if not lock["ok"]:
        raise SystemExit(f"RUNTIME LOCK FAILED: {lock['problems']}")
    meta = {"client": info, "lock": lock, "preflight": pre,
            "seed": seed, "fewshot_k": FEWSHOT_K,
            "quota": {fam: per_family for fam in FAMILIES} if per_family else SMOKE_QUOTA,
            "wall_s": round(time.monotonic() - t_start, 1),
            "schema_sha256_16": hashlib.sha256(SCHEMA_PATH.read_bytes()).hexdigest()[:16]}
    summary = summarise(rows, meta)
    summary["run"] = meta
    V.write_jsonl(outdir / "cases.jsonl", rows)
    V.write_json(outdir / "summary.json", summary, indent=1)
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight", help="hash the frozen splits and the test hashes in gates.json G7")
    p = sub.add_parser("smoke", help="10 cases: 5 in-domain + 5 OOD, Gear/Nut/Screw, FA+EN")
    p.add_argument("--client", choices=["oracle", "stub", "ollama"], default="oracle")
    p.add_argument("--model", default=None)
    p.add_argument("--host", default=None)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--limit", type=int, default=0, help="cap the total cases (0 = no cap)")
    p.add_argument("--per-family", type=int, default=None,
                   help="cases per family per split (default: the smoke's 2/2/1).  25 -> 150 cases")
    p.add_argument("--outdir", default=None)
    args = ap.parse_args(argv)

    if args.cmd == "preflight":
        ev = preflight()
        print(json.dumps({k: ev[k] for k in ("ok", "data_dir", "entries", "test_hashes")}, indent=1))
        print("PREFLIGHT OK")
        return 0

    outdir = Path(args.outdir) if args.outdir else OUT / (
        f"smoke-{args.client}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
    summary = smoke(args.client, args.model, args.host, outdir, args.seed, args.limit,
                    args.per_family)
    print()
    for key in ("extraction", "assembler", "decomposition", "timings_ms"):
        print(json.dumps({key: summary[key]}, indent=1, ensure_ascii=False))
    print(f"\nwrote {outdir/'cases.jsonl'} and {outdir/'summary.json'}")
    if not summary["model_answered"]:
        print("NOT A MODEL MEASUREMENT: accuracy undefined (no model answered).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
