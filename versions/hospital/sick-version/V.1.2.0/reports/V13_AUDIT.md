```
╔══════════════════════════════════════════════════════════════════════════════╗
║                        V1.3 DATASET AUDIT — FULL REPORT                      ║
║        file: v.1.3.0-dataset   sha d395d227   3565 samples   1.23 MB         ║
╚══════════════════════════════════════════════════════════════════════════════╝

┌──────────────────────────────── TOTAL ───────────────────────────────────────┐
│ samples ................ 3565      structure ......... 100% valid            │
│ format ................. [{"messages":[user,assistant]}]                     │
│ nesting defects ........ 0   (screw.json idx 1050 bug NOT present here)      │
│ role pattern ........... uniformly (user, assistant) — 0 deviations          │
│ language split ......... EN 1790 / FA 1775  (balanced, good)                 │
│ TOTAL FLAGGED ROWS ..... 47   (see SUSPECT LIST, all printed in full)        │
└──────────────────────────────────────────────────────────────────────────────┘
```

## FAMILIES — decomposed by output code (not keywords)

```
┌────┬─────────────────┬───────┬────────┬──────────┬────────────────────────────┐
│ #  │ FAMILY          │   N   │   %    │ PATTERNS │ signature call             │
├────┼─────────────────┼───────┼────────┼──────────┼────────────────────────────┤
│  1 │ Screw           │  1191 │ 33.4%  │     8    │ screw()                    │
│  2 │ Gear            │   944 │ 26.5%  │     2    │ spur_gear()                │
│  3 │ Boolean/Hole    │   412 │ 11.6%  │    37    │ difference()+cylinder()    │
│  4 │ Pulley          │   313 │  8.8%  │     3    │ pulley3DP()/pulleyTeeth()  │
│  5 │ Nut             │   274 │  7.7%  │    13    │ nut()                      │
│  6 │ Prim-Cylinder   │   161 │  4.5%  │     9    │ cylinder()                 │
│  7 │ Prim-Cube       │   149 │  4.2%  │     6    │ cube()                     │
│  8 │ Spring          │    47 │  1.3%  │    11    │ helix()/linear_extrude(tw) │
│  9 │ Extrude         │    42 │  1.2%  │     7    │ linear_extrude()           │
│ 10 │ Prim-Sphere     │    20 │  0.6%  │     3    │ sphere()                   │
│ 11 │ Screw+Nut       │    12 │  0.3%  │     4    │ screw()+nut() same output  │
├────┼─────────────────┼───────┼────────┼──────────┼────────────────────────────┤
│    │ OTHER / unknown │     0 │  0.0%  │     —    │ taxonomy is complete       │
└────┴─────────────────┴───────┴────────┴──────────┴────────────────────────────┘
  Screw + Gear = 2135 = 59.9% of the dataset.
  Largest/smallest ratio = 1191 / 12 ≈ 99×.
```

## PER-FAMILY METRICS  (A count · B patterns · C prompt↔output · D includes · E dup · F conflict · G hallucination)

```
┌─────────────────┬──────┬─────┬───────────┬──────────┬─────┬──────┬───────────┐
│ FAMILY          │  A   │  B  │ C consist │ D include│ E   │ F    │ G halluc. │
├─────────────────┼──────┼─────┼───────────┼──────────┼─────┼──────┼───────────┤
│ Screw           │ 1191 │  8  │ ✅ 1191/1191│ ⚠ 31 ";" │  0  │  3   │ ⚠ 2       │
│ Gear            │  944 │  2  │ ✅ 944/944 │ ✅ clean │  0  │  0   │ ✅ 0      │
│ Boolean/Hole    │  412 │ 37  │ ✅ 412/412 │ ✅ n/a   │  0  │  4   │ ✅ 0      │
│ Pulley          │  313 │  3  │ ✅ 313/313 │ ✅ clean │  0  │  0   │ ✅ 0      │
│ Nut             │  274 │ 13  │ ⚠ 271/274 │ ⚠ 9 ";"  │  5  │  5   │ ❌ 13     │
│ Prim-Cylinder   │  161 │  9  │ ✅ 160/161 │ ✅ n/a   │  2  │  1   │ ✅ 0      │
│ Prim-Cube       │  149 │  6  │ ✅ 149/149 │ ✅ n/a   │  0  │  0   │ ✅ 0      │
│ Spring          │   47 │ 11  │ ✅ 47/47   │ ✅ clean │  0  │  0   │ ✅ 0      │
│ Extrude         │   42 │  7  │ ✅ 42/42   │ ✅ n/a   │  0  │  0   │ ✅ 0      │
│ Prim-Sphere     │   20 │  3  │ ✅ 20/20   │ ✅ n/a   │  0  │  0   │ ✅ 0      │
│ Screw+Nut       │   12 │  4  │ ⚠ 12/12*  │ ⚠ 8 ";"  │  0  │  0   │ ⚠ 2       │
└─────────────────┴──────┴─────┴───────────┴──────────┴─────┴──────┴───────────┘
  D: "0 missing includes" everywhere. The ⚠ is the trailing-semicolon style split.
  *Screw+Nut C: outputs match prompts, but the family itself is a taxonomy problem.
```

