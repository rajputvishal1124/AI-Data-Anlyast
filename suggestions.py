"""Builds ready-made questions from the columns of any table. Fixed rules, no AI."""
import re

from charts import is_id
from database import QueryFailed, Table

NUMBER = re.compile(r"INT|DOUBLE|FLOAT|REAL|DECIMAL|NUMERIC", re.I)
DATE = re.compile(r"DATE|TIMESTAMP", re.I)
TEXT = re.compile(r"CHAR|TEXT|ENUM|BOOL", re.I)
MONEY = re.compile(r"revenue|sales|amount|total|profit|income|cost|spend|spent|value|charges?|fees?|quantity|qty|units", re.I)
AVERAGE = re.compile(r"rating|score|age|price|rate|percent|pct|temp|marks|salary|height|weight|avg|average|mean|tenure|duration", re.I)
NOT_A_MEASURE = re.compile(r"^(index|row|sr|sno|s_no|year|month|day|hour|week|zip|pin|pincode|zipcode|postal|phone|mobile|lat|lon|lng|latitude|longitude|unnamed.*)$", re.I)
SAMPLE = 20000  # rows looked at when counting different values


def _words(name: str) -> str:
    return name.replace("_", " ")


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _different_values(db, table: Table) -> dict[str, tuple[int, int]]:
    """For each column: (how many different values, how many filled-in values)."""
    names = [c for c, _ in table.columns][:40]
    picks = ", ".join(f"COUNT(DISTINCT {_quoted(n)}), COUNT({_quoted(n)})" for n in names)
    row = db.run(f"SELECT {picks} FROM (SELECT * FROM {_quoted(table.name)} LIMIT {SAMPLE}) AS s").table.iloc[0]
    return {n: (int(row.iloc[i * 2]), int(row.iloc[i * 2 + 1])) for i, n in enumerate(names)}


def suggest(db, table: Table) -> list[dict]:
    """Up to 5 questions, each with the SQL that answers it."""
    if not table.row_count or not table.columns:
        return []
    try:
        different = _different_values(db, table)
    except QueryFailed:  # for example a column type that can't be counted
        different = {}

    measures, groups, dates = [], [], []
    for name, kind in table.columns:
        values, filled = different.get(name, (0, 0))
        if DATE.search(kind):
            if values > 1:
                dates.append(name)
        elif NUMBER.search(kind) and not is_id(name) and not NOT_A_MEASURE.match(name):
            if values > 2:
                measures.append(name)
            elif values == 2:
                groups.append(name)  # a yes/no column stored as 0 and 1
        elif TEXT.search(kind) and 2 <= values <= 60 and values <= filled / 2:
            groups.append(name)
    # Money-like columns first; averages (like rating) after plain ones.
    measures.sort(key=lambda n: 0 if MONEY.search(n) and not AVERAGE.search(n) else 2 if AVERAGE.search(n) else 1)

    source, found = _quoted(table.name), []

    def add(question: str, sql: str) -> None:
        found.append({"question": question, "sql": sql})

    def measure(name: str) -> tuple[str, str, str]:
        """Return (word, SQL, result name). Adding up ratings or prices makes no sense, so average those."""
        if AVERAGE.search(name):
            return "average", f"ROUND(AVG({_quoted(name)}), 2)", f"average_{name}"
        return "total", f"ROUND(SUM({_quoted(name)}), 2)", f"total_{name}"

    if measures and groups:
        word, sql, result = measure(measures[0])
        group = groups[0]
        add(
            f"What is the {word} {_words(measures[0])} for each {_words(group)}?",
            f"SELECT {_quoted(group)},\n       {sql} AS {_quoted(result)}\nFROM {source}\n"
            f"GROUP BY {_quoted(group)}\nORDER BY {_quoted(result)} DESC NULLS LAST\nLIMIT 15",
        )
    if dates:
        day = _quoted(dates[0])
        month = f"strftime({day}, '%Y-%m')" if db.dialect == "DuckDB" else f"to_char({day}, 'YYYY-MM')"
        if measures:
            word, sql, result = measure(measures[0])
            question = f"How did the {word} {_words(measures[0])} change each month?"
        else:
            sql, result, question = "COUNT(*)", "rows", f"How many rows are there each month, by {_words(dates[0])}?"
        add(
            question,
            f"SELECT {month} AS month,\n       {sql} AS {_quoted(result)}\nFROM {source}\n"
            f"WHERE {day} IS NOT NULL\nGROUP BY 1\nORDER BY 1",
        )
    if groups:
        group = groups[1] if len(groups) > 1 else groups[0]
        add(
            f"How many rows are there for each {_words(group)}?",
            f"SELECT {_quoted(group)},\n       COUNT(*) AS row_count\nFROM {source}\n"
            f"GROUP BY {_quoted(group)}\nORDER BY row_count DESC\nLIMIT 15",
        )
    if measures:
        name = _quoted(measures[1] if len(measures) > 1 else measures[0])
        add(
            f"What are the lowest, average and highest {_words(measures[1] if len(measures) > 1 else measures[0])}?",
            f"SELECT MIN({name}) AS lowest,\n       ROUND(AVG({name}), 2) AS average,\n       MAX({name}) AS highest\nFROM {source}",
        )
    checks = "\nUNION ALL\n".join(
        "SELECT '{}' AS column_name, COUNT(*) - COUNT({}) AS missing_values FROM {}".format(n.replace("'", "''"), _quoted(n), source)
        for n, _ in table.columns[:20]
    )
    add("Which columns have missing values?", f"{checks}\nORDER BY missing_values DESC, column_name")
    return found
