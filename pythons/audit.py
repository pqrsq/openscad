import json
import re
from collections import Counter, defaultdict

FILE = '../versions/last-versions/v.1.2.0/data/final/final-dataset.json'

with open(FILE, 'r', encoding='utf-8') as f:
    data = json.load(f)

print(f"تعداد کل داده‌ها: {len(data)}")


# -----------------------------
# استخراج متن user / assistant
# -----------------------------

def get_messages(item):
    messages = item.get("messages", [])

    user = ""
    assistant = ""

    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")

        if role == "user":
            user += content
        elif role == "assistant":
            assistant += content

    return user, assistant


# -----------------------------
# تشخیص نوع قطعه
# -----------------------------

categories = {
    "Gear": [
        "gear",
        "چرخ دنده",
        "چرخ‌دنده",
        "دنده"
    ],
    "Nut": [
        "nut",
        "مهره"
    ],
    "Screw": [
        "screw",
        "پیچ"
    ]
}


def detect_category(user, assistant):
    text = (user + " " + assistant).lower()

    for category, keywords in categories.items():
        for keyword in keywords:
            if keyword.lower() in text:
                return category

    return "Other"


# -----------------------------
# تشخیص format
# -----------------------------

def detect_format(code):

    formats = []

    # Libraries
    if "BOSL2" in code:
        formats.append("BOSL2")

    if "involute_gears" in code:
        formats.append("MCAD/involute_gears")

    if "pulley-generator" in code:
        formats.append("Pulley Generator")

    # include / use
    if re.search(r'\binclude\s*<', code):
        formats.append("include")

    if re.search(r'\buse\s*<', code):
        formats.append("use")

    # Common primitives
    primitives = [
        "cube(",
        "sphere(",
        "cylinder(",
        "polygon(",
        "polyhedron("
    ]

    if any(x in code for x in primitives):
        formats.append("Primitive-based")

    # Boolean operations
    booleans = [
        "difference(",
        "union(",
        "intersection("
    ]

    if any(x in code for x in booleans):
        formats.append("Boolean")

    # Modules
    if re.search(r'\bmodule\s+\w+\s*\(', code):
        formats.append("Custom module")

    # Specific functions
    if "spur_gear(" in code:
        formats.append("spur_gear")

    if "gear(" in code:
        formats.append("gear")

    if "screw(" in code:
        formats.append("screw")

    if "nut(" in code:
        formats.append("nut")

    if "thread" in code.lower():
        formats.append("Thread-based")

    if not formats:
        formats.append("Unknown")

    return tuple(formats)


# -----------------------------
# شمارش category
# -----------------------------

category_counts = Counter()

# category → format → count
format_counts = defaultdict(Counter)

# برای دیدن نمونه‌های هر format
examples = defaultdict(list)


for item in data:

    user, assistant = get_messages(item)

    category = detect_category(user, assistant)

    category_counts[category] += 1

    fmt = detect_format(assistant)

    format_counts[category][fmt] += 1

    if len(examples[(category, fmt)]) < 2:
        examples[(category, fmt)].append({
            "user": user,
            "assistant": assistant
        })


# -----------------------------
# چاپ نتایج
# -----------------------------

print("\n" + "=" * 60)
print("تعداد هر دسته")
print("=" * 60)

for category, count in category_counts.most_common():
    print(f"{category:15} : {count}")


print("\n" + "=" * 60)
print("FORMAT های Gear / Nut / Screw")
print("=" * 60)

for category in ["Gear", "Nut", "Screw"]:

    print(f"\n### {category}")

    if category not in format_counts:
        print("هیچ داده‌ای پیدا نشد.")
        continue

    for fmt, count in format_counts[category].most_common():

        print(f"\n{count} نمونه")
        print("Format:", fmt)

        for example in examples[(category, fmt)]:
            print("  User:", example["user"][:120])
            print("  Code:", example["assistant"][:250])