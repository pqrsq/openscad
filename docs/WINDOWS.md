# Running the whole flow on Windows (no `make`, no WSL)

`make` is not installed on the owner's machine, and the Makefile assumes a POSIX venv. Everything
below is a single `python` command, run from the repository root
(`C:\Users\<you>\openscad`). `scripts/tasks.py` is a thin runner over the same modules the Makefile
calls, so both paths do exactly the same work; `--dry-run` prints what it will run.

## 0. Once per clone

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python scripts/tasks.py status
```

`status` prints the versions under `data\`, which one is frozen, whether any native results exist and
whether the tree is clean. If `Activate.ps1` is blocked, run
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` first, or just call
`.\.venv\Scripts\python.exe scripts\tasks.py status` throughout.

## 1. Isolate the machine before any sweep

OpenSCAD always searches the user library directory. `pulley-generator.scad` lives there, and a
sweep that silently picks it up produces verdicts nobody else can reproduce. Rename it away:

```powershell
Rename-Item "$env:USERPROFILE\Documents\OpenSCAD\libraries\pulley-generator.scad" "pulley-generator.scad.bak"
```

`scripts/native_retest.py` refuses to sweep if its canary resolves. Restore it when you are done:

```powershell
Rename-Item "$env:USERPROFILE\Documents\OpenSCAD\libraries\pulley-generator.scad.bak" "pulley-generator.scad"
```

## 2. Sweep A — the 236 torx rows (already done, keep for a re-run)

```powershell
$osc = "C:\Program Files\OpenSCAD (Nightly)\openscad.com"

# which binary will be used?  prints path + version + a one-cube self-test
python scripts/eval/harness.py --renderer --openscad $osc
python scripts/native_retest.py --jobs 4 --openscad $osc
# -> build\native\native_results.jsonl   (236 rows, keyed by record id)
```

## 3. Sweep B — the PolySet gap (the 1,163 programs with no kernel verdict)

```powershell
python scripts/native_retest.py --poly-set-gap --jobs 4 --openscad $osc
# -> build\native\program_results.jsonl  (one row per program uid, keyed by uid)
```

`--poly-set-gap` takes the programs whose WASM render printed only a `PolySet` census
(`audit/compile_results.jsonl`) — those rows were admitted on STL closure alone. Any other list works
too: `--programs my_list.jsonl` (`{"uid": ...}` or `{"id": ..., "code": ...}` per line) or
`--from-report reports/watertight_recheck.json`. At ~0.9 s/program on real hardware this is minutes.

## 3b. Optional — a probe that can *disprove* a PolySet row

Sweep B comes back `POLYSET_UNVERIFIED` for every one of the 1,163 (they are direct polyhedra:
OpenSCAD never runs CGAL/Manifold on them). If you want to know whether any of them is actually a bad
solid, force the kernel path on a verification copy:

```powershell
python scripts/native_retest.py --poly-set-gap --force-kernel-wrap --jobs 4 --openscad $osc `
    --out build\native\program_probe.jsonl
