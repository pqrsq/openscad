#!/usr/bin/env python3
"""Baselines B0/B1 for dataset v2.0.1.  **NO TRAINING.  NO FINE-TUNING.**

What this file is for
---------------------
Task 3/3 asks a yes/no question before anyone spends a GPU-week on LoRA: *can a stock model already
satisfy the pre-registered bar, and is few-shot + retrieval + repair (B1) enough to clear it?*
This module runs that comparison honestly:

* **Preflight first, always.**  Every split file is hashed against `data/v2.0.1/manifest.sha256`
  and the test hashes are compared with `gates.json → G7`.  A mismatch aborts before a token is
  spent; a stale or edited corpus cannot produce a baseline number.
* **Leakage is asserted, not hoped for.**  Few-shot examples come only from `split_train`, and every
  prompt is checked against the test rows for (a) the same program uid, (b) the same twin group,
  (c) the same skeleton *and* the same numeric instantiation, (d) verbatim test prompt text and
  (e) any test program quoted as code.  Any hit aborts the run.
* **The runtime is locked** — `temperature 0`, `seed 0`, `top_p 1`, no sampling tricks, a single
  turn, an empty system message — and the lock is re-verified on every start
  (`runtime_lock_selftest`), because a temperature of 1.5 was exactly what the old Modelfile shipped.
* **Verdicts are geometric.**  A case passes only if the generated code compiles, produces a
  non-degenerate solid, and passes every analytic parameter check that applies to its family
  (`scripts/eval/harness.py::evaluate_one`, tolerances from `docs/EVALUATION.md §2`).
  A missing renderer yields `UNTESTABLE`, never `REJECT`.
* **The split semantics are respected.**  `test_in_domain` shares prompt skeletons with train *by
  design* (interpolation); `test_ood` shares none (extrapolation).  They are reported separately,
  always, and never averaged into a single "accuracy".

No model is built in.  `--client ollama` talks to a local Ollama over HTTP (stdlib only);
`--client stub` exists so the pipeline and its tests can run on a machine with no model, and every
row it produces carries `stub: true` — `aggregate()` refuses to issue a go/no-go on stub data.

Usage
  python scripts/eval/baseline.py preflight
  python scripts/eval/baseline.py smoke  --client ollama --model qwen2.5:7b-instruct-q4_K_M
  python scripts/eval/baseline.py smoke  --client stub            # plumbing only, never a verdict
  python scripts/eval/baseline.py run    --baselines B0,B1 --client ollama --model ...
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
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "v2"))
import v2_lib as V  # noqa: E402  (write_json/write_jsonl: byte-exact LF on every platform)

DATA = REPO / "data" / "v2.0.1"
BOSL2 = REPO / "third_party" / "BOSL2"
RUNS = REPO / "reports" / "baseline"
PREREG = REPO / "experiments" / "preregistration.json"

SPLIT_FILES = {
    "train": "split_train.jsonl",
    "val": "split_val.jsonl",
    "test_in_domain": "split_test_in_domain.jsonl",
    "test_ood": "split_test_ood.jsonl",
}
# The files whose *contents* decide the baseline: the four splits and the corpus they came from.
# Their hashes block a run.  A manifest entry that is not in the repository (v2.0.1 lists two cache
# inputs that were never committed) is a provenance defect to report, not a reason to score the
# test set against an unverified file -- the test splits themselves are still hashed and checked.
REQUIRED_IN_MANIFEST = list(SPLIT_FILES.values()) + ["dataset.jsonl"]

# --- runtime lock -----------------------------------------------------------------------------
# One dict, applied to every request, hashed into every result.  If these values ever differ
# between two baselines, the comparison is void -- so they cannot differ: there is only one copy.
RUNTIME_LOCK = {
    "temperature": 0.0,        # greedy; the old Modelfile shipped 1.5
    "top_p": 1.0,
    "top_k": 1,
    "repeat_penalty": 1.0,
    "seed": 0,
    "num_predict": 1024,
    "num_ctx": 8192,
    "turns": 1,                # single turn; the repair loop is an explicit exception, logged
    "system": "",              # empty system message
}
LOCK_SHA256 = hashlib.sha256(json.dumps(RUNTIME_LOCK, sort_keys=True).encode()).hexdigest()[:16]

FEWSHOT_K = 3
RETRIEVAL_K = 3
MAX_REPAIRS = 3                # "max 3 iterations, log every attempt"
EVIDENCE_TAIL = 700            # characters of compiler stderr fed back on a repair

VERDICT_PASS = "PASS"
VERDICT_REJECT = "REJECT"
VERDICT_UNTESTABLE = "UNTESTABLE"


# ==============================================================================================
# 1. preflight -- earns the right to run
# ==============================================================================================
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(path: Path = DATA / "manifest.sha256") -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split(None, 1)
        entries[name.strip()] = digest.strip()
    return entries


def verify_manifest(data: Path = DATA) -> dict:
    """Recompute every manifest entry.  Returns evidence; `ok: False` means abort, not warn."""
    manifest = read_manifest(data / "manifest.sha256")
    checked, mismatched, missing = {}, [], []
    for name, want in manifest.items():
        p = data / name
        if not p.exists():
            missing.append(name)
            continue
        got = sha256_file(p)
        checked[name] = got == want
        if got != want:
            mismatched.append({"file": name, "expected": want, "actual": got})
    absent = [n for n in REQUIRED_IN_MANIFEST if n not in manifest]

    gates_path = data / "gates.json"
    gate_hashes = {}
    if gates_path.exists():
        g = json.loads(gates_path.read_text(encoding="utf-8"))
        gate_hashes = (g.get("gates", {}).get("G7_test_frozen", {}) or {}).get("test_set_hashes", {})
    gate_mismatch = [
        {"file": name, "gates_json": digest, "disk": manifest.get(name)}
        for name, digest in gate_hashes.items() if manifest.get(name) != digest
    ]
    blocking_missing = [m for m in missing if m in REQUIRED_IN_MANIFEST]
    unverifiable = [m for m in missing if m not in REQUIRED_IN_MANIFEST]
    ok = not (mismatched or blocking_missing or absent or gate_mismatch)
    return {"ok": ok, "data_dir": str(Path(data).name), "files": checked,
            "mismatched": mismatched, "missing": missing, "unverifiable": unverifiable,
            "unlisted": absent, "gates_json_mismatch": gate_mismatch, "entries": len(manifest),
            "required": REQUIRED_IN_MANIFEST}


def load_split(name: str, data: Path = DATA) -> list[dict]:
    path = data / SPLIT_FILES[name]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ==============================================================================================
# 2. leakage -- asserted against the test rows, on every prompt
# ==============================================================================================
def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


_NUM = re.compile(r"\d+(?:\.\d+)?")


def numbers_signature(text: str) -> tuple[float, ...]:
    """The *numeric instantiation* of a prompt: its numbers, in order, as floats.

    Replacing the digits with '#' would make 'cube of 11' and 'cube of 12' identical, which is the
    opposite of what the guard needs.  A skeleton with the same numbers is the same instance.
    """
    return tuple(sorted(float(x) for x in _NUM.findall(text or "")))


def norm_code(code: str) -> str:
    """Whitespace- and comment-insensitive form, for 'is this the same program?'."""
    code = re.sub(r"//[^\n]*", "", code or "")
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return re.sub(r"\s+", "", code)


def fingerprints(rows: list[dict]) -> dict[str, set]:
    fp = {"ids": set(), "uids": set(), "twins": set(), "skeletons": set(),
          "instantiations": set(), "prompts": set(), "codes": set()}
    for r in rows:
        g = r.get("groups") or {}
        fp["ids"].add(r["id"])
        if g.get("program_uid"):
            fp["uids"].add(g["program_uid"])
        if g.get("twin_group"):
            fp["twins"].add(g["twin_group"])
        if g.get("skeleton_id"):
            fp["skeletons"].add(g["skeleton_id"])
        fp["instantiations"].add((g.get("skeleton_id"), numbers_signature(r["prompt"])))
        fp["prompts"].add(norm_text(r["prompt"]))
        fp["codes"].add(norm_code(r["code"]))
    return fp


class LeakageError(RuntimeError):
    pass


def assert_no_leakage(pool_rows: list[dict], test_rows: list[dict], prompt_texts: list[str],
                      prompt_codes: list[str], exclude_ids: tuple[str, ...] = ()) -> dict:
    """Raise on any overlap between what the model sees and what it is judged on.

    `pool_rows` are the few-shot examples, `prompt_texts` every piece of text handed to the model
    (examples, library extracts, the task line), `prompt_codes` every program quoted in a prompt.
    `exclude_ids` is the case's *own* row: a model is supposed to see the prompt it is answering,
    and seeing any other test row's prompt is the leak.
    """
    skip = set(exclude_ids)
    considered = [r for r in test_rows if r["id"] not in skip]
    test = fingerprints(considered)
    pool = fingerprints(pool_rows)
    bad: list[dict] = []

    non_train = [r["id"] for r in pool_rows if (r.get("splits") or {}).get("split") != "train"]
    if non_train:
        bad.append({"check": "fewshot_from_train_only", "rows": non_train[:10]})

    for label, key in (("program_uid", "uids"), ("twin_group", "twins"),
                       ("skeleton+instantiation", "instantiations")):
        hit = sorted(pool[key] & test[key], key=str)
        if hit:
            bad.append({"check": f"fewshot_shares_{label}", "values": hit[:10]})

    # any test program quoted as code in a prompt?
    code_owner = {norm_code(r["code"]): r["id"] for r in considered if norm_code(r["code"])}
    for code in prompt_codes:
        owner = code_owner.get(norm_code(code))
        if owner:
            bad.append({"check": "test_program_quoted", "test_row": owner})

    # any prompt text that *contains* a test prompt (word-bounded, so 'cube(10)' inside a longer
    # library extract is not a false positive)?
    for text in prompt_texts:
        nt = norm_text(text)
        for r in considered:
            tp = norm_text(r["prompt"])
            if len(tp) < 12:
                continue
            if re.search(r"(?<!\w)" + re.escape(tp) + r"(?!\w)", nt):
                bad.append({"check": "test_prompt_verbatim", "test_row": r["id"]})
                break

    if bad:
        raise LeakageError("leakage guard failed: " + json.dumps(bad, ensure_ascii=False)[:1200])
    return {"checks": ["fewshot_from_train_only", "program_uid", "twin_group",
                       "skeleton+instantiation", "test_program_quoted", "test_prompt_verbatim"],
            "pool_rows": len(pool_rows), "test_rows": len(considered),
            "prompt_texts": len(prompt_texts), "prompt_codes": len(prompt_codes),
            "problems": [], "ok": True}


# ==============================================================================================
# 3. prompts -- B0 zero-shot, B1 few-shot + BOSL2 retrieval
# ==============================================================================================
INSTRUCTION = "Reply with OpenSCAD code only, inside one ```scad fenced block. No explanation."


def pick_examples(row: dict, train: list[dict], k: int = FEWSHOT_K, seed: int = 0) -> list[dict]:
    """Deterministic few-shot picks: same family first, same language preferred, never a test row.

    Family-matched examples are a legitimate use of train (B1 is a *retrieval* baseline); the
    skeleton-level restriction is what `test_ood` measures, and the guard above keeps the example's
    instantiations out of the test set.
    """
    rnd = random.Random(seed)
    same = [r for r in train if r["family"] == row["family"] and r["id"] != row["id"]]
    same.sort(key=lambda r: (r["language"] != row["language"], r["id"]))
    rnd.shuffle(same)
    same.sort(key=lambda r: (r["language"] != row["language"]))       # stable: language first
    if len(same) >= k:
        return same[:k]
    extra = [r for r in train if r["family"] != row["family"]]
    extra.sort(key=lambda r: (r["language"] != row["language"], r["id"]))
    return (same + extra)[:k]


def build_prompt_b0(row: dict) -> dict:
    return {"messages": [{"role": "user", "content": f"{row['prompt']}\n\n{INSTRUCTION}"}],
            "system": "", "examples": [], "references": []}


def build_prompt_b1(row: dict, examples: list[dict], refs: list[dict]) -> dict:
    parts = ["Solved examples from the training split:"]
    for i, ex in enumerate(examples, 1):
        parts.append(f"--- example {i} ---\nrequest: {ex['prompt']}\n"
                     f"```scad\n{ex['code'].strip()}\n```")
    if refs:
        parts.append("BOSL2 reference extracts (pinned source):")
        for ref in refs:
            parts.append(f"--- {ref['file']}:{ref['line']} ---\n```scad\n{ref['text']}\n```")
    parts.append(f"--- task ---\n{row['prompt']}")
    parts.append(INSTRUCTION)
    return {"messages": [{"role": "user", "content": "\n\n".join(parts)}],
            "system": "", "examples": [e["id"] for e in examples],
            "references": [f"{r['file']}:{r['line']}" for r in refs]}


# --- retrieval over the pinned BOSL2 source ---------------------------------------------------
# BOSL2's source and documentation are English; a Persian prompt has no Latin tokens to match, so
# retrieval would silently return nothing for half the corpus.  The family is corpus *metadata*
# (not the answer) and is used only to widen the query; the model never sees the label itself.
FAMILY_QUERY = {
    "Gear": "gear spur teeth module pitch diameter bore",
    "Nut": "nut hex metric nut across flats thickness",
    "Screw": "screw metric screw head length thread",
    "Screw+Nut": "screw nut metric fastener",
    "Prim-Cube": "cube box cuboid size",
    "Prim-Cylinder": "cylinder round rod diameter height",
    "Prim-Sphere": "sphere ball radius",
    "Extrude": "linear_extrude extrusion height 2d shape",
    "Boolean/Hole": "difference hole subtract boolean",
    "Pulley": "pulley groove belt",
}

_TOKEN = re.compile(r"[a-z_][a-z0-9_]{2,}")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def bosl2_blocks(root: Path = BOSL2) -> list[dict]:
    """Comment blocks + the definition they document, from the *pinned vendored* sources."""
    blocks: list[dict] = []
    for path in sorted(root.glob("*.scad")):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        run: list[str] = []
        start = 0
        for i, line in enumerate(lines + [""], 1):
            if line.lstrip().startswith("//"):
                if not run:
                    start = i
                run.append(line)
            else:
                if run:
                    # a documentation block is worth showing with its first two code lines
                    tail = [ln for ln in lines[i - 1:i + 2] if ln and not ln.lstrip().startswith("//")]
                    text = "\n".join([*run, *tail]).strip()
                    if len(text) > 40:
                        blocks.append({"file": path.name, "line": start, "text": text,
                                       "tokens": _tokens(text)})
                    run = []
    return blocks


_INDEX: list[dict] | None = None


def bosl2_index(root: Path = BOSL2) -> list[dict]:
    global _INDEX
    if _INDEX is None:
        _INDEX = bosl2_blocks(root)
    return _INDEX


def retrieve(query: str, k: int = RETRIEVAL_K, index: list[dict] | None = None,
             family: str | None = None) -> list[dict]:
    """BM25-ish ranking, deterministic (ties broken by file, line).

    `family` widens the query with English domain words so that a Persian prompt retrieves the same
    library sections an English one would.  It never reaches the model as a label.
    """
    idx = bosl2_index() if index is None else index
    if not idx:
        return []
    # prompt terms weight 1, family terms weight 3: a Persian prompt still retrieves the library
    # section an English prompt would, without the family word drowning out the prompt itself
    weight: Counter = Counter({t: 1.0 for t in _tokens(query)})
    if family:
        weight.update({t: 3.0 for t in _tokens(FAMILY_QUERY.get(family, ""))})
    if not weight:
        return []
    df = Counter()
    for b in idx:
        df.update(set(b["tokens"]))
    n = len(idx)
    scored = []
    for b in idx:
        tf = Counter(b["tokens"])
        score = 0.0
        for term, w in weight.items():
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += w * idf * (tf[term] * 2.2) / (tf[term] + 1.2)
        if score > 0:
            scored.append((score, b["file"], b["line"], b))
    scored.sort(key=lambda t: (-t[0], t[1], t[2]))
    out = []
    for score, _f, _l, b in scored[:k]:
        out.append({"file": b["file"], "line": b["line"], "score": round(score, 3),
                    "text": b["text"][:900]})
    return out


def bosl2_pin() -> dict:
    version = ""
    vf = BOSL2 / "version.scad"
    if vf.exists():
        m = re.search(r"BOSL_VERSION\s*=\s*\[\s*([\d,\s]+)\]", vf.read_text(encoding="utf-8"))
        version = m.group(1).strip() if m else ""
    pin = {}
    pf = REPO / "audit" / "workspace" / "PIN.json"
    if pf.exists():
        pin = json.loads(pf.read_text(encoding="utf-8")).get("bosl2", {})
    return {"commit": pin.get("commit"), "version_in_source": version,
            "files": len(list(BOSL2.glob("*.scad")))}


# ==============================================================================================
# 4. model clients -- ollama (real) and stub (plumbing only)
# ==============================================================================================
class OllamaClient:
    """stdlib-only client for a local Ollama.  Records the model digest, not just the tag."""

    name = "ollama"

    def __init__(self, model: str, host: str | None = None, timeout: int = 600):
        self.model = model
        self.host = (host or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        self.timeout = timeout

    def _get(self, path: str) -> dict:
        with urllib.request.urlopen(f"{self.host}{path}", timeout=30) as r:
            return json.loads(r.read().decode())

    def info(self) -> dict:
        version = self._get("/api/version").get("version")
        tags = self._get("/api/tags").get("models", [])
        match = next((m for m in tags if m.get("name") == self.model or m.get("model") == self.model), None)
        if match is None:
            raise SystemExit(f"model {self.model!r} is not pulled.  Run: ollama pull {self.model}\n"
                             f"available: {[m.get('name') for m in tags]}")
        det = match.get("details", {})
        return {"client": "ollama", "tag": match.get("name"), "digest": match.get("digest"),
                "size_bytes": match.get("size"), "family": det.get("family"),
                "parameter_size": det.get("parameter_size"), "quantization": det.get("quantization_level"),
                "ollama_version": version, "host": self.host}

    def chat(self, messages: list[dict], options: dict) -> dict:
        body = json.dumps({"model": self.model, "messages": messages, "stream": False,
                           "options": options, "keep_alive": "30m"}).encode()
        req = urllib.request.Request(f"{self.host}/api/chat", data=body,
                                     headers={"Content-Type": "application/json"})
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                payload = json.loads(r.read().decode())
        except urllib.error.URLError as exc:
            raise SystemExit(f"cannot reach Ollama at {self.host}: {exc}.  Is `ollama serve` running?")
        # prompt_eval_* and eval_* are Ollama's own phase timings, in ns.  They are recorded
        # separately because a prompt-side slowdown (long few-shot block) and a decode-side one
        # (long answer) are different problems, and wall clock cannot tell them apart.
        def _ms(key):
            ns = payload.get(key)
            return None if ns is None else int(ns / 1e6)
        return {"text": (payload.get("message") or {}).get("content", ""),
                "prompt_tokens": payload.get("prompt_eval_count"),
                "completion_tokens": payload.get("eval_count"),
                "prompt_eval_ms": _ms("prompt_eval_duration"),
                "eval_ms": _ms("eval_duration"),
                "wall_ms": int((time.monotonic() - t0) * 1000),
                "done_reason": payload.get("done_reason")}


class StubClient:
    """Deterministic canned answers.  Exists so the pipeline, the guards and the tests can run
    without a model.  Every row it produces is `stub: true` and no aggregate built from it is a
    verdict -- see `aggregate(..., allow_stub=False)`."""

    name = "stub"

    def __init__(self, model: str = "stub", **_kw):
        self.model = model
        self.calls = 0

    def info(self) -> dict:
        return {"client": "stub", "tag": self.model, "digest": "stub", "size_bytes": 0,
                "family": None, "parameter_size": None, "quantization": "n/a",
                "ollama_version": "n/a", "host": "none", "stub": True}

    def chat(self, messages: list[dict], options: dict) -> dict:
        self.calls += 1
        text = messages[-1]["content"]
        # a deterministic answer built from the request itself: good enough to exercise extraction,
        # the repair loop and scoring, and *obviously* not a model quality measurement
        prompt = text.split("--- task ---")[-1].split("\n")[0].strip()
        nums = [float(x) for x in _NUM.findall(prompt)] or [10.0]
        body = f"// stub answer for: {prompt[:60]}\ncube([{nums[0]}, {nums[0]}, {nums[0]}], center=false);"
        return {"text": f"```scad\n{body}\n```\n", "prompt_tokens": len(text) // 4,
                "completion_tokens": len(body) // 4, "wall_ms": 1, "done_reason": "stub"}


def make_client(kind: str, model: str, host: str | None = None):
    if kind == "stub":
        return StubClient(model)
    return OllamaClient(model, host)


# ==============================================================================================
# 5. runtime lock -- regression-tested, not documented
# ==============================================================================================
def runtime_lock_selftest(client=None) -> dict:
    """Assert the lock is complete, identical across baselines, and actually applied.

    Run before any case: a locked runtime is the only reason two baselines are comparable.
    """
    problems = []
    required = {"temperature": 0.0, "seed": 0, "top_p": 1.0, "num_ctx": 8192}
    for k, v in required.items():
        if RUNTIME_LOCK.get(k) != v:
            problems.append(f"{k}={RUNTIME_LOCK.get(k)!r}, expected {v!r}")
    if RUNTIME_LOCK.get("turns") != 1:
        problems.append("turns != 1 (multi-turn is not a baseline)")
    if RUNTIME_LOCK.get("system") != "":
        problems.append("system prompt is not empty")
    if client is not None and hasattr(client, "sent_options"):
        problems.extend(client.sent_options())
    return {"ok": not problems, "lock": RUNTIME_LOCK, "sha256_16": LOCK_SHA256,
            "problems": problems}


class RecordingProxy:
    """Wraps a client and verifies every request really carried the lock."""

    def __init__(self, client):
        self.client = client
        self.requests: list[dict] = []

    def info(self):
        return self.client.info()

    def chat(self, messages, options):
        diff = {k: (options.get(k), v) for k, v in RUNTIME_LOCK.items()
                if k not in ("turns", "system") and options.get(k) != v}
        self.requests.append({"n": len(self.requests) + 1, "roles": [m["role"] for m in messages],
                              "options": dict(options), "lock_violations": diff})
        if diff:
            raise SystemExit(f"runtime lock violated on request {len(self.requests)}: {diff}")
        return self.client.chat(messages, options)

    def sent_options(self):
        problems = []
        for r in self.requests:
            if r["lock_violations"]:
                problems.append(f"request {r['n']}: {r['lock_violations']}")
            if r["roles"][0] != "user":
                problems.append(f"request {r['n']}: first message is {r['roles'][0]}, not user")
        return problems


# ==============================================================================================
# 6. generation, extraction, repair
# ==============================================================================================
_FENCE = re.compile(r"```(?:scad|openscad|javascript|js)?\s*\n(.*?)```", re.S)


def extract_code(text: str) -> str:
    blocks = [b.strip() for b in _FENCE.findall(text or "") if b.strip()]
    if blocks:
        # the longest block is the model's answer; a one-liner fence is usually a stray snippet
        return max(blocks, key=len)
    stripped = (text or "").strip()
    return stripped if re.search(r"[;{]", stripped) else ""


def generate(client, messages: list[dict]) -> dict:
    out = client.chat(messages, dict(RUNTIME_LOCK))
    out["code"] = extract_code(out["text"])
    return out


def evaluate(row: dict, code: str, harness) -> dict:
    """One generated program -> a verdict.  Reuses the single scoring implementation."""
    if not code.strip():
        return {"verdict": VERDICT_REJECT, "reason": "NO_CODE", "checks": [], "geometry": None,
                "compile_ok": False}
    res = harness.evaluate_one(row["id"], code, backend="Manifold", family=row["family"],
                               params=row["params"])
    return res


def repair_message(row: dict, code: str, verdict: dict) -> str:
    failed = [c for c in verdict.get("checks", []) if c.get("status") == "FAIL"]
    detail = verdict.get("stderr_tail") or ""
    lines = [f"That code did not pass. Reason: {verdict.get('reason')}."]
    if failed:
        lines.append("Failed checks: " + "; ".join(
            f"{c['check']} expected {c.get('expected')} got {c.get('actual')}" for c in failed[:3]))
    if detail:
        lines.append("Compiler output (tail):\n" + detail[-EVIDENCE_TAIL:])
    lines.append("Return the corrected complete OpenSCAD program only, in one ```scad block.")
    return "\n\n".join(lines)


def run_case(row: dict, baseline: str, client, harness, examples: list[dict], refs: list[dict],
             max_repairs: int = MAX_REPAIRS) -> dict:
    """Generate, score, and (B1 only) repair against the compile/geometry evidence."""
    if baseline == "B0":
        prompt = build_prompt_b0(row)
    else:
        prompt = build_prompt_b1(row, examples, refs)
    messages = list(prompt["messages"])
    attempts = []
    total_ms = 0
    tokens_prompt = tokens_completion = 0
    verdict: dict = {}
    t0 = time.monotonic()

    for n in range(0, (max_repairs if baseline == "B1" else 0) + 1):
        gen = generate(client, messages)
        total_ms += gen["wall_ms"]
        tokens_prompt += gen.get("prompt_tokens") or 0
        tokens_completion += gen.get("completion_tokens") or 0
        verdict = evaluate(row, gen["code"], harness)
        attempts.append({"n": n, "wall_ms": gen["wall_ms"],
                         "prompt_tokens": gen.get("prompt_tokens"),
                         "completion_tokens": gen.get("completion_tokens"),
                         "code_sha256": hashlib.sha256(gen["code"].encode()).hexdigest()[:16],
                         "code_chars": len(gen["code"]),
                         "verdict": verdict.get("verdict"), "reason": verdict.get("reason"),
                         "failed_checks": [c["check"] for c in verdict.get("checks", [])
                                           if c.get("status") == "FAIL"]})
        if verdict.get("verdict") == VERDICT_PASS or verdict.get("verdict") == VERDICT_UNTESTABLE:
            break                       # UNTESTABLE is an environment fact: repairing cannot fix it
        messages = messages + [{"role": "assistant", "content": gen["text"]},
                               {"role": "user", "content": repair_message(row, gen["code"], verdict)}]

    return {"case_id": f"{baseline}:{row['id']}", "baseline": baseline, "row": row["id"],
            "split": row["splits"]["split"], "language": row["language"], "family": row["family"],
            "verdict": verdict.get("verdict"), "reason": verdict.get("reason"),
            "geometry": verdict.get("geometry"), "compile_ok": verdict.get("compile_ok"),
            "volume_mm3": verdict.get("volume_mm3"), "bbox": verdict.get("bbox"),
            "checks": verdict.get("checks", []),
            "checks_failed": [c["check"] for c in verdict.get("checks", []) if c.get("status") == "FAIL"],
            "attempts": attempts, "repairs": max(0, len(attempts) - 1),
            "repaired_to_pass": bool(len(attempts) > 1 and verdict.get("verdict") == VERDICT_PASS),
            "wall_ms": total_ms, "harness_wall_ms": int((time.monotonic() - t0) * 1000),
            "tokens": {"prompt": tokens_prompt, "completion": tokens_completion},
            "prompt": {"chars": sum(len(m["content"]) for m in prompt["messages"]),
                       "est_tokens": math.ceil(sum(len(m["content"]) for m in prompt["messages"]) / 3.6),
                       "examples": prompt["examples"], "references": prompt["references"]},
            "renderer": verdict.get("renderer")}


# ==============================================================================================
# 7. aggregation -- splits separate, Wilson intervals, no averaging across them
# ==============================================================================================
def wilson(k: int, n: int, z: float = 1.96) -> dict | None:
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return {"p": round(p, 4), "lo": round(max(0.0, centre - half), 4),
            "hi": round(min(1.0, centre + half), 4), "k": k, "n": n}


def _rate(cases: list[dict]) -> dict:
    judged = [c for c in cases if c["verdict"] in (VERDICT_PASS, VERDICT_REJECT)]
    passed = [c for c in judged if c["verdict"] == VERDICT_PASS]
    untestable = [c for c in cases if c["verdict"] == VERDICT_UNTESTABLE]
    return {"judged": len(judged), "passed": len(passed),
            "untestable": len(untestable),
            "rate": wilson(len(passed), len(judged)),
            "raw_rate": round(len(passed) / len(judged), 4) if judged else None}


def aggregate(cases: list[dict], allow_stub: bool = False) -> dict:
    if not cases:
        return {"baselines": {}, "error": "no cases"}
    stub = [c for c in cases if c.get("stub")]
    if stub and not allow_stub:
        return {"stub_rows": len(stub), "cases": len(cases), "verdict": "BLOCKED",
                "reason": "stub rows are not model verdicts; run with --client ollama",
                "note": "the cases file is still written: it is the evidence that the pipeline ran"}

    out: dict = {"lock_sha256_16": LOCK_SHA256, "cases": len(cases), "baselines": {}}
    for baseline in sorted({c["baseline"] for c in cases}):
        b = [c for c in cases if c["baseline"] == baseline]
        entry = {"overall": _rate(b), "by_split": {}, "by_language": {}, "by_family": {},
                 "repair": {}, "taxonomy": {}}
        for split in ("test_in_domain", "test_ood"):
            s = [c for c in b if c["split"] == split]
            entry["by_split"][split] = _rate(s)
            entry["by_split"][split]["by_language"] = {
                lang: _rate([c for c in s if c["language"] == lang])
                for lang in sorted({c["language"] for c in s})}
            entry["by_split"][split]["by_family"] = {
                fam: _rate([c for c in s if c["family"] == fam])
                for fam in sorted({c["family"] for c in s})}
        for lang in sorted({c["language"] for c in b}):
            entry["by_language"][lang] = _rate([c for c in b if c["language"] == lang])
        for fam in sorted({c["family"] for c in b}):
            entry["by_family"][fam] = _rate([c for c in b if c["family"] == fam])

        attempts = [a for c in b for a in c["attempts"]]
        entry["repair"] = {
            "mean_attempts": round(sum(len(c["attempts"]) for c in b) / len(b), 3),
            "cases_needing_repair": sum(1 for c in b if c["repairs"] > 0),
            "repaired_to_pass": sum(1 for c in b if c["repaired_to_pass"]),
            "mean_repairs": round(sum(c["repairs"] for c in b) / len(b), 3),
            "tokens_prompt": sum(a.get("prompt_tokens") or 0 for a in attempts),
            "tokens_completion": sum(a.get("completion_tokens") or 0 for a in attempts),
            "wall_ms": sum(a.get("wall_ms") or 0 for a in attempts),
            "by_attempt": {str(n): sum(1 for a in attempts if a["n"] == n)
                           for n in range(0, max((a["n"] for a in attempts), default=0) + 1)},
        }
        entry["taxonomy"] = dict(Counter(c["reason"] for c in b).most_common())
        out["baselines"][baseline] = entry
    return out


def decision(summary: dict, prereg: dict | None = None) -> dict:
    """Apply the pre-registered rule.  Refuses to decide on stub or empty evidence."""
    prereg = prereg or load_prereg()
    rule = prereg["rule"]
    if summary.get("verdict") == "BLOCKED" or not summary.get("baselines"):
        return {"verdict": "BLOCKED", "why": summary.get("reason", "no judged cases"),
                "rule": rule, "preregistration": prereg.get("sha256_16")}

    ranked = []
    for name, b in summary["baselines"].items():
        ind = b["by_split"].get("test_in_domain", {})
        ood = b["by_split"].get("test_ood", {})
        if not ind.get("judged") or not ood.get("judged"):
            continue
        ranked.append((name, ind["raw_rate"], ood["raw_rate"]))
    if not ranked:
        return {"verdict": "BLOCKED", "why": "no split had a judged case",
                "rule": rule, "preregistration": prereg.get("sha256_16")}

    best = max(ranked, key=lambda t: (t[1], t[2]))
    ok = best[1] >= rule["in_domain_min"] and best[2] >= rule["ood_min"]
    return {"verdict": "PREFER_HYBRID" if ok else "LORA_JUSTIFIED",
            "best_baseline": best[0],
            "test_in_domain": {"rate": best[1], "min": rule["in_domain_min"]},
            "test_ood": {"rate": best[2], "min": rule["ood_min"]},
            "rule": rule, "preregistration": prereg.get("sha256_16"),
            "note": "test_ood n is small; the Wilson interval bounds the claim, the point estimate "
                    "does not."}


def load_prereg(path: Path = PREREG) -> dict:
    if not path.exists():
        return {"version": 0, "rule": {"in_domain_min": 0.80, "ood_min": 0.50,
                                       "on_pass": "prefer hybrid/RAG, skip LoRA",
                                       "on_fail": "LoRA justified -> separate Task 4 approval"},
                "sha256_16": "missing"}
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    data["sha256_16"] = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return data


# ==============================================================================================
# 8. case selection -- smoke = 5 in-domain + 5 OOD, mixed FA/EN
# ==============================================================================================
def smoke_cases(seed: int = 0) -> list[dict]:
    picks: list[dict] = []
    for split in ("test_in_domain", "test_ood"):
        rows = load_split(split)
        rnd = random.Random(seed)
        rnd.shuffle(rows)
        chosen, families = [], set()
        for lang, quota in (("FA", 3), ("EN", 2)):
            got = 0
            for r in rows:
                if got == quota:
                    break
                if r["language"] != lang or r in chosen:
                    continue
                if r["family"] in families and got < quota:
                    # prefer a family we have not seen yet, but do not starve the quota
                    if any(x["family"] not in families and x["language"] == lang for x in rows):
                        continue
                chosen.append(r)
                families.add(r["family"])
                got += 1
        picks.extend(chosen)
    return picks


# ==============================================================================================
# 9. run driver
# ==============================================================================================
def _harness(openscad: str | None):
    if openscad:
        os.environ["OSCAD_BIN"] = openscad
    sys.path.insert(0, str(REPO / "scripts"))
    sys.path.insert(0, str(REPO / "scripts" / "eval"))
    import harness  # noqa: PLC0415  (import after OSCAD_BIN is set: the renderer resolves at import)
    if openscad and harness.RENDERER.get("kind") != "native":
        harness.RENDERER = harness.renderer_status(explicit=openscad, verbose=False)
    return harness


def preflight(quiet: bool = False) -> dict:
    ev = verify_manifest()
    if not quiet:
        print(json.dumps({k: ev[k] for k in ("ok", "entries", "mismatched", "missing",
                                             "unverifiable", "unlisted", "gates_json_mismatch")},
                         indent=1))
    if ev["unverifiable"]:
        print(f"NOTE: manifest lists sources that are not in the repository: {ev['unverifiable']}\n"
              f"      the frozen test splits are still hashed above; this is a provenance gap in\n"
              f"      v2.0.1's publish, recorded in the report, not a reason to trust it less.",
              file=sys.stderr)
    if not ev["ok"]:
        raise SystemExit("PREFLIGHT FAILED: the corpus on disk is not the manifest's corpus. "
                         "Aborting before any case is run (the split test hashes must match "
                         "data/v2.0.1/manifest.sha256 and gates.json G7).")
    return ev


def run(baselines: list[str], cases: list[dict], client, harness, outdir: Path,
        max_repairs: int = MAX_REPAIRS, examples_seed: int = 0, dump_prompts: Path | None = None) -> dict:
    t_pre = time.monotonic()
    ev = preflight(quiet=True)
    preflight_ms = int((time.monotonic() - t_pre) * 1000)
    lock = runtime_lock_selftest()
    if not lock["ok"]:
        raise SystemExit(f"RUNTIME LOCK FAILED: {lock['problems']}")
    proxy = RecordingProxy(client)
    info = proxy.info()
    train = load_split("train")
    test = load_split("test_in_domain") + load_split("test_ood")
    index = bosl2_index()

    outdir.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    started = time.time()
    timings = {"retrieval_ms": 0, "guard_ms": 0, "harness_ms": 0, "preflight_ms": preflight_ms}
    for b in baselines:
        for i, row in enumerate(cases, 1):
            t_ret = time.monotonic()
            examples = pick_examples(row, train, FEWSHOT_K, examples_seed) if b == "B1" else []
            refs = retrieve(row["prompt"], RETRIEVAL_K, index, family=row["family"]) if b == "B1" else []
            timings["retrieval_ms"] += int((time.monotonic() - t_ret) * 1000)
            t_guard = time.monotonic()
            # the guard runs on the *actual* prompt every time, not once at startup
            built = build_prompt_b1(row, examples, refs) if b == "B1" else build_prompt_b0(row)
            guard = assert_no_leakage(examples, test, [m["content"] for m in built["messages"]],
                                      [e["code"] for e in examples], exclude_ids=(row["id"],))
            timings["guard_ms"] += int((time.monotonic() - t_guard) * 1000)
            if dump_prompts is not None:
                dump_prompts.mkdir(parents=True, exist_ok=True)
                V.write_text_exact(dump_prompts / f"{b}-{row['id'].replace(':', '-')}.txt",
                                   built["messages"][0]["content"])
            rec = run_case(row, b, proxy, harness, examples, refs, max_repairs)
            timings["harness_ms"] += rec["harness_wall_ms"]
            rec.update({"stub": bool(info.get("stub")), "model": info, "lock": lock,
                        "leakage": guard, "prompt_id": f"baseline-v1/{b}",
                        "preflight": {"ok": ev["ok"], "entries": ev["entries"]},
                        "preregistration": load_prereg().get("sha256_16"),
                        "bosl2": bosl2_pin()})
            rows.append(rec)
            print(f"[{b} {i}/{len(cases)}] {row['id']:<10} {row['language']} {row['family']:<14} "
                  f"{rec['verdict']:<10} {rec['reason']:<16} {rec['wall_ms']:>6} ms "
                  f"tok={rec['tokens']['prompt']}+{rec['tokens']['completion']}"
                  + ("  [STUB]" if rec["stub"] else ""), flush=True)

    # never `allow_stub` here: a stub run is plumbing, and plumbing must not look like evidence
    summary = aggregate(rows)
    summary["run"] = {"started": started, "cases": len(rows), "baselines": baselines,
                      "model": info, "lock": lock, "renderer": harness.RENDERER,
                      "wall_s": round(time.time() - started, 1), "timings": timings,
                      "preflight": ev, "bosl2": bosl2_pin(),
                      "preregistration": load_prereg()}
    summary["decision"] = decision(summary)
    V.write_jsonl(outdir / "cases.jsonl", rows)
    V.write_json(outdir / "summary.json", summary, indent=1)
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="B0/B1 baselines for dataset v2.0.1 (no training)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("preflight", help="hash every split file against the manifest and G7")

    for name, helptext in (("smoke", "10 cases (5 in-domain, 5 OOD, mixed FA/EN) through B0 and B1"),
                           ("run", "a full or partial sweep")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--client", choices=["ollama", "stub"], default="ollama")
        p.add_argument("--model", default=os.environ.get("BASELINE_MODEL", "qwen2.5:7b-instruct-q4_K_M"))
        p.add_argument("--host", default=None, help="Ollama host (default http://127.0.0.1:11434)")
        p.add_argument("--baselines", default="B0,B1")
        p.add_argument("--openscad", default=None, help="path to the native openscad binary")
        p.add_argument("--outdir", default=None)
        p.add_argument("--max-repairs", type=int, default=MAX_REPAIRS)
        p.add_argument("--limit", type=int, default=0, help="cap cases per split (run only)")
        p.add_argument("--dump-prompts", default=None, help="write every prompt to this directory")
        p.add_argument("--splits", default="test_in_domain,test_ood")

    args = ap.parse_args(argv)
    if args.cmd == "preflight":
        preflight()
        print("PREFLIGHT OK")
        return 0

    harness = _harness(args.openscad)
    if harness.RENDERER["kind"] == "none":
        print("WARNING: no OpenSCAD renderer -- every case will be UNTESTABLE, which is not a\n"
              "         verdict about the model.  Pass --openscad <path>.\n", file=sys.stderr)

    if args.cmd == "smoke":
        cases = smoke_cases()
        outdir = Path(args.outdir) if args.outdir else RUNS / f"smoke-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    else:
        cases = []
        for split in [s.strip() for s in args.splits.split(",") if s.strip()]:
            rows = load_split(split)
            if args.limit:
                rows = rows[:args.limit]
            cases.extend(rows)
        outdir = Path(args.outdir) if args.outdir else RUNS / f"run-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"

    client = make_client(args.client, args.model, args.host)
    summary = run([b.strip() for b in args.baselines.split(",") if b.strip()], cases, client,
                  harness, outdir, max_repairs=args.max_repairs,
                  dump_prompts=Path(args.dump_prompts) if args.dump_prompts else None)
    print(json.dumps(summary.get("decision", {}), indent=1))
    print(f"\nwrote {outdir/'cases.jsonl'} and {outdir/'summary.json'}")
    if summary.get("verdict") == "BLOCKED":
        print(f"NOT A VERDICT: {summary.get('reason')}")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
