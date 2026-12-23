"""Loads data and runs SQL safely.

The AI writes the SQL, so every query is treated as untrusted:
  1. check_sql()  - only one SELECT is allowed
  2. the database is opened read-only, with file and internet access off
  3. slow queries are stopped and long results are cut
"""
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pandas as pd

MAX_ROWS = 1000
TIMEOUT_SECONDS = 20


class UnsafeQuery(Exception):
    """The query is not a single SELECT, so it was never run."""


class QueryFailed(Exception):
    """The query was allowed but the database returned an error."""


@dataclass
class Table:
    name: str
    columns: list[tuple[str, str]]  # (column name, type)
    row_count: int
    sample: pd.DataFrame


@dataclass
class Result:
    table: pd.DataFrame
    was_cut: bool = field(default=False)  # True when there were more than MAX_ROWS rows


def check_sql(sql: str) -> str:
    """Return the cleaned query, or raise UnsafeQuery."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise UnsafeQuery("The query is empty.")
    try:
        # DuckDB's own parser splits and labels the statements without running them.
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as error:
        raise QueryFailed(str(error)) from error
    if len(statements) != 1:
        raise UnsafeQuery("Only one query can run at a time.")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise UnsafeQuery("Only SELECT queries are allowed. This one tries to do something else.")
    return sql


def clean_name(name: str) -> str:
    """'Customer ID' -> 'customer_id', 'StockCode' -> 'stock_code'."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name).strip())
    name = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower() or "column"
    return f"c_{name}" if name[0].isdigit() else name


def _unique(names: list[str]) -> list[str]:
    seen, out = set(), []
    for name in names:
        candidate, n = name, 2
        while candidate in seen:
            candidate, n = f"{name}_{n}", n + 1
        seen.add(candidate)
        out.append(candidate)
    return out


def load_file(source: Path, db_path: Path, table_name: str) -> None:
    """Copy a CSV, Excel or Parquet file into a new DuckDB file."""
    db_path.unlink(missing_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        kind = source.suffix.lower()
        if kind == ".csv":
            try:
                rel = con.read_csv(str(source))
            except duckdb.Error:  # often an older Excel export that isn't UTF-8
                rel = con.from_df(pd.read_csv(source, encoding="cp1252"))
        elif kind == ".parquet":
            rel = con.read_parquet(str(source))
        elif kind == ".xlsx":
            rel = con.from_df(pd.read_excel(source))
        else:
            raise ValueError("Please use a .csv, .xlsx or .parquet file.")
        names = _unique([clean_name(c) for c in rel.columns])
        picks = ", ".join(
            '"{}" AS "{}"'.format(old.replace('"', '""'), new)
            for old, new in zip(rel.columns, names)
        )
        rel.project(picks).create(clean_name(table_name))
    finally:
        con.close()


def _to_frame(columns: list[str], rows: list[tuple]) -> pd.DataFrame:
    rows = [[float(v) if isinstance(v, Decimal) else v for v in row] for row in rows]
    return pd.DataFrame(rows, columns=_unique(list(columns)))


class DuckDatabase:
    """A DuckDB file, opened read-only and locked."""

    dialect = "DuckDB"

    def __init__(self, db_path: Path):
        self.con = duckdb.connect(str(db_path), read_only=True)
        # Order matters: the last line stops any query from undoing the ones above it.
        self.con.execute("SET enable_external_access = false")
        self.con.execute("SET memory_limit = '2GB'")
        self.con.execute("SET threads = 2")
        self.con.execute("SET lock_configuration = true")

    def run(self, sql: str) -> Result:
        sql = check_sql(sql)
        cursor = self.con.cursor()
        timer = threading.Timer(TIMEOUT_SECONDS, cursor.interrupt)
        timer.start()
        try:
            cursor.execute(sql)
            columns = [d[0] for d in cursor.description]
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except duckdb.InterruptException as error:
            raise QueryFailed(f"The query took longer than {TIMEOUT_SECONDS} seconds.") from error
        except duckdb.Error as error:
            raise QueryFailed(str(error)) from error
        finally:
            timer.cancel()
            cursor.close()
        return Result(_to_frame(columns, rows[:MAX_ROWS]), was_cut=len(rows) > MAX_ROWS)

    def tables(self) -> list[Table]:
        names = [r[0] for r in self.con.cursor().execute("SHOW TABLES").fetchall()]
        return [_describe(self, n) for n in names]

    def _columns(self, name: str) -> list[tuple[str, str]]:
        rows = self.con.cursor().execute(f'DESCRIBE "{name}"').fetchall()
        return [(r[0], r[1]) for r in rows]


class PostgresDatabase:
    """Your own PostgreSQL database. Always use a read-only login as well."""

    dialect = "PostgreSQL"

    def __init__(self, url: str):
        self.url = url
        self._query("SELECT 1")  # fail early if the address or password is wrong

    def _query(self, sql: str) -> tuple[list[str], list[tuple]]:
        import psycopg

        options = f"-c statement_timeout={TIMEOUT_SECONDS * 1000}"
        with psycopg.connect(self.url, options=options, connect_timeout=10) as con:
            con.read_only = True
            with con.cursor() as cursor:
                # prepare=True makes PostgreSQL itself refuse two queries in one.
                cursor.execute(sql, prepare=True)
                return [d.name for d in cursor.description], cursor.fetchmany(MAX_ROWS + 1)

    def run(self, sql: str) -> Result:
        import psycopg

        sql = check_sql(sql)
        try:
            columns, rows = self._query(sql)
        except psycopg.Error as error:
            raise QueryFailed(str(error)) from error
        return Result(_to_frame(columns, rows[:MAX_ROWS]), was_cut=len(rows) > MAX_ROWS)

    def tables(self) -> list[Table]:
        _, rows = self._query(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' ORDER BY table_name LIMIT 30"
        )
        return [_describe(self, r[0]) for r in rows]

    def _columns(self, name: str) -> list[tuple[str, str]]:
        safe = name.replace("'", "''")
        _, rows = self._query(
            "SELECT column_name, data_type FROM information_schema.columns "
            f"WHERE table_schema = 'public' AND table_name = '{safe}' ORDER BY ordinal_position"
        )
        return rows


def _describe(db, name: str) -> Table:
    quoted = '"' + name.replace('"', '""') + '"'
    count = db.run(f"SELECT count(*) AS n FROM {quoted}").table.iloc[0, 0]
    sample = db.run(f"SELECT * FROM {quoted} LIMIT 5").table
    return Table(name, db._columns(name), int(count), sample)


def schema_text(tables: list[Table]) -> str:
    """What the AI sees: table and column names, types, and 5 sample rows. Never the whole file."""
    parts = []
    for t in tables:
        columns = "\n".join(f"  {name} {kind}" for name, kind in t.columns)
        parts.append(
            f"Table {t.name} ({t.row_count:,} rows)\n{columns}\n"
            f"Sample rows:\n{t.sample.to_csv(index=False).strip()}"
        )
    return "\n\n".join(parts)


def is_date(value) -> bool:
    return isinstance(value, (date, datetime, pd.Timestamp))