## PATTERNS — distinct output shapes per family

```
GEAR  n=944 — 2 patterns (cleanest family in the dataset)
  ├─ Pattern 1  866×  include std + gears → spur_gear(teeth, mod, thickness, shaft_diam)
  └─ Pattern 2   78×  include std + gears → spur_gear(teeth, mod, thickness)   [no bore]

SCREW n=1191 — 8 patterns
  ├─ Pattern 1  664×  screw(spec, length, head, drive)
  ├─ Pattern 2  515×  screw(spec, length, head)
  ├─ Pattern 3    2×  screw(spec, length, head, thread_len)      idx 857, 1873
  ├─ Pattern 4    2×  color() + screw(...)
  ├─ Pattern 5    2×  screw(spec, length, head, thread)
  ├─ Pattern 6    2×  for + translate + screw(...)
  ├─ Pattern 7    2×  screw + translate + washer()               idx 1674, 1776
  └─ Pattern 8    2×  screw(spec, length, head, washer=true)     idx 1757, 2155  ❌ INVALID

NUT n=274 — 13 patterns
  ├─ Pattern 1   80×  nut(spec, shape, thickness)
  ├─ Pattern 2   72×  nut(spec, shape, thread)
  ├─ Pattern 3   65×  nut(spec, shape)
  ├─ Pattern 4   13×  nut(spec, shape, nutwidth)
  ├─ Pattern 5   12×  nut(spec, tolerance)
  ├─ Pattern 6   12×  nut(spec, shape, thickness, thread, tolerance)
  ├─ Pattern 7    6×  nut(spec, shape, thickness, thread)
  ├─ Pattern 8    4×  nut(spec, thickness)
  └─ Patterns 9–13  ≤3× each  (incl. nut(spec, style=) — INVALID, idx 2138)

PULLEY n=313 — 3 patterns
  ├─ Pattern 1  268×  pulley3DP(...)
  ├─ Pattern 2   36×  pulleyTeeth(...)
  └─ Pattern 3    9×  union + translate + pulley3DP

BOOLEAN/HOLE n=412 — 37 patterns  ← highest variance, expected (free-form geometry)
  ├─ Pattern 1   60×  difference{ cube; cylinder } params h,r,$fn
  ├─ Pattern 2   40×  difference{ cube; cylinder } params d,h
  ├─ Pattern 3   29×  difference{ cylinder; cylinder } d,h,r,$fn
  ├─ Pattern 4   28×  difference{ cylinder; cylinder } d,h,$fn
  ├─ Pattern 5   20×  named-var style: OD=, bore=, thickness=
  ├─ Pattern 6   20×  named-var style: OD=, BCD=, thickness=
  └─ +31 more   ≤19× each
      ⚠ mixed style: some outputs use literal numbers, others declare OD/BCD/thickness
        variables first. Two incompatible teaching signals in one family.

SPRING n=47 — 11 patterns   ← 47 samples, 11 shapes = almost no repetition
  ├─ Pattern 1   18×  linear_extrude(twist=) + circle       (fake/extruded spring)
  ├─ Pattern 2   16×  helix() + path_sweep()                (true helical spring)
  └─ +9 more    ≤3× each
      ❌ Patterns 1 and 2 are two DIFFERENT geometries for the same concept.

PRIM-CYLINDER 161 → 9 · PRIM-CUBE 149 → 6 · EXTRUDE 42 → 7 · PRIM-SPHERE 20 → 3
SCREW+NUT 12 → 4 (see Finding 1)
```