```

Every row is tagged `kernel_probe: "forced_kernel_wrap"` and keeps the original `program_sha256`.
`build.py` only ever uses such a verdict as **evidence against** a row (it lands in
`build_summary.geometry_disputes`); it never upgrades a row's `geometry_warrant` from `mesh_only`,
because the verdict describes a transformed program. The dataset code is never modified.

## 3c. If a build is left half-done

A failed build leaves `data\v2.0.1\` behind with a manifest in it. That directory is a **draft**: it
is not in git until you commit it, and until then it can be rebuilt.

```powershell
git status --short             # data\v2.0.1\ should appear as ?? (untracked)
git ls-files data/v2.0.1       # must print nothing -- nothing is committed
python scripts/tasks.py status # v2.0.1  SCRATCH (manifest on disk, NOT committed -- rebuildable)
```

Ingest and rebuild straight over it. The warning is expected and harmless; the next build regenerates
the manifest:

```powershell
python scripts/tasks.py native-ingest --version 2.0.1
python scripts/tasks.py status                          # 1399 rows
python scripts/tasks.py v2 --version 2.0.1 --accept-native
```

If you would rather start clean, `Remove-Item -Recurse -Force data\v2.0.1` is safe **only** while
`git ls-files data/v2.0.1` prints nothing. Do not bump the number to "get past" a draft: 2.0.2 would
claim a version that never existed.

## 3d. Line endings and the cache

`.gitattributes` keeps `data/` and `audit/` unconverted, and a reproduction always seeds its cache
from the **committed** bytes (`git cat-file blob HEAD:…`), never from the checkout. If you see
`committed blob (the working tree is CRLF: git autocrlf)` in the seeding lines, that is the checkout
being corrected, not an error.

## 3e. If `G9(i)` fails on a cache file

`cache/cgal_retest.jsonl` and `cache/spec_probe.json` are inputs: a reproduction reads them rather
than regenerating them. A leftover copy in `build\v2.0.0-repro\cache\` from an earlier run is now
replaced byte-for-byte from the published version at the start of every reproduction, and `compare.py`
prints where each file came from plus the first differing line. If you still see a `DIFF`, the source
column tells you whether the file was regenerated or reused.

## 4. Check coverage *before* publishing

```powershell
python scripts/native_retest.py --summarise build\native\native_results.jsonl
python scripts/native_retest.py --poly-set-gap --summarise build\native\program_results.jsonl
```

Each prints a coverage report and writes `<results>.summary.json`. It must say `complete: true` with
`problems: []`: every expected row covered, no duplicates, the vendored BOSL2 pin on every row,
toolchain identity present, measured geometry on every COMPILED row. It also prints the
**mesh** histogram — `WELDED_SEAM` rows are closed-but-not-2-manifold, i.e. admissible, and the count
is what a plain `VALID` hides.

## 5. Publish both sweeps into ONE version

```powershell
python scripts/tasks.py native-ingest --version 2.0.1
```

Ingests `native_results.jsonl` and `program_results.jsonl` into
`data\v2.0.1\native_results.jsonl`, merging by id (so torx and the PolySet gap land in one version
bump). It refuses an incomplete sweep, and refuses a version whose manifest is already committed.

Check it actually landed before building — this is the step that silently did nothing once:

```powershell
python scripts/tasks.py status
#  -> data\v2.0.1\native_results.jsonl  1399 rows   (236 torx + 1163 programs)
```

## 6. Build v2.0.1 and run the gates

```powershell
python scripts/tasks.py v2 --version 2.0.1 --accept-native
```

**Do not publish v2.0.1 until G1 passes and `native_coverage.covered == 236`.**

`--accept-native` is the owner sign-off that admits rows the WASM build could not compile: without it
those rows escalate as `DIVERGENT_BACKEND` and nothing is admitted. The runner runs `build.py`,
`split.py`, `validate.py`, then prints the gate table. Preview it with `--dry-run`.

What the gates should say, and what to do if they do not:

| gate | expected | if it fails |
|---|---|---|
| G1 schema | PASS — the inherited schema gains `validation.geometry_warrant`, `validation.kernel_verdict`, `validation.native_kernel`, `backend: native` and `compile.status: TOOLING_CRASH` (only for native rows) | read the error path; it names the row and the keyword |
| G2 compile | PASS, with `native_admitted` = number of native rows | a native row without a `COMPILED` native verdict is not admissible |
| G3 geometry | PASS, `warrant` = `{kernel, kernel_native, mesh_only}` | `mesh_only` is not a failure; it is the honest label for programs that stay PolySet |
| G4 param checks | PASS | **first thing to look at**: the analytic checks disagree with the rendered part. Report the ids; do not paper over them |
| G10 native coverage | PASS, `covered` = `pending_rows` = 236, `native_verdicts` = 1399. **FAIL/BLOCKED** means verdicts exist on disk but were never ingested — run `native-ingest` | a partial sweeps must not be published (`--allow-partial` exists for a deliberate exception) |

## 6b. Build v2.0.2 (the manifest fix) and, if you want byte-identity, do it here

```powershell
python scripts/tasks.py v2 --version 2.0.2 --accept-native
python scripts/v2/manifest_audit.py            # expect: v2.0.2 PASS — 10 entries
```

v2.0.2 is a *publication-structure* fix: the manifest now names every file the build reads, including
`native_results.jsonl` (without it the build silently drops the 236 torx rows and produces 3,519 rows
instead of 3,755). Ten entries, all present.

Built on Linux, everything matches v2.0.1 byte for byte **except** three rows' `volume_prism`
expectation, 1 ULP each (`sin` differs between glibc and MSVCRT — the same class v2.0.1 documents).
Building on this machine instead restores `dataset.jsonl` to `03b25ca1…`; on Linux it is `3f64746b…`.
Both are correct on every gate; the difference is the platform, and `build_summary.json → build_host`
records which one produced the bytes.

## 6c. Measure the torx rows natively in the hybrid ceiling

The assembler's own torx programs crash the local WASM build exactly as their gold code does, so the
ceiling test measures every other family locally and leaves those 236 rows as `RENDER_FAIL` *plus* an
`unrendered_equivalent` count (the emitted program is the gold program, argument for argument).

To turn that identity argument into a measurement, run the export on the machine that has a native
OpenSCAD:

```powershell
$osc = "C:\Program Files\OpenSCAD (Nightly)\openscad.com"
python prototypes/assembler/ceiling.py --export-unrendered build\assembler\unrendered.jsonl
python scripts/native_retest.py --programs build\assembler\unrendered.jsonl --jobs 4 --openscad $osc --out build\native\ceiling_programs.jsonl
python prototypes/assembler/ceiling.py --resume --native-results build\native\ceiling_programs.jsonl
```

The last command re-judges those rows from the native geometry (`.stl` measurement, not the WASM
renderer), marks their `render.toolchain` as `native`, and rewrites `summary.json`. Every other row is
unchanged: `--resume` reuses the renders and the cached measurements.

Two things to know before you spend your morning on it:

* **The seam is tested; the numbers are not.** `prototypes/assembler/tests/test_ceiling_native_seam.py`
  asserts the whole contract offline — that `--export-unrendered` writes
  `{"id": "asm_<spec_key>", "id_kind": "uid", "code": …}`, that `native_retest.py --programs` keeps
  that id and that inline code (so the sweep cannot pick up a different program), and that
  `--native-results` keys by the same id and judges a native row with the *same* tolerances, dropping
  `CRASHED`/`TIMEOUT`/geometry-less rows rather than counting them as matches. What is *not* tested
  is that your binary produces those numbers.
* **~98.7 % is arithmetic, not a measurement.** 2,711 matched + 236 equivalence = 2,947/2,985. It is
  what the ceiling becomes **if** all 236 native renders reproduce gold; the reportable number is
  whatever the third command prints. Do not paste the expected one.
* Run the three commands unchanged in the same shell; `--export-unrendered` is written from the
  render pass, so it must run *after* a `--resume` that has already tried the local renderer.

## 7. Prove v2.0.0 is untouched

```powershell
python scripts/tasks.py reproduce --version 2.0.0
```

Rebuilds v2.0.0 into `build\v2.0.0-repro\` and diffs the manifest. Expect
`G9(i) reproduction: PASS (9 files)` and `git status` still clean under `data\`.

**Reproducing v2.0.1 or v2.0.2 needs `--accept-native`**, because those versions adopted the 236 torx
rows and adoption is an explicit sign-off, never automatic:

```powershell
python scripts/tasks.py reproduce --version 2.0.2 --accept-native
```

Without it the reproduction comes out with 3,519 rows instead of 3,755 — the 236 torx rows are held
back as `PENDING_NATIVE` and the manifest will not match. That is the switch doing its job, but it
makes "reproduce" mean "reproduce, having accepted the same evidence". With it, v2.0.2 reproduces
10 of 10 files byte-identical (verified from a clean clone on Linux).

## 8. Tests, then commit

```powershell
python scripts/tasks.py test --openscad $osc   # forwards OSCAD_BIN; prints the resolved binary first

