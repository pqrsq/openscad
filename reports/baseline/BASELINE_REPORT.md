# BASELINE_REPORT.md — B0 / B1, dataset v2.0.1

**Task 3/3 · baseline gate · NO TRAINING, NO FINE-TUNING.**
**Status: harness complete and green; the smoke was executed; the model numbers are NOT in this file
because the model is not in this sandbox. Go/no-go: `BLOCKED` — not "pass", not "fail".**

Read this first:

| what | result |
|---|---|
| Preflight (split hashes vs manifest + `gates.json G7`) | **PASS** — 7/9 manifest entries verified; 2 are unverifiable (see §2) |
| Leakage guard (20 prompts checked against the frozen test rows) | **PASS** — 0 problems, 350 test rows guarded per prompt |
| Runtime-lock regression test | **PASS** (`temperature 0`, `seed 0`, `top_p 1`, 1 turn, empty system; sha `3b76cb7e…`) |
| Smoke: 10 cases × {B0, B1} | **executed, 20 records written** — all `UNTESTABLE_TOOLING` |
| Model wall-clock / token counts | **not measured** — no Ollama and no model in this environment (§5) |
| Geometry verdicts | **not measured** — no OpenSCAD here; the owner's native binary is the renderer (§5) |
| Pre-registered decision | **BLOCKED** — a rule cannot be applied to zero judged cases |

The two things the sandbox cannot supply are exactly the two things that need the owner's laptop.
Everything that *can* be checked without them has been, and the pipeline that produces the real
numbers is the pipeline that just ran.

---

## 1. What was run, with what

```
python scripts/eval/baseline.py preflight
python scripts/eval/baseline.py smoke --client stub --outdir reports/baseline/smoke-stub
```

* corpus: `data/v2.0.1` (3,755 rows; test_in_domain 253, test_ood 98, train 3,055, val 349)
* smoke selection: 5 in-domain + 5 OOD, 6 FA / 4 EN, 5 distinct families — deterministic
  (`smoke_cases(seed=0)`), ids in `reports/baseline/smoke-stub/cases.jsonl`
* renderer resolved by `scripts/eval/harness.py`: **`kind: none`** on this machine
  (`no OpenSCAD found: pass --openscad <path> or set OSCAD_BIN`)
* model client: **`stub`** — a deterministic canned responder. Every record carries `stub: true`,
  and `aggregate()` returns `BLOCKED` for stub data by construction (test:
  `test_stub_rows_never_yield_a_go_or_no_go`).

Both facts are the point: a green-looking number produced either way would be a lie, so neither is
produced. The harness refuses rather than guesses.

---

## 2. Preflight — the evidence, and a defect it found

`preflight` recomputes sha256 for every entry in `data/v2.0.1/manifest.sha256` and cross-checks the
two test hashes against `gates.json → G7_test_frozen.test_set_hashes`. A mismatch aborts the run
before a token is spent.

| entry | verified |
|---|---|
| `split_test_in_domain.jsonl` | ✅ `76bd829b…` (= G7) |
| `split_test_ood.jsonl` | ✅ `892b8d58…` (= G7) |
| `split_train.jsonl`, `split_val.jsonl` | ✅ |
| `dataset.jsonl`, `quarantine.jsonl`, `pending_native.jsonl` | ✅ |
| `cache/cgal_retest.jsonl`, `cache/spec_probe.json` | ⚠️ **listed in the manifest, absent from the repository** |

**Defect (v2.0.1 publish):** the manifest names two cache inputs that were never committed, so 2 of
9 entries cannot be verified by anyone. The frozen test splits — the files that decide this
comparison — are fully verified, so the run proceeds, but the gap is recorded here and in
`EXPERIMENT_LOG.md` (E1). Fix in the next version: either commit the cache or stop listing it.
`preflight` prints this as a NOTE and keeps `ok: true`; a *missing or mismatched split* is a hard
abort (`test_a_missing_split_file_is_not_a_pass`, `test_a_single_flipped_byte_is_caught`).

---

## 3. Leakage — asserted, not hoped for

The guard runs **on every prompt actually built**, not once at startup, and aborts the run on any
hit. For each of the 20 smoke prompts it checked all 350 *other* test rows (the case's own row is
excluded — a model is supposed to see the question it answers):

