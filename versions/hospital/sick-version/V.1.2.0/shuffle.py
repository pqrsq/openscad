import json
import random

INPUT = "cured-data/final-dataset-cured.json"
OUTPUT = "final-dataset-shuffled.json"

SEED = 42

with open(INPUT, "r", encoding="utf-8") as f:
    data = json.load(f)

random.seed(SEED)
random.shuffle(data)

with open(OUTPUT, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f"Shuffled {len(data)} samples.")