# A4 — scope fixed, oracle arm measured at full scope, model arm blocked here

Status: **A4.1 not measured in this environment, and therefore A4.2's model arm not run.** No model
exists in the sandbox that produced this commit: `ollama` is not installed, `127.0.0.1:11434` refuses
the connection (`Errno 111`), and there is no GPU. The harness reaches the model call and stops with
the documented message rather than inventing a number:

```
$ python prototypes/assembler/extraction.py run --scope a4 --arms oracle,model --client ollama
  ... [oracle 150/150] ...
  cannot reach Ollama at http://127.0.0.1:11434: <urlopen error [Errno 111] Connection refused>.
  Is `ollama serve` running?
```

So this page reports what *was* measured: the fixed scope, the **oracle arm at the full 150** (the
ceiling on exactly the subset A4.2 will use), the non-model wall clock, and the arithmetic that turns
one smoke run on your machine into the 150-case projection. Nothing here is a model result.

## 1. Scope fixed — intended and achieved

Owner decision: 150 cases = 100 `test_in_domain` (50 FA / 50 EN) + 50 `test_ood` (25 FA / 25 EN),
families as available. Achieved exactly, no shortfall (`reports/extraction/a4-oracle/summary.json →
scope`):

| split | language | intended | achieved | Gear | Screw | Nut |
|---|---|---|---|---|---|---|
| test_in_domain | FA | 50 | **50** | 20 | 20 | 10 |
| test_in_domain | EN | 50 | **50** | 20 | 20 | 10 |
| test_ood | FA | 25 | **25** | 11 | 8 | 6 |
| test_ood | EN | 25 | **25** | 9 | 8 | 8 |

Feasibility was checked against the frozen splits first: in-domain holds 123 rows per language in the
three assembled families, OOD 43 (EN) and 30 (FA), so the quotas fit. Cells with n < 30 are flagged
`descriptive_only` in every block (`track=kernel_native` is n=5 here).

## 2. Oracle arm on that subset — the ceiling A4.2 divides by

Same 150 cases, gold-derived spec, **strict** policy (corpus/ceiling accounting), 6 renders in
parallel. `/…/a4-oracle`, `policy=strict`, n=150:

| | k/n | % | Wilson 95 % |
|---|---|---|---|
| coverage (spec expressible) | 148/150 | 98.67 | 95.27–99.63 |
| chain (geometry given the correct spec) | 139/148 | 93.92 | 88.85–96.77 |
| **end-to-end (match)** | **139/150** | **92.67** | **87.35–95.86** |
| emitted | 144/150 | 96.00 | 91.55–98.15 |
| UNSUPPORTED | 0/150 | 0.00 | 0.00–2.50 |

By stratum (never averaged): in-domain 95/100 [88.8, 97.9], OOD 44/50 [76.2, 94.4]; FA 70/75
[85.3, 97.1], EN 69/75 [83.6, 96.3]; Gear 60/60 [94.0, 100], Screw 49/56 [76.4, 93.8], Nut 30/34
[73.4, 95.3]; kernel-verified 81/87 [85.8, 96.8], mesh-only 58/58 [93.8, 100], kernel_native 0/5
(the 5 torx rows; n=5, descriptive only). The 11 non-matches are named, not rounded off: **4**
standards refusals under strict policy (`NUTWIDTH_CONTRADICTS_ISO4032`), **5** torx rows the WASM
build cannot render (`kernel_native`, needs §6c on your machine), **2** arrangements
(`main:2037`, `main:2999` — one spec, one solid). The subset's own ceiling is 92.7 %, 2 points above
the corpus's 90.8 %, which is what a 100/50 in-domain-weighted scope should do.

## 3. Non-model wall clock — measured, and rendering stops scaling at ~6

| workers | render wall | render CPU (sum) | whole run | per-render mean |
|---|---|---|---|---|
| 6 | 155 s | 918.5 s (5.9×) | **190.4 s** | 8.7 s |
| 10 | 159 s | 1,564.9 s (3.9×) | 195.1 s | 15.0 s |

105 distinct programs behind 150 case-records (the two arms share a program when extraction is
exact). Above 6 workers on this 3 GB / 2-vCPU sandbox the wall clock is flat while CPU time nearly
doubles — contention, not parallelism. Decide `--workers` on your machine the same way: it is a
measured number, not a default worth trusting. Per case, non-render: guard 46 ms, assemble 12 ms,
prompt+derive 35 s total for 150.

## 4. Projection for 150 with a model — arithmetic, not a measurement

Measured constants: prompt is **5,516 chars mean** (5,327–5,746, ~1,380 tokens) and a correct answer
is ~112 chars (~30 tokens, max 154). So

```
total ≈ 150 × (prompt_eval_ms + eval_ms) / 1000  +  190 s     # the 190 s is measured
        └─ 210 k prompt tokens and ~5-12 k completion tokens fixed by the prompt, not by the model
```

At 1,000 tok/s prefill and 25 tok/s decode that is ≈ 210 s + 360 s + 190 s ≈ **13 min**; at 5,000
tok/s prefill ≈ 8 min. **Both speed constants come from your smoke, not from here.** Take them from
`summary.json → model_timing.prompt_eval.tok_per_s` and `.eval.tok_per_s` (Ollama's own counters,
reported with their own token counts and durations) — that is the only measurement of this that will
exist until the run.

## 5. Two findings from doing it

* **The leakage guard fired on the frozen test set, correctly.** `newnut:0071`'s prompt contains
  `main:1930`'s whole prompt ("m3 square nut"), so the verbatim rule saw a test prompt inside a test
  prompt. It is corpus structure, not contamination, and exactly one such pair exists among all test
  rows. The guard is **not weakened**: the scaffolding (schema + few-shot) is still checked with the
  verbatim rule on, and the task line only excludes rows whose prompt it literally contains, listed
  per case under `leakage.contained_test_rows`. Any other hit still aborts.
* **Arrangements were being mislabelled `INVALID`.** Feeding `{}` to the assembler for a row the
  schema cannot express produced a synthetic schema violation; those 2 rows now report
  `NOT_EXPRESSIBLE` (the ceiling's own label) and stay out of the INVALID count, so a coverage gap
  cannot masquerade as a refusal.

## 6. What you run next (exact, unchanged commands)

```powershell
# A4.1 — 10-case smoke, both arms, one seed. Records the model digest, prompt_eval/eval per phase,
# tok/s, `ollama ps` offload. ~2 min. STOP after this and send summary.json.
python prototypes/assembler/extraction.py smoke --client ollama --model qwen2.5:7b-instruct-q4_K_M `
    --arms oracle,model --outdir reports\extraction\smoke-owner

# A4.2 — only after that. 150 cases, both arms on the same cases.
python prototypes/assembler/extraction.py run --scope a4 --arms oracle,model --client ollama `
    --model qwen2.5:7b-instruct-q4_K_M --workers 6 --outdir reports\extraction\a4-run1
```

Policy is applied by arm and recorded on every row: **oracle strict, model permissive + mandatory
warning** (owner decision 2), so a permissive emission still carries its `standards_conflicts`
annotation in `cases.jsonl`. Preregistered thresholds are untouched.

**Owner decision 1 (publish v2.0.3 with the 36 rows annotated) is recorded as approved but not yet
executed** — publishing needs its own build run (`data/v2.0.3`, the `G11_declared_conflicts` gate,
`all_pass: false`), and `reports/gate_changes/v2.0.3_proposal.json` now carries that status and the
six-step procedure. No `data/` directory was written by this commit.
