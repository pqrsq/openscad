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
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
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
# A4 scope (owner-approved): 150 cases = 100 test_in_domain (50 FA / 50 EN) + 50 test_ood
# (25 FA / 25 EN).  Families fill "as available" and the achieved n per cell is reported.
A4_SCOPE = {"test_in_domain": {"language": {"FA": 50, "EN": 50}},
            "test_ood": {"language": {"FA": 25, "EN": 25}}}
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


def contained_test_rows(row: dict, test_rows: list[dict]) -> list[str]:
    """Test rows whose *whole prompt* is contained in this case's own prompt.

    The guard's `test_prompt_verbatim` rule asks "does anything the model sees contain a test
    prompt?".  For the few-shot block and the schema that is exactly right.  For the **task line**
    it is not: the task line *is* the case's own prompt, so a test row whose prompt is a substring
    of it is corpus structure, not contamination -- the model is not shown that row, it is shown a
    sentence that happens to contain the same words.  The frozen test splits hold exactly one such
    pair (`newnut:0071` contains `main:1930`'s "m3 square nut"), and it is recorded per case rather
    than silenced.  Every other rule -- program uid, twin group, skeleton+instantiation, quoted
    test code, verbatim test text in the scaffolding -- stays strict and unmodified.
    """
    nt = BL.norm_text(row["prompt"])
    out = []
    for r in test_rows:
        if r["id"] == row["id"]:
            continue
        t = BL.norm_text(r["prompt"])
        if len(t) >= 12 and re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", nt):
            out.append(r["id"])
    return out


def guard_prompt(row: dict, examples: list[dict], test_rows: list[dict],
                 prompt: str) -> dict:
    """Leakage, twice: strictly on the scaffolding, then on the whole prompt with the recorded
    containment exemption.  Any other kind of hit still aborts."""
    scaffolding = prompt.split(TASK_MARK)[0]
    strict = BL.assert_no_leakage(examples, test_rows, [scaffolding],
                                  [e["code"] for e in examples], exclude_ids=(row["id"],))
    contained = contained_test_rows(row, test_rows)
    full = BL.assert_no_leakage(examples, test_rows, [prompt], [e["code"] for e in examples],
                               exclude_ids=(row["id"], *contained))
    return {"ok": bool(strict["ok"] and full["ok"]), "scaffolding_ok": strict["ok"],
            "contained_test_rows": contained,
            "rules": full["checks"],
            "note": ("scaffolding checked with the verbatim rule on; task line checked with "
                     "rows whose prompt it literally contains excluded and listed.")}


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
# 6. cases -- a scope with intended and achieved n, and a paired two-arm run
# ==============================================================================================
def select_scope(data: Path = DATA, seed: int = 0, scope: dict | None = None) -> tuple[list[dict], dict]:
    """Deterministic selection for a declared scope.  Returns (cases, ledger).

    The scope fixes a **total per language per split** and lets the families fill "as available":
    families are served round-robin so the small ones (Nut: 10 rows per language in-domain) are
    exhausted first rather than starved, and the ledger records intended *and* achieved n per
    (split, language) and per (split, language, family).  Nothing is silently substituted: if a
    language runs out, the shortfall is in the ledger and it is reported.
    """
    scope = scope or A4_SCOPE
    picks: list[dict] = []
    ledger: dict = {"intended": {}, "achieved": {}, "available": {}, "shortfall": {}}
    for split, spec in scope.items():
        rows = [r for r in load_split(split, data) if r["family"] in FAMILIES]
        for lang, target in spec["language"].items():
            key = f"split={split}|language={lang}"
            ledger["intended"][key] = target
            cells = {fam: [r for r in rows if r["language"] == lang and r["family"] == fam]
                     for fam in FAMILIES}
            ledger["available"][key] = {fam: len(v) for fam, v in cells.items()}
            for fam, v in cells.items():
                v.sort(key=lambda r: r["id"])
                random.Random(f"{seed}|{split}|{lang}|{fam}").shuffle(v)
            chosen, ptr = [], {fam: 0 for fam in FAMILIES}
            while len(chosen) < target:
                progressed = False
                for fam in FAMILIES:
                    if len(chosen) == target:
                        break
                    if ptr[fam] < len(cells[fam]):
                        chosen.append(cells[fam][ptr[fam]])
                        ptr[fam] += 1
                        progressed = True
                if not progressed:
                    break
            picks.extend(chosen)
            ledger["achieved"][key] = len(chosen)
            if len(chosen) < target:
                ledger["shortfall"][key] = {"intended": target, "achieved": len(chosen),
                                            "reason": "split ran out of rows in the assembled families"}
            for fam in FAMILIES:
                ledger["achieved"][f"{key}|family={fam}"] = ptr[fam]
    return picks, ledger


