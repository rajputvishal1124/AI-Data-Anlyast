"""Tries to break in. No AI key needed."""
import time

import duckdb
import pytest

import database
from database import DuckDatabase, QueryFailed, UnsafeQuery, check_sql, load_file

NOT_SELECT = [
    "DROP TABLE sales",
    "DELETE FROM sales",
    "UPDATE sales SET price = 0",
    "INSERT INTO sales SELECT * FROM sales",
    "CREATE TABLE copy AS SELECT * FROM sales",
    "COPY sales TO 'stolen.csv'",
    "ATTACH 'other.db'",
    "INSTALL httpfs",
    "SET enable_external_access = true",
    "SELECT 1; DROP TABLE sales",
    "SELECT 1; SELECT 2",
    "",
]


@pytest.mark.parametrize("sql", NOT_SELECT)
def test_only_one_select_is_allowed(shop, sql):
    with pytest.raises(UnsafeQuery):
        shop.run(sql)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_csv('/etc/passwd', sep=':')",
    "SELECT * FROM read_text('/etc/passwd')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM glob('/*')",
    "SELECT * FROM read_csv('https://example.com/x.csv')",
])
def test_select_cannot_read_files_or_the_internet(shop, sql):
    with pytest.raises(QueryFailed):
        shop.run(sql)


def test_locks_hold_even_if_the_select_check_is_skipped(shop):
    for sql in ("DROP TABLE sales", "SET enable_external_access = true", "SET memory_limit = '99GB'"):
        with pytest.raises(duckdb.Error):
            shop.con.cursor().execute(sql)


def test_slow_query_is_stopped(shop, monkeypatch):
    monkeypatch.setattr(database, "TIMEOUT_SECONDS", 1)
    started = time.time()
    with pytest.raises(QueryFailed, match="longer than"):
        shop.run("SELECT count(*) FROM range(10000000) a, range(1000000) b WHERE a.range * b.range % 7 = 3")
    assert time.time() - started < 10
    assert shop.run("SELECT 1 AS ok").table.iloc[0, 0] == 1  # still works afterwards


def test_long_results_are_cut(shop):
    result = shop.run("SELECT * FROM sales")
    assert len(result.table) == database.MAX_ROWS and result.was_cut


def test_normal_queries_pass():
    for sql in ("SELECT 1;", "WITH a AS (SELECT 1 AS x) SELECT x FROM a", "SELECT 1 UNION ALL SELECT 2 -- done"):
        assert check_sql(sql)


@pytest.mark.parametrize("name,text", [("a.csv", "Customer ID,Order Total,Order Total,2020\nA1,10.5,1,2\nB2,20,3,4\n")])
def test_uploaded_file_gets_clean_columns(tmp_path, name, text):
    (tmp_path / name).write_text(text)
    load_file(tmp_path / name, tmp_path / "u.duckdb", "My File (1)")
    table = DuckDatabase(tmp_path / "u.duckdb").tables()[0]
    assert table.name == "my_file_1" and table.row_count == 2
    assert [c for c, _ in table.columns] == ["customer_id", "order_total", "order_total_1", "c_2020"]