| check | what it catches |
|---|---|
| `fewshot_from_train_only` | an example not drawn from `split_train` |
| `fewshot_shares_program_uid` | the exact program the case will be judged against |
| `fewshot_shares_twin_group` | the FA/EN twin of a test program |
| `fewshot_shares_skeleton+instantiation` | same prompt skeleton **and** the same numbers |
| `test_program_quoted` | any test program appearing as code inside a prompt |
| `test_prompt_verbatim` | a test prompt appearing verbatim (word-bounded) in a prompt |

Result: **0 problems in 20 prompts**, `test_rows: 350` guarded per prompt.

Two design decisions that make this more than theatre:

* the numeric signature is the **numbers themselves**, not the prompt with digits blanked — blanking
  them would make "cube of 11" and "cube of 12" identical, which is precisely the leak to catch
  (`test_numbers_signature_keeps_the_values`);
* B1 example headers carry **no family label** and the model never sees the corpus family field;
  the family is used only to widen the *retrieval query* so that a Persian prompt retrieves the same
  BOSL2 sections an English one does (§4).

The BOSL2 index is built from the **pinned vendored source** (`third_party/BOSL2`, `BOSL_VERSION
2,0,791`, commit `8158a705…`, 56 `.scad` files) — never the wiki, never the network.

---

## 4. The smoke itself — what it measured, per case

20 records (`reports/baseline/smoke-stub/cases.jsonl`), one per case per baseline. Verdict column is
the harness's, and it is uniform because the renderer is absent.

| # | row | split | lang | family | B0 verdict | B1 verdict | B0 prompt | B1 prompt |
|---|---|---|---|---|---|---|---|---|
| 1 | `main:0023` | in-domain | FA | Gear | UNTESTABLE | UNTESTABLE | 146 ch | 3,533 ch |
| 2 | `main:1787` | in-domain | FA | Screw | UNTESTABLE | UNTESTABLE | 119 ch | 3,700 ch |
| 3 | `main:0135` | in-domain | FA | Nut | UNTESTABLE | UNTESTABLE | 107 ch | 3,596 ch |
| 4 | `main:2435` | in-domain | EN | Prim-Cylinder | UNTESTABLE | UNTESTABLE | 132 ch | 3,533 ch |
| 5 | `main:1963` | in-domain | EN | Boolean/Hole | UNTESTABLE | UNTESTABLE | 174 ch | 3,533 ch |
| 6 | `main:1840` | OOD | FA | Boolean/Hole | UNTESTABLE | UNTESTABLE | 143 ch | 3,524 ch |
| 7 | `helical:0034` | OOD | FA | Gear | UNTESTABLE | UNTESTABLE | 128 ch | 3,576 ch |
| 8 | `main:1296` | OOD | FA | Screw | UNTESTABLE | UNTESTABLE | 118 ch | 3,700 ch |
| 9 | `newnut:0047` | OOD | EN | Nut | UNTESTABLE | UNTESTABLE | 131 ch | 3,827 ch |
| 10 | `main:0339` | OOD | EN | Prim-Cylinder | UNTESTABLE | UNTESTABLE | 146 ch | 4,650 ch |

All ten rows share `reason: UNTESTABLE_TOOLING`. That is an **environment fact, not a model failure**
— `scripts/eval/harness.py` returns it before the model's code is even parsed, and the repair loop
explicitly does not retry on it (`test_untestable_is_not_repaired`): retrying spends tokens to learn
nothing.

### Wall-clock and tokens — the honest table

| component | measured here | note |
|---|---|---|
| preflight (9 sha256 over 3,755 rows + 351 test rows) | **18 ms** | one-off per run |
| retrieval (BOSL2 BM25, 3 refs) | **46 ms per B1 case** (455 ms total) | the index is built once |
| leakage guard (350 test rows × prompt) | **23 ms / case** (459 ms total) | every prompt, every run |
| harness (generate→score, excluding the model) | **≈1 ms / case** | the stub "generation"; no render |
| **model prompt tokens, B0** | 107–174 chars → **~30–60 tokens** | characters are measured; tokens are an estimate |
| **model prompt tokens, B1** | 3,524–4,650 chars → **~1,000–2,600 tokens** | Persian tokenises worse than English; do not trust the /3.6 heuristic |

**No model wall-clock and no completion-token count is reported**, because none was measured. A stub
that answers in 1 ms says nothing about a 7B model, and presenting it as "latency" would be the exact
kind of number this project exists to stop producing. The real figures come from Ollama's
`prompt_eval_count`, `eval_count` and the harness's own `wall_ms` — both are recorded per attempt the
moment `--client ollama` is used.

