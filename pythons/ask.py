from llama_cpp import Llama
# اتصال به گوگل درایو (اگر قبلاً متصل نکرید)
from google.colab import drive
drive.mount('/content/drive')
# مسیر فایل GGUF که داری (اگه توی درایوه، آدرسش رو بده)
llm = Llama(
    model_path="/content/drive/MyDrive/OpenSCAD_Models/Qwen2.5-7B-Instruct.Q8_0.gguf",
    n_ctx=2048,
    n_threads=2
)

def ask(prompt):
    print(f"🧠 سوال: {prompt}\n")
    output = llm(
        prompt,
        max_tokens=512,
        temperature=0.2,
        stop=["</s>", "<|im_end|>"]
    )
    print(output["choices"][0]["text"])
    print("\n" + "-"*60 + "\n")

# تست
ask("یک پیچ M8 با طول ۴۰ میلی‌متر و سر شش‌گوش طراحی کن.")