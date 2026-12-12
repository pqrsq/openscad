import json
import random

data = []
INC = "include <BOSL2/std.scad>\ninclude <BOSL2/screws.scad>"


def add(user, asst):
    data.append({"messages": [
        {"role": "user", "content": user},
        {"role": "assistant", "content": asst}
    ]})


# ============================
# پارامترهای مجاز (بدون extra fine)
# ============================
metric_sizes = ["M2", "M2.5", "M3", "M4", "M5", "M6", "M8"]

# فقط 3 سایز برای tolerance کافی است
tolerance_sizes = ["M4", "M5", "M6"]
tolerances = ["6H", "7G"]

shapes = ["hex", "square"]
thicknesses = ["thin", "normal", "thick", "din", "undersized"]

# threadless رو به "none" تغییر دادم و فقط 10 نمونه ازش می‌سازم
threads = ["coarse", "fine"]
threadless_samples = 10  # تعداد نمونه‌های بدون رزوه

# ============================
# دیکشنری‌های ترجمه
# ============================
fa_shape = {"hex": "شش‌گوش", "square": "مربعی"}
fa_thick = {"thin": "نازک", "normal": "معمولی", "thick": "ضخیم",
            "din": "دین", "undersized": "زیراندازه"}
fa_thread = {"coarse": "رزوه درشت", "fine": "رزوه ریز"}

# ============================
# ۱. ساده — فقط spec + shape
# ============================
for spec in metric_sizes:
    for shape in shapes:
        asst = f"{INC}\nnut(\n    spec=\"{spec}\",\n    shape=\"{shape}\"\n);"
        add(f"مهره {fa_shape[shape]} سایز {spec}", asst)
        add(f"{spec} {shape} nut", asst)
        add(f"یک مهره {spec} {fa_shape[shape]} بساز", asst)
        add(f"create a {shape} nut size {spec}", asst)

print(f"بعد از ساده: {len(data)}")

# ============================
# ۲. spec + shape + thickness
# ============================
for spec in metric_sizes:
    for shape in shapes:
        # برای مهره مربعی فقط "normal" مجاز است
        valid_thicknesses = ["normal"] if shape == "square" else thicknesses
        for thick in valid_thicknesses:
            asst = (f"{INC}\nnut(\n    spec=\"{spec}\",\n"
                    f"    shape=\"{shape}\",\n    thickness=\"{thick}\"\n);")
            add(
                f"مهره {fa_shape[shape]} {spec} با ضخامت {fa_thick[thick]}",
                asst
            )
            add(
                f"{spec} {shape} nut, {thick} thickness",
                asst
            )

print(f"بعد از thickness: {len(data)}")

# ============================
# ۳. spec + shape + thread (فقط coarse و fine)
# ============================
for spec in metric_sizes:
    for shape in shapes:
        for thread in threads:
            asst = (f"{INC}\nnut(\n    spec=\"{spec}\",\n"
                    f"    shape=\"{shape}\",\n    thread=\"{thread}\"\n);")
            add(
                f"مهره {fa_shape[shape]} {spec} با {fa_thread[thread]}",
                asst
            )
            add(
                f"{spec} {shape} nut with {thread} thread",
                asst
            )

print(f"بعد از thread: {len(data)}")

# ============================
# ۴. threadless (فقط ۱۰ نمونه)
# ============================
threadless_specs = ["M4", "M5", "M6", "M3", "M8"]
threadless_shapes = ["hex", "square"]
for i in range(threadless_samples):
    spec = random.choice(threadless_specs)
    shape = random.choice(threadless_shapes)
    # برای مهره مربعی فقط "normal" مجازه
    if shape == "square":
        thick = "normal"
    else:
        thick = random.choice(["thin", "normal", "thick"])

    asst = (f"{INC}\nnut(\n    spec=\"{spec}\",\n"
            f"    shape=\"{shape}\",\n    thread=\"none\"\n);")
    if thick != "normal":
        asst = (f"{INC}\nnut(\n    spec=\"{spec}\",\n"
                f"    shape=\"{shape}\",\n"
                f"    thickness=\"{thick}\",\n    thread=\"none\"\n);")
    add(
        f"مهره {fa_shape[shape]} {spec} بدون رزوه (سوراخ ساده)",
        asst
    )
    add(
        f"{spec} {shape} nut no thread (plain hole)",
        asst
    )

print(f"بعد از threadless: {len(data)}")

# ============================
# ۵. nutwidth (کاهش‌یافته)
# ============================
nutwidth_combos = [
    ("M4", "hex", 12),
    ("M5", "hex", 14),
    ("M6", "hex", 16),
    ("M8", "hex", 20),
    ("M4", "square", 12),
    ("M6", "square", 16),
]
for (spec, shape, nw) in nutwidth_combos:
    asst = (f"{INC}\nnut(\n    spec=\"{spec}\",\n"
            f"    shape=\"{shape}\",\n    nutwidth={nw}\n);")
    add(
        f"مهره {fa_shape[shape]} {spec} با پهنای {nw} میلیمتر",
        asst
    )
    add(
        f"{spec} {shape} nut with {nw}mm width override",
        asst
    )