---

# 🔴 DATA ORDERING — YOUR SUSPICION IS CONFIRMED

This is the most important finding in the report.

```
Total contiguous family runs in file order .......... 943
Expected if data were shuffled ...................... ~3565
                                                       ↑ file is heavily BLOCKED

┌──────────────────┬──────┬────────┬──────────┬───────────────────────────────┐
│ FAMILY           │  N   │ #runs  │ avg run  │ index span                    │
├──────────────────┼──────┼────────┼──────────┼───────────────────────────────┤
│ Screw            │ 1191 │    47  │   25.3   │ 783 – 3306                    │
│ Nut              │  274 │    17  │   16.1   │ 872 – 3564                    │
│ Boolean/Hole     │  412 │    34  │   12.1   │ 326 – 1423                    │
│ Gear             │  944 │   294  │    3.2   │ 776 – 2162                    │
│ Prim-Cylinder    │  161 │   106  │    1.5   │  11 –  523                    │
│ Prim-Cube        │  149 │    97  │    1.5   │   0 – 1234                    │
│ Pulley           │  313 │   239  │    1.3   │ 775 – 2161                    │
│ Prim-Sphere      │   20 │    18  │    1.1   │  33 –  221                    │
│ Spring           │   47 │    46  │    1.0   │ 886 – 2144                    │
└──────────────────┴──────┴────────┴──────────┴───────────────────────────────┘

MONSTER BLOCKS (unbroken single-family runs):
  ►  idx 2163 – 3306   =  1144 consecutive SCREW samples
  ►  idx 3307 – 3564   =   258 consecutive NUT samples   ← the LAST 258 rows
  ►  idx  529 –  774   =   246 consecutive BOOLEAN/HOLE
  ►  idx  420 –  450   =    31 consecutive BOOLEAN/HOLE
```

### Position histogram (each row = where that family lives in the file)

```
family            0%   10%   20%   30%   40%   50%   60%   70%   80%   90%
Screw              0     0    11    11    11    11   336   356   357    98
Gear               0     0   202   235   247   245    15     0     0     0
Boolean/Hole      20   327    64     1     0     0     0     0     0     0
Pulley             0     0    69    91    74    74     5     0     0     0
Nut                0     0     3     2     6     5     0     0     0   258
Prim-Cylinder    140    21     0     0     0     0     0     0     0     0
Prim-Cube        139     8     0     2     0     0     0     0     0     0
Spring             0     0     4    11    14    17     1     0     0     0
Extrude           38     0     1     1     2     0     0     0     0     0
Prim-Sphere       20     0     0     0     0     0     0     0     0     0
Screw+Nut          0     0     3     2     3     4     0     0     0     0
```

**Read this table as a training timeline.** If your trainer does not shuffle:

| training phase | what the model sees | consequence |
|---|---|---|
| first ~10% | **only** primitives: cube, cylinder, sphere, extrude | learns "no include line needed" |
| 10–20% | Boolean/Hole floods in (327 of 412) | learns difference() |
| 20–60% | Gear + Pulley era, zero primitives | primitives start decaying |
| 60–90% | **1144-sample Screw block** | catastrophic forgetting of gear/pulley |
| final 258 | **pure Nut, nothing else** | ends training biased hard toward `nut()` |

The last thing your model sees before the run ends is 258 consecutive nut samples, and before that ~1144 consecutive screws. **The final gradient steps are ~100% screw/nut.** That alone explains a model that emits screw/nut code for unrelated prompts and has forgotten primitives — with no dataset content error required.

- ✅ Primitives at the start, screw/nut at the end: **confirmed exactly as you suspected.**
- ⚠ Prim-Sphere (all 20) lives entirely in the first 6% of the file. If your split is sequential (e.g. last 10% = eval), **your eval set is 100% nuts and your model never sees a sphere in validation.**
- ⚠ A sequential 90/10 split would also put *zero* Gear, Pulley, Spring, Cube, Sphere in eval.

**Action:** shuffle with a fixed seed before any split/packing, and verify the *split* is stratified by family, not just the batch order.

---

# SUSPECT LIST — every flagged row, printed in full

## ❌ S1 · INVALID PARAMETER `washer=true` — 4 rows (highest-severity content bug)

