import os
import collections

# مسیر پوشه ارورها
INVALID_DIR = "processed_dataset/invalid"


def generate_error_report():
    error_counts = collections.Counter()
    total_invalid = 0

    # گشتن در تمام پوشه‌های داخل invalid
    for root, dirs, files in os.walk(INVALID_DIR):
        if "error.log" in files:
            total_invalid += 1
            with open(os.path.join(root, "error.log"), 'r', encoding='utf-8') as f:
                content = f.read()

                # اینجا الگوهای ارور BOSL2 را شناسایی می‌کنیم
                if "Assertion" in content:
                    # استخراج بخش اصلی ارور (مثلاً: Assertion 'driveOK' failed)
                    start = content.find("Assertion")
                    end = content.find("'", start + 10)
                    error_type = content[start:end + 1] if start != -1 else "Unknown Assertion"
                    error_counts[error_type] += 1
                else:
                    error_counts["Other Errors"] += 1

    # چاپ گزارش
    print(f"📊 مجموع نمونه‌های معیوب: {total_invalid}")
    print("-" * 40)
    for err, count in error_counts.most_common():
        print(f"❌ {err}: {count} مورد")


if __name__ == "__main__":
    generate_error_report()