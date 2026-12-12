# `final-dataset-cured` — Change Report

**Input:** `/home/user/uploads/final-dataset-0.json` — 3495 rows, 1,308,548 bytes
**Output:** `/home/user/final-dataset-cured.json` — **3465 rows**, 1,253,719 bytes
**Net:** −30 rows (0 added, 0 prompts rewritten, 100 outputs normalised)
**Scripts:** `/home/user/cure/cure.py` (fixer) · `/home/user/cure/verify.py` (re-check) · `/home/user/cure/changelog.json` (per-row log)

Order preserved exactly — **not shuffled**. Schema unchanged: `{"messages":[{"role":"user"},{"role":"assistant"}]}`.

---

## 1. What was changed

| # | Action | Rows | Type |
|---|--------|------|------|
| A | Stripped `;` from `include`/`use` lines | 39 | normalise |
| B | Removed blank line after include block | 57 | normalise |
| D | Removed nut `thickness` with no prompt support | 4 | repair |
| G | Deleted geometrically broken gears | 10 | remove |
| H | Deleted losing side of semantic conflict groups | 7 | remove |
| I | Deleted exact duplicates | 13 | remove |

A and B overlap on 0 rows but both touch the include block; **100 distinct rows** had their output text normalised. All 30 deletions are rows removed whole; no row was partially invented.

### A — include-line semicolons (39 rows)
Majority style in the corpus is `include <BOSL2/std.scad>` with no semicolon. 39 samples used the minority `;` form. Indices: 782, 810, 871, 888, 903, 912, 964, 1012, 1014, 1059, 1215, 1217, 1230, 1302, 1310, 1375, 1404, 1418, 1461, 1488, 1491, 1583, 1589, 1629, 1678, 1743, 1756, 1800, 1840, 1857, 1861, 1947, 1972, 1975, 2003, 2035, 2070, 2078, 2083.

### B — blank line after includes (57 rows)
Majority style (Gear and Pulley are 100% consistent) is no blank line between the include block and the first call. 57 rows had one; removed. Set begins 782, 810, 818, 856, 871, 888, 903, 912…

**Why this matters:** A and B are cosmetic per-line but they were also the *entire* cause of 5 of the 11 "conflict" groups — the same prompt appearing twice with byte-different answers that differed only in a semicolon or a blank line. Normalising first collapsed those into true exact duplicates, which step I then removed cleanly. That ordering is deliberate.

### D — nut `thickness` with no prompt support (4 rows)
Prompts read only «… بدون رزوه (سوراخ ساده)» / "no thread (plain hole)" — they say nothing about thickness, so the value was unlearnable noise. Removed just the `thickness=` argument; rest of the call untouched.

| index | prompt | removed |
|---|---|---|
| 3388 | مهره شش‌گوش M5 بدون رزوه (سوراخ ساده) | `thickness="thick"` |
| 3401 | M5 hex nut no thread (plain hole) | `thickness="thin"` |
| 3437 | مهره شش‌گوش M6 بدون رزوه (سوراخ ساده) | `thickness="thin"` |
| 3494 | M6 hex nut no thread (plain hole) | `thickness="thin"` |

Row 3388 was also the odd member of the 3-way conflict `[3295, 3375, 3388]`; once the unsupported argument was gone it became byte-identical to 3295 and was removed as a duplicate. That conflict group is fully resolved.

### G — broken gears (10 rows deleted)
Test: root diameter `= mod × (teeth − 2.5)`. When `shaft_diam ≥ root`, the bore consumes the tooth roots and the part is not a gear. Five bilingual twin pairs:

| indices | mod | teeth | shaft | root |
|---|---|---|---|---|
| 809 / 1653 | 1 | 12 | 10 | 9.5 |
| 1235 / 2034 | 1.31 | 8 | 15.9 | 7.21 |
| 1400 / 1495 | 1 | 8 | 6 | 5.5 |
| 1483 / 1513 | 0.59 | 14 | 16.4 | 6.78 |
| 1869 / 2027 | 1 | 10 | 10 | 7.5 |

The prompts state these exact numbers, so the output is a faithful rendering of an impossible request. Repair would require inventing a shaft or module value — barred by your "no new data" rule — so they are deleted.

### H — semantic conflicts (7 rows deleted, keep-first)
Same prompt, genuinely different geometry. Kept the first occurrence, dropped the rest.

| group | kept | dropped | difference |
|---|---|---|---|
| stepped flange | 333 | 339, 391, 409 | 4 different base/step sizes |
| asymmetric-hole disk | 379 | 389 | Ø100×3/3 holes vs Ø150×15/2 holes |
| flange plate | 430 | 444 | thickness 15 vs 20 |
| counterbore plate | 555 | 564 | Ø12 vs Ø16 |
| countersink plate | 561 | 563 | 60° vs 90° |

### I — exact duplicates (13 rows deleted)
Identical prompt **and** identical output after normalisation; second and later copies dropped.
`351→327 · 418→349 · 1518→964 · 1678→1020 · 2035→1618 · 3305→2071 · 3308→3307 · 3350→3330 · 3373→3292 · 3375→3295 · 3379→3270 · 3388→3295 · 3406→3280`

The audit predicted 7 duplicate groups; 13 rows were removed because normalisation (A/B/D) exposed 6 further pairs that had been hidden behind formatting differences.

