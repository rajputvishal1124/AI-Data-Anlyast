"""Checks the correct answers themselves. Each one is worked out a second time in pandas,
written separately from the SQL. If the two ways disagree, the test question is wrong."""
import csv
from pathlib import Path

import pandas as pd
import pytest

from grading import is_correct

HERE = Path(__file__).parent
QUESTIONS = list(csv.DictReader(open(HERE / "questions.csv", encoding="utf-8")))

raw = pd.read_parquet(HERE.parent / "data" / "online_retail.parquet")
raw["money"] = raw["quantity"] * raw["price"]
raw["month"] = raw["invoice_date"].dt.to_period("M").astype(str)
raw["year"] = raw["invoice_date"].dt.year
first = raw["invoice"].str[0]
money = raw[first != "A"]
cancelled = raw[first == "C"]
sales = raw[first.str.isdigit() & (raw["quantity"] > 0) & (raw["price"] > 0)]
known = sales.dropna(subset=["customer_id"])


def real(d):
    return d[d["stock_code"].str[:5].str.fullmatch(r"\d{5}")]


def one(value):
    return pd.DataFrame({"v": [value]})


def by(series, n=None):
    if n:
        series = series.sort_values(ascending=False).head(n)
    return series.reset_index()


orders = sales["invoice"].nunique()
per_customer = known.groupby("customer_id")["invoice"].nunique()
customer_money = money.groupby("customer_id")["money"].sum()
monthly = money.groupby("month")["money"].sum()
in_2011 = sales[sales["year"] == 2011]
first_month = known.sort_values("invoice_date").drop_duplicates("customer_id")["month"]
country = sales.groupby("country").agg(m=("money", "sum"), n=("invoice", "nunique"))
country = country[country["n"] >= 10]
one_per_order = sales.drop_duplicates("invoice")
month_2011 = in_2011.groupby("month")

PANDAS = {
    1: one(money["money"].sum()),
    2: one(orders),
    3: one(known["customer_id"].nunique()),
    4: one(sales["money"].sum() / orders),
    5: one(sales["quantity"].sum()),
    6: one(cancelled["invoice"].nunique()),
    7: one(round(100 * cancelled["invoice"].nunique() / (cancelled["invoice"].nunique() + orders), 2)),
    8: one(real(sales)["stock_code"].nunique()),
    9: by(customer_money, 10),
    10: by(money[money["country"] != "United Kingdom"].groupby("country")["money"].sum(), 5),
    11: by(real(sales).groupby("stock_code")["quantity"].sum(), 10),
    12: by(real(money).groupby("stock_code")["money"].sum(), 10),
    13: by(country["m"] / country["n"], 1),
    14: by(one_per_order["invoice_date"].dt.day_name().value_counts(), 1),
    15: by(per_customer, 5),
    16: by(real(cancelled).groupby("stock_code")["invoice"].nunique(), 5),
    17: by(monthly),
    18: by(month_2011["invoice"].nunique()),
    19: by(first_month[first_month.str.startswith("2010")].value_counts()),
    20: by(money[money["year"] >= 2010].groupby("year")["money"].sum()),
    21: by(monthly, 1),
    22: by(month_2011["customer_id"].nunique()),
    23: by(month_2011["money"].sum() / month_2011["invoice"].nunique()),
    24: one(round(100 * (per_customer >= 2).mean(), 2)),
    25: one(round(100 * customer_money.nlargest(10).sum() / money["money"].sum(), 2)),
    26: one(round(100 * (monthly["2011-11"] / monthly["2010-11"] - 1), 2)),
    27: one(len(set(known[known["year"] == 2010]["customer_id"]) - set(known[known["year"] == 2011]["customer_id"]))),
}


@pytest.mark.parametrize("row", [q for q in QUESTIONS if q["correct_sql"]], ids=lambda q: q["id"])
def test_sql_and_pandas_agree(shop, row):
    assert is_correct(PANDAS[int(row["id"])], shop.run(row["correct_sql"]).table), row["question"]


def test_every_question_is_covered():
    assert len(QUESTIONS) == 30
    assert {int(q["id"]) for q in QUESTIONS if q["correct_sql"]} == set(PANDAS)


def test_grading_is_strict():
    right = pd.DataFrame({"month": ["2011-01", "2011-02"], "n": [5, 6]})
    dates = pd.to_datetime(["2011-02-01", "2011-01-01"])
    assert is_correct(right, pd.DataFrame({"extra": ["x", "y"], "count": [6, 5], "m": dates}))
    assert not is_correct(right, pd.DataFrame({"m": ["2011-01", "2011-02"], "n": [6, 5]}))  # swapped
    assert not is_correct(right, right.head(1))  # missing row
    assert not is_correct(right, None)