def select_cases(data: Path = DATA, seed: int = 0, per_family: int | None = None) -> list[dict]:
    """The 10-case smoke: 2 Gear / 2 Nut / 1 Screw per split, FA and EN where both exist."""
    per_family = 2 if per_family is None else per_family
    scope = {}
    for split in ("test_in_domain", "test_ood"):
        rows = [r for r in load_split(split, data) if r["family"] in FAMILIES]
        langs = Counter(r["language"] for r in rows)
        scope[split] = {"language": {lang: min(langs.get(lang, 0), per_family * 2)
                                     for lang in ("EN", "FA") if langs.get(lang)}}
    cases, _ = select_scope(data, seed, scope)
    return cases


# ==============================================================================================
# 7. one case: decide (prompt -> spec -> code), then render in one parallel pass
# ==============================================================================================
ARM_ORACLE, ARM_STUB, ARM_MODEL = "oracle", "stub", "model"
# Owner decision (A4.2): STRICT for corpus/ceiling accounting, PERMISSIVE + mandatory warning for
# extraction pipelines.  The policy in force is recorded on every row and in every summary block,
# because a rate computed under one policy is not comparable with a rate computed under the other.
POLICY_FOR_ARM = {ARM_ORACLE: A.POLICY_STRICT, ARM_STUB: A.POLICY_STRICT,
                  ARM_MODEL: A.POLICY_PERMISSIVE}


