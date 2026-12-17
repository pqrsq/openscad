# Dataset changelog


## v2.0.3 — APPROVED, NOT YET PUBLISHED: G4 stops passing the 36 rows it never tested

**Status: approved by the owner (2026-12-12) — annotate, do not quarantine — and not yet
published.** `data/v2.0.3` does not exist in the tree; v2.0.1 and v2.0.2 are untouched.  The
publication procedure is the six-step checklist in `reports/gate_changes/v2.0.3_proposal.json`.

When it is published, the headline is `all_pass: false`: 36 rows violate a clause the gate now
checks, the failure set is fully explained by the annotation, and that is stated plainly here and in
`docs/DATASET_CARD.md` rather than hidden behind a green board.
The numbers come from a scratch build over v2.0.2's inputs (`build/v2.0.3-repro`, untracked); the
full record, options and costs are in `reports/gate_changes/v2.0.3_proposal.json`.

v2.0.2 published `G4_param_checks: PASS` with 8,191 PASS, 324 SKIP and **0 FAIL**. Two blind spots
made that statement wrong rather than conservative:

* the nut branch returned `no_analytic_expectation` as soon as a `nutwidth` was present, so 38 nut
  rows were never compared with ISO 4032's width across flats;
* nothing related a gear's `shaft_diam` to its root circle, so a bore that removes the rim passed.

Both checks now exist (`nutwidth_vs_iso4032`, `|Δ| ≤ 0.05 mm`; `rim_after_bore`, at least half a
module of rim inside `m·(z/2 − 1.25)`), and the same rows re-judge as:

| | SKIP | PASS | FAIL | checks |
|---|---|---|---|---|
| v2.0.2 | 324 | 8,191 | 0 | 8,515 |
| proposed v2.0.3 | 286 | 9,187 | **36** | 9,509 |

Nothing in the corpus changed: the 3,755 rows are byte-identical except `validation.param_checks`
on 994 of them (956 gears gain the rim check; 38 nuts swap one SKIP for two real checks). The 36
failures are exactly the 36 rows the deterministic assembler refuses and exactly the 36 rows named
in `reports/assembler/invalid_gold.json`.

What publishing would require: `G4_param_checks: FAIL` with the 36 ids, a new
`G11_declared_conflicts` gate that passes only when that failure set equals the annotated fixtures
(`prototypes/assembler/fixtures/standards_conflicts.json`), and `all_pass: false`. The alternative —
quarantining 36 buildable, correctly-rendering programs to keep a green board — is rejected in the
proposal. **Owner decides.**

## v2.0.2 — the manifest names what the build reads, and `native_results.jsonl` gains a hash

**Status: built here (Linux, `build_host` recorded in `build_summary.json`), all ten gates PASS,
manifest audited against HEAD. v2.0.1 is untouched.**

v2.0.1 carries nine manifest entries. Seven verify. Two —
`cache/cgal_retest.jsonl` and `cache/spec_probe.json` — name files that are **not in the commit**, and
whose recorded hashes are not the hashes of the canonical files either:

| entry | v2.0.1 manifest | committed v2.0.0 bytes (LF) | v2.0.0 bytes as CRLF |
|---|---|---|---|
| `cache/cgal_retest.jsonl` | `faaf970d…` | `9e693290…` | **`faaf970d…`** (+78 B) |
| `cache/spec_probe.json` | `1a4a348e…` | `1aeb0127…` | **`1a4a348e…`** (+145 B) |

One added byte per line: the published hashes are **CRLF images** of the committed v2.0.0 files. So
the entries are not merely missing content — they attest to a Windows text-mode artefact that was
never committed anywhere.

### Why it happened (structural, not carelessness)

`scripts/v2/validate.py` built the manifest from a **hand-written list** of nine names, and when a
name was missing from the version directory it hashed **another version's copy** instead of failing:

```python
p = DATA / name
if not p.exists():
    p = V.cache_file(name.split("/")[-1])   # ← another version's bytes, hashed as if owned
```

On the owner's Windows run that fallback resolved to a working-tree copy with CRLF line endings, so
the hash was of the wrong bytes *and* named a file the version did not contain. Neither mistake can
be caught by reading the version directory — only by reading the commit.

### Is each file an essential input or a derived cache?

**Both are derived artefacts that the pipeline consumes and does not recompute**, i.e. essential
reproducibility inputs:

* `cache/cgal_retest.jsonl` — produced by `cgal_retest.py` (re-renders 176 non-watertight programs);
  read by `validate.py` (G3 backend assignment), `v2_lib._published_caches` (seeding),
  `backfill_cgal.py`, `recheck_geometry.py`. Without it a version cannot re-derive its own
  `backend=cgal` rows.
* `cache/spec_probe.json` — produced by `spec_probe.py` (compiles a fastener probe per spec); read by
  `harness.supported_specs()` for the eval domain lint. It is an input to *evaluation*, committed
  since v2.0.0 so a lint verdict is reproducible without a renderer.

### Why not simply commit them into v2.0.1

Because the manifest would still be wrong. Committing the canonical LF files leaves the recorded
hashes mismatched; committing the CRLF copies makes the hash pass by baking a mangled text file into
a frozen corpus, against `.gitattributes` (`data/** -text`). The **manifest itself must change**, so
the fix belongs in a new version.

### The fix (implemented, tested)

| change | where |
|---|---|
| the manifest is **derived** — one entry per file the version owns, each verified to exist | `v2_lib.manifest_entries()` |
| the two cache inputs are **staged into each new version**, byte-exact, with provenance; staging refuses a published version | `v2_lib.stage_manifest_inputs()` |
| no cross-directory fallback: a missing input raises instead of borrowing bytes | `ManifestError` |
| every published manifest is audited against **HEAD**, not the working tree | `v2_lib.audit_published_manifests()`, `scripts/v2/manifest_audit.py` |
| 11 regression tests, including one that pins this defect and one that proves an untracked file cannot vouch for a published manifest | `scripts/v2/tests/test_manifest_integrity.py` |

### A third input the manifest did not name: `native_results.jsonl`

Found by building v2.0.2 without it. The build then reports `native_verdicts=0`, gate G10 goes
`SKIP`, the 236 torx rows are never admitted, and the corpus comes out with **3,519 rows instead of
3,755** — with no manifest entry, no gate failure, and no changelog line to explain the difference.
That is the same defect as the two caches, one level more dangerous: not a wrong hash but a silently
smaller dataset.

It is CRLF in v2.0.1 (committed from the Windows sweep) and it is staged **CRLF**, not normalised: a
silent transformation on the way into a manifest is the defect class this whole section is about, and
`test_staged_bytes_are_byte_identical_to_the_published_source` now pins that the staged copy equals
the source byte for byte. Normalising it is a data change, for a version that says so.

The input set is scoped by version (`manifest_inputs_for`), because a published manifest is a promise
about its own bytes: v2.0.0 must still reproduce its nine entries, and staging a newer release's
verdicts into an older reproduction is the very defect that once made a v2.0.0 reproduction inherit
v2.0.1's evidence. `make v2-reproduce` (v2.0.0) still reports **PASS (9 files)**.

So `native_results.jsonl` is now a declared **input**: staged byte-exact from the published version
that owns it (provenance in `build_summary.json → cache_sources`), hashed in the manifest, and
counted in the ten entries. Building with `--accept-native` while the version has no verdicts is a
hard error, so the 236-row drop can no longer happen quietly.

### What v2.0.2 actually contains (built here, Linux x86_64, glibc 2.36, Python 3.11.2)

| file | sha256 | vs v2.0.1 |
|---|---|---|
| `split_train.jsonl` | `9f84ba7a…` | identical |
| `split_val.jsonl` | `3b27bb48…` | identical |
| `split_test_in_domain.jsonl` | `76bd829b…` | identical |
| `split_test_ood.jsonl` | `892b8d58…` | identical |
| `quarantine.jsonl` | `1dcbe854…` | identical |
| `pending_native.jsonl` | `e3b0c442…` (empty) | identical |
| `dataset.jsonl` | `3f64746b…` | **3 rows differ, 1 ULP each** |
| `cache/cgal_retest.jsonl` | `9e693290…` | canonical LF bytes, now present |
| `cache/spec_probe.json` | `1aeb0127…` | canonical LF bytes, now present |
| `native_results.jsonl` | `31530536…` | staged from v2.0.1, newly hashed |

The three rows are `main:0992`, `main:1189`, `main:1932`, all `Prim-Cylinder` with `$fn` below 24, all
in `validation.param_checks[*].expected` of `volume_prism`:

```
0.5 * n * r^2 * sin(2*pi/n)          n=8   -> glibc 4419.417382415922   MSVCRT 4419.4173824159225
```

