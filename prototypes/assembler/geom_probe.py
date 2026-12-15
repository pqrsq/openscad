"""Measure one STL in a child process (trimesh does not return memory to the OS).

Same reason the audit renders this way: a parent process that loads 1,200 meshes grows until it is
killed, and a killed run is a run whose numbers do not exist.

Usage: python prototypes/assembler/geom_probe.py <file.stl>
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts" / "v2"))

import mesh_verdict as M  # noqa: E402

if __name__ == "__main__":
    try:
        print(json.dumps(M.measure_stl(Path(sys.argv[1]))))
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"geometry_verdict": "LOAD_FAILED", "closed": False,
                          "detail": str(exc)[:300]}))