# the eval harness needs a renderer: it is the same binary the sweep uses
python scripts/tasks.py eval --openscad $osc --fixtures
python scripts/tasks.py eval --openscad $osc --gold
git status --short
python scripts/tasks.py commit --message "v2.0.1: ..." --yes
git push origin arena/5ee4e2f1-openscad
```

`commit --yes` stages everything (`git add -A`); that is why it needs the flag and prints the diffstat
first. Restore the pulley library (step 1) either way.

## 9. Baselines B0/B1 (no training) — smoke first, scope second

The baseline runner answers one question: *does a stock model already clear the pre-registered bar,
or is fine-tuning justified?* It never trains anything. It refuses to run at all if the corpus on
disk is not the corpus the manifest describes, if any prompt could have seen a test row, or if the
runtime lock has drifted.

### 9.1 One-time model setup

```powershell
ollama --version                                  # needs >= 0.5 for options.seed on /api/chat
ollama pull qwen2.5:7b-instruct-q4_K_M            # ~4.7 GB of weights
ollama list                                       # keep the IMAGE ID: that digest goes into every case
```

There is a reason the digest matters: a tag can be re-pointed, a digest cannot. Every case record
carries `model.tag`, `model.digest`, `model.quantization` and `ollama_version`.

| laptop class | what happens | rough speed |
|---|---|---|
| 6 GB GPU (RTX 3060/4050) | model fits, `ollama ps` shows 100 % GPU | ~20–30 tok/s |
| 4 GB GPU (RTX 3050 / 3050 Ti) | ~25–28 of 29 layers on GPU, rest on CPU | ~4–8 tok/s |
| no usable GPU / 16 GB RAM | CPU only | ~2–3 tok/s |

These are order-of-magnitude figures for a 7B q4 model, not measurements. `ollama ps` after the first
call is the authority, and the smoke records real per-case wall-clock. If 4 GB makes the full sweep
unaffordable, `qwen2.5:3b-instruct-q4_K_M` is a legitimate fallback **only as a separately named
baseline** — swapping models under a baseline name invalidates the comparison.

### 9.2 The three commands

```powershell
$osc = "$env:LOCALAPPDATA\Programs\OpenSCAD\openscad.com"   # or C:\Program Files\OpenSCAD (Nightly)\openscad.com

