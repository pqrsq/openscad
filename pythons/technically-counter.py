import json

FILE = '../versions/last-versions/v.1.2.0/data/final/final-dataset.json'

with open(FILE, 'r', encoding='utf-8') as f:
    data = json.load(f)

stats = {
    "total": len(data),
    "include": 0,
    "no_include": 0,
    "BOSL2": 0,
    "spur_gear": 0,
    "nut": 0,
    "screw": 0,
    "screw_and_nut": 0,
}

for item in data:
    assistant = ""

    for msg in item.get("messages", []):
        if msg.get("role") == "assistant":
            assistant += msg.get("content", "")

    if "include <" in assistant:
        stats["include"] += 1
    else:
        stats["no_include"] += 1

    if "BOSL2" in assistant:
        stats["BOSL2"] += 1

    if "spur_gear(" in assistant:
        stats["spur_gear"] += 1

    if "nut(" in assistant:
        stats["nut"] += 1

    if "screw(" in assistant:
        stats["screw"] += 1

    if "screw(" in assistant and "nut(" in assistant:
        stats["screw_and_nut"] += 1


print("\n===== DATASET STATS =====")

for key, value in stats.items():
    print(f"{key:20}: {value}")