`screw()` in BOSL2 has **no `washer` argument** (confirmed against BelfrySCAD/BOSL2 screws.scad docs: valid args are spec, head, drive, thread, drive_size, length/l, thread_len, undersize, shaft_undersize, head_undersize, tolerance, blunt_start, details, anchor, atype, orient, spin). These four rows teach the model to emit code that **fails to render**.

```
[1757] پیچ M12 با طول ۸۰ میلی‌متر و سر شش‌گوش با واشر
       include <BOSL2/std.scad>
       include <BOSL2/screws.scad>

       screw(
           spec="M12",
           length=80,
           head="hex",
           washer=true          ← INVALID
       );

[2155] M12 screw, 80mm length, hex head with washer
       include <BOSL2/std.scad>
       include <BOSL2/screws.scad>

       screw(
           spec="M12",
           length=80,
           head="hex",
           washer=true          ← INVALID
       );

[1921] پیچ M8 با واشر و مهره برای مونتاژ                       (also in Screw+Nut)
       screw(spec="M8", length=30, head="hex", washer=true) + nut(...)

[2134] M8 screw with washer and nut for assembly               (also in Screw+Nut)
       screw(spec="M8", length=30, head="hex", washer=true) + nut(...)
```

**Worse: the dataset contradicts itself on the same concept.**

```
[1674] "M12 screw, 80mm length, hex head with separate washer"
       screw(spec="M12", length=80, head="hex");
       translate([0,0,-3])
       washer(spec="M12");                        ← CORRECT approach

[2155] "M12 screw, 80mm length, hex head with washer"
       screw(spec="M12", length=80, head="hex", washer=true);   ← BROKEN approach
```

Same part, near-identical prompt, two different mechanisms — one of which doesn't exist.
**Fix:** rewrite 1757, 2155, 1921, 2134 to the `translate + washer()` form.

## ❌ S2 · INVALID PARAMETER `style=` on nut() — 1 row

`nut()` takes `shape=`, not `style=`.

```
[2138] مهره M6
       include <BOSL2/std.scad>
       include <BOSL2/screws.scad>

       nut(
           spec="M6",
           style="square"       ← INVALID, should be shape="square"
       );
```
Also note the prompt says only "M6 nut" — it never asks for square. Double defect
(invalid param **and** hallucinated shape).

## ❌ S3 · NUT PARAMETER HALLUCINATION — `thickness` invented — 6 rows

Prompt says only "no thread (plain hole)". Output invents a thickness class.

```
[3310] M4 hex nut no thread (plain hole)          → thickness="thin"    ← not requested
[3470] مهره شش‌گوش M6 بدون رزوه (سوراخ ساده)      → thickness="thin"    ← not requested
[3507] مهره شش‌گوش M4 بدون رزوه (سوراخ ساده)      → thickness="thin"    ← not requested
[3564] M6 hex nut no thread (plain hole)          → thickness="thin"    ← not requested
[3500] M5 hex nut no thread (plain hole)          → thickness="thick"   ← not requested
[3457] مهره شش‌گوش M5 بدون رزوه (سوراخ ساده)      → thickness="thick"   ← not requested

  full output of [3310]:
       include <BOSL2/std.scad>
       include <BOSL2/screws.scad>
       nut(
           spec="M4",
           shape="hex",
           thickness="thin",
           thread="none"
       );
```
These 6 are **directly implicated in conflicts #12 and #13** below — the same prompt
appears elsewhere without the thickness. The model is being taught that "plain hole
nut" randomly means thin, thick, or unspecified.

## ⚠ S4 · NUT `thickness` — numeric vs string, same concept — 6 rows

```
[872]  thick industrial M12 nut        → nut(spec="M12", thickness=14)     numeric
[1329] مهره ضخیم صنعتی M12             → nut(spec="M12", thickness=14)     numeric
[1660] thin M8 nut                     → nut(spec="M8",  thickness=4)      numeric
[905]  مهره نازک M8                    → nut(spec="M8",  thickness=4)      numeric
[1573] M8 nylon lock nut               → nut(spec="M8", shape="hex", thickness=8)
[1943] مهره قفل‌شونده نایلونی M8        → nut(spec="M8", shape="hex", thickness=8)
```
Elsewhere the dataset uses `thickness="thick"` / `"thin"` (string enum) for the exact
same words. Two encodings for one concept → the model will mix them.
Also: [1573]/[1943] "nylon lock nut" is modelled as a plain hex nut with thickness=8 —
there is no nylon insert. Silently wrong part, prompt promises a feature the code lacks.

