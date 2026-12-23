"""Ready-made questions must work on any file, without an AI key."""
import pytest

from database import DuckDatabase, load_file
from suggestions import suggest

FILES = {
    "orders": "Order ID,Order Date,City,Sales Amount,Rating\n" + "".join(
        f"{i},2026-0{i % 9 + 1}-1{i % 9},{['Pune', 'Delhi', 'Akola'][i % 3]},{i * 10.5},{i % 5 + 1}\n" for i in range(60)),
    "only_text": "Name,Comment\nA,hello\nB,\nC,bye\n",
    "only_numbers": "x,y\n1,2\n3,4\n5,7\n",
    "awkward": "Customer's \"Name\",select,Pincode,% change\n" + "".join(f"P{i % 3},g{i % 2},41100{i % 9},{i}\n" for i in range(30)),
    "one_row": "a,b\n1,x\n",
}


@pytest.mark.parametrize("name", FILES)
def test_every_question_runs(tmp_path, name):
    (tmp_path / "f.csv").write_text(FILES[name])
    load_file(tmp_path / "f.csv", tmp_path / "f.duckdb", name)
    db = DuckDatabase(tmp_path / "f.duckdb")
    questions = suggest(db, db.tables()[0])
    assert questions  # there is always something to click
    for item in questions:
        assert not db.run(item["sql"]).table.empty, item


def test_picks_sensible_questions(tmp_path):
    (tmp_path / "f.csv").write_text(FILES["orders"])
    load_file(tmp_path / "f.csv", tmp_path / "f.duckdb", "orders")
    db = DuckDatabase(tmp_path / "f.duckdb")
    questions = [q["question"] for q in suggest(db, db.tables()[0])]
    assert questions[0] == "What is the total sales amount for each city?"
    assert questions[1] == "How did the total sales amount change each month?"
    assert not any("order id" in q for q in questions)
    assert not any("total rating" in q for q in questions)


def test_empty_file_has_no_questions(tmp_path):
    (tmp_path / "f.csv").write_text("a,b\n")
    load_file(tmp_path / "f.csv", tmp_path / "f.duckdb", "empty")
    db = DuckDatabase(tmp_path / "f.duckdb")
    assert suggest(db, db.tables()[0]) == []
