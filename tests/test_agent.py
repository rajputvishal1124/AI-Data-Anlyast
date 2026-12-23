"""Tests the agent's steps with a pretend AI, so no key is needed."""
import json

import pandas as pd

import charts
from agent import Analyst, ModelError


def pretend(*replies):
    """An AI that gives these replies in order, and remembers what it was sent."""
    queue, seen = list(replies), []

    def model(system, user):
        seen.append((system, user))
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    model.seen = seen
    return model


def sql(text):
    return json.dumps({"can_answer": True, "sql": text})


def test_good_answer(shop):
    model = pretend("```json\n" + sql("SELECT count(*) AS n FROM sales") + "\n```", "There are 1,044,848 rows.")
    answer = Analyst(shop, "Revenue = money", model).ask("How many rows?")
    assert answer.status == "ok" and answer.table.iloc[0, 0] == 1_044_848
    assert answer.message == "There are 1,044,848 rows."
    assert "Revenue = money" in model.seen[0][0] and "customer_id" in model.seen[0][0]


def test_error_is_sent_back_and_fixed(shop):
    model = pretend(sql("SELECT nope FROM sales"), sql("SELECT 1 AS n"), "One.")
    answer = Analyst(shop, "", model).ask("?")
    assert answer.status == "ok" and len(answer.errors) == 1
    assert "nope" in model.seen[1][1]


def test_gives_up_after_three_tries(shop):
    model = pretend("not json", sql("SELECT nope FROM sales"), sql("SELECT nope2 FROM sales"))
    answer = Analyst(shop, "", model).ask("?")
    assert answer.status == "failed" and len(answer.errors) == 3 and len(model.seen) == 3


def test_unsafe_query_is_blocked_without_retry(shop):
    model = pretend(sql("DROP TABLE sales"))
    answer = Analyst(shop, "", model).ask("Delete everything")
    assert answer.status == "blocked" and answer.table is None and len(model.seen) == 1


def test_says_when_data_has_no_answer(shop):
    model = pretend('{"can_answer": false, "reason": "There are no costs."}')
    answer = Analyst(shop, "", model).ask("Profit?")
    assert answer.status == "no_data" and answer.message == "There are no costs."


def test_table_still_shows_if_summary_fails(shop):
    answer = Analyst(shop, "", pretend(sql("SELECT 1 AS n"), ModelError("down"))).ask("?")
    assert answer.status == "ok" and answer.message == "" and answer.table.iloc[0, 0] == 1


def test_follow_up_sees_the_last_question(shop):
    model = pretend(sql("SELECT 1 AS n"), "One.", sql("SELECT 2 AS n"), "Two.")
    analyst = Analyst(shop, "", model)
    first = analyst.ask("First question")
    analyst.ask("And now?", history=[first])
    assert "First question" in model.seen[2][1]


def test_chart_choice():
    frame = pd.DataFrame
    assert charts.pick(frame({"month": ["2011-01", "2011-02", "2011-03"], "revenue": [1, 2, 3]})) == ("line", "month", "revenue")
    assert charts.pick(frame({"country": ["a", "b"], "revenue": [1, 2]})) == ("bar", "country", "revenue")
    assert charts.pick(frame({"customer_id": [1, 2], "revenue": [1.5, 2]})) == ("bar", "customer_id", "revenue")
    assert charts.pick(frame({"stock_code": ["1", "2"], "name": ["a", "b"], "units": [1, 2]})) == ("bar", "name", "units")
    assert charts.pick(frame({"revenue": [5]})) is None
    assert charts.pick(frame({"a": ["x", "y"], "b": ["z", "w"]})) is None
    for data in ({"month": ["2011-01", "2011-02", "2011-03"], "r": [1, -2, None]}, {"c": ["a", None], "r": [1, -2]}):
        assert charts.draw(frame(data)) is not None


def test_saved_examples_run_and_show_real_product_names(shop):
    from pathlib import Path

    for example in json.loads((Path(__file__).parent.parent / "examples.json").read_text(encoding="utf-8")):
        table = shop.run(example["sql"]).table
        assert not table.empty
        if "product" in table:
            assert table["product"].str.isupper().all()  # staff notes are in lower case


def test_key_settings_come_from_env(monkeypatch):
    from agent import ModelSettings, settings_from_env

    monkeypatch.setenv("AI_API_KEY", "")
    monkeypatch.setenv("AI_MODEL", "m")
    assert settings_from_env() is None
    monkeypatch.setenv("AI_API_KEY", " k ")
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    assert settings_from_env() == ModelSettings("k", "m", "")