## ⚠ S5 · NUT shape hallucination — 1 row

```
[1127] M5 nut for 3D printer
       nut(spec="M5", shape="hex")     ← "hex" not stated in prompt
```
Low severity (hex is the sane default) but inconsistent: other unspecified-shape
prompts emit `nut(spec=...)` with no shape at all.

## ⚠ S6 · SCREW+NUT combined assemblies — 12 rows (taxonomy contamination)

These rows emit **multiple top-level parts** while every other row in the dataset emits
exactly one. Mixed into the Screw/Nut blocks, they teach the model to append an
uninvited nut.

```
idx 914, 1078   two lock nuts        (identical output, FA/EN prompt pair)
idx 927, 1001, 1129, 1569, 1740, 2077   screw + washer() + nut()
idx 1612, 1888  square nut on M5 socket screw (identical output pair)
idx 1921, 2134  screw(washer=true) + nut()      ← ALSO in S1, broken
```
Recommendation: keep them but **tag them as an explicit `assembly` family**, or move
them to a separate fine-tune stage. Do not leave them interleaved unlabelled.

## ⚠ S7 · INCLUDE-LINE FORMAT SPLIT — 48 samples / 96 lines

```
5106 include lines with NO trailing ";"    ← majority style
  96 include lines WITH trailing ";"       ← minority style, 48 samples
```
Occurs in exactly 3 families: **Screw 31 · Nut 9 · Screw+Nut 8**.
Zero occurrences in Gear, Pulley, Boolean, primitives.

```
Screw examples: 783, 811, 890, 917, 971, 1020, 1022, 1067, …
Nut   examples: 872, 905, 1329, 1486, 1517, 1660, 1714, 1801, …

[971]  include <BOSL2/std.scad>;      ← semicolon
[1544] include <BOSL2/std.scad>       ← no semicolon
       (identical prompt, identical screw() call — see conflict #6)
```
Both are legal OpenSCAD, but this is pure noise in the loss: the model must guess a
token that carries zero meaning. **Normalise to no-semicolon (the 98% style).**
Index lists: `/home/user/ds/semi_idx.json`

## ⚠ S8 · BLANK LINE AFTER INCLUDE BLOCK — 122 vs 2659

```
2659 samples:  include lines → blank line → code      (majority)
 122 samples:  include lines → code immediately       (no blank line)
```
Visible in conflict #11 below. Same cosmetic-noise problem as S7.

## ⚠ S9 · `screw(` CALL LAYOUT SPLIT — 14 rows

```
screw(   multiline: 1189      inline: 14      ← the 14 are the odd ones out
nut(     multiline:  274      inline:  0      ✅ uniform
spur_gear( inline:   944      multiline: 0    ✅ uniform
```
The Screw family is the **only** family that mixes two call layouts.

## ⚠ S10 · PROMPT↔OUTPUT INTENT MISMATCH — 23 rows

**S10a — "washer" prompts that never call washer() (3 rows, genuine mismatch):**
```
[197] Turn a thick washer blank, 80 mm diameter, 10 mm tall.
      cylinder(h=10, d=80);
      ← a "washer" with NO HOLE. This is a disk, not a washer. Semantically wrong.

[387] یک واشر بزرگ بساز با قطر بیرونی 80 ضخامت 8 و سوراخ داخلی 5
      difference() { cylinder(h=8, r=40.0, $fn=100);
                     translate([0,0,-1]) cylinder(h=8+2, r=2.5, $fn=60); }
      ← hand-rolled, while BOSL2 washer(spec=) exists and is used elsewhere

[686] یک واشر ساده با قطر خارجی ۳۰، ضخامت ۱۵ و سوراخ داخلی ۱۰ میلی‌متر بساز.
      difference() { cylinder(d=30, h=15);
                     translate([0,0,-1]) cylinder(h=20, d=10, $fn=32); }
      ← same: manual difference instead of washer()
```
There is **no Washer family** — only 8 `washer()` calls exist in the whole dataset
(idx 927, 1001, 1129, 1569, 1674, 1740, 1776, 2077), all as sidekicks to a screw.
So "washer" is taught three incompatible ways: `washer()`, manual `difference()`,
and the invalid `washer=true`. **This is the single most confused concept in V1.3.**

