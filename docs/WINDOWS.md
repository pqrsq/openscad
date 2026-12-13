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

## 7. Prove v2.0.0 is untouched

```powershell
python scripts/tasks.py reproduce --version 2.0.0
```

Rebuilds v2.0.0 into `build\v2.0.0-repro\` and diffs the manifest. Expect
`G9(i) reproduction: PASS (9 files)` and `git status` still clean under `data\`.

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

## What a program that *still* has no kernel verdict looks like

Some models are raw polyhedra: OpenSCAD prints a `PolySet` census and no topology verdict, natively
too. The native sweep records them as `POLYSET_UNVERIFIED` (closed mesh) or `POLYSET_OPEN`, and the
build labels every such row `validation.geometry_warrant: "mesh_only"` with
`kernel_verdict: "POLYSET_UNVERIFIED"` and the native verdict in `validation.native_kernel`. They stay
in the dataset on the evidence they were admitted on, they are counted separately in G3, and they are
never described as kernel-verified. Making them kernel-verified would mean changing the program
(wrapping it in `render()`, which is a code transform and therefore a provenance-changing operation),
not changing the measurement — that is a separate decision, not a silent one.
