import json
import os
import subprocess
from multiprocessing import Pool

# --- تنظیمات ---

DATASET_FILE = "../versions/v.1.2.0/data/final/final-dataset.json"
OUTPUT_DIR = "../versions/v.1.2.0/data/validates"
OPENSCAD_PATH = r"C:\Program Files\OpenSCAD\openscad.exe"

VALID_DIR = os.path.join(OUTPUT_DIR, "valid")
INVALID_DIR = os.path.join(OUTPUT_DIR, "invalid")
GALLERY_DIR = os.path.join(OUTPUT_DIR, "gallery")
os.makedirs(VALID_DIR, exist_ok=True)
os.makedirs(INVALID_DIR, exist_ok=True)
os.makedirs(GALLERY_DIR, exist_ok=True)

# --- تنظیمات رنج ایندکس ---
START_INDEX = 3160
END_INDEX = 3565  # شامل این ایندکس میشود


def process_single_item(args):
    idx, item = args
    messages = item.get("messages", [])
    code = next((m["content"] for m in messages if m["role"] == "assistant"), None)
    if not code: return f"⚠️ {idx}: کد خالی"

    temp_folder = os.path.join(OUTPUT_DIR, "temp", f"{idx:04d}")
    os.makedirs(temp_folder, exist_ok=True)
    scad_path = os.path.join(temp_folder, "model.scad")
    stl_path = os.path.join(temp_folder, "model.stl")
    png_path = os.path.join(temp_folder, "model.png")

    with open(scad_path, 'w', encoding='utf-8') as f:
        f.write(code)

    # اجرای OpenSCAD
    cmd = [
        OPENSCAD_PATH,
        scad_path,
        "-o", stl_path,
        "-o", png_path,
        "--imgsize=800,600",
        "--projection=o",
        "--camera=0,0,0,45,0,45,350"
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    # بررسی موفقیت آمیز بودن خروجی
    if result.returncode == 0 and os.path.exists(stl_path):
        final_folder = os.path.join(VALID_DIR, f"{idx:04d}")

        # جابجایی فایل ها
        os.makedirs(final_folder, exist_ok=True)
        os.replace(stl_path, os.path.join(final_folder, "model.stl"))

        # چک کردنِ وجودِ عکس قبل از کپی
        if os.path.exists(png_path):
            os.replace(png_path, os.path.join(final_folder, "model.png"))
            import shutil
            shutil.copy(os.path.join(final_folder, "model.png"), os.path.join(GALLERY_DIR, f"{idx:04d}.png"))

        # پاکسازی پوشه موقت
        import shutil
        shutil.rmtree(temp_folder)
        return f"✅ {idx}: موفق"
    else:
        # در صورت خطا، فایل لاگ خطا را نگه میداریم
        final_folder = os.path.join(INVALID_DIR, f"{idx:04d}")
        os.makedirs(final_folder, exist_ok=True)
        with open(os.path.join(final_folder, "error.log"), 'w', encoding='utf-8') as f:
            f.write(result.stderr)
        return f"❌ {idx}: خطا در کامپایل"


def run_parallel():
    with open(DATASET_FILE, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # انتخاب فقط رنج مورد نظر
    selected_data = list(enumerate(data))[START_INDEX:END_INDEX + 1]

    print(f"شروع پردازش از ایندکس {START_INDEX} تا {END_INDEX} با تولید تصویر...")
    print(f"تعداد آیتم‌های انتخاب شده: {len(selected_data)}")

    with Pool(processes=8) as pool:
        for result in pool.imap_unordered(process_single_item, selected_data):
            print(result)


if __name__ == "__main__":
    run_parallel()