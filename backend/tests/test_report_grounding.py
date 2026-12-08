import copy

from ai_assistant import response_generator as rg
from ai_assistant.root_cause import root_cause
from demo_data import build_demo_frame

PLAN = {"metric": "revenue", "date_column": "order_date", "dimensions": [],
        "period_a": {"start": "2026-02-01", "end": "2026-03-01"}, "period_b": {"start": "2026-03-01", "end": "2026-04-01"}}
A = root_cause(build_demo_frame(), PLAN)

GOOD = {
    "summary": "Total revenue fell 18.5% from 16,167,861 in Feb 2026 to 13,182,134 in Mar 2026.",
    "observed": ["Smartphone explains 86.6% of the drop.", "Inside Smartphone, Delta explains 89.3% of that drop."],
    "possible_causes": ["A stock shortage of smartphones in Delta could be one reason (not proven)."],
    "limitations": ["The file has no stock or marketing data."],
    "recommendations": [{"text": "Check smartphone stock in Delta.", "based_on": "Delta holds 77.3% of the total drop."}],
}


def run(fake_llm, report):
    fake_llm(json_fn=lambda s, u, p: report)
    return rg.explain_root_cause("Why did sales decrease in March?", A)


def test_grounded_report_is_used(fake_llm):
    assert run(fake_llm, GOOD) == {**GOOD}


def test_rounded_numbers_are_tolerated(fake_llm):
    r = copy.deepcopy(GOOD)
    r["summary"] = "Revenue fell 18% from about 16.2 million in Feb 2026 to 13.2 million in Mar 2026."
    assert run(fake_llm, r)["summary"] == r["summary"]


def test_invented_percentage_is_rejected(fake_llm):
    r = copy.deepcopy(GOOD)
    r["observed"][0] = "Smartphone explains 95.2% of the drop."
    out = run(fake_llm, r)
    assert out == rg.template_report(A) and "95.2" not in " ".join(out["observed"])


def test_invented_money_is_rejected(fake_llm):
    r = copy.deepcopy(GOOD)
    r["recommendations"][0]["based_on"] = "Delta lost 4,200,000 in sales."
    assert run(fake_llm, r) == rg.template_report(A)


def test_bad_shape_and_llm_failure_fall_back(fake_llm):
    assert run(fake_llm, {"summary": "x"}) == rg.template_report(A)
    assert run(fake_llm, "not a dict") == rg.template_report(A)
    fake_llm()   # LLM down
    assert rg.explain_root_cause("q", A) == rg.template_report(A)


def test_privacy_mode_never_calls_the_llm(fake_llm):
    def boom(*args):
        raise AssertionError("LLM must not be called")
    fake_llm(json_fn=boom)
    assert rg.explain_root_cause("q", A, privacy=True) == rg.template_report(A)