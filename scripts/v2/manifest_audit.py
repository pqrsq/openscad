#!/usr/bin/env python3
"""Audit every published manifest against the commit — the check v2.0.1 would have failed.

For each `data/v*/manifest.sha256` that is committed, every entry must exist at HEAD and its bytes
must hash to the recorded digest.  The working tree is not evidence: an untracked file cannot vouch
for a published manifest, which is exactly how two phantom entries survived a publish.

Exit codes
  0  every published manifest is either complete, or its defect is *explained* (a known, documented
     one, e.g. v2.0.1's two CRLF-image entries)
  1  a manifest names a file the commit does not contain, with no explanation
  2  the audit could not run (not a git checkout)

Usage: python scripts/v2/manifest_audit.py [--json]
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if subprocess.run(["git", "rev-parse", "--git-dir"], cwd=V.REPO,
                      capture_output=True).returncode != 0:
        print("not a git checkout: cannot audit a manifest against a commit", file=sys.stderr)
        return 2
    report = V.audit_published_manifests()
    unexplained = []
    for problem in report["problems"]:
        # a missing entry is tolerable only if we can say *why* it is missing; "explained" is a
        # named mechanism (here: the published hash is the CRLF image of a committed file)
        still_unknown = [n for n in problem["absent_from_commit"] if n not in problem["explained"]]
        problem["unexplained"] = still_unknown + [m["name"] for m in problem["hash_mismatch"]]
        if problem["unexplained"]:
            unexplained.append(problem)
    report["unexplained"] = unexplained
    report["verdict"] = "PASS" if not unexplained else "FAIL"

    if "--json" in argv:
        print(json.dumps(report, indent=1, ensure_ascii=False))
    else:
        for version, info in report["versions"].items():
            if info["status"] != "published":
                print(f"{version}: not published ({info['status']}) — not audited")
                continue
            bad = info["absent_from_commit"] or info["hash_mismatch"]
            print(f"{version}: {'FAIL' if bad else 'PASS'} — {info['entries']} entries, "
                  f"{len(info['absent_from_commit'])} absent from the commit, "
                  f"{len(info['hash_mismatch'])} hash mismatches")
            for name, why in info["explained"].items():
                print(f"  {name}: {why['kind']} of {why['source']} "
                      f"(+{why['bytes_added']} bytes of line endings)")
        print(report["verdict"])
    return 0 if report["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