# 1. preflight — hashes every split file against data\v2.0.1\manifest.sha256 and gates.json G7.
python scripts/tasks.py baseline --openscad "$osc" preflight

# 2. smoke — 10 cases (5 in-domain, 5 OOD, mixed FA/EN) through B0 and B1. ~5 minutes. Then STOP and read it.
python scripts/tasks.py baseline --openscad "$osc" smoke `
    --client ollama --model qwen2.5:7b-instruct-q4_K_M `
    --baselines B0,B1 --outdir reports/baseline/smoke-owner

# 3. only after the smoke is read and a scope is approved (~1.5 h for 150 cases):
python scripts/tasks.py baseline --openscad "$osc" run `
    --client ollama --model qwen2.5:7b-instruct-q4_K_M `
    --baselines B0,B1 --limit 60 --outdir reports/baseline/stage1
```

`--openscad` is forwarded as `OSCAD_BIN`, the renderer probe prints the resolved binary and version
once, and every verdict records `renderer: native`. Without it every case is `UNTESTABLE_TOOLING`,
which is an environment verdict, not a model verdict — the runner exits 3 rather than reporting a
pass rate of zero.

### 9.3 What it writes

* `cases.jsonl` — one line per case: verdict, reason, failed checks, both attempt-level token counts
  and wall-clock, the code's sha256, prompt size, model digest, lock hash, leak-guard result.
* `summary.json` — per baseline × split × language × family, Wilson 95 % intervals, repair cost,
  failure taxonomy, timings, preflight evidence, and the pre-registered `decision`.

`test_in_domain` (interpolation) and `test_ood` (extrapolation) are never averaged together: the
first shares prompt skeletons with train by design, the second shares none.

### 9.4 If something looks wrong

| symptom | cause | fix |
|---|---|---|
| `PREFLIGHT FAILED` | a split file changed on disk | `git checkout -- data/v2.0.1`; never edit a frozen version |
| every case `UNTESTABLE_TOOLING` | no renderer / broken binary | pass `--openscad`, check `openscad.com --version` |
| `cannot reach Ollama` | `ollama serve` not running | start it, or pass `--host http://127.0.0.1:11434` |
| `model ... is not pulled` | wrong tag | `ollama list`, use the exact name shown |
| `RUNTIME LOCK FAILED` | someone edited `RUNTIME_LOCK` | revert; a baseline at temperature 1.5 is not a baseline |
| `leakage guard failed` | an example shares a test program/twin/instantiation | do not weaken the guard — fix the example pool |

