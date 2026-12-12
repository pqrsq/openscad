"""audit/lineage.json -- the version history the git log cannot give us.

The repository has a single commit ("first"), so archaeology has to be done from
files.  Every dataset-shaped JSON under versions/ is read, its schema detected and
its row count recorded, together with a sha256 of the canonical row set so that
byte-identical copies are visible as a single fingerprint.

Usage: python audit/scripts/lineage.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/lineage.json"


def rows_fingerprint(rows) -> str:
    h = hashlib.sha256()
    for r in rows:
        h.update(json.dumps(r, sort_keys=True, ensure_ascii=False).encode())
    return h.hexdigest()[:16]


def main() -> None:
    entries = []
    for path in sorted(REPO.glob("versions/**/*.json")):
        rel = path.relative_to(REPO).as_posix()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not (isinstance(data, list) and data and isinstance(data[0], dict)):
            continue
        keys = sorted(data[0].keys())
        if "messages" in keys:
            schema = "ChatML(messages)"
            roles = sorted({m.get("role") for r in data if isinstance(r, dict) for m in r.get("messages", [])})
            payload = [r["messages"] for r in data if "messages" in r]
        elif "instruction" in keys and "output" in keys:
            schema = "instruction/output (legacy)"
            roles = []
            payload = [{"instruction": r.get("instruction"), "output": r.get("output")} for r in data]
        else:
            schema = "other:" + ",".join(keys)
            roles = []
            payload = data
        entries.append({
            "path": rel,
            "rows": len(data),
            "schema": schema,
            "roles": roles,
            "rows_fingerprint": rows_fingerprint(payload),
            "bytes": path.stat().st_size,
            "is_audited_source": rel in {str(p.relative_to(REPO)) for p in L.SOURCES.values()},
        })

    # group by fingerprint: identical row *sets* (order-insensitive per row, but the list
    # order is preserved in the fingerprint, so this detects re-orderings too)
    groups = {}
    for e in entries:
        groups.setdefault(e["rows_fingerprint"], []).append(e["path"])
    dup = {k: v for k, v in groups.items() if len(v) > 1}

    payload = {
        "command": "python audit/scripts/lineage.py",
        "note": "single-commit repo; this is the version history reconstructed from file contents",
        "datasets": entries,
        "identical_row_sets": dup,
        "schema_migration": {
            "instruction_output_versions": [e["path"] for e in entries if e["schema"].startswith("instruction")],
            "chatml_versions": [e["path"] for e in entries if e["schema"].startswith("ChatML")],
        },
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"-> {OUT.relative_to(REPO)}: {len(entries)} dataset files, {len(dup)} identical row-set groups")
    for e in entries:
        print(f"{e['rows']:>5} rows  {e['schema']:<26} {e['path']}")


if __name__ == "__main__":
    main()