def render_key(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()[:16]


def prepare_case(row: dict, arm: str, client, requests: list[dict], test_rows: list[dict],
                 examples_seed: int = 0, policy: str | None = None) -> dict:
    """Everything except rendering.  Cheap, sequential, and where the model call happens."""
    t0 = time.monotonic()
    tm = Counter()
    gold = C.derive_spec(row)
    policy = policy or POLICY_FOR_ARM[arm]
    train = load_split("train")
    t = time.monotonic()
    examples, ex_info = pick_examples(row, train, test_rows, FEWSHOT_K, examples_seed)
    tm["example_pick_ms"] += int((time.monotonic() - t) * 1000)
    built = build_prompt(row, examples)
    prompt = built["messages"][0]["content"]

    t = time.monotonic()
    guard = guard_prompt(row, examples, test_rows, prompt)
    tm["guard_ms"] += int((time.monotonic() - t) * 1000)

    if isinstance(client, OracleClient):
        client.current = row["id"]
    t = time.monotonic()
    answer = ask(client, built["messages"], requests)
    tm["request_ms"] += int((time.monotonic() - t) * 1000)

    spec, parse_reason = parse_spec(answer["text"])
    if isinstance(client, OracleClient) and gold["verdict"] != C.DERIVABLE:
        # The oracle cannot invent a spec for a row the schema does not express (an arrangement, a
        # program outside the three families).  Feeding "{}" to the assembler would be a synthetic
        # schema violation dressed up as an INVALID row, and it would count a coverage gap as a
        # refusal -- the ceiling's own convention is to name it MULTI_INSTANCE / NOT_DERIVABLE.
        spec, parse_reason = None, gold["verdict"]
    t = time.monotonic()
    if gold["verdict"] != C.DERIVABLE and spec is None:
        verdict, asm = "NOT_EXPRESSIBLE", {"verdict": "NOT_EXPRESSIBLE", "code": None,
                                           "problems": [], "notes": [],
                                           "standards_conflicts": []}
    elif spec is None:
        verdict, asm = "PARSE_FAIL", {"verdict": "PARSE_FAIL", "code": None, "problems": [],
                                      "notes": [], "standards_conflicts": []}
    else:
        asm = A.assemble(spec, policy=policy)
        verdict = asm["verdict"]
    tm["assemble_ms"] += int((time.monotonic() - t) * 1000)

    code = asm.get("code") if verdict == A.EMITTED else None
    return {
        "prompt_text": prompt,
        "arm": arm, "policy": policy,
        "id": row["id"], "family": row["family"], "split": row["splits"]["split"],
        "language": row["language"], "track": track_of(row), "prompt": row["prompt"],
        "stub": bool(client.info().get("stub")),
        "oracle": bool(client.info().get("oracle")),
        "gold_expressible": gold["verdict"], "gold_expressible_reason": gold["reason"],
        "gold_spec": gold["spec"], "extracted_spec": spec, "parse_reason": parse_reason,
        "assembler_verdict": verdict,
        "assembler_problems": [p["code"] for p in (asm.get("problems") or [])],
        "standards_conflicts": asm.get("standards_conflicts") or [],
        "emitted_code": code, "render_key": render_key(code) if code else None,
        "extraction": score_spec(spec, gold["spec"]),
        "examples": ex_info, "leakage": guard,
        "tokens": {"prompt": answer.get("prompt_tokens"),
                   "completion": answer.get("completion_tokens")},
        "timings_ms": {**dict(tm), "prompt_eval": answer.get("prompt_eval_ms"),
                       "eval": answer.get("eval_ms"), "decide_total": int(
                           (time.monotonic() - t0) * 1000)},
    }


def render_all(records: list[dict], workers: int = 4) -> dict[str, dict]:
    """One render per *distinct program*, in a pool.  Rendering is the bottleneck (2.7 s/case), so
    two arms that emit the same program are rendered once.  Returns {render_key: result}."""
    codes: dict[str, str] = {}
    for rec in records:
        if rec.get("emitted_code"):
            codes.setdefault(rec["render_key"], rec["emitted_code"])
    out: dict[str, dict] = {}
    if not codes:
        return out
    t0 = time.monotonic()
    mode = "serial" if workers <= 1 else f"{workers} workers"
    print(f"rendering {len(codes)} distinct programs ({mode}) for {len(records)} case-records",
          file=sys.stderr, flush=True)

    def job(item):
        key, code = item
        t = time.monotonic()
        res = C.render_code(key, code)
        res["render_ms"] = int((time.monotonic() - t) * 1000)
        return key, res

    if workers <= 1:
        for item in codes.items():
            k, v = job(item)
            out[k] = v
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for k, v in pool.map(job, codes.items()):
                out[k] = v
    print(f"  {sum(1 for v in out.values() if v.get('rendered'))}/{len(out)} rendered in "
          f"{int(time.monotonic() - t0)} s", file=sys.stderr, flush=True)
    return out


def finish_case(rec: dict, rendered: dict[str, dict], gold_geo: dict) -> dict:
    """Attach the render, compare with gold, and name the failure in the taxonomy's terms."""
    res = rendered.get(rec["render_key"]) if rec.get("render_key") else None
    cmp_ = None
    if res is not None and res.get("rendered"):
        cmp_ = C.compare(res["geometry"], gold_geo)
    rec["render"] = None if res is None else {
        "rendered": res.get("rendered"), "error_class": res.get("error_class"),
        "render_ms": res.get("render_ms")}
    rec["geometry"] = cmp_
    rec["timings_ms"]["render"] = None if res is None else res.get("render_ms")
    rec["outcome"] = outcome_of(rec)
    rec["wrong_fields"] = sorted(k for k, f in (rec["extraction"].get("fields") or {}).items()
                                 if not f["match"])
    return rec


SEVERITY = ["PARSE_FAIL", "NOT_EXPRESSIBLE", "UNSUPPORTED", "INVALID", "RENDER_FAIL",
            "NO_GEOMETRY", "NOT_CLOSED", "GEOMETRY_DIFF", "MATCH"]


def outcome_of(rec: dict) -> str:
    """One label per case, in the order the pipeline fails."""
    if rec["assembler_verdict"] == "PARSE_FAIL":
        return "PARSE_FAIL"
    if rec["assembler_verdict"] == "NOT_EXPRESSIBLE":
        return "NOT_EXPRESSIBLE"
    if rec["assembler_verdict"] == "UNSUPPORTED":
        return "UNSUPPORTED"
    if rec["assembler_verdict"] == "INVALID":
        return "INVALID"
    if not (rec.get("render") or {}).get("rendered"):
        return "RENDER_FAIL"
    kind = (rec.get("geometry") or {}).get("kind") or "NO_GEOMETRY"
    return kind


# ==============================================================================================
# 8. summary -- per arm, stratified, never averaged; n beside every percentage
# ==============================================================================================
def wilson(k: int, n: int, z: float = 1.96) -> dict | None:
    return C.wilson(k, n, z)


DESCRIPTIVE_N = 30


def _rate(k: int, n: int) -> dict:
    return {"k": k, "n": n, "p": round(k / n, 4) if n else None, "wilson95": wilson(k, n),
            "descriptive_only": n < DESCRIPTIVE_N}


def _cells(rows: list[dict]) -> dict[str, list[dict]]:
    cells: dict[str, list[dict]] = {}
    for r in rows:
        for key in (f"split={r['split']}", f"language={r['language']}", f"family={r['family']}",
                    f"track={r['track']}", f"split={r['split']}|language={r['language']}",
                    f"split={r['split']}|family={r['family']}"):
            cells.setdefault(key, []).append(r)
    return cells


def _strata(rows: list[dict]) -> dict:
    """Every cell carries its own n, its own interval, and a flag when n < 30 (descriptive only)."""
    out = {}
    for name, rs in sorted(_cells(rows).items()):
        n = len(rs)
        out[name] = {
            "n": n, "descriptive_only": n < DESCRIPTIVE_N,
            "expressible": _rate(sum(1 for r in rs if r["gold_expressible"] == C.DERIVABLE), n),
            "spec_exact": _rate(sum(1 for r in rs if r["extraction"]["exact"]), n),
            "emitted": _rate(sum(1 for r in rs if r["assembler_verdict"] == A.EMITTED), n),
            "unsupported": _rate(sum(1 for r in rs if r["assembler_verdict"] == A.UNSUPPORTED), n),
            "invalid": _rate(sum(1 for r in rs if r["assembler_verdict"] == A.INVALID), n),
            "rendered": _rate(sum(1 for r in rs if (r["render"] or {}).get("rendered")), n),
            "geometry_match": _rate(sum(1 for r in rs if (r["geometry"] or {}).get("match")), n),
        }
    return out


def _field_errors(rows: list[dict]) -> dict:
    """Which field was wrong, how often, and by how much -- the extraction error, attributed."""
    per_field: dict[str, dict] = {}
    for r in rows:
        for name, f in (r["extraction"].get("fields") or {}).items():
            if f["match"]:
                continue
            cell = per_field.setdefault(name, {"n_wrong": 0, "examples": []})
            cell["n_wrong"] += 1
            if len(cell["examples"]) < 3:
                cell["examples"].append({"id": r["id"], "extracted": f["extracted"],
                                         "gold": f["gold"]})
        for name in (r["extraction"].get("missing") or []):
            per_field.setdefault(name, {"n_wrong": 0, "examples": []})["n_wrong"] += 1
        for name in (r["extraction"].get("extra") or []):
            per_field.setdefault(name, {"n_wrong": 0, "examples": []})["n_wrong"] += 1
    # rank by how often, then alphabetically, so the report is stable
    return dict(sorted(per_field.items(), key=lambda kv: (-kv[1]["n_wrong"], kv[0])))


def _taxonomy(rows: list[dict], worst: int = 10) -> dict:
    """The ten worst cases, each with the specific field that was wrong."""
    def distance(r):
        n_wrong = len(r.get("wrong_fields") or []) + len(r["extraction"].get("missing") or []) \
            + len(r["extraction"].get("extra") or [])
        sev = SEVERITY.index(r["outcome"]) if r["outcome"] in SEVERITY else 0
        delta = ((r.get("geometry") or {}).get("bbox") or {}).get("rel_delta_max") or 0.0
        vdelta = ((r.get("geometry") or {}).get("volume") or {}).get("rel_delta") or 0.0
        return (-n_wrong, -sev, -max(delta, vdelta))

    failing = [r for r in rows if r["outcome"] != "MATCH"]
    failing.sort(key=distance)
    top = [{"id": r["id"], "family": r["family"], "split": r["split"], "language": r["language"],
            "track": r["track"], "outcome": r["outcome"],
            "wrong_fields": r.get("wrong_fields") or [],
            "missing_fields": r["extraction"].get("missing") or [],
            "extra_fields": r["extraction"].get("extra") or [],
            "first_wrong": ({k: {"extracted": v["extracted"], "gold": v["gold"]}
                             for k, v in (r["extraction"].get("fields") or {}).items()
                             if not v["match"]} if r["extraction"].get("fields") else {}),
            "assembler_problems": r["assembler_problems"],
            "gold_expressible": r["gold_expressible"]}
           for r in failing[:worst]]
    return {"failing": len(failing), "of": len(rows), "worst": top,
            "counting": "ranked by (number of wrong fields, pipeline stage reached, geometry delta)"}


def _arm_block(rows: list[dict], model_answered: bool) -> dict:
    n = len(rows)
    exact = sum(1 for r in rows if r["extraction"]["exact"])
    expressible = sum(1 for r in rows if r["gold_expressible"] == C.DERIVABLE)
    emitted = sum(1 for r in rows if r["assembler_verdict"] == A.EMITTED)
    matched = sum(1 for r in rows if (r["geometry"] or {}).get("match"))
    field_ok = sum(r["extraction"].get("n_match") or 0 for r in rows)
    field_n = sum(r["extraction"].get("n_fields") or 0 for r in rows)
    timings: dict[str, list] = {}
    for r in rows:
        for k, v in r["timings_ms"].items():
            if isinstance(v, (int, float)):
                timings.setdefault(k, []).append(v)
    return {
        "cases": n,
        "model_measurement": model_answered,
        "policy": rows[0]["policy"] if rows else None,
        "verdicts": dict(sorted(Counter(r["outcome"] for r in rows).items())),
        "extraction": {
            "spec_exact": _rate(exact, n),
            "field_accuracy": ({"k": field_ok, "n": field_n,
                                "p": round(field_ok / field_n, 4) if field_n else None}
                               if model_answered else None),
            "field_errors": _field_errors(rows) if model_answered else None,
        },
        "assembler": {
            "emitted": _rate(emitted, n),
            "unsupported": _rate(sum(1 for r in rows
                                     if r["assembler_verdict"] == A.UNSUPPORTED), n),
            "invalid": _rate(sum(1 for r in rows if r["assembler_verdict"] == A.INVALID), n),
            "not_expressible": _rate(sum(1 for r in rows
                                          if r["assembler_verdict"] == "NOT_EXPRESSIBLE"), n),
            "render_success": _rate(sum(1 for r in rows if (r["render"] or {}).get("rendered")), n),
            "geometry_match": _rate(matched, n),
        },
        "decomposition": {
            "coverage": _rate(expressible, n),
            "accuracy_on_covered": ({"k": exact, "n": expressible,
                                     "p": round(exact / expressible, 4) if expressible else None,
                                     "wilson95": wilson(exact, expressible),
                                     "descriptive_only": expressible < DESCRIPTIVE_N}
                                    if model_answered else None),
            "chain_given_correct_spec": ({"k": matched, "n": exact,
                                          "p": round(matched / exact, 4) if exact else None,
                                          "wilson95": wilson(matched, exact)}
                                         if exact else None),
            "end_to_end": _rate(matched, n) if model_answered else None,
            "identity": ("end_to_end = coverage x accuracy_on_covered x chain; every factor "
                         "carries its own n.  Without a model only coverage (and, in the oracle "
                         "arm, chain) exist, so end_to_end stays null rather than being filled "
                         "with coverage."),
        },
        "timings_ms": {k: {"n": len(v), "mean": round(sum(v) / len(v), 1), "max": max(v),
                           "sum": sum(v)} for k, v in sorted(timings.items())},
        "taxonomy": _taxonomy(rows),
    }


def summarise(rows: list[dict], meta: dict) -> dict:
    arms = sorted({r["arm"] for r in rows})
    model_answered = any(r["arm"] == ARM_MODEL for r in rows)
    blocks = {arm: _arm_block([r for r in rows if r["arm"] == arm],
                              model_answered and arm == ARM_MODEL) for arm in arms}

    # oracle vs model, case by case: the extraction error is the difference, not a separate number
    paired = None
    if ARM_ORACLE in blocks and ARM_MODEL in blocks:
        oracle = {r["id"]: r for r in rows if r["arm"] == ARM_ORACLE}
        model = {r["id"]: r for r in rows if r["arm"] == ARM_MODEL}
        common = sorted(set(oracle) & set(model))
        paired = {
            "cases": len(common),
            "ceiling_on_subset": _rate(sum(1 for i in common
                                          if (oracle[i]["geometry"] or {}).get("match")),
                                       len(common)),
            "achieved": _rate(sum(1 for i in common
                                  if (model[i]["geometry"] or {}).get("match")), len(common)),
            "extraction_error": {
                "field_errors": _field_errors([model[i] for i in common]),
                "rows_identical_to_gold": sum(1 for i in common if model[i]["extraction"]["exact"]),
                "rows_oracle_matches_model_does_not": [
                    {"id": i, "oracle": oracle[i]["outcome"], "model": model[i]["outcome"],
                     "wrong_fields": model[i].get("wrong_fields") or []}
                    for i in common
                    if (oracle[i]["geometry"] or {}).get("match")
                    and not (model[i]["geometry"] or {}).get("match")],
            },
        }

    answered = [r for r in rows if r["arm"] == ARM_MODEL] or rows
    timings = blocks[answered[0]["arm"]]["timings_ms"] if blocks else {}
    tokens = {"prompt": sum(r["tokens"]["prompt"] or 0 for r in answered),
              "completion": sum(r["tokens"]["completion"] or 0 for r in answered)}
    pe = [r["timings_ms"]["prompt_eval"] for r in answered
          if r.get("timings_ms", {}).get("prompt_eval") is not None]
    ev = [r["timings_ms"]["eval"] for r in answered
          if r.get("timings_ms", {}).get("eval") is not None]
    phases = {
        "prompt_eval": {"n": len(pe), "mean_ms": round(sum(pe) / len(pe), 1) if pe else None,
                        "sum_ms": sum(pe) if pe else None,
                        "tokens": tokens["prompt"] or None,
                        "tok_per_s": (round(tokens["prompt"] / (sum(pe) / 1000), 2)
                                      if pe and tokens["prompt"] else None)},
        "eval": {"n": len(ev), "mean_ms": round(sum(ev) / len(ev), 1) if ev else None,
                 "sum_ms": sum(ev) if ev else None,
                 "tokens": tokens["completion"] or None,
                 "tok_per_s": (round(tokens["completion"] / (sum(ev) / 1000), 2)
                               if ev and tokens["completion"] else None)},
    }
    return {
        "what": meta.get("what", "B3 extraction"),
        "data": meta["preflight"]["data_dir"],
        "arms": arms,
        "cases": len({r["id"] for r in rows}),
        "case_records": len(rows),
        "model_answered": model_answered,
        "policies": {arm: blocks[arm]["policy"] for arm in arms},
        "scope": meta.get("ledger"),
        "seed": meta.get("seed"),
        "arms_detail": blocks,
        "paired": paired,
        "model_timing": {
            "prompt_eval": phases["prompt_eval"],
            "eval": phases["eval"],
            "note": ("prompt_eval and eval are Ollama's own phase counters and durations, reported "
                     "separately with their own token counts and tok/s.  They are null when no "
                     "model answered: request wall-clock is not a substitute and is not used in "
                     "their place."),
        },
        "offload": meta.get("offload"),
        "runtime_lock": meta["lock"],
        "leakage": {
            "guard": "scripts/eval/baseline.py::assert_no_leakage",
            "case_records_checked": sum(1 for r in rows if (r.get("leakage") or {}).get("ok")),
            "problems": [f"{r['arm']}/{r['id']}" for r in rows
                         if not (r.get("leakage") or {}).get("ok")],
            "examples_rejected": {f"{r['arm']}/{r['id']}": r["examples"]["rejected_n"]
                                  for r in rows if (r.get("examples") or {}).get("rejected_n")},
            "contained_test_rows": {f"{r['arm']}/{r['id']}": r["leakage"]["contained_test_rows"]
                                    for r in rows
                                    if (r.get("leakage") or {}).get("contained_test_rows")},
            "scaffolding_checked_verbatim": True,
        },
        "strata": {arm: _strata([r for r in rows if r["arm"] == arm]) for arm in arms},
        "timings_ms": timings,
        "preflight": meta["preflight"],
        "scope_note": ("cells with n < 30 are descriptive only and are flagged; no percentage in "
                       "this file is averaged across splits, languages, families or tracks."),
    }


# ==============================================================================================
# 9. driver
# ==============================================================================================
def ps_info(client) -> dict | None:
    """`ollama ps`, so offload is measured rather than asserted from a spec sheet."""
    if not hasattr(client, "_get"):
        return None
    try:
        models = client._get("/api/ps").get("models", [])
    except Exception as exc:                      # noqa: BLE001  (an unreachable daemon is data)
        return {"error": str(exc)[:200]}
    return {"models": [{"name": m.get("name"), "size": m.get("size"),
                        "size_vram": m.get("size_vram"),
                        "gpu_fraction": (round(m.get("size_vram", 0) / m["size"], 3)
                                         if m.get("size") else None),
                        "processor": m.get("details", {}).get("processor") or m.get("processor"),
                        "until": m.get("expires_at")} for m in models]}


def run(cases: list[dict], arms: list[str], model_client, outdir: Path, workers: int = 4,
        seed: int = 0, what: str = "B3 extraction", ledger: dict | None = None) -> dict:
    t_start = time.monotonic()
    pre = preflight()
    test_rows = load_split("test_in_domain") + load_split("test_ood")
    by_id = {r["id"]: r for r in cases}
    clients = {}
    for arm in arms:
        if arm == ARM_ORACLE:
            clients[arm] = OracleClient(by_id)
        elif arm == ARM_STUB:
            clients[arm] = StubSpecClient()
        else:
            if model_client is None:
                raise SystemExit("arm 'model' needs --client ollama --model <tag>")
            clients[arm] = model_client

    outdir.mkdir(parents=True, exist_ok=True)
    prompts_dir = outdir / "prompts"
    shutil.rmtree(prompts_dir, ignore_errors=True)   # a stale prompt from an earlier draw is not evidence
    requests: dict[str, list[dict]] = {arm: [] for arm in arms}
    records: list[dict] = []
    t_decide = time.monotonic()
    for arm in arms:
        for i, row in enumerate(cases, 1):
            rec = prepare_case(row, arm, clients[arm], requests[arm], test_rows, seed)
            if arm == arms[0]:
                V.write_text_exact(prompts_dir / f"{row['id'].replace(':', '-')}.txt",
                                   rec.pop("prompt_text"))
            else:
                rec.pop("prompt_text", None)
            records.append(rec)
            print(f"[{arm} {i}/{len(cases)}] {row['id']:<11} {rec['split']:<15} "
                  f"{row['language']} {row['family']:<6} {rec['track']:<13} "
                  f"expr={rec['gold_expressible']:<13} "
                  f"spec={'exact' if rec['extraction']['exact'] else 'diff':<5} "
                  f"asm={rec['assembler_verdict']:<11} "
                  f"{rec['timings_ms']['decide_total']:>6} ms", flush=True)
    decide_s = time.monotonic() - t_decide

    rendered = render_all(records, workers)
    for rec in records:
        finish_case(rec, rendered, gold_geometry(by_id[rec["id"]]))

    lock = {arm: runtime_lock_selftest(clients[arm], requests[arm]) for arm in arms}
    bad = {arm: v["problems"] for arm, v in lock.items() if not v["ok"]}
    if bad:
        raise SystemExit(f"RUNTIME LOCK FAILED: {bad}")
    offload = ps_info(clients[ARM_MODEL]) if ARM_MODEL in clients and clients[ARM_MODEL] else None

    meta = {"what": what, "client": clients[arms[-1]].info(), "lock": lock[arms[-1]],
            "locks": lock, "preflight": pre, "seed": seed, "fewshot_k": FEWSHOT_K,
            "ledger": ledger, "offload": offload, "workers": workers,
            "schema_sha256_16": hashlib.sha256(SCHEMA_PATH.read_bytes()).hexdigest()[:16],
            "wall_s": round(time.monotonic() - t_start, 1),
            "decide_s": round(decide_s, 1),
            "render_s": round(sum(v.get("render_ms") or 0 for v in rendered.values()) / 1000, 1)}
    summary = summarise(records, meta)
    summary["run"] = meta
    V.write_jsonl(outdir / "cases.jsonl", records)
    V.write_json(outdir / "summary.json", summary, indent=1)
    return summary


def report(summary: dict) -> None:
    for arm, b in summary["arms_detail"].items():
        print(f"\n== {arm} (policy={b['policy']}, n={b['cases']}, "
              f"model_measurement={b['model_measurement']})")
        print(json.dumps({k: b[k] for k in ("verdicts", "extraction", "assembler")},
                         indent=1, ensure_ascii=False))
        print(json.dumps({"decomposition": b["decomposition"]}, indent=1))
    if summary.get("paired"):
        print(json.dumps({"paired": summary["paired"]}, indent=1)[:3000])
    print(json.dumps({"model_timing": summary["model_timing"],
                      "offload": summary["offload"],
                      "wall_s": summary["run"]["wall_s"],
                      "render_s": summary["run"]["render_s"]}, indent=1))
    if not summary["model_answered"]:
        print("\nNOT A MODEL MEASUREMENT: no model arm in this run; accuracy and the "
              "prompt_eval/eval timings are null.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight", help="hash the frozen splits and the test hashes in gates.json G7")

    for name in ("smoke", "run"):
        p = sub.add_parser(name, help=("10 cases, one arm" if name == "smoke"
                                       else "a declared scope, oracle and model arms paired"))
        p.add_argument("--arms", default=None,
                       help="comma list: oracle,model (smoke defaults to one arm by --client)")
        p.add_argument("--client", choices=["oracle", "stub", "ollama"], default="oracle")
        p.add_argument("--model", default=None)
        p.add_argument("--host", default=None)
        p.add_argument("--policy", choices=[A.POLICY_STRICT, A.POLICY_PERMISSIVE], default=None,
                       help="model-arm policy; default permissive (extraction), oracle stays strict")
        p.add_argument("--seed", type=int, default=0)
        p.add_argument("--workers", type=int, default=4, help="parallel renders")
        p.add_argument("--limit", type=int, default=0, help="cap the total cases (0 = no cap)")
        p.add_argument("--per-split", type=int, default=5,
                       help="smoke only: cases per split (default 5 -> 10 cases)")
        p.add_argument("--scope", choices=["smoke", "a4"], default="smoke")
        p.add_argument("--outdir", default=None)
    args = ap.parse_args(argv)

    if args.cmd == "preflight":
        ev = preflight()
        print(json.dumps({k: ev[k] for k in ("ok", "data_dir", "entries", "test_hashes")}, indent=1))
        print("PREFLIGHT OK")
        return 0

    model_client = (BL.OllamaClient(args.model or os.environ.get(
        "BASELINE_MODEL", "qwen2.5:7b-instruct-q4_K_M"), args.host)
        if args.client == "ollama" else None)

    if args.arms:
        arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    elif args.client == "ollama":
        arms = [ARM_MODEL]
    elif args.client == "stub":
        arms = [ARM_STUB]
    else:
        arms = [ARM_ORACLE]
    if ARM_MODEL in arms and args.policy:
        POLICY_FOR_ARM[ARM_MODEL] = args.policy

    if args.scope == "a4" and args.cmd == "run":
        cases, ledger = select_scope(seed=args.seed, scope=A4_SCOPE)
    else:
        cases, ledger = select_scope(seed=args.seed, scope=_smoke_scope(args.per_split))
    if args.limit:
        cases = cases[:args.limit]

    tag = args.scope if args.cmd == "run" else "smoke"
    outdir = Path(args.outdir) if args.outdir else OUT / (
        f"{tag}-{'-'.join(arms)}-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
    summary = run(cases, arms, model_client, outdir, workers=args.workers, seed=args.seed,
                  what=f"B3 extraction {tag}", ledger=ledger)
    report(summary)
    print(f"\nwrote {outdir/'cases.jsonl'} and {outdir/'summary.json'}")
    return 0


def _smoke_scope(per_split: int = 5) -> dict:
    """The smoke's scope: 5 per split, i.e. 10 cases in total (A3/A4.1 protocol).

    Five cannot be halved into two languages, so EN takes the odd one (3/2 here) and the imbalance
    is visible in every stratum table rather than being averaged away.  `per_split` is not a knob for
    the scoped run -- that is `--scope a4`.
    """
    scope = {}
    for split in ("test_in_domain", "test_ood"):
        rows = [r for r in load_split(split) if r["family"] in FAMILIES]
        langs = Counter(r["language"] for r in rows)
        en = (per_split + 1) // 2
        scope[split] = {"language": {"EN": min(langs.get("EN", 0), en),
                                     "FA": min(langs.get("FA", 0), per_split - en)}}
    return scope


if __name__ == "__main__":
    raise SystemExit(main())
