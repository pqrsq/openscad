import json

with open('../versions/current/v.1.5.0/data/helical-dataset.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

print(f"تعداد کل داده‌ها: {len(data)}")