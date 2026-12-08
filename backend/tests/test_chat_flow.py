"""
The whole assistant through the real HTTP route, with a scripted "LLM" and a throw-away test database.
It never calls Gemini/Groq and never touches your real datapilot.db.
"""
from types import SimpleNamespace

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from ai_assistant.routes import router
from database import Base, get_db, migrate_chat_conversations
from demo_data import build_demo_frame
from llm import LLMError
from models import Dataset

FRAME = build_demo_frame()
MONTHLY = ("SELECT strftime(date_trunc('month', order_date), '%Y-%m') AS month, round(sum(revenue), 2) AS total_revenue "
           "FROM data GROUP BY 1 ORDER BY 1")
GOOD_SQL = {"type": "sql", "title": "Revenue by month", "chart": {"kind": "line", "x": "month", "y": "total_revenue"}, "sql": MONTHLY}
PLANS = {
    "highest revenue": {"type": "sql", "title": "Revenue by product", "chart": {"kind": "bar", "x": "product", "y": "total_revenue"},
        "sql": "SELECT product, round(sum(revenue), 2) AS total_revenue FROM data GROUP BY product ORDER BY total_revenue DESC LIMIT 10"},
    "most profitable": {"type": "unsupported", "reason": "There is no profit or cost column, so I can't tell which region is most profitable."},
    "lowest performance": {"type": "sql", "title": "Revenue by month", "chart": {"kind": "bar", "x": "month", "y": "total_revenue"},
        "sql": MONTHLY.replace("ORDER BY 1", "ORDER BY total_revenue ASC")},
    "top 5 customers": {"type": "sql", "title": "Top 5 customers", "chart": {"kind": "bar", "x": "customer_id", "y": "total_revenue"},
        "sql": "SELECT customer_id, round(sum(revenue), 2) AS total_revenue FROM data GROUP BY customer_id ORDER BY total_revenue DESC LIMIT 5"},
    "relationship": {"type": "sql", "title": "Discount vs revenue", "chart": {"kind": "none"},
        "sql": "SELECT round(corr(discount, revenue), 4) AS correlation FROM data"},
    "compare q1": {"type": "sql", "title": "Q1 vs Q2", "chart": {"kind": "bar", "x": "quarter", "y": "total_revenue"},
        "sql": "SELECT 'Q' || CAST(quarter(order_date) AS VARCHAR) AS quarter, round(sum(revenue), 2) AS total_revenue FROM data GROUP BY 1 ORDER BY 1"},
    "average order value": {"type": "sql", "title": "AOV by region", "chart": {"kind": "bar", "x": "region", "y": "average_order_value"},
        "sql": "SELECT region, round(sum(revenue) / count(distinct order_id), 2) AS average_order_value FROM data GROUP BY region ORDER BY region"},
    "weather": {"type": "unsupported", "reason": "I can only answer questions about your sales data."},
    "how are we doing": GOOD_SQL,
    "decrease in march": {"type": "root_cause", "metric": "revenue", "date_column": "order_date", "dimensions": ["product", "region", "category"],
        "period_a": {"start": "2026-02-01", "end": "2026-03-01"}, "period_b": {"start": "2026-03-01", "end": "2026-04-01"}},
    # a misbehaving model:
    "drop it": {"type": "sql", "title": "x", "chart": {}, "sql": "DROP TABLE data"},
    "bad column": {"type": "sql", "title": "x", "chart": {}, "sql": "SELECT sum(sales_amount) AS t FROM data"},
    "always evil": {"type": "sql", "title": "x", "chart": {}, "sql": "SELECT * FROM read_csv('/etc/passwd')"},
}
REPAIRS = {"drop it": GOOD_SQL, "bad column": GOOD_SQL, "always evil": PLANS["always evil"]}


@pytest.fixture
def env(tmp_path, fake_llm):
    calls = []
    prompts = []

    def scripted(system, user, purpose):
        calls.append(purpose)
        prompts.append(user)
        if purpose == "assistant_root_cause":
            raise LLMError("report model unavailable")          # forces the template answer
        question = user.split("Question:")[1].split("\n")[0].lower()
        table = REPAIRS if purpose == "assistant_repair" else PLANS
        for key, plan in table.items():
            if key in question:
                return plan
        raise AssertionError(f"no scripted plan for: {question}")

    fake_llm(json_fn=scripted, text_fn=lambda s, u, p: "Explained in plain words.")

    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(engine)
    parquet = tmp_path / "cleaned.parquet"
    FRAME.write_parquet(parquet)
    with Session() as db:
        db.add(Dataset(id="d1", name="demo", original_path="x", cleaned_parquet_path=str(parquet)))
        db.add(Dataset(id="d2", name="not cleaned", original_path="x"))
        db.commit()

    def override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = override
    client = TestClient(app)
    return SimpleNamespace(
        ask=lambda q, ds="d1", conversation_id=None: client.post(
            f"/datasets/{ds}/chat", json={"question": q, "conversation_id": conversation_id},
        ),
        get=client.get, calls=calls, prompts=prompts, fake_llm=fake_llm, Session=Session,
    )


