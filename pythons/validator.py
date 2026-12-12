import json
import os
import subprocess
from multiprocessing import Pool, cpu_count

# --- تنظیمات ---
DATASET_FILE = "../versions/Current/V.1.5.0/data/helical-dataset.json"
OUTPUT_DIR = "../versions/v.1.1.0/data/validates"
OPENSCAD_PATH = r"C:\Program Files\OpenSCAD\openscad.exe"

# ایجاد مسیرها
VALID_DIR = os.path.join(OUTPUT_DIR, "valid")
INVALID_DIR = os.path.join(OUTPUT_DIR, "invalid")
os.makedirs(VALID_DIR, exist_ok=True)
os.makedirs(INVALID_DIR, exist_ok=True)


def process_single_item(args):
    idx, item = args
    messages = item.get("messages", [])
    code = next((m["content"] for m in messages if m["role"] == "assistant"), None)
    if not code: return f"⚠️ {idx}: کد خالی"

    # ساخت مسیر موقت
    temp_folder = os.path.join(OUTPUT_DIR, "temp", f"{idx:04d}")
    os.makedirs(temp_folder, exist_ok=True)
    scad_path = os.path.join(temp_folder, "model.scad")
    stl_path = os.path.join(temp_folder, "model.stl")

    with open(scad_path, 'w', encoding='utf-8') as f:
        f.write(code)

    # اجرای OpenSCAD
    cmd = [OPENSCAD_PATH, "-o", stl_path, scad_path]
    result = subprocess.run(cmd, capture_output=True, text=True)

    # تعیین مقصد نهایی
    if result.returncode == 0 and os.path.exists(stl_path):
        final_folder = os.path.join(VALID_DIR, f"{idx:04d}")
        os.replace(temp_folder, final_folder)
        return f"✅ {idx}: موفق"
    else:
        final_folder = os.path.join(INVALID_DIR, f"{idx:04d}")
        with open(os.path.join(temp_folder, "error.log"), 'w', encoding='utf-8') as f:
            f.write(result.stderr)
        os.replace(temp_folder, final_folder)
        return f"❌ {idx}: خطا"


def run_parallel():
    with open(DATASET_FILE, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # حذف تکراری‌ها
    unique_data = {json.dumps(i, sort_keys=True): i for i in data}.values()
    data = list(unique_data)

    print(f"شروع پردازش...")

    # استفاده از imap_unordered برای نمایش آنی خروجی
    with Pool(processes=8) as pool:
        for result in pool.imap_unordered(process_single_item, enumerate(data)):
            print(result)  # اینجا هر نتیجه به محض آماده شدن پرینت می‌شود


if __name__ == "__main__":
    run_parallel()