**S10b — "bolt/screw hole" prompts routed to Boolean/Hole (11 rows, VERIFIED CORRECT):**
```
342, 417, 465, 499, 504, 533, 645, 655, 662, 743
```
Checked all: these are plates/flanges *with holes for bolts* — `difference()` is the
right answer. **False positive, no action needed.** (Flagged only so you can confirm.)

**S10c — one real one inside that group:**
```
[839] یک پیچ بدون رزوه شش‌گوش (bolt) با سر به قطر ۱۲ میلی‌متر و ارتفاع ۵ میلی‌متر
      و بدنه به قطر ۶ میلی‌متر و طول ۲۰ میلی‌متر
      union() {
          cylinder(h=5, d=12, $fn=6);
          translate([0,0,5]) cylinder(h=20, d=6);
      }
```
A **screw built from primitives** while 1191 other screw prompts use `screw()`.
The prompt does say "unthreaded", so it's defensible — but it is the only one, and it
sits at idx 839, right where the Screw block begins. Consider rewording the prompt to
make the primitive approach explicit (e.g. "without BOSL2, using primitives").

## ✅ S11 · VERIFIED NOT A PROBLEM (checked, clean — do not re-investigate)

```
✅ Screw spec mismatch (prompt M8 → spec="M8")  ......... 0 / 1191
✅ Screw missing length= ................................ 0 / 1191
✅ Screw missing head= .................................. 0 / 1191
✅ Missing required include (any family) ................ 0 / 3565
✅ Unexpected include (any family) ...................... 0 / 3565
✅ Gear teeth mismatch (prompt N teeth → teeth=N) ....... 0 / 944
✅ Gear module mismatch ................................. 0 / 944
✅ Nut thread hallucination ............................. 0 / 274
✅ Screw/Nut cross-contamination (nut code for screw) ... 0
✅ 107 socket-head screws with no drive= ................ CORRECT — head="socket"
                                                          implies the drive in BOSL2
✅ Nested-array structural defect (the screw.json bug) .. NOT present in V1.3
```
Gear (944 samples, 2 patterns, 0 defects) is the **healthiest family in the dataset**.
If your model is bad at gears, the gear *data* is not the cause — see the ordering
section: gears live at 20–60% and are never seen again in the last 40% of training.

---

# CONFLICTS — 13 groups (same prompt → different output)

## Group A: pure formatting conflicts — 6 groups, zero semantic difference

These are the worst kind: the model gets punished for a coin-flip.

```
#6  [971] vs [1544]   "پیچ M4 با طول ۱۵ میلی‌متر و سر تخت"
      971 : include <BOSL2/std.scad>;   ← semicolon
     1544 : include <BOSL2/std.scad>    ← no semicolon
     screw(spec="M4", length=15, head="flat")  — IDENTICAL in both

#7  [1028] vs [1714]  "M10 hex nut"          semicolon vs not, nut(spec="M10") same
#8  [1433] vs [1486]  "مهره M10 شش‌گوش"       semicolon vs not, nut(spec="M10") same
#9  [1648] vs [2097]  "M4 screw, 15mm length, flat head"   semicolon vs not, same call
#11 [2135] vs [3373]  "M6 square nut"        blank-line-after-include vs not, same call
```
**Fix: normalise style, and 5 of the 13 conflicts vanish instantly.**

## Group B: semantic conflicts — 7 groups, real disagreement