One ULP in `sin`, relative 1.1e-16, against a check tolerance of 3 %. This is exactly the class
v2.0.1 documented (see its own section below) — it is not new, it is the *same* three values seen from
the other side, because v2.0.1 was built on Windows and this build is on Linux. Every rate, every
split, every verdict is unaffected.

A reproduction of v2.0.2 must pass `--accept-native` (the same sign-off the build needed): without it
the 236 torx rows stay `PENDING_NATIVE` and the reproduction has 3,519 rows. With it, a clean clone
reproduces **10 of 10** manifest entries byte-identical.

**If the owner wants byte-identity**, rebuild on the machine that built v2.0.1 and the dataset hash
returns to `03b25ca1…`; the command is in `docs/WINDOWS.md`. Both outcomes are recorded here because
the difference is a property of the platform, not of the fix.

**Does not require v2.0.2:** nothing in v2.0.0. Its manifest is complete and correct (audited against
HEAD) and its reproduction still reports nine of nine `SAME`.


## v2.0.1 — cross-platform determinism: a 1-ULP difference in a computed expectation (documented, not fixed)

**Status: v2.0.1 is published (owner commit `29fd742`) and contains this difference in its bytes. It is
the version of record. Nothing was normalised away, nothing was re-published to hide it, and v2.0.0 is
untouched.**

The last remaining `G9(i)` difference was one field in one row:

```
dataset.jsonl line 850 (main:0992), fields: validation
  validation.param_checks[0].expected: '4419.417382415922' -> '4419.4173824159225'
```

`param_checks[0]` is `volume_prism` (a rectangular prism, `a·b·c` with a `sqrt` in the family's
expectation). The two values are **adjacent doubles**: exactly one ULP apart at this magnitude.

### What it is, and what I got wrong

An analytic expectation is computed in floating point by the platform's libm. glibc and MSVCRT
implement `sqrt`/`sin`/`cos`/`atan` correctly rounded *or* within 1 ULP of each other, so the same
expression can round differently. This is not a path, a separator, a locale, a stale cache, or a
toolchain string.

My round-7 scan searched every published row for drive letters, backslashes, `/home/`, `/Users/`,
`/tmp/` and carriage returns, and then claimed the corpus contained "no platform-dependent values".
**That claim was too strong and is withdrawn: it was true of strings only.** Numeric platform
dependence is invisible to a pattern scan and only shows up as a byte diff on another platform.

### Physical significance

| quantity | value |
|---|---|
| published `expected` | `4419.417382415922` |
| reproduced on Windows | `4419.4173824159225` |
| absolute difference | `9.095e-13 mm³` (= 1 ULP at 4419.4) |
| relative difference | `2.06e-16` |
| declared tolerance for `volume_prism` | `0.03` (3 %) |
| difference / tolerance | `~7e-15` |

The difference is fourteen orders of magnitude below the gate's tolerance and **cannot change any
verdict**: G4 compares the *measured* volume against the expectation with a 3 % band, and a 1-ULP shift
in the expectation moves the band by 1e-16 relative. Both builds pass with the same check statuses.

### Provenance: which machine built which version

| version | built on | note |
|---|---|---|
| v2.0.0 | Linux x86_64, glibc 2.36, Python 3.11 | the published corpus; its rows carry glibc-rounded expectations |
| v2.0.1 | Windows 11, MSVCRT, native OpenSCAD | owner's machine, built while publishing; `build_summary.json` predates the field |