def table_dict(body, key_col, val_col):
    t = body["table"]
    k, v = t["columns"].index(key_col), t["columns"].index(val_col)
    return {r[k]: r[v] for r in t["rows"]}


def test_q1_highest_revenue_product(env):
    body = env.ask("Which product generated the highest revenue?").json()
    expected = FRAME.group_by("product").agg(pl.col("revenue").sum()).sort("revenue", descending=True)
    assert body["type"] == "sql" and body["table"]["rows"][0][0] == expected["product"][0]
    assert body["table"]["rows"][0][1] == pytest.approx(expected["revenue"][0], abs=0.01)
    assert body["chart"]["data"][0]["type"] == "bar" and body["sql"].startswith("SELECT")
    assert body["answer"] == "Explained in plain words."


def test_q2_unsupported_profit(env):
    body = env.ask("What is the most profitable region?").json()
    assert body["type"] == "unsupported" and "profit" in body["answer"] and body["table"] is None


def test_q3_lowest_month(env):
    body = env.ask("Which month had the lowest performance?").json()
    got = table_dict(body, "month", "total_revenue")
    mar = FRAME.filter(pl.col("order_date").dt.month() == 3)["revenue"].sum()
    assert got["2026-03"] == pytest.approx(mar, abs=0.01)
    assert body["table"]["rows"][0][1] == min(got.values())


def test_q4_top_customers(env):
    body = env.ask("Top 5 customers by revenue").json()
    exp = FRAME.group_by("customer_id").agg(pl.col("revenue").sum()).sort("revenue", descending=True).head(5)
    assert [r[0] for r in body["table"]["rows"]] == exp["customer_id"].to_list()


def test_q5_correlation(env):
    body = env.ask("Is there a relationship between discounts and sales?").json()
    exp = FRAME.select(pl.corr("discount", "revenue")).item()
    assert body["table"]["rows"][0][0] == pytest.approx(exp, abs=1e-4) and body["chart"] is None


def test_q7_q1_vs_q2(env):
    body = env.ask("Compare Q1 and Q2 revenue").json()
    got = table_dict(body, "quarter", "total_revenue")
    q1 = FRAME.filter(pl.col("order_date").dt.month() <= 3)["revenue"].sum()
    assert got["Q1"] == pytest.approx(q1, abs=0.01) and set(got) == {"Q1", "Q2"}


def test_q8_average_order_value_by_region(env):
    body = env.ask("Average order value by region").json()
    got = table_dict(body, "region", "average_order_value")
    for region, rev, orders in FRAME.group_by("region").agg(pl.col("revenue").sum(), pl.col("order_id").n_unique().alias("n")).iter_rows():
        assert got[region] == pytest.approx(rev / orders, abs=0.01)


def test_q9_weather_refused(env):
    assert env.ask("What's the weather?").json()["type"] == "unsupported"


def test_q10_how_are_we_doing_gives_line_chart(env):
    body = env.ask("How are we doing?").json()
    assert body["chart"]["data"][0]["type"] == "scatter" and len(body["table"]["rows"]) == 6


def test_q6_why_sales_decreased_in_march(env):
    r = env.ask("Why did sales decrease in March?")
    body = r.json()
    assert r.status_code == 200 and body["type"] == "root_cause"
    assert "18.5%" in body["answer"] and "Feb 2026" in body["answer"]
    assert body["analysis"]["drill_down"]["label"] == "Smartphone in Delta"
    observed = " ".join(body["insights"]["observed"])
    assert "Smartphone" in observed and "Delta" in observed
    assert body["insights"]["recommendations"] and body["insights"]["limitations"]
    assert body["chart"]["layout"]["barmode"] == "group" and body["method"] and body["sql"] is None
    assert body["table"]["rows"][0][1] == "Total"


def test_model_writes_drop_table_guard_blocks_then_repair_succeeds(env):
    body = env.ask("please drop it").json()
    assert body["type"] == "sql" and len(body["table"]["rows"]) == 6
    assert env.calls.count("assistant_repair") == 1
    assert env.ask("How are we doing?").json()["type"] == "sql"      # data is still intact


def test_wrong_column_is_repaired_once(env):
    body = env.ask("use a bad column").json()
    assert body["type"] == "sql" and env.calls.count("assistant_repair") == 1


def test_model_that_keeps_attacking_gets_a_polite_failure(env):
    body = env.ask("always evil").json()
    assert body["type"] == "failed" and "rephras" in body["answer"].lower() and body["table"] is None
    assert env.calls.count("assistant_repair") == 1


