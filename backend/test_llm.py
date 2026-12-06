import logging

from llm import ask_llm_detailed, ask_llm_json, get_llm_manager

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("datapilot").setLevel(logging.INFO)

manager = get_llm_manager()
print(f"Primary:  {manager.primary.name} / {manager.primary.model}")
if manager.fallback:
    print(f"Fallback: {manager.fallback.name} / {manager.fallback.model}")
else:
    print("Fallback: disabled")

result = ask_llm_detailed(
    "You are a helpful assistant.",
    "Reply with exactly: DataPilot is alive",
    purpose="test_text",
)
print(f"\nAnswered by: {result.provider} / {result.model} "
      f"(fallback used: {result.used_fallback}, {result.latency_ms} ms)")
print(result.text)

data = ask_llm_json(
    "You are a data assistant. Reply with JSON only.",
    'Return a JSON object with one key "status" whose value is "ok".',
    purpose="test_json",
)
print("\nParsed JSON:", data)