import os

from dotenv import load_dotenv

load_dotenv()

gemini_key = os.getenv("GEMINI_API_KEY")
if gemini_key:
    from google import genai

    print("\n[GEMINI] text-generation models available to your key:")
    try:
        client = genai.Client(api_key=gemini_key)
        names = []
        for model in client.models.list():
            actions = getattr(model, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                names.append((model.name or "").removeprefix("models/"))
        for name in sorted(names):
            print("  ", name)
    except Exception as exc:
        print("   failed:", exc)
else:
    print("\n[GEMINI] skipped (GEMINI_API_KEY missing)")

groq_key = os.getenv("GROQ_API_KEY")
if groq_key:
    from groq import Groq

    print("\n[GROQ] models available to your key:")
    try:
        client = Groq(api_key=groq_key)
        for model in sorted(client.models.list().data, key=lambda m: m.id):
            print("  ", model.id)
    except Exception as exc:
        print("   failed:", exc)
else:
    print("\n[GROQ] skipped (GROQ_API_KEY missing)")