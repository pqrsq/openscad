"""Print the geometry verdict for one STL as JSON.

Run as a separate process by render.py: trimesh's fragmenting of large meshes never returns
memory to the OS, and the audit renders 2,581 meshes (the parent reached 3.6 GB RSS / OOM on a
4 GB box). One short-lived process per mesh keeps the parent flat.

Usage: python audit/scripts/geometry_probe.py <file.stl>
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render as R  # noqa: E402

if __name__ == "__main__":
    try:
        print(json.dumps(R.geometry(Path(sys.argv[1])), ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"geometry_verdict": "LOAD_FAILED", "detail": str(e)[:300]}))