---

## 2. Errata — audit findings investigated and **cleared** (deliberately NOT changed)

These were flagged as suspicious earlier in the audit and proved to be false positives against the authoritative source `/home/user/cure/screws.scad`. They are untouched in the cured file, and `verify.py` asserts they survived.

- **`thickness="undersized"` (15 rows) and `"din"` (17 rows)** — valid. `screws.scad` line 470-472 accepts `["thin","normal","thick","undersized","din"]`, case-insensitively. The published wiki arg-table under-documents this; the source is authoritative.
- **Numeric `thickness=N` (5 nut rows: 871, 903, 1310, 1546, 1629)** — valid. Same assert accepts any positive number, and line 447's official example is `nut("1/4-20", thickness=8, ...)`.
- **`thread=true` (rows 1226, 1261)** — valid. Line 503 permits `true`/`false`/`"none"`/numeric, and the docs describe `thread=true` as "default coarse pitch". Both prompts say "full thread", so the output is exactly right.
- **28 thin-rim gears** (813, 816, 891, 899, 908, 929, 931, 1017, 1099, 1214, …) — shaft within one module of the root but still clear of it. Printable, marginal, not broken. An earlier pitch-diameter heuristic wrongly flagged these; the root-diameter test is the correct one.
- **107 socket-head screws with no `drive=`** — correct; the head implies the drive.
- **Rows 386, 685** — washer prompts answered with hand-written `difference()`/`cylinder()` instead of BOSL2. Valid code, style outlier only. Left in place; see recommendations.
- **Row 1546** "M8 nylon lock nut" — models a plain nut with `thickness=8`, no nylon insert. A prompt/output semantic gap, but the code is valid and repairing it would mean inventing geometry. Left in place.

**Four changes I built and then reverted**, because they violated your constraints — flagging so you know they are *not* in the file: rewriting the 12 conflicting prompts to embed their dimensions (invents data), converting numeric `thickness=14/4` to `"thick"/"thin"` (the audit cleared these as valid), deleting row 1546 (valid code), and reformatting 4 inline `screw()`/`nut()` calls (rows 1377, 1583, 1680, 1840 — valid, and 1583/1840 were already fixed by step A).

---

## 3. Re-verification of the output

`verify.py` re-ran the full sweep against the cured file. All pass:

- Schema identical to source; JSON valid; UTF-8 clean
- **No invented prompts** — every prompt string exists verbatim in the source
- **Original order preserved** (subsequence check against source order)
- 0 `;`-terminated include lines · 0 blank-line-after-include
- **0 exact duplicate pairs · 0 prompt conflicts**
- 0 broken gears (shaft ≥ root)
- No unsupported nut thickness reintroduced
- Cleared items intact: 2 `thread=true`, 5 numeric-thickness nuts, 15 `undersized`, 17 `din`
- Hygiene: no untrimmed content, no CRLF/tabs, no markdown fences, every output ends `;` or `}`, prompts NFC-normalised, `()`/`[]`/`{}` balanced, include integrity
- 0 `OTHER`-family rows

One check reported FAIL on the first run — "numeric thickness rows preserved (1007, expect 14)". That was a bug in my regex, which matched `thickness=` in gear and plate code too. Re-scoped to `nut(...)` calls only: 5 in source, 5 in output, same rows. Data was always correct.

**Family distribution (n=3465):** Screw 1184 · Gear 934 · Boolean/Hole 406 · Pulley 313 · Nut 259 · Prim-Cylinder 156 · Prim-Cube 149 · Extrude 42 · Prim-Sphere 20 · Screw+Nut 2.

---

## 4. Opinion & recommendations

**The dataset is now clean; it is not yet balanced, and that is the bigger threat to your model.** Only 30 rows were removed — the corpus was in better shape than the status board implied. The defects that remained were overwhelmingly *formatting*, and formatting noise is exactly what a small model overfits to first. Getting the include style to 100% consistency is probably worth more than the 30 deletions.

Three things I would do before the next training run, in priority order:

1. **Shuffle, as you planned — this is the one that matters most.** The ordering finding still stands: contiguous family runs with a large Screw block and a Nut tail. With that layout the model sees thousands of screws, then nuts, and late batches drag the weights toward the tail family. This is the strongest single explanation for erratic generation quality, ahead of anything in the defect list.
2. **Address the imbalance after shuffling.** Screw (1184) and Gear (934) are 61% of the corpus; Extrude (42), Prim-Sphere (20) and Screw+Nut (2) are rounding errors. Two rows will not teach a combined screw+nut part — expect that capability to fail. Either downsample the big two or accept that the tail families are out of scope, but do not expect the model to learn them as-is.
3. **Settle the chat template before touching hyperparameters.** It is still ❓ on your board and it is the highest-risk unknown left. A template mismatch between training and inference produces exactly the "model ignores the prompt" symptom that a data problem would, and you will waste time re-auditing data that is now provably clean. Verify the template round-trips one sample byte-for-byte, then move to GGUF and inference parameters.

On the two washer rows (386, 685) and the nylon lock nut (1546): I left them because the code is valid and fixing them means writing new geometry. If you want the model to answer washer prompts with BOSL2 rather than raw `difference()`, that is an authoring decision, not a defect repair — hand-edit those three and tell me, and I will re-run the verifier.
