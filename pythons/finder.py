import json
import os

def find_code_by_index(file_path, index):
    if not os.path.exists(file_path):
        return "❌ فایل پیدا نشد."

    with open(file_path, 'r', encoding='utf-8') as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError:
            return "❌ فایل JSON معتبر نیست."

    if 0 <= index < len(data):
        item = data[index]
        # پیدا کردن محتوای دستیار (کد)
        messages = item.get("messages", [])
        code = next((m["content"] for m in messages if m["role"] == "assistant"), "کدی در این سلول یافت نشد.")
        return code
    else:
        return f"❌ شماره وارد شده خارج از محدوده است. (تعداد کل: {len(data)})"

if __name__ == "__main__":
    path = "../versions/Current/V.1.5.0/data/new-nut-dataset.json"
    try:
        idx = int(input("کدام شماره (Index) را می‌خواهید؟ "))
        result = find_code_by_index(path, idx)
        print("\n--- کد خروجی ---\n")
        print(result)
        print("\n----------------")
    except ValueError:
        print("❌ لطفاً یک عدد صحیح وارد کنید.")