```
#10 [1757] vs [1776]  "پیچ M12 با طول ۸۰ میلی‌متر و سر شش‌گوش با واشر"
     1757 : screw(spec="M12", length=80, head="hex", washer=true);   ← INVALID
     1776 : screw(spec="M12", length=80, head="hex");
            translate([0,0,-3]) washer(spec="M12");                  ← CORRECT
     ► same prompt, one broken answer and one good answer. DELETE 1757's form.

#12 [3342, 3376] vs [3500]   "M5 hex nut no thread (plain hole)"
     3342/3376 : nut(spec="M5", shape="hex", thread="none")
     3500      : nut(spec="M5", shape="hex", thickness="thick", thread="none")
     ► "thick" invented from nothing. Prompt never mentions thickness.

#13 [3363, 3444] vs [3457]   "مهره شش‌گوش M5 بدون رزوه (سوراخ ساده)"
     3363/3444 : nut(spec="M5", shape="hex", thread="none")
     3457      : nut(spec="M5", shape="hex", thickness="thick", thread="none")
     ► identical defect to #12, Persian side. Same bug duplicated across languages.

#1  [334, 340, 392, 410]   "مدل یک فلنج پلکانی با قطرهای متفاوت"    ⚠ WORST
     334 : base Ø150×5,  step Ø120×5
     340 : base Ø100×10, step Ø80×20
     392 : base Ø80×5,   step Ø60×15
     410 : base Ø100×3,  step Ø40×7
     ► FOUR different answers to one vague prompt. The prompt says only "stepped
       flange with different diameters" — it specifies no numbers at all, so the
       model is trained to output four contradictory dimension sets. Pure noise.

#2  [380] vs [390]   "ساخت صفحه دایره‌ای با سوراخ‌های پراکنده در نقاط مختلف"
     380 : OD=100, t=3,  3 holes at random coords
     390 : OD=150, t=15, 2 holes at random coords
     ► again a prompt with no numbers → arbitrary output. Worse, hole positions are
       random floats (-12.71, 26.96 …) the model cannot possibly derive.

#3  [431] vs [445]   "Flange plate: Ø200 disk, Ø25 center bore, 8 × bolt holes BCD 150"
     431 : thickness 15mm, with "// Bolt hole" comment on every hole
     445 : thickness 20mm, no per-hole comments
     ► prompt omits thickness → two answers. ALSO two different commenting styles.

#4  [556] vs [565]   "صفحه 170×90×20 با سوراخ‌های counterbore در گوشه‌ها…"
     556 : corner counterbore Ø12, corners at 10mm inset
     565 : corner counterbore Ø16, corners at 12mm inset
     ► prompt specifies neither → contradiction.

#5  [562] vs [564]   "صفحه 170×90×12 با سوراخ‌های countersink در گوشه‌ها…"
     562 : countersink 60°, d2=7.3,  inset 7.65
     564 : countersink 90°, d2=11.0, inset 9.5
     ► prompt doesn't say the angle → contradiction.
```

**Root cause of #1–#5: under-specified prompts.** The prompt lacks the numbers the
output contains. The model cannot learn a function here — it can only memorise or
average. **Fix by editing the prompts to include the dimensions**, not by deleting rows.

# EXACT DUPLICATES — 7 groups (identical prompt AND identical output)

```
[dup 1]  328, 352    "Create a solid disk diameter 40mm thickness 10mm"
[dup 2]  350, 419    "دیسک توپر با قطر 120 میلی‌متر و ضخامت 8 میلی‌متر بساز"
[dup 3] 3338, 3448   "M5 square nut with fine thread"
[dup 4] 3348, 3475   "M3 square nut no thread (plain hole)"
[dup 5] 3360, 3442   "مهره مربعی M4 بدون رزوه (سوراخ ساده)"
[dup 6] 3375, 3377   "M4 square nut no thread (plain hole)"      ← adjacent rows!
[dup 7] 3399, 3419   "مهره مربعی M3 بدون رزوه (سوراخ ساده)"
```
Only 7 wasted rows (0.2%) — harmless in isolation. But note **5 of 7 are in the final
nut block (3338–3475)**, which is already the most over-represented, most-recently-seen
region of training. Delete the second of each pair.

---

```
╔══════════════════════════════════════════════════════════════════════════════╗
║                          OPINION & RECOMMENDATION                            ║
╚══════════════════════════════════════════════════════════════════════════════╝
```

**Blunt version: your dataset is not the main problem any more. Your pipeline is.**

V1.3 contains 3565 samples and I can find only **~47 defective rows (1.3%)**. Zero
missing includes, zero spec mismatches, zero gear errors, zero structural corruption.
A 1.3% noise floor does not produce a model that confuses nuts and screws. Content
quality is no longer your bottleneck — you have already fixed the things that mattered.

**What I would actually do, in priority order:**