Both summaries were checked: v2.0.1's has no `build_host` key yet (`['version', 'geometry_triage',
…]`), so the table above *is* its provenance until a version is built with the field.

From now on every `build_summary.json` records `build_host {system, release, machine, python, libc}`,
so a version carries its platform with it. (v2.0.1's own summary predates the field; this table is the
record for the two published versions.)

### The honest limitation

**A corpus is byte-reproducible on the platform that built it, and to within ≤1 ULP across platforms.**
`G9(i)` is therefore a *same-platform* byte-identity claim for corpora whose rows contain computed
expectations. Everything else about the corpus — rows, splits, quarantine, caches, hashes of
non-numeric fields — reproduces exactly; the numeric difference is confined to `expected` values.

This does not weaken `G9(i)` in the direction that matters: a *drift* (a stale cache, a changed rule, a
different toolchain) moves values by far more than 1 ULP, and still fails. Re-verified on Linux after
this entry: `reproduce --version 2.0.0` → all nine files `SAME`, `G9(i) PASS (9 files)`.

### Also fixed this round — publishing v2.0.1 broke the *parent* rule

`PUBLISHED` (the version a build inherits schema, cache and native inputs from) was "the newest
published version", full stop. That was correct while only one version existed. The moment v2.0.1 was
committed, **reproducing v2.0.0 inherited v2.0.1's schema, v2.0.1's cache and v2.0.1's native
results** — a green gate built on another version's evidence, which is the exact failure mode this
project exists to avoid. It was caught by a one-line probe before it could be reported as a pass.

The rule is now:

* a **published version is its own parent** — a reproduction rebuilds from its own committed inputs,
  never from a newer sibling;
* an **unpublished version inherits the newest published version strictly older than itself**
  (`v2.0.2` → `v2.0.1`), compared numerically so `v2.0.10` sorts after `v2.0.9`;
* no published parent → the version is the root and inherits nothing.

Three regression tests in `scripts/v2/tests/test_ingest_and_paths.py` (`TestParentVersion`) pin this
down, including the numeric ordering. Two existing tests were also corrected for the new reality:
`test_ingest_refuses_a_partial_sweep` asserted that `data/v2.0.1/native_results.jsonl` *did not exist*
(now it must assert the refusal left the published bytes **unchanged**), and the frozen-version tests
now run against a genuinely published v2.0.1.


## v2.0.1 blocker round 7 — 2026-12-12. The working tree is not the commit.

Three items; the first two were mine, the third turned out not to be a platform problem at all.

### 1. Seeding was byte-exact — but it copied the *checkout*, not the commit

`seed_cache_from_published()` did use `write_bytes`, so the bytes it wrote were exactly the bytes it
read. It read `data/v2.0.0/cache/*` **from the working tree**, and on a Windows clone with
`core.autocrlf=true` those files are CRLF: the checkout rewrites every text file, while the manifest
records the committed LF bytes. Copying faithfully therefore still produced `faaf970d…`/`1a4a348e…`.
The absent "LINE ENDINGS ONLY" label was the tell: published-on-disk and reproduction were *identical*
CRLF, so the only difference left was against the manifest hash.

Fixed: seeding takes `git cat-file blob HEAD:<path>` (the committed bytes) and only falls back to the
working tree for untracked files, saying which it used. `.gitattributes` (`data/** -text`,
`audit/** -text`, `*.json[l] text eol=lf`) stops the checkout from mangling these files in the first
place. Tests: seeding prefers the committed blob over a CRLF working tree, and the real published
cache seeds without a single `\r`.

### 2. The resolution tests could not isolate themselves

On a machine that really has OpenSCAD installed, `renderer_status()` scanned the Windows install
directories regardless of the test's PATH override, so the fixture could not win and "nothing usable"
could not be simulated. `_candidates(roots=…)` / `renderer_status(roots=…)` now accept an explicit
search root, and the tests use it. The product behaviour was right; the test was not isolated.

### 3. `dataset.jsonl` line 850 — not a platform-dependent value

Evidence gathered before changing anything:

* **All 3,519 published rows were scanned** for drive letters, backslashes, `/home/`, `/Users/`,
  `/tmp/` and carriage returns: **no match in any field**.
* `main:0992` — the row the owner named — is line 850, backend `manifold`, and its program is not even
  in the CGAL cache. Every field in its `validation` comes from committed artefacts:
  `compile.wall_ms` and `compile.cache_parts` from `audit/compile_results.jsonl`,
  `manifold`/`bbox`/`volume` from `audit/geometry_results.jsonl`, `param_checks` from `validate.py`.
  None of them is platform-dependent, so nothing needs normalising and nothing should be removed from
  the record.
* A **full CRLF-mangled checkout** of `data/v2.0.0` (every text file converted, as autocrlf does) was
  built through the whole pipeline: `G9(i) reproduction: PASS (9 files)`, all nine SAME.

Conclusion: the line-850 difference was **content**, and the only content channel a reproduction can
get from outside the commit is a leftover in `build/v2.0.0-repro/` — which item 1's fix now closes, and
which `compare.py` prints exhaustively if it ever happens again: for every mismatch it now shows the
first differing line, the row id, and **each differing key with both values**, e.g.

```
dataset.jsonl: first difference at line 850 (main:0992), fields: validation
  validation.volume.mm3: '4419.4174' -> '4420.0'
  validation.param_checks[0].status: 'PASS' -> 'SKIP'
```

and flags any value that *does* look platform-dependent with `<-- PLATFORM-DEPENDENT`.

### Verified here

`make test`: 28 eval (9 skipped: no real renderer in this sandbox) + 101 v2, OK.
`make v2-reproduce` from a wiped reproduction directory: `ALL GATES: PASS`, `G9(i) reproduction:
PASS (9 files)`, all nine SAME with their source named. `data/` clean.


## v2.0.1 blocker round 6 — 2026-12-12. The reproduction was reading a cache nobody chose.

Six of nine files now reproduce (the CRLF fix holds). The three that did not were two cache files and
`dataset.jsonl`, and the caches explained the dataset.

### Evidence

* `cache/cgal_retest.jsonl` and `cache/spec_probe.json` are **inputs to a build, not outputs of it** —
  they come from `scripts/v2/cgal_retest.py` and `scripts/v2/spec_probe.py`. A reproduction therefore
  *reads* them, and `build/v2.0.0-repro/cache/` is not cleaned between runs. A pre-fix copy left there
  by the earlier Windows run is inherited silently.
* Their expected hashes (`faaf970d…`, `1a4a348e…`) are exactly the CRLF image of the published bytes,
  which is the signature of a file written before the byte-exact change. Planted locally, the same two
  hashes appear — `9e693290… -> faaf970d…` and `1aeb0127… -> 1a4a348e…` — reproducing the report
  exactly.
* `dataset.jsonl` then follows: perturbing one `volume_mm3` in that planted cache moves
  `validation` in the rows that depend on it (`first difference at line 1` locally, `line 850` for the
  owner — same cause, different rows, because their stale cache had more than line endings in it).
* Nothing regenerates these caches, so "reuse" is the honest description — and the version they were
  reused *from* was nobody's decision.

### Fixed

* **A scratch reproduction seals its cache.** `v2_lib.seed_cache_from_published()` byte-copies every
  published cache file into the reproduction and deletes anything that belongs to no published
  version, printing what it changed. The build now starts with the published cache by construction, so
  the corpus cannot depend on what an earlier local run left behind. (New builds out of `data/` are
  untouched: they inherit a published cache deliberately, which is documented behaviour.)
* **`compare.py` says where each file came from** — `[regenerated by the build]`,
  `[cache in the reproduction (seeded from the published version)]`, `[reused: data/v2.0.0/cache/…]` —
  and, for every mismatch, prints the **first differing line, the fields that moved, and both values**,
  instead of two hashes.
* **`WinError 193` is a rejected candidate, not a crash.** `_run_cli` catches `OSError` (PATH can hold
  a file named `openscad` that is not executable on this OS) and the resolver records it as
  "not executable on this OS". The resolution fixtures are `.cmd` on Windows for the same reason: a
  test fixture that cannot run on the platform under test is not a test. The `\P` docstring is raw.

### Result

Clean reproduction: `G9(i) reproduction: PASS (9 files)`, `ALL GATES: PASS`. With a planted pre-fix
cache (CRLF, one perturbed verdict, one stray file): the build prints

```
reproduction cache re-seeded from the published version:
  cache/cgal_retest.jsonl <- v2.0.0/cache (byte-exact copy)
  cache/spec_probe.json <- v2.0.0/cache (byte-exact copy)
  cache/stale_experiment.json removed (not part of v2.0.0)
```

and `G9(i)` is PASS. Tests: `scripts/v2/tests/test_repro_cache.py` covers replacement, stray removal,
no-op on repeat, no-op outside scratch, first-differing-line reporting, and an end-to-end build whose
cache was corrupted on purpose.


## v2.0.1 blocker round 5 — 2026-12-12. The test runner never received the binary.

`tasks.py eval --openscad "<nightly>" --fixtures` was correct (11/11 REJECT/EMPTY_OBJECT). The same
command's sibling, `tasks.py test`, resolved a *different* toolchain and four assertions failed —
including `test_valid_part_passes` rejecting a cube with `checks=[]`, i.e. nothing measured.

Confirmed mechanism, two parts:

1. **Nothing was forwarded.** `test` ran the unittest subprocess with `BOSL2_DIR` and no `OSCAD_BIN`,
   so the harness resolved on PATH. The eval tests therefore adjudicated with a binary the owner never
   named.
2. **Resolution took the first match, not the best one.** `WINDOWS_CANDIDATES` starts with
   `C:\Program Files\OpenSCAD\openscad.exe` — the 2021.01 install — and that is a *GUI* binary:
   invoked from a console it returns immediately without writing an STL. BOSL2 2.0.791 cannot run
   there either. Either way, every render came back with no geometry, which the harness turned into
   `EMPTY_OBJECT` — a verdict about the model, awarded by the toolchain.

### Fixed

* **`tasks.py test --openscad <path>`** forwards it as `OSCAD_BIN` into both unittest subprocesses,
  exactly like `eval`. The env dump is printed per command, so the forwarding is visible.
* **The resolved renderer is printed before the tests run** (`harness.py --renderer` prints the JSON
  resolution; `test` calls it first). A wrong toolchain is now something you *read*, not something you
  infer from four odd failures.
* **Resolution picks the newest working binary, and says what it skipped.** Every PATH directory is
  scanned (not just `shutil.which`'s first hit), plus `C:\Program Files*\OpenSCAD*\openscad.com|.exe`;
  each candidate gets a **self-test** (render `cube([10,20,30]);`, require facets > 0). Newest version
  wins; at equal versions `openscad.com` (the console wrapper) beats `openscad.exe` (the GUI binary).
  Rejected candidates are listed with the reason.
* **A binary that cannot render never emits a verdict.** Self-test failure makes the renderer
  unusable: `evaluate_one` returns `UNTESTABLE / UNTESTABLE_TOOLING`, never `REJECT`. If nothing is
  usable, `test` prints one line saying the geometry tests will report untestable rather than fail.
* **Library causes are named even when the old toolchain only produced nothing**: `Can't open
  library` / `unknown module` now map to `MISSING_LIBRARY`, not `EMPTY_OBJECT`.

### Tests

`TestResolutionPicksTheNewestWorkingBinary` builds the owner's machine in miniature: a fake 2021
binary that returns without writing an STL (first on PATH) and a fake 2026 binary that renders. It
asserts the newer one wins, that the non-rendering one is refused for verdicts (UNTESTABLE, never
REJECT), and that "nothing usable" says so. `test_tasks` asserts the runner forwards `--openscad` as
`OSCAD_BIN` to the test process and prints the resolution first.


## v2.0.1 blocker round 4 — 2026-12-12. Windows: newline translation, and a draft hijacking the parent.

Two Windows-only failures, and they were two different bugs wearing the same coat.

### A. `G9(i)` reproduction failed on all nine files — diagnosed, not guessed

The owner's report gave nine pairs of hashes. Eight of nine reproduce **exactly** as the
CRLF-transformed bytes of the published files, and the ninth does not:

| file | published | CRLF-simulated | owner's build |
|---|---|---|---|
| `split_train.jsonl` | `a9e0b664…` | `54cb50fb…` | `54cb50fb…` ✓ |
| `split_val.jsonl` | `4a43c7aa…` | `9f26bae5…` | `9f26bae5…` ✓ |
| `split_test_in_domain.jsonl` | `537e66b8…` | `ab4627fb…` | `ab4627fb…` ✓ |
| `split_test_ood.jsonl` | `7881582f…` | `d43d2d3a…` | `d43d2d3a…` ✓ |
| `quarantine.jsonl` | `1dcbe854…` | `96bf27e3…` | `96bf27e3…` ✓ |
| `pending_native.jsonl` | `8fd4d99c…` | `58d601d5…` | `58d601d5…` ✓ |
| `cache/cgal_retest.jsonl` | `9e693290…` | `faaf970d…` | `faaf970d…` ✓ |
| `cache/spec_probe.json` | `1aeb0127…` | `1a4a348e…` | `1a4a348e…` ✓ |
| `dataset.jsonl` | `5cb558ab…` | `8d002e33…` | `7abd6a14…` ✗ |

So: **eight files were CRLF** — `open(path, "w")` and `Path.write_text()` map `\n` to `os.linesep`,
so the same corpus written on Windows is a different file, byte for byte. And **`dataset.jsonl` was
something else**, because reproduction is not broken on every platform: `make v2-reproduce` passes
here, with the published hashes, on unmodified inputs.

Cause of the ninth, found by reproducing the owner's state: `PUBLISHED` is resolved with
`git ls-files data`, which reports the **index**. A staged-but-uncommitted `data/v2.0.1` draft — one
`git add -A` is enough — therefore counted as "published", became the parent of the v2.0.0
reproduction, and its 1,399 native verdicts stamped `geometry_warrant` / `kernel_verdict` /
`native_kernel` into 3,519 reproduced rows. Splits, quarantine and pending are id lists and did not
change; only `dataset.jsonl` did. Reproduced locally before fixing: `PUBLISHED -> data/v2.0.1`.

### Fixed

* **All artefact writes are byte-exact.** `V.write_text_exact()` / `V.write_json()` write UTF-8 bytes;
  `write_jsonl()` builds the text and writes once. Converted every writer in `scripts/v2/`,
  `scripts/eval/`, and pinned `newline="\n"` on the two append-mode logs. A static test
  (`scripts/v2/tests/test_byte_exact.py`) now fails the suite if any writer in `scripts/` uses
  `write_text()` or a text-mode `open()` without `newline=` — this class of bug is invisible on POSIX,
  so it needs a test that does not depend on the platform.
* **`published` means committed at HEAD.** `_published_dir()` and the cache fallback use
  `manifest_status()` (`git cat-file -e HEAD:`), never the index. A staged draft can no longer become
  another version's parent, feed its cache, or leak its verdicts.
* **A reproduction only consumes its own version's inputs.** `native_input_files()` reads the version
  directory and `SELF`; other versions are consulted only for a *new* build, never in scratch
  reproduction mode.
* **`compare.py` names the kind of difference** instead of printing two hashes: "LINE ENDINGS ONLY
  (CRLF vs LF): a writer used text mode", "missing", "line count 3519 vs 3518", "first difference at
  line 1204". Nine opaque hashes cost a round trip; a named cause costs five minutes.

Verified with the owner's exact state staged (a draft `data/v2.0.1` with 236 verdicts and a manifest,
`git add`ed): `PUBLISHED -> data/v2.0.0`, `native_verdicts 0`, `G9(i) reproduction: PASS (9 files)`,
`ALL GATES: PASS`.

### B. The eval harness had no renderer on Windows — and blamed the model for it

Seven of eighteen eval tests failed, all in the same shape: programs that should be
`EMPTY_OBJECT` / `MISSING_LIBRARY` / `DEGENERATE_BBOX` came back `COMPILE_ERROR`, and a valid cube
was rejected with `checks=[]`. The harness called the node/WASM renderer that only ever existed in the
Linux audit sandbox; on Windows it could not run, and the failure was folded into a verdict about the
*program*. (The four that "passed" were passing for the wrong reason: everything failed to compile.)

* **Renderer resolution, same as the native sweep**: `--openscad <path>` / `OSCAD_BIN`, then PATH, then
  the Windows install paths, then the node/WASM build, then nothing. `python scripts/tasks.py eval
  --openscad "<path>"` passes it through.
* **No renderer is `UNTESTABLE_TOOLING`, never `COMPILE_ERROR`.** `classify()` returns
  `UNTESTABLE / UNTESTABLE_TOOLING` before any branch that could blame the model, `evaluate_one`
  reports `checks: []`, and the summary counts untestable rows separately with the rate computed over
  *rendered* parts only (`rate: null` when nothing was rendered). The CLI exits 2 with the reason.
* **Native rendering is the default when available**: `openscad --backend Manifold -o out.stl in.scad`,
  with empty-object detection (`Current top level object is empty` / zero facets) and missing-include
  detection (`Can't open include file`/`library`) so a library gap is named as one.
* **Tests know the difference.** Geometry assertions are skipped when no real renderer exists; a
  separate class asserts the UNTESTABLE behaviour in both directions (a valid part and a broken import
  are both UNTESTABLE, never REJECT); and a plumbing class drives the native path through a stub and
  asserts a stub is recognised as a stub, never as the owner's toolchain. The fixture test now asserts
  the *class* of rejection (never accepted, never blamed on the environment) rather than one exact
  label, which was asserting the toolchain's mood.
* `test_harness.py` opens every file through a context manager (the ResourceWarnings).


## v2.0.1 blocker round 3 — 2026-12-12. The schema the build was validating against never learned the new fields.

The owner's third run built a *correct* corpus — 3,755 rows, 236 native-admitted, `geometry_disputes 0`,
G4 8,191 checks with zero failures — and G1 rejected all of it:

```
main:0000: Additional properties are not allowed ('geometry_warrant', ...)
```

The cause was not the data. `bootstrap_version()` inherited `data/v2.0.0/schema.json` into the draft
and **returned early if that file already existed** — and it did, because the first, verdict-less
attempt had inherited it. That draft schema has no `geometry_warrant`, no `native`, no `backend:
native`, and `additionalProperties: false` forbids all of them. A stale artefact of a failed build was
silently deciding the shape of the successful one. (Same failure shape as the frozen-manifest
deadlock: a leftover file treated as an authority.)

### Fixed

* **Extension is convergent, not conditional.** `bootstrap_version()` now inherits only if the file is
  absent, then always loads it and calls `extend_schema_for_native()`, which is idempotent and reports
  what it changed. A draft schema is repaired rather than trusted.
* **Inheritance only from published versions.** The parent schema is chosen from versions whose
  manifest is committed, so a draft can never become the ancestor of the next version's schema.
* **Build-time schema check.** After extending, the build asserts the fields it is about to write are
  allowed (`geometry_warrant`, `kernel_verdict`, `native_kernel`, `native`, `backend: native`) and
  that `validation.additionalProperties` is still `false`. It exits before writing a corpus that G1
  would reject afterwards.
* **No relaxing of `additionalProperties`.** It stays `false` at row and validation level; every new
  field is declared with a type or closed enum (`geometry_warrant` ∈ {kernel, kernel_native,
  mesh_only}, `evidence` ∈ {neutral, against}, `backend` ∈ {manifold, cgal, native},
  `compile.status` ∈ {COMPILED, TOOLING_CRASH}). A schema `allOf` branch keeps `COMPILED` mandatory
  for every non-native backend, so the gate has two branches instead of a hole.

### The v2.0.1 schema delta (also in docs/DATASET_SCHEMA.md)

```
+ validation.backend                      enum += "native"   (declared backend and compile.cache_parts)
+ validation.compile.status               enum += "TOOLING_CRASH", constrained by allOf:
                                          backend != native -> status MUST be COMPILED
+ validation.native                       the native-CLI verdict the row was admitted on
+ validation.geometry_warrant             enum: kernel | kernel_native | mesh_only
+ validation.kernel_verdict               string | null
+ validation.native_kernel                object | null: evidence (neutral | against),
                                          agrees_with_mesh_admission, kernel_probe, probe_transform
```

`data/v2.0.0/schema.json` and the nine published files are untouched; `make v2-reproduce` still reports
`G9(i) PASS (9 files)`.

### Verified

Reproduced the owner's exact state (draft directory holding the unextended schema, plus a draft
manifest), then ingested stub verdicts and built: schema extended, `G1 PASS rows_validated=3755`,
`G2 PASS native_admitted=236`, `G3 PASS warrant {kernel 1883, kernel_native 236, mesh_only 1636}`,
`G10 PASS`. Tests: `scripts/v2/tests/test_schema_native.py` asserts the unextended schema rejects a
native-admitted row **and** the extended one accepts it, that a corpus of such rows validates, that a
manifold row claiming `TOOLING_CRASH` is still rejected, and that v2.0.0's schema never learns the new
fields.

### For the record

G4 passed 8,191 checks with 0 failures on the owner's real torx STLs: the 236 native-admitted parts
are dimensionally correct, not merely renderable.


## v2.0.1 blocker round 2 — 2026-12-12. The deadlock, the vacuous green light, and a mislabel.

The owner's second local run got further and then hit a wall of my making. Nothing was committed,
`data/v2.0.0` is untouched, and **`data/v2.0.1` has never existed in this repository** — see below.

### FIX 1 — "frozen" meant "a manifest file exists", which deadlocked repair

A failed build leaves `data/v2.0.1/manifest.sha256` on disk. `--ingest` refused to write there
because the manifest existed, so the only path that could repair the version was blocked by the
artefact of the failed attempt:

```
data/v2.0.1/ is frozen (manifest.sha256 exists): bump the version instead of writing verdicts into it
```

Freezing is about **published bytes** — what someone can check out — not about files on disk. There is
now one predicate, `v2_lib.manifest_status()`:

| status | meaning | ingest | build |
|---|---|---|---|
| `absent` | nothing there | writes | writes |
| `scratch` | manifest on disk, **not in the committed tree** | writes, after a loud warning | rebuilds, after a loud warning |
| `published` | manifest **committed at HEAD** | refuses — bump the version | refuses |

It is a `git cat-file -e HEAD:<path>` test, not `ls-files`: a staged-but-uncommitted manifest is
still a scratch build. `python scripts/tasks.py status` now prints `PUBLISHED`, `SCRATCH
(manifest on disk, NOT committed -- rebuildable)` or `unbuilt` per version, so the state is never
ambiguous again. Regression tests: scratch→ingest succeeds with a warning; published→ingest still
refuses; `build → ingest → build` converges over two rounds.

**Why no bump to 2.0.2:** a version number is a claim about published bytes. v2.0.1 was never
committed (`git ls-files data/` lists only `v2.0.0`), so the local directory is a draft. Discarding it
and rebuilding the same number is correct; bumping would advertise a version nobody ever had.

### FIX 2 — "ALL GATES: PASS" over a corpus that used no evidence

`validate.py` reported `G10 SKIP` when a version held no native verdicts, and SKIP does not fail the
run — so a build that had ignored 236 available verdicts printed a green light. G10 now fails in that
state:

```
G10_native_coverage  FAIL  pending_rows=236, native_verdicts=0, covered=0,
  note="BLOCKED: 1 native verdicts covering 1 of 236 pending rows are on disk
        (build/native/native_results.jsonl) but none reached data/v2.0.1/ --
        run: python scripts/tasks.py native-ingest --version 2.0.1"
```

SKIP survives in exactly two honest cases: a **published** version (where the absence is a property
of the artefact) and a **reproduction target** under `build/`, which reproduces published bytes. Both
now print `evidence_on_disk` so the decision is visible rather than implied. Defence in depth at the
build layer: `--accept-native` with pending rows and no native verdicts is a hard error, not a build.

### FIX 3 — warrant gating mislabelled 236 kernel-verified rows

The warrant fields were emitted only once a *program* sweep existed. The 236 torx verdicts are
record-keyed, so with only those ingested, the build wrote no `geometry_warrant` and G3's fallback
labelled every one of them `mesh_only` — reporting less evidence than the dataset actually had, which
is the same class of error as reporting more. Emission is now keyed on *any* native evidence
(`build.emits_warrant`), and `v2.0.0` (no native evidence at all) still emits none, so its reproduction
stays byte-identical.

### Verified

Synthetic 2.0.1 in `data/` (ingested stub verdicts, deleted afterwards): `included 3755`,
`native_coverage {pending_rows 236, covered 236}`, `G1 PASS`, `G2 PASS native_admitted=236`,
`G3 PASS warrant {kernel 1883, kernel_native 236, mesh_only 1636}`, `G10 PASS`, G4 failing only on the
stub's fabricated cube. `make v2-reproduce`: `G9(i) PASS (9 files)`, G10 SKIP (published), all gates
PASS. Tests 18 + 70 OK.


## v2.0.1 blocker round — 2026-12-12. Two bugs fixed, one claim withdrawn. Still no data change.

The owner's local build of v2.0.1 failed, and both failures were mine. Nothing was committed on their
machine; `data/v2.0.0` is untouched and v2.0.1 still does not exist.

### BUG 1 — `native-ingest` published nothing (fixed)

`--ingest` sat *after* the resume check, so a finished sweep took this path:

```
nothing to do: 236 selected, 236 already have a verdict in native_results.jsonl   -> return
```

and returned before publishing. `build.py` then correctly reported `native_coverage: pending_rows
236, native_verdicts 0, covered 0` — so v2.0.1 was v2.0.0 under a new name, with torx still
`PENDING_NATIVE` and G10 SKIP. Ingest is now a pure publish/merge step that runs before the resume
logic, never needs OpenSCAD, **reads the destination back** and fails loudly if it is empty or the
row count does not match what was written. `V2_DATA_ROOT` allows the path to be tested without
touching `data/`. Regression test: `scripts/v2/tests/test_ingest_and_paths.py` runs the exact
scenario (sweep finished → second invocation has nothing to render → `--ingest`) and asserts the
destination file exists with 3 rows, that `build.native_index()` sees them, and that a second,
disjoint sweep merges to 5 rows instead of overwriting.

### BUG 2 — G1 failed on Windows: provenance used backslashes (fixed)

The schema pins `provenance.source_file` to `^versions/.*\.json$`. On Windows,
`str(path.relative_to(REPO))` yields `versions\Current\V.1.5.0\data\dataset-shuffled.json`, so G1
rejected every row. Paths are now normalised to `/` at write time (`v2_lib.posix()`), which is a
**no-op on POSIX** — that is why `make v2-reproduce` still reports `PASS (9 files)` and v2.0.0's bytes
are unchanged. Tests cover the Windows input (`PureWindowsPath`), the schema pattern accepting only the
normalised form, and idempotence.

### FINDING — the PolySet gap is not closable by re-rendering. Claim withdrawn.

Sweep B re-rendered all 1,163 PolySet programs natively: **every one still printed a `PolySet`
census, kernel `POLYSET_UNVERIFIED`, mesh `CLOSED`, admissible 0/1,163.** These are direct polyhedra
(BOSL2 VNF output); OpenSCAD never invokes CGAL or Manifold for them, on any toolchain. So the earlier
sentence "closing the gap is a measurement, not a rewrite" was wrong, and it is withdrawn here:

> **~1,636 of 3,519 rows (46.5 %) rest on the two-sided mesh criterion (`open_edges == 0` + kernel
> verdict where one exists), not on a kernel verdict. That is the honest state of v2.0.1 and it is
> not going to change by running the sweep again.**

`mesh_only` rows are labelled as such, counted separately in G3 and `build_summary.geometry_warrant`,
and never described as kernel-verified. A native `POLYSET_UNVERIFIED` is **neutral** — it is exactly
what the WASM render already said — so it raises no dispute (the previous code would have logged
1,163 false disputes; fixed, and covered by a test).

### Is a forced-wrap probe admissible G3 evidence? Only against a row, never for it.

The way to get a kernel verdict for these programs is to force the kernel path — `render()` (or a
no-op intersection with an oversized cube) around a **verification copy**, because the dataset code
must stay byte-identical. Implemented as `--force-kernel-wrap`, which tags every row
`kernel_probe: "forced_kernel_wrap"`, keeps `program_sha256` of the original and records the
transform.

Rule, enforced in `build.py`:

* a forced-wrap verdict **may disprove** a row — kernel invalid, mesh open, or kernel/mesh disagree
  → `evidence: "against"`, recorded in `build_summary.geometry_disputes`, escalated to the owner;
* it **may never promote** a row: the warrant stays `mesh_only`, because the verdict describes a
  transformed program, not the one in the dataset. Additional evidence can remove a row from the
  corpus; it cannot upgrade the label of the row it did not measure.

Closing the gap *legitimately* would mean changing the dataset's programs (emitting `render()`), which
is a code transform with provenance and prompt-sync consequences — a separate, explicit decision for a
future version, not a measurement tweak and not something to slip into v2.0.1.


## PolySet sweep + Windows entry points — 2026-12-12 (tooling; still no data change)

The torx sweep settled that `WASM_CRASH` was environmental. The second measurement gap from
`docs/EVALUATION.md` §3.3 is bigger and now has a tool: **1,163 of the 2,295 compiled programs
rendered as a raw `PolySet`, i.e. with no kernel verdict at all**, and were admitted on STL closure
alone. At ~0.9 s/program on the owner's hardware that is minutes of work, so it is worth doing before
anything is frozen.

### One pipeline, two sweeps, one version bump

`scripts/native_retest.py` now accepts an arbitrary program list instead of only the pending rows:

```powershell
python scripts/native_retest.py --poly-set-gap --jobs 4 --openscad $osc   # the 1,163
python scripts/native_retest.py --programs my_list.jsonl                  # {"uid": ...} or {"id":..., "code":...}
python scripts/native_retest.py --from-report reports/watertight_recheck.json
```

Program rows are keyed by **uid**, not by record id, because a kernel verdict is a property of the
program while one program can back several records (the FA/EN twins); each row carries `id_kind:
"uid"` and the `record_ids` it covers. `--ingest` **merges** by id into
`data/v<ver>/native_results.jsonl`, so the torx sweep and the PolySet sweep become one version
(v2.0.1), not two.

### Every included row now says how its verdict was earned

`validation.geometry_warrant`, one of:

| value | meaning |
|---|---|
| `kernel` | the WASM render itself printed a kernel verdict (`manifold / NoError`, `Nef polyhedron`) |
| `kernel_native` | WASM printed only a `PolySet` census; the native sweep supplied the verdict |
| `mesh_only` | still a `PolySet` after the native sweep — admitted on STL closure **alone** |

`mesh_only` rows keep the label for the life of the version; they are counted separately in G3
(`warrant: {...}`) and in `build_summary.geometry_warrant`, and they are never described as
kernel-verified. A native verdict that *contradicts* the mesh-only admission does not silently
rewrite the row: it is recorded in `validation.native_kernel.agrees_with_mesh_admission: false`,
counted in `build_summary.geometry_disputes`, and escalated — the row stays included on the evidence
it was admitted on.

On the published v2.0.0 the same split reads **1,883 rows `kernel` · 1,636 `mesh_only`** (47 % of rows
rest on mesh evidence), computed from `audit/compile_results.jsonl` because the frozen schema forbids
the new field. In v2.0.1 the field is real, and the schema that permits it is inherited-and-extended
by `bootstrap_version()` (`backend: native`, `compile.status: TOOLING_CRASH` only on native rows,
`geometry_warrant`, `kernel_verdict`, `native_kernel`).

Two gate fixes fell out of exercising the native path end to end (throwaway 2.0.1 build in
`build/`, since deleted; no `data/` write):

* **G2** demanded `compile.status == "COMPILED"` from every row, which a native-admitted row cannot
  say honestly — its WASM compile *did* crash. G2 now accepts exactly the pair (native verdict
  COMPILED + backend `native` + geometry VALID) and reports `native_admitted`.
* **G10** measured coverage against the *remaining* pending rows, which is vacuously true after a
  full adoption. It now measures against the rows that needed a verdict, recorded in
  `build_summary.native_coverage.pending_ids`.

### Windows entry points (no `make`)

`docs/WINDOWS.md` is the full PowerShell runbook; `scripts/tasks.py` is the runner it uses
(`status`, `native-summarise`, `native-ingest`, `v2 --accept-native`, `reproduce`, `test`, `eval`,
`commit --yes`, each with `--dry-run`). It only calls the same modules the Makefile does, through
`sys.executable`, and sets `VERSION` / `V2_ACCEPT_NATIVE` / `V2_SCRATCH` / `BOSL2_DIR` explicitly.

**Nothing is frozen yet.** `data/v2.0.0` is untouched, no verdict has been ingested, and v2.0.1 does
not exist until the owner runs the two sweeps and the build.


## Owner native sweep — 2026-12-12 (Windows 11, OpenSCAD nightly 2026.12.12). Results not yet ingested.

The owner ran the full torx sweep with `scripts/native_retest.py`:

```
pending  : 235/236 rows   ->  C:\Users\Parsa\openscad\build\native\native_results.jsonl
isolation: pulley-generator.scad did not resolve, so no user library was searched
verdicts : {'COMPILED': 235}      geometry : {'VALID': 235}      admissible : 235/235  (56s total)
openscad : 2026.12.12   binary sha256 2507d65c547314da…   BOSL2 8158a705… (2.0.791)
```

Read carefully, that line means:

* **235/236 pending, then 235/235 rendered.** Both numbers are right: one row already had a verdict
  in the results file (the earlier single-row smoke test), so this run only rendered the remaining
  235 — it did not skip a row. The file should therefore hold **236** rows.
* **`admissible 235/235`** — every row is `COMPILED` with a kernel verdict and a closed mesh. The
  `geometry: {'VALID': 235}` histogram is the *combined* verdict; how many of those are closed-but-
  welded (`mesh_verdict: WELDED_SEAM`) is a separate question and is now printed by `--summarise`.
* **56 s for 235 rows at `--jobs 4`** ≈ 0.86 s/row ≈ the per-row times shown, so the parallelism is
  real and no row silently timed out (`TIMEOUT` would appear in the verdict histogram).
* **The isolation canary passed because the library was renamed away** (`pulley-generator.scad.bak`)
  and restored afterwards — that is the correct precondition for a clean sweep, and it must be
  repeated on the next run (or accepted explicitly with `--allow-user-libraries`, which stamps the
  leak into every row).

Two things are *not* yet done, and neither may be skipped:

1. **Coverage.** A 235-row file published as v2.0.1 would leave one torx row looking like an ordinary
   `PENDING_NATIVE`. New gate **G10_native_coverage** refuses that: every pending row must have a
   verdict, with toolchain identity, a matching BOSL2 pin, and measured geometry when it says
   COMPILED. It is `SKIP` for versions without native verdicts (v2.0.0), so nothing is claimed that
   was not measured. `native_retest.py --summarise <file>` prints the same report *before* anything
   is published, and `--ingest` refuses an incomplete sweep.
2. **Ingestion.** The results file lives on the owner's machine; it is not in this repository yet, so
   this changelog records the transcript, not the verdicts. Nothing below changes `data/v2.0.0`,
   which is still frozen with 3,519 rows.

The v2.0.1 plan, in order, once the file is here: `--summarise` (expect 236/236, no problems) →
`--ingest 2.0.1` → build with `V2_ACCEPT_NATIVE=1` (the owner's sign-off, because every one of these
rows is by definition a WASM-crash/native-pass disagreement and the default disposition is
`DIVERGENT_BACKEND`, i.e. escalate) → gates → new manifest. Two things the owner is accepting when
that build runs: torx rows enter as `backend: "native"`, and the corpus then carries **two**
toolchains (2025.01.19 WASM for 3,283 rows, 2026.12.12 native for ~236), each recorded per row.


## Owner smoke test — 2026-12-12 (Windows 11, OpenSCAD nightly 2026.12.12). No data change.

The owner ran a single torx row natively, on his own machine, with his own OpenSCAD. Four measured
facts came back, and three of them change what this project can claim. `data/v2.0.0` is untouched:
each one is evidence for v2.0.1, recorded here with the artefact that backs it.

### 1. Torx is not broken — the WASM build was

`main:0009` rendered in **0.076 s**: `manifold / NoError / Genus 0 / Vertices 1085 / Facets 2166`.
The 354 WASM attempts that crashed (audit/torx_probe.json) were a property of the evaluator, not of
the programs, which is exactly why those 236 rows sit in `pending_native.jsonl` instead of in
`quarantine.jsonl`. The full 236-row native sweep is now unblocked.

New tooling, because a sweep has to run on the machine that owns a native binary:
`scripts/native_retest.py` (`make native-smoke`, `make native`). It is cross-platform and
Windows-first — no WSL, no AppImage, `--openscad "C:/Program Files/OpenSCAD/openscad.exe"` — and it
carries, per row: OpenSCAD version string, executable path and **sha256 of the executable itself**,
BOSL2 commit `8158a705…` (2.0.791), backend and flags, the WASM reference it is compared against,
host OS/python, and both a kernel and a mesh verdict. `TIMEOUT`, `CRASHED`, `COMPILE_ERROR`,
`NO_OUTPUT` and `COMPILED` are five distinct outcomes — a hang is not a crash and a crash is not a
defect. It writes `build/native/` only and refuses to write anywhere under `data/`; `--ingest
<version>` is the one door in, and it refuses a frozen version.

### 2. `is_watertight` is not a safe criterion (G3)

The same row exposed a measurement defect: the STL and the OFF export both load as 1061 v / 2166 f,
`is_watertight=False`, euler 26, **open_edges=0**, nonmanifold_edges=24, while CGAL keeps 1085
vertices and reports manifold. Twenty-four coincident-but-distinct vertices are welded on export, so
24 edges end up shared by >2 faces. A closed mesh with non-manifold edges is a valid solid touching
itself tangentially; `is_watertight` demands exactly-two-faces-per-edge and says no.

G3 now requires two agreeing verdicts and records both (`scripts/v2/mesh_verdict.py`, gate text in
`docs/EVALUATION.md` §3): kernel verdict (what the backend printed) + mesh closure (`open_edges`).
`KERNEL_OK_WELDED_SEAM` is admissible and labelled; `MESH_KERNEL_DISAGREE` (kernel valid, export
open) escalates. Both findings are regression fixtures:
`scripts/v2/tests/test_mesh_verdict.py` rebuilds the welded signature from two boxes sharing an edge
and asserts that the old rule would have failed it and the new one does not.

**Re-measurement of the affected population** (`make recheck-geometry` →
`reports/watertight_recheck.json`, all 78 programs re-rendered on the pinned toolchain): 77 carry a
`manifold / NoError` kernel verdict, 1 is a raw PolySet, **0 have a real hole** (`open_edges > 0`),
77 are `WELDED_SEAM`. The 4 that even CGAL called non-watertight are closed too (1–4 non-manifold
edges). Conclusion: v2.0.0's `backend: "cgal"` for 176 rows was a reaction to an export artefact,
not to a geometry defect. Undoing it is a v2.0.1 decision — `data/v2.0.0` keeps its bytes.

### 3. A PolySet render has no kernel verdict — silence must not be a PASS

`main:0064` (Gear) exports as `3D object (PolySet)`, `Convex: no`, `Triangles: 4120`, CGAL cache
empty: a direct `polyhedron()` bypasses the kernel, so there is no topology verdict at all, only a
census. Rows like that are now `POLYSET_UNVERIFIED` / `POLYSET_OPEN` and never PASS.

This is not a corner case. Across the 2,295 compiled programs in the audit, **1,163 produced a
PolySet** — i.e. half the corpus was admitted on mesh evidence alone (1,162 of them watertight, and
they are the ones the frozen dataset calls `backend: "manifold"` without a kernel verdict). Fixture:
`test_mesh_verdict.TestPolySetIsNeverAPass`, built from the verbatim census text the owner captured.

### 4. Pulley: provenance located, licence still missing — quarantine stands, now evidenced

The owner has the file: `C:\Users\Parsa\Documents\OpenSCAD\libraries\pulley-generator.scad`,
and it renders locally (`pulley3DP("MXL", 80, 10, 6)` → `manifold / NoError / Genus 3 / Vertices
5451 / Facets 10910`). Its header:

    // Parametric Pulley with multiple belt profiles
    // by droftarts January 2012
    // by isc August 2021
    // Based on pulleys by: thing:11256 by me! / prusajr/PrusaMendel by Josef Prusa /
    // thing:3104 by GilesBathgate / thing:2079 by nophead

That file is byte-identical to `IanSC/openscad.pulley-generator` (27,125 bytes, the size the audit
recorded; GitHub reports `license: null` for the repo, and the repo description calls it a generic
version of thing:16627 — while the file itself credits thing:11256). A licence search of the file
for `licen[cs]e|copyright|GPL|MIT|BSD|Creative|CC-BY` returns **nothing but credit URLs**
(`reports/pulley_provenance.json`).

So `LICENSE_UNVERIFIED` for the 313 rows stands, and it is now evidenced rather than assumed: no
licence in the file, no licence on the fork, and the Thingiverse ancestors' terms unverifiable. Do
not vendor it, do not ship the rows; the BOSL2 rewrite in `ROADMAP.md` item 1 remains the way in.

**Reproducibility hazard recorded:** those local renders succeed only because a *user library
directory* is on OpenSCAD's search path. `scripts/native_retest.py` runs an isolation canary
(`include <pulley-generator.scad>`, a library deliberately not vendored) and refuses to sweep if it
resolves, recording `isolation.user_library_leak` and any out-of-repo absolute path per row. A
verdict that depends on a file outside this repository is not a verdict.

### What this does **not** change

`data/v2.0.0` (3,519 rows, 9 manifest entries) is byte-identical; `make v2-reproduce` still prints
`PASS (9 files)`. Every finding above is either a tool, a test, a report, or a note in a doc. The
three dataset-level consequences — un-doing the CGAL split, deciding what to do about 1,163
PolySet-only rows, and reintegrating 236 torx rows once the sweep is in — all require a **v2.0.1**,
in that order, after the native results exist.


## Versioning policy (enforced in code)

`data/v<X.Y.Z>/` is **immutable the moment its `manifest.sha256` is committed**.  This is not a
convention: `scripts/v2/v2_lib.py::guard_frozen()` refuses to run `build.py`, `split.py`,
`validate.py`, `cgal_retest.py` or `backfill_cgal.py` when the version's `manifest.sha256` exists, so

```bash
make v2                      # -> "REFUSING TO WRITE: data/v2.0.0/ is frozen ..."
make v2 VERSION=2.0.1        # -> a NEW version directory, new manifest, new hashes
make v2-reproduce            # -> rebuilds into build/v2.0.0-repro/ and diffs the manifest
```

* **Never mutate a published version.**  Not for a bug fix, not for a doc tweak, not for a re-run.
  A correction is a new version with a new manifest and an entry in this file.
* **Torx reintegration produces v2.0.1.**  When the native verdicts arrive
  (`data/v2.0.0/native_results.jsonl`), rebuilding is `make v2 VERSION=2.0.1`; the 236 pending rows
  either enter the dataset (native PASS) or move to `quarantine.jsonl` with a reason code (native
  FAIL), and the *published* v2.0.0 keeps its 3,519 rows and its hashes forever.
  A v2.0.1 that changes no row is not written — the guard makes this an explicit decision, not an
  accident.
* The only mutation a frozen version tolerates is a **new file that is not in the manifest** (e.g.
  the `native_results.jsonl` that a CI run drops in).  Adding one to the manifest requires a
  version bump by definition.
* `make v2-reproduce` (gate G9(i)) must print `PASS (9 files)` before any version is called
  reproducible; it compares the rebuilt scratch directory against the committed manifest.


Exact deltas only. Every number here is produced by `make v2`; none is estimated.

---


## Closure round — 2026-12-12 (documentation + tooling; **no data change**, v2.0.0 untouched)

### Reconciliation: 27 duplicate candidates, 26 `DEFECT_DUPLICATE` rows

The newnut source has 49 rows in 22 groups, i.e. 27 rows are nominal duplicates.  The quarantine
holds **26** `DEFECT_DUPLICATE` rows plus 7 `DEFECT_UNSUPPORTED_SPEC` rows (33 newnut rows in
total).  The missing 27th duplicate is **`newnut:0012`**:

* `newnut:0012` is a duplicate of `newnut:0004`, the *kept* row of its group.
* `newnut:0004` carries `DEFECT_UNSUPPORTED_SPEC` (a square M12 nut 2 mm thick — no honest edit of
  the source makes it a supported spec under the pinned BOSL2).

So the group is unsupported, and `newnut:0012` is filed under the reason that explains its group's
first real failure rather than being counted twice.

**Reason-precedence rule** (applied uniformly, and the reason the arithmetic closes):

> A row gets exactly one reason: the one for its **first real failure**, in the order
> `LICENSE_UNVERIFIED` → `DEFECT_*` (compile, geometry, semantic, unsupported spec) →
> `DEFECT_DUPLICATE` → `PENDING_NATIVE`.
> Duplication is a property *relative to a kept twin*; when the twin the row duplicates is itself
> excluded, the duplicate inherits the twin's defect class and is not double-counted.  A row is
> never listed under two reasons, and `sum(reason counts) == excluded rows` is asserted by
> `make audit`.

Consequence: "27 duplicates" is the raw pairwise count, "26 `DEFECT_DUPLICATE`" is the disposition
count, and the difference is explained by one row, not rounded away.

### Native verdicts: pin, divergence, and what is *not* a quarantine

`scripts/native_retest.sh` + `.github/workflows/native-compile.yml` produce
`native_results.jsonl`.  Each row carries its own toolchain identity — OpenSCAD version, build file
name and sha256, BOSL2 commit `8158a705…` (2.0.791), backend flag, render flags, and the WASM
reference it is compared against.  `build.py::native_index()` **ignores** any row missing that
metadata or carrying a different BOSL2 pin: an unpinned verdict cannot be compared with a pinned
one, so it is not a verdict.

* native PASS + WASM PASS → row included (`include_native` if WASM alone could not decide).
* native FAIL → `quarantine.jsonl` with a reason code.  This is the *only* route by which a torx
  row may be called broken; the WASM crash is `UNTESTABLE_TOOLING`, never a defect.
* native ≠ WASM → **`DIVERGENT_BACKEND`**, written to `native_divergent.jsonl` with *both* verdicts
  and **escalated to the owner**.  It is never auto-quarantined: a disagreement is evidence about
  the toolchain, not about the program, and it is not our call to resolve it silently.
* Promotion of native passes needs `V2_ACCEPT_NATIVE=1` (owner switch).  Default is to escalate.

Toolchain caveat, recorded so it cannot be discovered later: there is **no official 2025.01
AppImage** (2025.01.19 exists only as the WASM snapshot; the release list is 2026.11-RC0, 2021.01,
2019.05, …).  The workflow therefore pins the newest official AppImage by digest and records it as
a *different* toolchain; `apt`'s 2021.01 is rejected as an unusable substitute.  Native verdicts are
cross-version by construction until a 2025.01.x native build exists, and they are labelled so.


### Three code-level findings from enforcing the freeze (all fixed here, no data change)

**1. `make eval` used to rewrite a frozen directory.**  The harness wrote
`data/v2.0.0/eval_report_*.json` unconditionally, and those reports embed `wall_ms` and the
`Total rendering time: 0:00:00.143` line from OpenSCAD's stderr — i.e. a frozen, committed artifact
contained the clock.  Running `make eval` therefore produced a dirty tree on every machine, and no
one could tell a real corpus change from a faster CPU.  Fixed both ways: the harness now canonicalises
its reports (drops `wall_ms`, replaces the render-time line with `<elapsed>`) and, when the version is
frozen (`V.is_frozen()`: manifest committed), writes reports to `build/eval/v<VER>/` instead of the
published directory.  `make eval` now leaves `git status` clean: 120/120 gold PASS, 11/11 fixtures
rejected, identical verdicts.  The v2.0.0 reports keep their `wall_ms` values — they are frozen, and
that is the point of a version bump; the canonical form starts with v2.0.1.

**2. Version 2.0.1 could not inherit anything from 2.0.0.**  `V.PUBLISHED` was
`data/v<VERSION>`, so a bump looked for its inputs (schema, cgAL cache, native verdicts) in a
directory that did not exist yet, and the freeze guard would have read the *new* manifest.  Split into
`SELF` (this version's directory) and `PUBLISHED` (newest `data/v*/` whose manifest is **committed** —
an uncommitted half-built version never counts).  `bootstrap_version()` now inherits the schema of the
newest published version, so a bump cannot silently fork it, and refuses to run when there is nothing
to inherit.

The native path was exercised end to end on a throwaway `VERSION=2.0.1` build with three synthetic
verdicts and one deliberately mis-pinned row (all deleted afterwards; v2.0.0 untouched):

| synthetic native verdict | disposition |
|---|---|
| `COMPILED` + `VALID` + measured geometry | included, `backend: native`, `validation.native` populated |
| `COMPILED` but **no** STL measurements | `DIVERGENT_BACKEND` — a row whose prompt cannot be checked is not admissible |
| `FAILED` | `DIVERGENT_BACKEND` by default; quarantine only under `V2_ACCEPT_NATIVE=1` |
| wrong `bosl2_commit` | ignored (`native_results: 1 rows ignored`) |

**3. The CGAL cache producers ignored `VERSION` and wrote timings into a committed artifact.**
`scripts/v2/cgal_retest.py` and `backfill_cgal.py` hard-coded `data/v2.0.0/cache/`, so a
`VERSION=2.0.1` build would have warmed the frozen v2.0.0 cache, and `cgal_retest.jsonl` (a manifest
entry) recorded `wall_ms`, which is exactly what makes a "reproducible" cache not reproducible the
moment a row is re-rendered.  Both now resolve the path through `V.CACHE`, call `V.guard_frozen()`
before doing any work (so `make v2` fails at the first step, not after re-rendering), seed a scratch
build from the published cache instead of re-rendering 78 programs, and no longer store `wall_ms`.
`make v2-reproduce` still reports `PASS (9 files)`; the committed v2.0.0 cache is untouched.

The fabricated geometry (`[10,10,5]`, 300 mm³) was then rejected by **G4** (`param_checks FAIL` on
exactly that row) — the analytic gate doing its job, and the reason `scripts/native_retest.sh` now
refuses to emit a `COMPILED` row without a trimesh measurement of the STL.  Two schema gaps surfaced
the same way and are handled in `bootstrap_version()`: `validation.backend` and
`validation.compile.cache_parts.backend` need the third value `native`, and `compile.status` needs
`TOOLING_CRASH` — but only on `backend: native` rows, re-imposed as `const: COMPILED` for every other
row by an `allOf` branch so the gate is not weakened.  All of this is a **schema change**, so it is
printed by the build and belongs in the v2.0.1 entry, not in this one.

## v2.0.0 — 2026-12-12

**Inputs:** `versions/Current/V.1.5.0/data/dataset-shuffled.json` (3,465),
`helical-dataset.json` (435), `new-nut-dataset.json` (210) → **4,110 rows**.
`versions/`, `hospital/`, `data/` (pre-existing), `notes/`, `pythons/` were not touched.

### Audit corrections carried into the data

* **The v1.3 cure report claimed zero remaining broken gears and screws. That claim is false.**
  The audit found **4 `BROKEN_COMPILE` screw rows in the cured main dataset**
  (`main:1140`, `main:1670`, `main:1686`, `main:3387` — all "M2 cheese head with phillips drive",
  which the pinned BOSL2 cannot build: it returns an empty object). The **7 broken new-nut rows**
  (`newnut:0004`, `0012`, `0130`, `0171`, `0182`, `0207`, `0208`) are **new**, not a regression.
  Those 4 screw rows are the **first entries in the v2.0.0 defect list** and are quarantined with
  `DEFECT_UNSUPPORTED_SPEC`.
* The cure's duplicate accounting is 13 removed / **4** produced by normalisation (not 6).
* "28 thin-rim gears within one module" should read **within two modules** (8 within one).

### Included / excluded

| | v1.5.0 (input) | v2.0.0 (included) | delta |
|---|---|---|---|
| rows | 4,110 | **3,519** | −591 |
| unique programs | 2,581 | 2,290 | −291 |
| Gear | 1,369 | 1,369 | 0 |
| Screw | 1,184 | 944 | −240 |
| Nut | 469 | 436 | −33 |
| Boolean/Hole | 406 | 402 | −4 |
| Pulley | 313 | 0 | −313 |
| Prim-Cylinder | 156 | 156 | 0 |
| Prim-Cube | 149 | 149 | 0 |
| Extrude | 42 | 41 | −1 |
| Prim-Sphere | 20 | 20 | 0 |
| Screw+Nut | 2 | 2 | 0 |

Exclusions, by reason (**591 = 355 quarantine + 236 pending**):

| reason | rows | detail |
|---|---|---|
| `LICENSE_UNVERIFIED` | 313 | pulley; `pulley-generator.scad` has no licence in any upstream fork (owner decision (a): quarantine, do not vendor) |
| `PENDING_NATIVE` | 236 | torx; WASM crash, native verdict pending (owner decision (d)) — **not** labelled broken |
| `DEFECT_DUPLICATE` | 26 | new-nut: 22 code groups / 49 rows collapsed to one row per program (27 duplicates; one of them is itself an unsupported-spec row, so 26 here and 1 there) |
| `DEFECT_UNSUPPORTED_SPEC` | 11 | 4 main screw rows (above) + 7 new-nut rows whose prompts ask for parts BOSL2 cannot build |
| `DEFECT_GEOMETRY` | 4 | non-watertight under **both** backends |
| `DEFECT_SEMANTIC` | 1 | `main:2014`: the boolean removes nothing (measured volume == bbox volume) |

### Geometry triage of the audit's 180 `GEOMETRY_SUSPECT` rows (owner request: categorise first)

| category | rows | action |
|---|---|---|
| `ENVIRONMENT_LIMITATION` | 176 | Manifold mesh not watertight, **CGAL mesh is a valid solid** → included with `backend: "cgal"` |
| `DEFECT_GEOMETRY` | 4 | invalid under both backends → quarantined |
| `FIXABLE_DIMENSION_ERROR` | 0 | — |
| `FIXABLE_PARAM_MISMATCH` | 0 | — |

The 78 non-watertight programs were all re-rendered with CGAL (not sampled): **74 became valid**.
Full table: `data/v2.0.0/geometry_triage.json`.

### Code or prompt edits applied

**None.** No defensible repair existed that would not change the task itself: an M2 cheese-head
cannot take a phillips drive in BOSL2 at any parameter, and a square M12 nut 2 mm thick has no
standard entry. Those rows are quarantined with a reason instead of being rewritten.
`transform_log.jsonl` records `fixes_applied: 0` and the per-row outcome.

### Splits (new)

`train 2,836 / val 346 / test_in_domain 235 / test_ood 102` — group-aware, twins atomic, OOD
skeletons disjoint, frozen in `manifest.sha256`. The audit measured a faithful random 80/10/10 split
to leak 69.7 % exact programs and 68.3 % twins into train; the new split measures **0 / 0**.

### Harness

* String matching demoted to a smoke test; verdicts now come from compile → geometry → analytic
  parameter checks → BOSL2 domain lint.
* New rejections: `EMPTY_OBJECT` (the v1.3 blind spot), `DEGENERATE_BBOX`, `ZERO_VOLUME`,
  `MISSING_LIBRARY`, `TOOLCHAIN_CRASH`, `NO_GEOMETRY`, `OUT_OF_SCALE`, `CHECK_FAILED`.
* 11 defect programs are regression fixtures (`make test`: 18 tests, all passing).
* `Modelfile.chat` recreated: temperature 0, single user turn, no baked SYSTEM line, and
  regression-tested.

### Known, unfixed, carried forward

1. 4 twin pairs with FA-only numbers (`main:0194`, `main:2245`, `main:0775`, `main:2749` and their
   EN twins) — prompt sync would change the task, so it is a roadmap item, not a silent edit.
2. `Screw+Gear` = 65.8 % of included rows; class weights published, macro-averaging required.
3. Pulley (313) and torx (236) still absent — roadmap items 1 and 2.
4. `data/v2.0.0/manifest.sha256` covers the 9 data products but **not** `schema.json` (it is
   hashed by git, not by the manifest).  Adding it changes the manifest, so it is a v2.0.1 item —
   recorded here rather than retrofitted.
5. Native OpenSCAD remains unavailable in the build environment; the torx verdict depends on
   `.github/workflows/native-compile.yml` (now pinned to a digest-verified AppImage — see the
   closure-round note above; there is no 2025.01 native build, so those verdicts are cross-version
   by construction and labelled as such).
