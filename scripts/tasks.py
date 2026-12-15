"""Task runner for the whole v2 flow, with no `make` and no shell magic.

WHY: `make` is not installed on the owner's Windows box, and the Makefile also assumes a POSIX venv
path.  This script runs the same steps through `sys.executable`, sets the same environment variables
the modules read (`VERSION`, `V2_ACCEPT_NATIVE`, `V2_SCRATCH`, `BOSL2_DIR`), and prints exactly what
it is about to run -- so it is auditable, and `--dry-run` shows the plan without touching anything.

    python scripts/tasks.py status
    python scripts/tasks.py native-summarise --programs-mode poly-set-gap
    python scripts/tasks.py native-ingest --version 2.0.1
    python scripts/tasks.py v2 --version 2.0.1 --accept-native
    python scripts/tasks.py reproduce --version 2.0.0
    python scripts/tasks.py test
    python scripts/tasks.py commit --message "v2.0.1: ..." --yes

Every step is also a single command you can run by hand; nothing here is hidden state.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PY = sys.executable
SCRIPTS = REPO / "scripts"


def _env(version: str | None = None, accept_native: bool = False, scratch: bool = False) -> dict:
    env = dict(os.environ)
    env.setdefault("BOSL2_DIR", str(REPO / "third_party" / "BOSL2"))
    env.pop("VERSION", None)
    env.pop("V2_ACCEPT_NATIVE", None)
    env.pop("V2_SCRATCH", None)
    if version:
        env["VERSION"] = version
    if accept_native:
        env["V2_ACCEPT_NATIVE"] = "1"
    if scratch:
        env["V2_SCRATCH"] = "1"
    return env


def run(cmd: list[str], env: dict, dry_run: bool, label: str = "") -> int:
    printable = " ".join(str(c) for c in cmd[1:])
    shown_env = {k: env[k] for k in ("VERSION", "V2_ACCEPT_NATIVE", "V2_SCRATCH", "BOSL2_DIR",
                                     "OSCAD_BIN") if k in env}
    print(f"$ {' '.join([Path(cmd[0]).name] + [str(c) for c in cmd[1:]])}")
    if shown_env:
        print(f"  env: {json.dumps(shown_env)}")
    if dry_run:
        return 0
    completed = subprocess.run(cmd, env=env)
    if completed.returncode != 0:
        print(f"FAILED ({completed.returncode}): {printable}", file=sys.stderr)
    return completed.returncode


def cmd_status(args, dry_run: bool) -> int:
    env = _env()
    print(f"repo    : {REPO}")
    print(f"python  : {PY}")
    print(f"branch  : {subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()}")
    sys.path.insert(0, str(REPO / "scripts" / "v2"))
    import v2_lib

    for p in sorted((REPO / "data").glob("v*")):
        status = v2_lib.manifest_status(p / "manifest.sha256")
        label = {"published": "PUBLISHED (manifest committed -- frozen)",
                 "scratch": "SCRATCH (manifest on disk, NOT committed -- rebuildable)",
                 "absent": "unbuilt (no manifest)"}[status]
        nat = p / "native_results.jsonl"
        count = f"  native_results.jsonl: {len(nat.read_text(encoding='utf-8').strip().splitlines())} rows" if nat.exists() else ""
        print(f"version : {p.name}  {label}{count}")
    for name in ("native_results.jsonl", "program_results.jsonl"):
        p = REPO / "build" / "native" / name
        n = len(p.read_text(encoding="utf-8").splitlines()) if p.exists() else 0
        print(f"native  : build/native/{name}  {n} rows" if p.exists() else f"native  : build/native/{name}  (absent)")
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    print(f"git     : {'clean' if not dirty else str(len(dirty.splitlines())) + ' changed paths'}")
    return 0


def _native_mode_args(args) -> list[str]:
    if args.programs_mode == "poly-set-gap":
        return ["--poly-set-gap"]
    if args.programs_mode == "report":
        return ["--from-report", args.report]
    if args.programs_mode == "file":
        return ["--programs", args.programs]
    return []


def cmd_native_summarise(args, dry_run: bool) -> int:
    files = [args.file] if args.file else [str(REPO / "build/native/native_results.jsonl")]
    if not args.file:
        prog = REPO / "build/native/program_results.jsonl"
        if prog.exists():
            files.append(str(prog))
    rc = 0
    for f in files:
        mode_args = _native_mode_args(args)
        if not mode_args and Path(f).name == "program_results.jsonl":
            mode_args = ["--poly-set-gap"]
        cmd = [PY, str(SCRIPTS / "native_retest.py"), "--summarise", f, *mode_args]
        rc |= run(cmd, _env(), dry_run, f)
    return rc


def cmd_native_ingest(args, dry_run: bool) -> int:
    files = [args.file] if args.file else [
        str(p) for p in (REPO / "build/native/native_results.jsonl",
                         REPO / "build/native/program_results.jsonl") if p.exists()]
    if not files:
        print("nothing to ingest: no results in build/native/", file=sys.stderr)
        return 1
    rc = 0
    for f in files:
        # one version bump for both sweeps: --ingest merges by id into data/v<ver>/native_results.jsonl
        # A program sweep is checked against the program list it swept, not against the pending rows:
        # default to `--poly-set-gap` for program_results.jsonl unless the caller said otherwise.
        mode_args = _native_mode_args(args)
        if not mode_args and Path(f).name == "program_results.jsonl":
            mode_args = ["--poly-set-gap"]
        cmd = [PY, str(SCRIPTS / "native_retest.py"), "--ingest", args.version,
               "--out", f, *mode_args,
               *(["--allow-partial"] if args.allow_partial else [])]
        rc |= run(cmd, _env(), dry_run, f)
    return rc


def _v2_steps(args, scratch: bool) -> list[list[str]]:
    env_ignored = None  # kept for clarity: env is passed by run()
    return [
        [PY, str(SCRIPTS / "v2" / "build.py")],
        [PY, str(SCRIPTS / "v2" / "split.py")],
        [PY, str(SCRIPTS / "v2" / "validate.py")],
    ]


def cmd_v2(args, dry_run: bool) -> int:
    env = _env(args.version, args.accept_native, args.scratch)
    rc = 0
    for cmd in _v2_steps(args, args.scratch):
        rc = run(cmd, env, dry_run)
        if rc != 0:
            return rc
    if not dry_run:
        gates = REPO / ("build" if args.scratch else "data") / f"v{args.version}" / "gates.json"
        if gates.exists():
            data = json.loads(gates.read_text(encoding="utf-8"))
            print(json.dumps(data.get("gate_status", {}), indent=1))
            print(f"ALL GATES: {'PASS' if data.get('all_pass') else 'FAIL'}")
    return 0


def cmd_reproduce(args, dry_run: bool) -> int:
    env = _env(args.version, scratch=True)
    rc = run([PY, str(SCRIPTS / "v2" / "build.py")], env, dry_run)
    if rc == 0:
        rc = run([PY, str(SCRIPTS / "v2" / "split.py")], env, dry_run)
    if rc == 0:
        rc = run([PY, str(SCRIPTS / "v2" / "validate.py")], env, dry_run)
    if rc == 0:
        rc = run([PY, str(SCRIPTS / "v2" / "compare.py")], _env(), dry_run)
    return rc


def _renderer_env(args) -> dict:
    """OSCAD_BIN is how a test subprocess learns which binary to use -- same as the sweeps."""
    env = _env()
    if getattr(args, "openscad", None):
        env["OSCAD_BIN"] = args.openscad
    return env


def cmd_test(args, dry_run: bool) -> int:
    env = _renderer_env(args)
    probe = [PY, str(SCRIPTS / "eval" / "harness.py"), "--renderer"]
    if args.openscad:
        probe += ["--openscad", args.openscad]
    rc = run(probe, env, dry_run)          # say which toolchain the tests will use, before they run
    if rc == 3 and not dry_run:
        print("\nWARNING: no usable OpenSCAD renderer.  Geometry tests will report "
              "UNTESTABLE_TOOLING (not failures) -- pass --openscad \"<path to openscad.com>\".",
              file=sys.stderr)
    rc = run([PY, "-m", "unittest", "discover", "-s", str(REPO / "scripts/eval/tests")], env, dry_run)
    if rc == 0:
        rc = run([PY, "-m", "unittest", "discover", "-s", str(REPO / "scripts/v2/tests")], env, dry_run)
    if rc == 0:
        # the prototype's tests run with everything else: a prototype that is allowed to rot is a
        # prototype nobody can cite
        rc = run([PY, "-m", "unittest", "discover", "-s", str(REPO / "prototypes/assembler/tests")],
                 env, dry_run)
    return rc


def cmd_eval(args, dry_run: bool) -> int:
    cmd = [PY, str(SCRIPTS / "eval" / "harness.py")]
    if args.limit:
        cmd += ["--limit", str(args.limit)]
    if args.openscad:
        cmd += ["--openscad", args.openscad]
    if args.fixtures:
        cmd.append("--fixtures")
    if args.gold:
        cmd.append("--gold")
    return run(cmd, _renderer_env(args), dry_run)


def cmd_baseline(args, dry_run: bool) -> int:
    """B0/B1 baselines.  Arguments after `baseline` go to scripts/eval/baseline.py unchanged.

    Deliberately a thin pass-through: the baseline runner owns its own CLI, so a flag cannot be
    silently dropped between here and there (and `--openscad` reaches the renderer probe as well).
    """
    cmd = [PY, str(SCRIPTS / "eval" / "baseline.py"), *args.baseline_args]
    return run(cmd, _renderer_env(args), dry_run)


def cmd_commit(args, dry_run: bool) -> int:
    status = subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    print(status or "(nothing to commit)")
    if not status:
        return 0
    if dry_run:
        print(f"would run: git add -A && git commit -m {args.message!r}")
        return 0
    if not args.yes:
        print("refusing to commit without --yes (git add -A stages everything in the tree)", file=sys.stderr)
        return 2
    subprocess.run(["git", "add", "-A"], cwd=REPO, check=True)
    stat = subprocess.run(["git", "diff", "--cached", "--stat"], cwd=REPO, capture_output=True, text=True).stdout
    print(stat)
    return subprocess.run(["git", "commit", "-m", args.message], cwd=REPO).returncode


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="what is here: versions, native results, git state")

    for name, fn in (("native-summarise", cmd_native_summarise), ("native-ingest", cmd_native_ingest)):
        p = sub.add_parser(name)
        p.set_defaults(func=fn)
        p.add_argument("--file", help="results file (default: build/native/*.jsonl)")
        p.add_argument("--version", default="2.0.1")
        p.add_argument("--allow-partial", action="store_true")
        p.add_argument("--programs-mode", default="none",
                       choices=["none", "poly-set-gap", "report", "file"],
                       help="which expected list the coverage check uses")
        p.add_argument("--programs", help="program list jsonl (with --programs-mode file)")
        p.add_argument("--report", default="reports/watertight_recheck.json")

    p = sub.add_parser("v2", help="build + split + gates for a version")
    p.set_defaults(func=cmd_v2)
    p.add_argument("--version", default="2.0.1")
    p.add_argument("--accept-native", action="store_true", help="owner sign-off: admit native passes")
    p.add_argument("--scratch", action="store_true", help="write into build/v<ver>-repro/")

    p = sub.add_parser("reproduce", help="rebuild a published version into build/ and diff the manifest")
    p.set_defaults(func=cmd_reproduce)
    p.add_argument("--version", default="2.0.0")

    p = sub.add_parser("test")
    p.add_argument("--openscad", help="path to openscad.exe/.com; forwarded as OSCAD_BIN to the tests")
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("eval")
    p.set_defaults(func=cmd_eval)
    p.add_argument("--version", default="2.0.0")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--openscad", help="path to openscad.exe/.com (else OSCAD_BIN, PATH)")
    p.add_argument("--gold", action="store_true", help="calibrate against the dataset's own answers")
    p.add_argument("--fixtures", action="store_true", help="the eight known defect programs")

    p = sub.add_parser("baseline", help="B0/B1 baselines (NO training); `preflight`, then `smoke`")
    p.set_defaults(func=cmd_baseline)
    p.add_argument("--openscad", help="path to openscad.com; forwarded as OSCAD_BIN")
    p.add_argument("baseline_args", nargs=argparse.REMAINDER,
                   help="preflight | smoke | run, plus their flags (see scripts/eval/baseline.py)")

    p = sub.add_parser("commit")
    p.set_defaults(func=cmd_commit)
    p.add_argument("--message", "-m", required=True)
    p.add_argument("--yes", action="store_true")

    args = ap.parse_args()
    if args.command == "status":
        sys.exit(cmd_status(args, args.dry_run))
    sys.exit(args.func(args, args.dry_run) or 0)


if __name__ == "__main__":
    main()