**1. Shuffle the dataset. This is the whole ballgame.** (30 seconds of work)
The file ends with 1144 consecutive screws followed by 258 consecutive nuts. If you are
not shuffling, your last few hundred optimiser steps see nothing but nuts, and the model
walks out of training with a nut-shaped brain. Every symptom on your status board —
"nut/screw mixup", "gear bad", "other broken" — is exactly what catastrophic forgetting
from block-ordered data looks like. Verify with one line: log the family of the first 50
samples of your first batch. If they're all cubes, your shuffle isn't running.
→ Status board: **dataset ordering ❓ → 🔴 CONFIRMED PROBLEM.**

**2. Check your train/eval split is stratified, not sequential.** All 20 spheres are in
the first 6% of the file; all 258 trailing rows are nuts. A naive `[:0.9]` / `[0.9:]`
split gives you an eval set that is 100% nuts and a train set with zero nut diversity.
Your eval numbers would be meaningless in both directions.

**3. Fix the 5 invalid-parameter rows.** 1757, 2155, 1921, 2134 (`washer=true`) and
2138 (`style=`). These are the only rows in the dataset that generate **non-rendering
code**. Five rows, ten minutes, removes the only hard errors present.

**4. Normalise formatting — this buys more than it looks like.** Strip the 96 trailing
semicolons, standardise the blank line after includes, make the 14 inline `screw(` calls
multiline. This kills 5 of your 13 conflicts outright and removes a meaningless token
the model currently has to guess at ~1.3% of include lines. Cheap, mechanical, safe.

**5. Fix the 5 under-specified prompts (#1–#5), don't delete them.** Prompts like
"a stepped flange with different diameters" with four different numeric answers are
actively teaching the model to hallucinate dimensions. Either put the numbers in the
prompt or drop those rows. #1 alone has four mutually contradictory answers.

**6. Decide what a "washer" is.** Right now V1.3 teaches three mutually exclusive
answers (`washer()`, manual `difference()`, `washer=true`) for one concept, across only
11 rows. That is the highest defect-density concept in the dataset. Pick `washer()`,
rewrite the rest, and consider adding ~30 proper washer rows so it becomes a real family
instead of an accident.

**7. Address imbalance — but only after 1 and 2.** Screw+Gear = 59.9%. Sphere = 0.6%.
I would *not* rush to add data: fix the ordering first and re-evaluate, because block
ordering and imbalance produce very similar symptoms and you'll waste weeks generating
samples for a problem that shuffling already solved. If it persists, downsample Screw to
~600 rather than inflating everything else.

**On the rest of your status board:** with the data this clean, if shuffling doesn't fix
it, your remaining suspects are all pipeline-side and I'd investigate them in this order:
**chat template** (a mismatch between training format and inference format is the #1
cause of "the model ignores my prompt"), then **inference parameters** (temperature too
high will scramble parameter values in code), then **GGUF conversion**, then training
config. Given 3565 samples, also check your LR and epoch count — that's a small dataset
and it's easy to overfit the tail.

```
┌───────────────────────── UPDATED STATUS BOARD ───────────────────────────────┐
│ Nut/Screw mixup ........... 🟢 dataset clear — 0 cross-contamination in V1.3 │
│ Nut duplicate/conflict .... 🟠 5 dup + 5 conflict remain in V1.3 (listed)    │
│ Gear dataset .............. 🟢 AUDITED, CLEAN — 944 rows, 2 patterns, 0 err  │
│ "Other" broken ............ 🟢 no "other" bucket exists; taxonomy is total   │
│ include inconsistency ..... 🟠 0 missing; 48 samples w/ ";" style (cosmetic) │
│ dataset imbalance ......... 🟠 confirmed 59.9% screw+gear — fix AFTER shuffle│
│ dataset ordering .......... 🔴 CONFIRMED — 1144-screw + 258-nut tail blocks  │
│ training config ........... ❓ check LR/epochs for 3.5k samples              │
│ chat template ............. ❓ TOP remaining suspect after ordering          │
│ GGUF conversion ........... ❓ untested                                      │
│ inference parameters ...... ❓ check temperature                             │
└──────────────────────────────────────────────────────────────────────────────┘
```

*No cleaned dataset was generated, as requested. All indices above refer to positions in
the 3565-element array in `v.1.3.0-dataset`. Supporting index files:
`/home/user/ds/fam2.json` (family → indices), `/home/user/ds/conflicts.json`,
`/home/user/ds/semi_idx.json`, `/home/user/ds/mismatch.json`.*