Why B1's prompt is ~3.6 k characters: 3 few-shot programs from train (same family, same language
where possible) + 3 BOSL2 documentation extracts + the task. It is inside `num_ctx 8192` even with a
pessimistic Persian tokenisation, which is the constraint that matters on a 4 GB laptop GPU.

---

## 5. Why the numbers are not here — and what they cost to obtain

This sandbox has **no Ollama, no model weights, and no OpenSCAD** (2 cores, 3 GB RAM; the outbound
network allows GitHub/npm/PyPI only). Qwen2.5-7B cannot run here at all, and the native OpenSCAD that
must produce the geometry verdicts is on the owner's Windows machine by standing instruction. So:

* **B0/B1 numbers: not produced here.** Deliberately not faked.
* **The pipeline that produces them: built, tested (73 tests) and exercised end-to-end** — including
  the parts that usually break silently (leakage, lock, preflight, extraction, repair bookkeeping).

A full run is 351 judged rows × 2 baselines = 702 generations, plus B1 repairs. Order-of-magnitude,
for a 7B q4 model on a laptop GPU, **assuming** ~20 tok/s generation and ~300 tok/s prompt processing
(measured numbers from the owner's smoke replace these):

| workload | prompts | est. per case | total |
|---|---|---|---|
| B0, 351 rows | ~50 tok | ~13 s (mostly generation) | **~1.3 h** |
| B1, 351 rows | ~1.5–2.5 k tok | ~18 s + repairs | **~1.8 h + ~0.5 h repair** |
| **full sweep** | | | **≈3.5–4.5 h** |

That is why the instructions say *smoke first, then approve a scope*. The 20-case smoke is ~5 minutes.

---

## 6. Pre-registered decision — and why it is `BLOCKED`

`experiments/preregistration.json` (sha256 `df390c1c…`, recorded in every case record and in
`summary.json`) fixes the rule **before** any run:

> best baseline ≥ **80 %** `test_in_domain` **and** ≥ **50 %** `test_ood` → prefer hybrid/RAG, skip
> LoRA. Otherwise LoRA is justified → propose Task 4 for separate approval.

With zero judged cases the rule cannot be applied. `decision()` returns:

```json
{"verdict": "BLOCKED", "why": "no split had a judged case"}
```

`BLOCKED` is not `LORA_JUSTIFIED` and not `PREFER_HYBRID`: both would be claims about a model that
was never asked a question. `main()` exits 3 on it, so a script cannot mistake it for success.

**On the "small n" instruction:** `test_ood` is 98 rows. Every rate in `aggregate()` is a Wilson 95 %
interval (`wilson(k, n)`), and the pre-registration commits to not resting a decision on a difference
smaller than the intervals' overlap. At n=98, a 50 % pass rate has a 95 % interval of roughly
[40 %, 60 %] — the smoke cannot and will not resolve 5-point differences.

---

## 7. The `mesh_only` bound on any geometry claim

Reported now because it decides how strong *any* later number can be, and it is a property of the
corpus, not of the model:

| split | kernel | kernel_native | mesh_only | mesh_only share |
|---|---|---|---|---|
| test_in_domain (253) | 106 | 16 | **131** | **51.8 %** |
| test_ood (98) | 50 | 0 | **48** | **49.0 %** |
| smoke selection (10) | 6 | 0 | **4** | 40 % |

A `mesh_only` row was accepted because its STL is closed, not because a kernel said the solid is
valid (`docs/EVALUATION.md` §3). A model output that renders to a PolySet inherits exactly that
limitation, so **about half of any pass rate here is closure-verified rather than kernel-verified**,
and the report will say which half. This is a ceiling on the claim, not a correction to it.

---

## 8. Failure taxonomy

The runner emits a closed vocabulary (`aggregate(...)[baseline]["taxonomy"]`), and the per-case record
keeps the code, its sha256, every attempt and the failed check names, so a cause can always be found:

`NO_CODE` · `COMPILE_ERROR` · `MISSING_LIBRARY` · `EMPTY_OBJECT` · `ZERO_VOLUME` ·
`DEGENERATE_BBOX` · `OUT_OF_SCALE` · `CHECK_FAILED` · `UNTESTABLE_TOOLING` · `TOOLCHAIN_CRASH`

**The taxonomy is empty of model failures, and the "10 worst cases" table is absent on purpose.** Ten
worst of what? No case was judged. Producing a list from stub output would be fabrication, and
ranking models by the quality of a canned string is how the v1.3 harness scored a nut request answered
with a screw.

---

## 9. What the owner needs to run this for real

### 9.1 Runtime (Windows 11, Dell G15)

| item | value | why |
|---|---|---|
| Ollama | ≥ 0.5 (`ollama --version`) | `/api/chat` with `options.seed`, `/api/tags` for the digest |
| model | `qwen2.5:7b-instruct-q4_K_M` | 7B, 4-bit K-quant ≈ 4.7 GB of weights |
| VRAM | 6 GB → fits (~20–30 tok/s); 4 GB (RTX 3050/3050 Ti) → partial offload, ~4–8 tok/s | measure, do not trust this table: `ollama ps` shows the split |
| RAM | 16 GB is enough for partial offload; CPU-only fallback ~2–3 tok/s | a 4 h sweep becomes a 12 h sweep |
| context | 8,192 (`num_ctx` in the lock) | B1 prompts are ~2.5 k tokens worst case |
| disk | ~5 GB for the model | |

If the 7B is too slow on a 4 GB card, the honest fallback is `qwen2.5:3b-instruct-q4_K_M` **recorded as
a different baseline** (e.g. `--model qwen2.5:3b-instruct-q4_K_M`) — not silently substituted into
B0/B1, whose identity is part of the result.

### 9.2 Commands (PowerShell, no `make`)

```powershell
# once
ollama pull qwen2.5:7b-instruct-q4_K_M
ollama list                       # copy the IMAGE ID: that digest is written into every case record
ollama ps                         # after the first call: GPU/CPU split and size

# in the repo
git pull
$osc = "C:\Program Files\OpenSCAD (Nightly)\openscad.com"

# 1. preflight: split hashes vs manifest + G7.  Aborts on any mismatch.
python scripts/tasks.py baseline --openscad "$osc" preflight

# 2. smoke: 10 cases x {B0,B1} = 20 generations.  ~5 minutes.  Inspect before approving scope.
python scripts/tasks.py baseline --openscad "$osc" smoke `
    --client ollama --model qwen2.5:7b-instruct-q4_K_M `
    --baselines B0,B1 --outdir reports/baseline/smoke-owner

# 3. only after the smoke is read and a scope is approved:
python scripts/tasks.py baseline --openscad "$osc" run `
    --client ollama --model qwen2.5:7b-instruct-q4_K_M `
    --baselines B0,B1 --limit 60 --outdir reports/baseline/stage1
```

No `make`, no manual file handling, and every step is a single `python scripts/tasks.py baseline …`.
`--openscad` is forwarded as `OSCAD_BIN`, the renderer probe prints the resolved version once, and
each verdict carries `renderer: native`.

Expected smoke output shape (`reports/baseline/smoke-owner/`):

* `cases.jsonl` — one line per case: verdict, reason, failed checks, code sha256, attempts (code
  chars, tokens, ms each), prompt size, model tag+digest, lock hash, leak-guard result, `mesh_only`
  status of the reference row;
* `summary.json` — per baseline × split × language × family, Wilson intervals, repair cost,
  taxonomy, timings, preflight evidence, `decision`.

---

## 10. Scope proposal (the owner picks one)

| option | what runs | est. wall-clock | what it buys |
|---|---|---|---|
| **A — smoke only** | 20 generations | ~5 min | proves the toolchain end-to-end; no go/no-go |
| **B — stratified 150** | 100 in-domain + 50 OOD, × 2 baselines | ~1.5 h | go/no-go with usable intervals on in-domain, ±9 pts on OOD |
| **C — full 351** | all test rows × 2 | ~4 h | the pre-registered answer at full n, per family |
| **D — C + B2** | C plus `qwen2.5-coder:7b` | ~6 h | answers the "is it a code model question?" question |
| **E — D + B3 prototype** | plus NL→JSON→BOSL2 assembler for gear/nut/screw | ~+3 h | tests the architecture claim without fine-tuning |

Recommendation: **B first**, then C only if B lands near the 80 %/50 % thresholds (a 150-row run
that is far from the line does not need 351 rows to confirm it). B3 (the assembler prototype) is the
cheapest way to test the *architecture* question and needs no GPU at all — it is proposed as its own
unit of work, not smuggled into this one.

**Nothing beyond the smoke has been run. Awaiting approval of B, C, D or E.**