## 9.5 B3 extraction (NL → JSON spec → assembler), smoke first

B3 does not ask the model for OpenSCAD. It asks for one JSON object against `spec_schema.json`
(~1,380 prompt tokens, no BOSL2 retrieval); the deterministic assembler turns it into a program, and
the same geometry comparison judges it. Two arms run on the **same cases**:

    end_to_end = coverage x accuracy_on_covered x chain

* **oracle arm** — spec derived from the gold program; measures coverage and chain. No model, ~3 min
  for 150 cases at 6 render workers (measured: `docs/A4_STATUS.md` §3).
* **model arm** — the model's spec; measures accuracy. Policy is per arm and recorded on every row:
  **oracle strict, model permissive + mandatory warning.**

```powershell
# 0. no model needed: frozen splits, leakage guard, lock, spec -> render -> geometry (~2 min for 10)
python prototypes/assembler/extraction.py preflight
python prototypes/assembler/extraction.py smoke --client oracle --outdir reports\extraction\smoke-oracle

# 1. A4.1 — the 10-case smoke with the model, both arms. Then STOP and send summary.json.
python prototypes/assembler/extraction.py smoke --client ollama --model qwen2.5:7b-instruct-q4_K_M `
    --arms oracle,model --outdir reports\extraction\smoke-owner

# 2. A4.2 — after the smoke is read. The owner-approved scope: 100 in-domain (50 FA/50 EN)
#    + 50 OOD (25 FA/25 EN), families as available. Achieved n per cell is what gets reported.
python prototypes/assembler/extraction.py run --scope a4 --arms oracle,model --client ollama `
    --model qwen2.5:7b-instruct-q4_K_M --workers 6 --outdir reports\extraction\a4-run1
```

`summary.json` carries `arms_detail` (per arm: verdicts, extraction exact match **and** field-level
accuracy with a per-field error attribution, assembler UNSUPPORTED / INVALID / render success,
geometry match, the coverage × accuracy × chain decomposition), `paired` (ceiling and achieved on the
identical cases, plus every case the oracle matches and the model does not, with the wrong fields),
`strata` (split, language, family, track — each cell with its own n, Wilson interval and a
`descriptive_only` flag when n < 30), `model_timing` (**prompt_eval and eval separately**, with their
own counts and tok/s), `offload` (`ollama ps`: size, size_vram, gpu fraction) and `scope`
(intended vs achieved n per cell). Without a model arm those fields are `null` and the summary says
"NOT A MODEL MEASUREMENT" rather than filling the gap with coverage.

`--workers` is a measured choice, not a default worth trusting: on the sandbox that produced
`docs/A4_STATUS.md`, 6 workers won (155 s render) and 10 workers was flat (159 s) with 70 % more CPU
time. Try two values on your machine.

## What a program that *still* has no kernel verdict looks like

Some models are raw polyhedra: OpenSCAD prints a `PolySet` census and no topology verdict, natively
too. The native sweep records them as `POLYSET_UNVERIFIED` (closed mesh) or `POLYSET_OPEN`, and the
build labels every such row `validation.geometry_warrant: "mesh_only"` with
`kernel_verdict: "POLYSET_UNVERIFIED"` and the native verdict in `validation.native_kernel`. They stay
in the dataset on the evidence they were admitted on, they are counted separately in G3, and they are
never described as kernel-verified. Making them kernel-verified would mean changing the program
(wrapping it in `render()`, which is a code transform and therefore a provenance-changing operation),
not changing the measurement — that is a separate decision, not a silent one.
