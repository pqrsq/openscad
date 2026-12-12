import json
import subprocess
import os
import requests

# تنظیمات اتصال به اولاما روی سیستم لوکال
OLLAMA_API_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "v.1.3"

# مسیر دقیق OpenSCAD (در صورت نیاز می توانی اینجا مسیر سیستم خود را دقیق‌تر وارد کنی)
OPENSCAD_EXE = r"C:\Program Files\OpenSCAD\openscad.exe"


def query_ollama(prompt):
    payload = {
        "model": MODEL_NAME,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.0
        }
    }
    try:
        response = requests.post(OLLAMA_API_URL, json=payload)
        if response.status_code == 200:
            return response.json().get("response", "")
        else:
            print(f"❌ خطا در ارتباط با اولاما: {response.status_code}")
            return ""
    except Exception as e:
        print(f"❌ خطا: {e}")
        return ""


def clean_code_block(text):
    if "```openscad" in text:
        parts = text.split("```openscad")
        if len(parts) > 1:
            return parts[1].split("```")[0].strip()
    elif "```" in text:
        parts = text.split("```")
        if len(parts) >= 2:
            return parts[1].strip()
    return text.strip()


def check_text_validation(code, requirements):
    must_contain = requirements.get("must_contain", [])
    must_not_contain = requirements.get("must_not_contain", [])
    expected_parameters = requirements.get("expected_parameters", {})

    # ۱. بررسی must_contain
    passed_contain = sum(1 for item in must_contain if item in code)
    contain_pass = (passed_contain == len(must_contain))
    contain_status = f"{passed_contain}/{len(must_contain)}"

    # ۲. بررسی must_not_contain (اصلاح‌شده)
    passed_not_contain = sum(1 for item in must_not_contain if item not in code) if must_not_contain else 0
    total_not_contain = len(must_not_contain)
    not_contain_pass = (passed_not_contain == total_not_contain)
    not_contain_status = f"{passed_not_contain}/{total_not_contain}" if total_not_contain > 0 else "0/0"

    # ۳. بررسی expected_parameters (اضافه شده)
    passed_params = 0
    total_params = len(expected_parameters)
    for param, val in expected_parameters.items():
        # بررسی اینکه آیا پارامتر و مقدارش (یا فرمت معادل) در کد وجود دارد
        # مثلاً مقایسه ساده‌ی وجود پترن مثل spec="M8"
        pattern = f'{param}\\s*=\\s*{val}'
        if import_regex_match(pattern, code):
            passed_params += 1

    params_pass = (passed_params == total_params) if total_params > 0 else True

    # تجمیع وضعیت کلی متن
    is_text_pass = contain_pass and not_contain_pass and params_pass

    text_details = {
        "passed": is_text_pass,
        "must_contain": {"passed": passed_contain, "total": len(must_contain), "status": contain_pass},
        "must_not_contain": {"passed": passed_not_contain, "total": total_not_contain, "status": not_contain_pass},
        "parameters": {"passed": passed_params, "total": total_params, "status": params_pass}
    }

    return is_text_pass, text_details


def import_regex_match(pattern, text):
    import re
    return bool(re.search(pattern, text, re.IGNORECASE))


def check_compilation(code):
    temp_scad = "temp_test_eval.scad"
    temp_stl = "temp_test_eval.stl"

    with open(temp_scad, "w", encoding="utf-8") as f:
        f.write(code)

    try:
        result = subprocess.run(
            [OPENSCAD_EXE, "-o", temp_stl, temp_scad],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10
        )
        if os.path.exists(temp_scad): os.remove(temp_scad)
        if os.path.exists(temp_stl): os.remove(temp_stl)

        if result.returncode == 0:
            return {"passed": True, "error": None}
        else:
            return {"passed": False, "error": result.stderr.strip()}
    except Exception as e:
        if os.path.exists(temp_scad): os.remove(temp_scad)
        if os.path.exists(temp_stl): os.remove(temp_stl)
        return {"passed": False, "error": str(e)}


def run_evaluation():
    if not os.path.exists("../json/v1.3.0_evaluation.json"):
        print("❌ فایل v1.3.0_evaluation.json پیدا نشد!")
        return

    with open("../json/v1.3.0_evaluation.json", "r", encoding="utf-8") as f:
        tests = json.load(f)

    print(f"🚀 شروع ارزیابی پیشرفته روی مدل: {MODEL_NAME}\n" + "=" * 40)

    evaluation_results = []

    for test in tests:
        test_id = test["id"]
        prompt = test["prompt"]
        requirements = test["expected_requirements"]

        print(f"\nدر حال اجرای تست: {test_id} ({test.get('description', '')})")

        # ۱. گرفتن پاسخ از مدل
        raw_response = query_ollama(prompt)
        clean_code = clean_code_block(raw_response)

        # ۲. اعتبارسنجی متنی پیشرفته
        is_text_valid, text_details = check_text_validation(clean_code, requirements)

        # ۳. اعتبارسنجی کامپایل با OpenSCAD
        compile_result = check_compilation(clean_code)

        # ۴. نتیجه نهایی (Overall)
        overall = "PASS" if (is_text_valid and compile_result["passed"]) else "FAIL"

        # چاپ گزارش تفکیک‌شده و دقیق
        print(f"{test_id}")
        print(f"  Text validation:")
        print(
            f"    must_contain: {text_details['must_contain']['passed']}/{text_details['must_contain']['total']} {'✓' if text_details['must_contain']['status'] else '✗'}")
        print(
            f"    must_not_contain: {text_details['must_not_contain']['passed']}/{text_details['must_not_contain']['total']} {'✓' if text_details['must_not_contain']['status'] else '✗'}")
        print(
            f"    parameters: {text_details['parameters']['passed']}/{text_details['parameters']['total']} {'✓' if text_details['parameters']['status'] else '✗'}")
        print(f"  OpenSCAD compilation:")
        print(
            f"    Status: {'PASS ✓' if compile_result['passed'] else 'FAIL ✗ (' + str(compile_result['error']) + ')'}")
        print(f"  Overall:")
        print(f"    {overall}\n" + "-" * 30)

        evaluation_results.append({
            "id": test_id,
            "overall": overall,
            "text_validation": text_details,
            "compilation": compile_result,
            "raw_response": raw_response
        })

    # ذخیره گزارش ساختاریافتۀ نهایی در فایل JSON
    with open("evaluation_report.json", "w", encoding="utf-8") as f:
        json.dump(evaluation_results, f, indent=4, ensure_ascii=False)
    print("\n✅ گزارش ساختاریافته کامل در فایل evaluation_report.json ذخیره شد.")


if __name__ == "__main__":
    run_evaluation()