print(f"بعد از nutwidth: {len(data)}")

# ============================
# ۶. tolerance (فقط برای M4, M5, M6)
# ============================
for spec in tolerance_sizes:
    for tol in tolerances:
        asst = (f"{INC}\nnut(\n    spec=\"{spec}\",\n"
                f"    tolerance=\"{tol}\"\n);")
        add(
            f"مهره {spec} با تلرانس {tol}",
            asst
        )
        add(
            f"{spec} nut tolerance class {tol}",
            asst
        )

print(f"بعد از tolerance: {len(data)}")

# ============================
# ۷. ترکیب کامل (کاهش‌یافته)
# ============================
full_combos = [
    ("M4", "hex", "normal", "coarse", "6H", None),
    ("M5", "hex", "thick", "fine", "7G", None),
    ("M6", "hex", "thin", "fine", "6H", 16),
    ("M4", "square", "normal", "coarse", "6H", None),
    ("M5", "square", "normal", "fine", "6H", None),
    ("M6", "hex", "din", "coarse", "7G", None),
    ("M8", "hex", "normal", "coarse", "6H", None),
]
for (spec, shape, thick, thread, tol, nw) in full_combos:
    lines = [f"    spec=\"{spec}\"",
             f"    shape=\"{shape}\"",
             f"    thickness=\"{thick}\"",
             f"    thread=\"{thread}\"",
             f"    tolerance=\"{tol}\""]
    if nw:
        lines.append(f"    nutwidth={nw}")
    asst = f"{INC}\nnut(\n" + ",\n".join(lines) + "\n);"

    nw_fa = f" با پهنای {nw}mm" if nw else ""
    add(
        f"مهره {fa_shape[shape]} {spec}، ضخامت {fa_thick[thick]}، {fa_thread[thread]}، تلرانس {tol}{nw_fa}",
        asst
    )
    add(
        f"{spec} {shape} nut: {thick}, {thread} thread, tolerance {tol}" + (f", nutwidth={nw}mm" if nw else ""),
        asst
    )

print(f"بعد از کامل: {len(data)}")

# ============================
# ۸. پرامپت‌های دستی با تنوع زبانی
# ============================
manual_prompts = [
    ("مهره M5 مربعی بساز", "nut(\n    spec=\"M5\",\n    shape=\"square\"\n);"),
    ("برای پیچ M6 یک مهره شش گوش طراحی کن", "nut(\n    spec=\"M6\",\n    shape=\"hex\"\n);"),
    ("A hex nut for M4 bolt", "nut(\n    spec=\"M4\",\n    shape=\"hex\"\n);"),
    ("Generate a square nut for M5", "nut(\n    spec=\"M5\",\n    shape=\"square\"\n);"),
    ("Create a thick M6 hex nut", "nut(\n    spec=\"M6\",\n    shape=\"hex\",\n    thickness=\"thick\"\n);"),
    ("یک مهره نازک M8 شش گوش بساز", "nut(\n    spec=\"M8\",\n    shape=\"hex\",\n    thickness=\"thin\"\n);"),
    ("M5 square nut with fine thread", "nut(\n    spec=\"M5\",\n    shape=\"square\",\n    thread=\"fine\"\n);"),
    ("مهره M4 شش گوش با رزوه درشت", "nut(\n    spec=\"M4\",\n    shape=\"hex\",\n    thread=\"coarse\"\n);"),
    ("Generate a DIN M6 hex nut", "nut(\n    spec=\"M6\",\n    shape=\"hex\",\n    thickness=\"din\"\n);"),
    ("یک مهره M3 مربعی با ضخامت معمولی", "nut(\n    spec=\"M3\",\n    shape=\"square\",\n    thickness=\"normal\"\n);"),
    ("Create an undersized M4 hex nut", "nut(\n    spec=\"M4\",\n    shape=\"hex\",\n    thickness=\"undersized\"\n);"),
    ("مهره شش گوش M5 با تلرانس 6H", "nut(\n    spec=\"M5\",\n    shape=\"hex\",\n    tolerance=\"6H\"\n);"),
    ("A hex nut for M8 with 7G tolerance", "nut(\n    spec=\"M8\",\n    shape=\"hex\",\n    tolerance=\"7G\"\n);"),
    ("یک مهره M6 مربعی با پهنای 16mm", "nut(\n    spec=\"M6\",\n    shape=\"square\",\n    nutwidth=16\n);"),
    ("M4 hex nut, 12mm width, fine thread",
     "nut(\n    spec=\"M4\",\n    shape=\"hex\",\n    thread=\"fine\",\n    nutwidth=12\n);"),
]

for user, asst_body in manual_prompts:
    asst = f"{INC}\n{asst_body}"
    add(user, asst)

print(f"بعد از پرامپت‌های دستی: {len(data)}")

# ============================
# ذخیره فایل نهایی
# ============================
random.shuffle(data)
with open('nut_dataset.json', 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f"\n✅ دیتاست نهایی با {len(data)} نمونه ذخیره شد.")