def test_http_errors(env):
    assert env.ask("hi", "nope").status_code == 404
    assert env.ask("hi", "d2").status_code == 409
    assert env.ask("   ").status_code == 422
    assert env.ask("x" * 600).status_code == 422
    env.fake_llm()   # the LLM goes down
    assert env.ask("anything").status_code == 503


def test_history_is_saved_in_order_with_evidence(env):
    env.ask("How are we doing?")
    env.ask("Why did sales decrease in March?")
    hist = env.get("/datasets/d1/chat/history").json()
    assert [m["role"] for m in hist] == ["user", "assistant", "user", "assistant"]
    assert hist[0]["content"] == "How are we doing?"
    assert hist[1]["evidence"]["type"] == "sql" and hist[3]["evidence"]["type"] == "root_cause"
    assert hist[3]["evidence"]["analysis"]["drill_down"]["label"] == "Smartphone in Delta"
    assert env.get("/datasets/nope/chat/history").status_code == 404


def test_conversation_history_is_scoped_retrievable_and_used_for_followups(env, monkeypatch):
    from ai_assistant import routes as chat_routes
    from ai_assistant.query_generator import _user_prompt
    from ai_assistant.routes import ChatRequest

    contexts = []

    def answer(_path, question, _roles, previous):
        contexts.append(previous)
        return {"type": "sql", "answer": f"Calculated answer to: {question}", "table": {"columns": ["value"], "rows": [[1]]},
                "chart": None, "sql": "SELECT 1"}

    monkeypatch.setattr(chat_routes, "answer_question", answer)
    with env.Session() as db:
        first = chat_routes.chat("d1", ChatRequest(question="How are we doing?", conversation_id="sales-follow-up"), db)
        chat_routes.chat("d1", ChatRequest(question="Which product generated the highest revenue?", conversation_id=first["conversation_id"]), db)
        assert contexts[1] == [
            {"role": "user", "content": "How are we doing?"},
            {"role": "assistant", "content": "Calculated answer to: How are we doing?"},
        ]
        prompt = _user_prompt("Which product generated the highest revenue?", "Dataset schema", contexts[1])
        assert "User: How are we doing?" in prompt
        assert "DataPilot: Calculated answer to: How are we doing?" in prompt
        assert "Question: Which product generated the highest revenue?" in prompt

        separate = chat_routes.chat("d1", ChatRequest(question="Which product generated the highest revenue?", conversation_id="separate-chat"), db)
        assert contexts[2] == []

        conversations = chat_routes.chat_conversations("d1", db)
        assert {item["conversation_id"] for item in conversations} == {"sales-follow-up", "separate-chat"}
        titles = {item["conversation_id"]: item["title"] for item in conversations}
        assert titles["sales-follow-up"] == "How are we doing?"
        history = chat_routes.chat_history("d1", conversation_id="sales-follow-up", db=db)
        assert [item["role"] for item in history] == ["user", "assistant", "user", "assistant"]
        assert all(item["conversation_id"] == "sales-follow-up" for item in history)
        other_history = chat_routes.chat_history("d1", conversation_id="separate-chat", db=db)
        assert other_history[0]["role"] == "user"
        assert other_history[0]["content"] == "Which product generated the highest revenue?"
        assert len(other_history) == 2
        assert separate["conversation_id"] == "separate-chat"


def test_chat_conversation_migration_preserves_existing_messages(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE chat_messages (id VARCHAR(32) PRIMARY KEY, dataset_id VARCHAR(32), "
            "role VARCHAR(10), content TEXT, evidence JSON, created_at DATETIME)"
        ))
        connection.execute(text(
            "INSERT INTO chat_messages (id, dataset_id, role, content) VALUES ('old', 'd1', 'user', 'Hello')"
        ))

    migrate_chat_conversations(engine)

    columns = {column["name"] for column in inspect(engine).get_columns("chat_messages")}
    assert "conversation_id" in columns
    with engine.connect() as connection:
        assert connection.execute(text("SELECT content FROM chat_messages WHERE id = 'old'")).scalar_one() == "Hello"
    engine.dispose()


def test_privacy_mode_hides_values_and_never_sends_rows(env, monkeypatch):
    monkeypatch.setenv("ASSISTANT_PRIVACY_MODE", "true")
    seen = []

    def spy(system, user, purpose):
        seen.append(user)
        return PLANS["highest revenue"]

    def no_rows(*args):
        raise AssertionError("result rows must not be sent to the LLM in privacy mode")

    env.fake_llm(json_fn=spy, text_fn=no_rows)
    body = env.ask("Which product generated the highest revenue?").json()
    assert "Smartphone" not in seen[0] and "Delta" not in seen[0]
    assert body["type"] == "sql" and "Revenue by product" in body["answer"]
