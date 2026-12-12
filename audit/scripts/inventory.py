"""audit/inventory.json -- every tracked file: size, sha256, role, duplicate map.

Roles are assigned by rule, not by hand, so the inventory is reproducible:

  authoritative   the only copy of its content AND on the live path (versions/Current)
  duplicate-of    byte-identical to an earlier-seen file (kept in `dup_of`)
  lineage         hospital/ or .v.1.3.0-dead -- kept for archaeology, not a source
  regenerable     rendered artefacts (STL/PNG) that the pipeline can rebuild
  tooling         python/website scripts
  metadata        .idea, notes, dotfiles

Usage: python audit/scripts/inventory.py
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib_data import REPO  # noqa: E402

OUT = REPO / "audit/inventory.json"
# audit/workspace holds cloned/pinned third-party tooling (BOSL2, venv, render
# scratch); it is not repository content and is excluded from repository stats.
# It is pinned and recorded in audit/workspace/PIN.json + requirements.txt.
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "workspace"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def role_for(rel: str) -> str:
    p = rel.split("/")
    if rel.startswith("audit/") or rel.startswith("docs/"):
        return "audit-artifact"
    if ".idea" in rel:
        return "metadata"
    if rel.startswith("versions/hospital/") or "v.1.3.0-dead" in rel:
        return "lineage"
    if rel.startswith("versions/Current/"):
        return "current"
    if rel.endswith((".stl", ".png", ".gif", ".jpg")):
        return "regenerable"
    if rel.endswith((".py", ".html", ".js", ".css")):
        return "tooling"
    if rel.startswith("notes/"):
        return "metadata"
    if rel.endswith((".json", ".jsonl")):
        return "data"
    if rel.endswith((".md", ".txt")):
        return "docs"
    return "other"


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=False).stdout.strip()


def main() -> None:
    tracked = set(git("ls-files").split("\n")) - {""}
    files = []
    for p in sorted(REPO.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(REPO).as_posix()
        parts = p.relative_to(REPO).parts
        if any(part in SKIP_DIRS for part in parts):
            continue
        if parts[:2] == ("audit", "workspace"):
            continue
        files.append(rel)

    by_hash: dict[str, list[str]] = defaultdict(list)
    entries = []
    for rel in files:
        p = REPO / rel
        digest = sha256_file(p)
        by_hash[digest].append(rel)
        entries.append(
            {
                "path": rel,
                "size": p.stat().st_size,
                "sha256": digest,
                "git_tracked": rel in tracked,
                "ext": p.suffix.lower(),
                "role": role_for(rel),
            }
        )

    # duplicate map: canonical = first path in sorted order
    dup_map = {h: paths for h, paths in by_hash.items() if len(paths) > 1}
    for e in entries:
        paths = by_hash[e["sha256"]]
        if len(paths) > 1:
            canon = sorted(paths)[0]
            if e["path"] != canon:
                e["role"] = "duplicate-of"
                e["dup_of"] = canon
            else:
                e["role"] = "authoritative-copy" if e["role"] in ("data", "current") else e["role"]
                e["also_at"] = sorted(paths)[1:]

    groups = {
        h: {"size": (REPO / sorted(p)[0]).stat().st_size, "paths": sorted(p)}
        for h, p in sorted(dup_map.items(), key=lambda kv: -len(kv[1]))
    }

    ext_counts: dict[str, int] = defaultdict(int)
    size_by_ext: dict[str, int] = defaultdict(int)
    for e in entries:
        ext_counts[e["ext"] or "<none>"] += 1
        size_by_ext[e["ext"] or "<none>"] += e["size"]

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": "python audit/scripts/inventory.py",
        "repo": str(REPO),
        "git_head": git("rev-parse", "HEAD"),
        "n_files": len(entries),
        "n_tracked": len(tracked),
        "n_untracked": len(entries) - len([e for e in entries if e["git_tracked"]]),
        "total_bytes": sum(e["size"] for e in entries),
        "by_extension": {k: {"files": ext_counts[k], "bytes": size_by_ext[k]} for k in sorted(ext_counts)},
        "duplicate_groups": groups,
        "n_duplicate_groups": len(groups),
        "n_files_with_a_copy": sum(len(v["paths"]) for v in groups.values()),
        "files": entries,
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"inventory: {len(entries)} files, {len(groups)} duplicate groups -> {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
